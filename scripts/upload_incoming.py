# 功能：上传 data/incoming 真实文件 → 多格式解析入库（验证 docx/xlsx/pdf 链路）
# 数据流向：文件 → 按扩展名分流(pdf=fitz提文本/docx|xlsx=二进制交parser) → store.index_document → Milvus
# 用法：python scripts/upload_incoming.py
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "ai-service"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_HOME", "D:/huggingface_cache")

from app.rag import store  # noqa: E402

INCOMING = os.path.join(ROOT, "ai-service", "data", "incoming")


def pdf_to_text(raw: bytes) -> str:
    import fitz
    doc = fitz.open(stream=raw, filetype="pdf")
    parts = []
    ocr = None
    for page in doc:
        t = page.get_text("text") or ""
        if len(t.strip()) >= 20:
            parts.append(t)
            continue
        try:
            if ocr is None:
                from rapidocr_onnxruntime import RapidOCR
                ocr = RapidOCR()
            import numpy as np
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.height, pix.width, pix.n)
            if pix.n == 4:
                img = img[:, :, :3]
            result, _ = ocr(img)
            if result:
                parts.append("\n".join(line[1] for line in result))
        except Exception as e:
            print(f"  OCR fail: {e}")
    return "\n".join(parts)


def main() -> int:
    t0 = time.time()
    ok = 0
    for f in sorted(os.listdir(INCOMING)):
        path = os.path.join(INCOMING, f)
        ext = os.path.splitext(f)[1].lower()
        title = os.path.splitext(f)[0]
        raw = open(path, "rb").read()
        doc = {"doc_id": f"file-{title}", "title": title,
               "category": "导入", "scope": "GLOBAL"}
        if ext in (".pdf", ".docx", ".xlsx", ".xls", ".pptx"):
            # 统一走 parser data 路径（fitz 提文本 + pdfplumber 抽表格）——
            # 跳过 OCR：文本型 PDF 无需逐页 rapidocr（95页卡22分钟的教训）
            doc["data"] = raw
            doc["filename"] = f
            doc["content"] = ""
        else:
            doc["content"] = raw.decode("utf-8", errors="replace")
        try:
            n = store.index_document(doc)
            ok += 1
            print(f"OK chunks={n:>4}  {f}", flush=True)
        except Exception as e:
            print(f"FAIL {f}: {type(e).__name__}: {e}", flush=True)
    st = store.stats()
    print(f"DONE {time.time()-t0:.0f}s ok={ok} | {st}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
