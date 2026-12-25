# 功能：入库质量报告——每篇文档的块数/长度分布/结构指标（摄取管道体检）
# 数据流向：MySQL 51篇 + data/incoming 9文件 → chunk_document 模拟切块 → 统计报表
# 数据形状：每行 {title, chunks, avg_len, min_len, max_len, breadcrumb覆盖率}
# 用法：python scripts/ingest_report.py
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "ai-service"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from app.rag.parser import chunk_document  # noqa: E402


def load_mysql_docs():
    import subprocess
    env = dict(os.environ)
    env["PATH"] = r"D:\MySql\MySqll\bin;" + env.get("PATH", "")
    q = subprocess.run(
        ["mysql", "-uroot", "-p123456", "--default-character-set=utf8mb4",
         "-N", "-e", "SELECT title, category, content FROM jxc.knowledge_doc "
                     "WHERE status='PUBLISHED' ORDER BY id"],
        capture_output=True, env=env)
    docs = []
    for line in q.stdout.decode("utf-8", errors="replace").split("\n"):
        if "\t" not in line:
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        docs.append({"title": parts[0], "category": parts[1],
                     "content": "\t".join(parts[2:]).replace("\\n", "\n")})
    return docs


def main() -> int:
    t0 = time.time()
    rows = []
    docs = load_mysql_docs()
    print(f"MySQL docs = {len(docs)}", flush=True)
    for i, d in enumerate(docs, 1):
        chunks = chunk_document(d)
        lens = [len(c["text"]) for c in chunks] or [0]
        bc = sum(1 for c in chunks if c["text"].startswith("【"))
        rows.append({
            "title": d["title"], "src": "mysql",
            "chunks": len(chunks), "avg": sum(lens) // max(len(lens), 1),
            "min": min(lens), "max": max(lens),
            "bc": f"{bc}/{len(chunks)}",
        })
        print(f"[{i}/{len(docs)}] chunks={len(chunks)} avg={rows[-1]['avg']}  {d['title']}",
              flush=True)

    IN = os.path.join(ROOT, "ai-service", "data", "incoming")
    for f in sorted(os.listdir(IN)):
        path = os.path.join(IN, f)
        ext = os.path.splitext(f)[1].lower()
        raw = open(path, "rb").read()
        doc = {"doc_id": "r", "title": os.path.splitext(f)[0],
               "category": "导入", "content": "", "data": raw, "filename": f}
        if ext not in (".pdf", ".docx", ".xlsx", ".pptx"):
            doc["content"] = raw.decode("utf-8", errors="replace")
            doc.pop("data", None)
        try:
            chunks = chunk_document(doc)
            lens = [len(c["text"]) for c in chunks] or [0]
            bc = sum(1 for c in chunks if c["text"].startswith("【"))
            rows.append({
                "title": f, "src": "file",
                "chunks": len(chunks), "avg": sum(lens) // max(len(lens), 1),
                "min": min(lens), "max": max(lens),
                "bc": f"{bc}/{len(chunks)}",
            })
        except Exception as e:
            rows.append({"title": f, "src": "file", "chunks": 0,
                         "avg": 0, "min": 0, "max": 0, "bc": f"ERR:{e}"})

    print("\n===== 入库质量报告 =====")
    print(f"{'title':<38} {'src':<6} {'chunks':>6} {'avg':>6} {'min':>6} {'max':>6} breadcrumb")
    total_c = 0
    thin = 0
    for r in rows:
        total_c += r["chunks"]
        if r["chunks"] == 0 or (r["src"] == "mysql" and r["avg"] < 500):
            thin += 1
        print(f"{r['title'][:36]:<38} {r['src']:<6} {r['chunks']:>6} "
              f"{r['avg']:>6} {r['min']:>6} {r['max']:>6} {r['bc']}")
    print(f"\nTOTAL docs={len(rows)} chunks={total_c} thin/err={thin} "
          f"time={time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
