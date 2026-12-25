# 功能：文档解析层（生产级第一波：缩块 + breadcrumb + 多格式）
# 数据流向：content → unstructured 元素级解析(md/文本/docx/xlsx/pdf) → 标题层级合并(顺序+depth 栈)
#          → >1200 字语义分块(percentile 断点) → 每块加 breadcrumb(文档名前缀)
#          → chunk_document(doc) 兼容原接口 [{text,doc_id,title,category,chunk_index}]
# 与参考实现的差异说明：unstructured>=0.26 不再暴露 element_id，
#   故用「文档顺序 + category_depth 维护标题栈」重建父子关系（语义等价 parent_id 方案）。
# 第一波改动（2026-12-11，两轮调参）：
#   ① MAX_CHUNK_CHARS：5800 → 1500 → **800**（业界主流 300~800 字/块 ≈ 500~1000 tokens；
#      1500 仍偏大，对齐 RAGFlow/LangChain 默认区间；块小对齐准，直接攻 Hit@1）
#   ② 重叠 overlap：120 字（800 的 15%，业界 10~20%）防语义拦腰切断
#   ③ breadcrumb：每块 text 前拼「【文档名】」——检索命中块自带出处上下文
#   ④ 多格式 + 清洗：docx/xlsx/pdf 分区 + 页码/水印/空行清洗
# 数据形状示例：
#   in:  {"doc_id":7,"title":"盘点管理制度","category":"库存","content":"# 盘点管理制度\\n## 盘点类型\\n..."}
#   out: [{"text":"【盘点管理制度】\\n盘点类型 -> 月度盘点...","doc_id":"7","title":"盘点管理制度","category":"库存","chunk_index":0}]
import io
import os
import re
from typing import Any

from app.rag.chunker import chunk_document as _fallback_chunk  # 解析失败时的兜底

MAX_CHUNK_CHARS = int(os.getenv("RAG_MAX_CHUNK_CHARS", "800"))        # 业界主流 300~800 字/块
SEMANTIC_THRESHOLD = int(os.getenv("RAG_SEMANTIC_THRESHOLD", "1600"))  # >1600 才语义切（800~1600 硬切）
BREAKPOINT_PERCENTILE = float(os.getenv("RAG_SEMANTIC_PERCENTILE", "95"))
# 独立小段打包目标长度（纯文本无层级时聚合，避免碎片）
PACK_TARGET = int(os.getenv("RAG_PACK_TARGET", "400"))

_MD_HEADING = re.compile(r"^#{1,4}\s", re.M)
_SENT_SPLIT = re.compile(r"(?<=[。！？；!?；\n])")
_EXT = re.compile(r"\.(md|markdown|txt|docx|xlsx|xls|pptx|pdf)$", re.I)
# 页码行：12 / 第3页 / 第3页共10页 / - 5 - （独立成行才删）
_PAGE_NO = re.compile(
    r"^\s*(?:第\s*\d+\s*页(?:\s*[（(]?\s*共\s*\d+\s*页\s*[)）]?)?|-\s*\d+\s*-|\d+\s*/\s*\d+|\d+)\s*$",
    re.M,
)


def clean_text(text: str) -> str:
    """基础文本清洗（生产级第一波）：
    ① 统一换行 ② 去控制字符 ③ 删页码行 ④ 连续重复行去重（水印特征）
    ⑤ 连续空行压成一个 ⑥ 首尾去空白。不做语义改写——只删噪声不删事实。"""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = _PAGE_NO.sub("", text)
    # 连续重复行去重（页眉/水印常逐行重复）
    lines = text.split("\n")
    out: list[str] = []
    for ln in lines:
        s = ln.strip()
        if s and out and out[-1].strip() == s:
            continue
        out.append(ln)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _partition(content: str):
    """unstructured 元素级解析：按扩展名/内容特征路由。"""
    os.environ.setdefault("UNSTRUCTURED_DISABLE_NOTICE", "1")
    # 扩展名路由（由 _partition_bytes / chunk_document 传入 content 时已在内存，
    # docx/xlsx 二进制走 _partition_bytes；此处仍按文本特征分流 md/纯文本）
    if _MD_HEADING.search(content):
        from unstructured.partition.md import partition_md
        return partition_md(text=content, mode="elements", strategy="fast")
    from unstructured.partition.text import partition_text
    return partition_text(text=content, mode="elements")


class _El:
    """轻量元素对象：兼容 merge_title_content 的 text/category/metadata 接口。"""

    def __init__(self, text: str, category: str = "NarrativeText", depth: int | None = None):
        self.text = text
        self.category = category
        class _M:
            category_depth = depth
            title = None
            languages = None
        self.metadata = _M()


def _partition_bytes(data: bytes, filename: str):
    """二进制格式分区（不依赖 unstructured.partition.auto——其 import 链在本环境段错误）：
    - .docx → python-docx 段落+表格（标题按 Heading 样式映射 depth）
    - .xlsx/.xls → openpyxl 逐 sheet（sheet 名作标题，单元格拼表格）
    - .pdf → fitz 提文本（扫描页 OCR 由调用方 routes 处理；此处兜底纯文本）
    返回元素列表，供 merge_title_content 继续走标题栈。"""
    name = (filename or "").lower()
    if name.endswith(".docx"):
        return _docx_elements(data)
    if name.endswith(".pptx"):
        return _pptx_elements(data)
    if name.endswith((".xlsx", ".xls")):
        return _xlsx_elements(data)
    if name.endswith(".pdf"):
        import fitz
        doc = fitz.open(stream=data, filetype="pdf")
        texts = [p.get_text("text") or "" for p in doc]
        out: list[_El] = []
        body = clean_text("\n".join(t for t in texts if t.strip()))
        # OCR 节流兜底：全文 < 1000 字视为疑似扫描件 → 只 OCR 前 3 页（防逐页卡死）
        if len(body) < 1000:
            try:
                import numpy as np
                from rapidocr_onnxruntime import RapidOCR
                ocr = RapidOCR()
                ocr_parts = []
                for i, page in enumerate(doc):
                    if i >= 3:
                        break
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
                    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                        pix.height, pix.width, pix.n)
                    if pix.n == 4:
                        img = img[:, :, :3]
                    result, _ = ocr(img)
                    if result:
                        ocr_parts.append("\n".join(line[1] for line in result))
                ocr_text = clean_text("\n".join(ocr_parts))
                if len(ocr_text) > len(body):
                    body = ocr_text
            except Exception:
                pass  # OCR 失败保留 fitz 文本
        if body:
            out.append(_El(body))
        # 表格专项：pdfplumber 抽结构化表格 → markdown（复杂表格不再是一坨乱文本）
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                for page in pdf.pages:
                    for tbl in (page.extract_tables() or []):
                        if not tbl or len(tbl) < 2:
                            continue
                        rows = []
                        for row in tbl:
                            cells = [("" if c is None else str(c).replace("|", "/")).strip()
                                     for c in row]
                            rows.append("| " + " | ".join(cells) + " |")
                        if rows:
                            ncol = len(tbl[0])
                            rows.insert(1, "| " + " | ".join(["---"] * ncol) + " |")
                            out.append(_El("\n".join(rows), category="Table"))
        except Exception:
            pass  # 表格抽取失败不影响正文
        return out
    # 未知扩展：尝试按纯文本解码
    return [_El(clean_text(data.decode("utf-8", errors="replace")))]


def _docx_elements(data: bytes) -> list[_El]:
    import io as _io

    import docx as _docx
    d = _docx.Document(_io.BytesIO(data))
    out: list[_El] = []
    depth_map = {"Heading 1": 1, "Heading 2": 2, "Heading 3": 3, "Heading 4": 4}
    for p in d.paragraphs:
        t = (p.text or "").strip()
        if not t:
            continue
        style = (p.style.name if p.style is not None else "") or ""
        if style.startswith("Heading") or style in depth_map:
            out.append(_El(t, category="Title", depth=depth_map.get(style, 2)))
        else:
            out.append(_El(t))
    # 表格 → markdown 管道表
    for tbl in d.tables:
        rows = []
        for row in tbl.rows:
            cells = [(c.text or "").replace("|", "/").strip() for c in row.cells]
            rows.append("| " + " | ".join(cells) + " |")
        if rows:
            rows.insert(1, "| " + " | ".join(["---"] * len(tbl.rows[0].cells)) + " |")
            out.append(_El("\n".join(rows), category="Table"))
    return out


def _xlsx_elements(data: bytes) -> list[_El]:
    import io as _io

    import openpyxl
    wb = openpyxl.load_workbook(_io.BytesIO(data), read_only=True, data_only=True)
    out: list[_El] = []
    for ws in wb.worksheets:
        out.append(_El(str(ws.title), category="Title", depth=1))
        rows = []
        for row in ws.iter_rows(values_only=True):
            if row is None:
                continue
            cells = ["" if v is None else str(v).replace("|", "/") for v in row]
            if any(c.strip() for c in cells):
                rows.append("| " + " | ".join(cells) + " |")
        if rows:
            header_n = len(rows[0].split("|")) - 2
            rows.insert(1, "| " + " | ".join(["---"] * max(header_n, 1)) + " |")
            out.append(_El("\n".join(rows), category="Table"))
    try:
        wb.close()
    except Exception:
        pass
    return out


def _pptx_elements(data: bytes) -> list[_El]:
    """PPTX：每页标题作 Title(depth=1)，页内文本框/表格逐段并入。"""
    import io as _io

    from pptx import Presentation
    prs = Presentation(_io.BytesIO(data))
    out: list[_El] = []
    for i, slide in enumerate(prs.slides, 1):
        title_text = ""
        texts = []
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            t = (shape.text_frame.text or "").strip()
            if not t:
                continue
            if shape == slide.shapes.title and not title_text:
                title_text = t
            else:
                texts.append(t)
        page_title = title_text or f"第{i}页"
        out.append(_El(page_title, category="Title", depth=1))
        for t in texts:
            out.append(_El(clean_text(t)))
        # 页内表格
        for shape in slide.shapes:
            if getattr(shape, "has_table", False):
                tbl = shape.table
                rows = []
                for row in tbl.rows:
                    cells = [(c.text or "").replace("|", "/").strip()
                             for c in row.cells]
                    rows.append("| " + " | ".join(cells) + " |")
                if len(rows) >= 2:
                    ncol = len(tbl.rows[0].cells)
                    rows.insert(1, "| " + " | ".join(["---"] * ncol) + " |")
                    out.append(_El("\n".join(rows), category="Table"))
    return out


def merge_title_content(elements) -> list[Any]:
    """标题层级合并（顺序 + category_depth 栈，等价参考项目的 parent_id 方案）：
    - Title：按 depth 维护栈；成为其后非标题元素的父；子标题文本拼 'A -> B' 链
    - 非 Title 且栈非空：内容并入当前栈顶标题文档（category 置 content）
    - 栈空的独立段落：单独保留（后续打包）
    """
    out: list[Any] = []
    stack: list[Any] = []          # 元素栈
    depths: list[int] = []         # 与栈对齐的 depth

    def _depth(el) -> int:
        d = getattr(el.metadata, "category_depth", None)
        try:
            return int(d)
        except (TypeError, ValueError):
            return -1

    for el in elements:
        try:
            if hasattr(el.metadata, "languages"):
                el.metadata.languages = None
        except Exception:
            pass
        category = getattr(el, "category", None) or getattr(el.metadata, "category", None)

        if category == "Title":
            depth = _depth(el)
            if depth < 0:
                depth = len(stack)
            # 弹出深度 >= 当前的（同级或更深的旧标题出栈）；弹出即定稿发射
            while stack and depths[-1] >= depth:
                out.append(stack.pop())
                depths.pop()
            if stack:
                el.text = stack[-1].text + " -> " + el.text
            try:
                el.metadata.title = el.text
            except Exception:
                pass
            stack.append(el)
            depths.append(depth)
            continue

        # 非标题
        if stack:
            parent = stack[-1]
            parent.text = parent.text + " " + (el.text or "")
            try:
                parent.metadata.category = "content"
            except Exception:
                pass
        else:
            out.append(el)

    out.extend(stack)
    return out


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    if na == 0 or nb == 0:
        return 1.0
    return 1.0 - dot / (na * nb)


def _hard_split(text: str, size: int = MAX_CHUNK_CHARS, overlap: int = 120) -> list[str]:
    out = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        out.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return out


def semantic_split(text: str) -> list[str]:
    """语义分块：句子 → 相邻句余弦距离 → percentile 断点切分。
    算法与 langchain SemanticChunker(breakpoint_threshold_type='percentile') 一致。"""
    if len(text) <= SEMANTIC_THRESHOLD:
        return _hard_split(text) if len(text) > MAX_CHUNK_CHARS else [text]
    sentences = [s.strip() for s in _SENT_SPLIT.split(text) if s and s.strip()]
    if len(sentences) < 3:
        return _hard_split(text)
    from app.rag.embedder import embed_documents
    vecs = embed_documents(sentences)
    dists = [_cosine(vecs[i], vecs[i + 1]) for i in range(len(vecs) - 1)]
    if not dists:
        return _hard_split(text)
    ordered = sorted(dists)
    idx = min(int(len(ordered) * BREAKPOINT_PERCENTILE / 100.0), len(ordered) - 1)
    threshold = ordered[idx]
    pieces: list[str] = []
    buf = ""
    for i, s in enumerate(sentences):
        buf = (buf + s) if buf else s
        if i < len(dists) and dists[i] >= threshold:
            pieces.append(buf)
            buf = ""
    if buf:
        pieces.append(buf)
    out: list[str] = []
    for p in pieces:
        if len(p) > MAX_CHUNK_CHARS:
            out.extend(_hard_split(p))
        else:
            out.append(p)
    return out or [text]


def _is_structured(el) -> bool:
    """结构化单元：标题链文档（含其归并内容）。"""
    cat = getattr(el, "category", None)
    if cat == "Title":
        return True
    return getattr(el.metadata, "category", None) == "content"


def _pack_standalone(items: list[Any]) -> list[str]:
    """无层级的独立小段按 PACK_TARGET 打包（保序）。"""
    texts: list[str] = []
    buf = ""
    for el in items:
        t = (el.text or "").strip()
        if not t:
            continue
        if len(buf) + len(t) + 1 <= PACK_TARGET:
            buf = (buf + "\n" + t) if buf else t
        else:
            if buf:
                texts.append(buf)
            buf = t
    if buf:
        texts.append(buf)
    return texts


def chunk_document(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """单篇文档 → 解析/层级合并/（语义）切块 → 每块加 breadcrumb 前缀。"""
    content = doc.get("content") or ""
    # 二进制格式（docx/xlsx/pdf/pptx）：data 走 _partition_bytes
    data = doc.get("data")
    filename = doc.get("filename") or doc.get("title") or ""
    if not data and not content.strip():
        return []
    try:
        if data:
            elements = _partition_bytes(data, filename)
            # 二进制分区后的元素逐个清洗（页码/重复行/控制字符）
            for el in elements:
                try:
                    if el.text:
                        el.text = clean_text(el.text)
                except Exception:
                    pass
        else:
            content = clean_text(content)   # 文本路径先清洗再解析
            if not content:
                return []
            elements = _partition(content)
        merged = merge_title_content(elements)

        structured = [m for m in merged if _is_structured(m)]
        standalone = [m for m in merged if not _is_structured(m)]

        raw_units: list[str] = []
        for m in structured:
            t = (m.text or "").strip()
            if t:
                raw_units.append(t)
        raw_units.extend(_pack_standalone(standalone))

        doc_title = (doc.get("title") or "").strip()
        out: list[dict[str, Any]] = []
        idx = 0
        for text in raw_units:
            # 只有超过 MAX_CHUNK 才需要切：长文优先语义切（保语义完整），阈值内直接用
            # （修复：1200~1500 字的单元不该触发语义切分——纯浪费 embedding 时间）
            if len(text) > MAX_CHUNK_CHARS:
                if len(text) > SEMANTIC_THRESHOLD:
                    pieces = semantic_split(text)
                else:
                    pieces = _hard_split(text)
            else:
                pieces = [text]
            for p in pieces:
                p = p.strip()
                if not p:
                    continue
                # breadcrumb：每块前拼文档名（若正文开头没有），检索命中自带出处上下文
                if doc_title and not p.startswith("【" + doc_title):
                    p = f"【{doc_title}】\n{p}"
                out.append({
                    "text": p,
                    "doc_id": str(doc.get("doc_id")),
                    "title": doc_title,
                    "category": doc.get("category") or "通用",
                    "chunk_index": idx,
                })
                idx += 1
        if out:
            return out
        return _fallback_chunk(doc)
    except Exception:
        try:
            return _fallback_chunk(doc)
        except Exception:
            return []
