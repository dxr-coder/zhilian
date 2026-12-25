# 功能：知识切块——按标题/段落切，控制长度，带来源元数据
# 数据流向：{doc_id,title,category,content} → [{text,doc_id,title,category,chunk_index}]
# 数据形状示例：
#   in: {"doc_id":1,"title":"安全库存制度","category":"库存","content":"# 总则\n安全库存..."}
#   out: [{"text":"总则\n安全库存...","doc_id":1,"title":"安全库存制度",
#          "category":"库存","chunk_index":0}]

import re
from typing import Any

MAX_CHARS = int(__import__("os").getenv("RAG_CHUNK_CHARS", "400"))
OVERLAP = int(__import__("os").getenv("RAG_CHUNK_OVERLAP", "60"))


def _split_sections(content: str) -> list[str]:
    """按 Markdown 标题或空行分段。"""
    parts = re.split(r"\n(?=#{1,4}\s)|\n{2,}", content)
    return [p.strip() for p in parts if p and p.strip()]


def _pack(sections: list[str]) -> list[str]:
    """过长段再按字符滑窗切，带重叠。"""
    chunks: list[str] = []
    buf = ""
    for sec in sections:
        if len(sec) > MAX_CHARS:
            if buf:
                chunks.append(buf)
                buf = ""
            start = 0
            while start < len(sec):
                end = min(start + MAX_CHARS, len(sec))
                chunks.append(sec[start:end])
                if end >= len(sec):
                    break
                start = max(end - OVERLAP, start + 1)
            continue
        if len(buf) + len(sec) + 1 <= MAX_CHARS:
            buf = (buf + "\n" + sec) if buf else sec
        else:
            if buf:
                chunks.append(buf)
            buf = sec
    if buf:
        chunks.append(buf)
    return chunks


def chunk_document(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """单篇文档 → 切块列表（含元数据）。"""
    content = doc.get("content") or ""
    sections = _split_sections(content)
    texts = _pack(sections)
    out = []
    for i, t in enumerate(texts):
        out.append({
            "text": t,
            "doc_id": str(doc.get("doc_id")),
            "title": doc.get("title") or "",
            "category": doc.get("category") or "通用",
            "chunk_index": i,
        })
    return out
