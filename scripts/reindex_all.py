# 功能：知识库全量重索引（parser 改动后同步 Milvus）
# 数据流向：MySQL knowledge_doc(PUBLISHED) → store.index_document（先删后写幂等）→ Milvus
# 用途：缩块/breadcrumb/rerank 等 parser 或索引结构变更后执行；可重复跑
# 用法：python scripts/reindex_all.py   （约 3~8 分钟，取决于语料量与模型缓存）
import os
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "ai-service"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_HOME", "D:/huggingface_cache")

from app.rag import store  # noqa: E402


def load_docs_from_mysql() -> list[dict]:
    env = dict(os.environ)
    env["PATH"] = r"D:\MySql\MySqll\bin;" + env.get("PATH", "")
    q = subprocess.run(
        ["mysql", "-uroot", "-p123456", "--default-character-set=utf8mb4", "-N", "-e",
         "SELECT id, title, category, content, IFNULL(store_id,'') FROM jxc.knowledge_doc "
         "WHERE status='PUBLISHED' ORDER BY id"],
        capture_output=True, env=env,
    )
    docs = []
    for line in q.stdout.decode("utf-8", errors="replace").split("\n"):
        if "\t" not in line:
            continue
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        doc_id, title, category, content, sid = parts[0], parts[1], parts[2], "\t".join(parts[3:-1]), parts[-1]
        docs.append({
            "doc_id": doc_id,
            "title": title,
            "category": category,
            "content": content.replace("\\n", "\n"),
            "scope": "GLOBAL",  # 公司级制度全局可见；门店专属后续按 store_id 映射
        })
    return docs


def main() -> int:
    docs = load_docs_from_mysql()
    print(f"docs={len(docs)}", flush=True)
    if len(docs) < 40:
        print("MySQL 解析异常，中止", flush=True)
        return 2
    t0 = time.time()
    total = 0
    fails = 0
    for i, doc in enumerate(docs, 1):
        try:
            n = store.index_document(doc)
            total += n
            print(f"[{i}/{len(docs)}] chunks={n:>4}  {doc['title']}", flush=True)
        except Exception as e:
            fails += 1
            print(f"[{i}/{len(docs)}] FAIL {type(e).__name__}: {e}  {doc['title']}", flush=True)
    st = store.stats()
    print(f"DONE {time.time()-t0:.0f}s total_chunks={total} fails={fails} | {st}", flush=True)
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
