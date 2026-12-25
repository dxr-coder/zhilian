# 功能：多进程批量入库（对标参考项目 write_milvus.py · 生产者-消费者）
# 数据流向：目录扫描 .md → parser 解析切块（生产者进程）→ Queue(maxsize=20)
#          → Milvus 写入（消费者进程）→ None 终止信号
# 用法：python scripts/bulk_ingest.py <md目录> [--backend milvus|chroma]
import multiprocessing
import os
import sys
import time
from multiprocessing import Queue

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ai-service"))


def file_parser_process(dir_path: str, output_queue: Queue, batch_size: int = 20):
    """进程1：解析目录下所有 .md/.txt 并分批放入队列（参考同构）。"""
    print(f"[parser] 扫描目录: {dir_path}")
    files = [
        os.path.join(dir_path, f)
        for f in os.listdir(dir_path)
        if f.endswith(".md") or f.endswith(".txt")
    ]
    if not files:
        print("[parser] 未找到 .md/.txt 文件")
        output_queue.put(None)
        return

    from app.rag.parser import chunk_document
    batch = []
    ok_files = 0
    for fp in files:
        try:
            content = open(fp, encoding="utf-8", errors="ignore").read()
            name = os.path.splitext(os.path.basename(fp))[0]
            chunks = chunk_document({
                "doc_id": name, "title": name, "category": "导入", "content": content,
            })
            if chunks:
                batch.extend(chunks)
                ok_files += 1
            if len(batch) >= batch_size:
                output_queue.put(batch.copy())
                batch.clear()
        except Exception as e:
            print(f"[parser] 解析失败 {fp}: {e}")
    if batch:
        output_queue.put(batch)
    output_queue.put(None)
    print(f"[parser] 完成：处理 {len(files)} 个文件（成功 {ok_files}）")


def writer_process(input_queue: Queue, backend: str):
    """进程2：从队列读 chunk 批次写入向量库。"""
    print(f"[writer] 启动 backend={backend}")
    os.environ["RAG_STORE"] = backend
    from app.rag import store
    total = 0
    while True:
        chunks = input_queue.get()  # 阻塞
        if chunks is None:
            break
        if isinstance(chunks, list) and chunks:
            # 组装成伪 doc（scope=GLOBAL）
            doc = {"doc_id": chunks[0].get("doc_id"), "title": chunks[0].get("title"),
                   "category": chunks[0].get("category"), "scope": "GLOBAL"}
            # 逐 chunk 写（store.index_document 会重新切块 → 这里直连后端）
            if backend == "milvus":
                from app.rag import milvus_store
                milvus_store.delete_document(str(doc["doc_id"]))
                total += milvus_store.index_document(doc, chunks)
            else:
                total += store._chroma_index(doc, chunks)
            print(f"[writer] 累计入写: {total}")
    print(f"[writer] 结束，总计写入 {total} chunks")


def main():
    if len(sys.argv) < 2:
        print("用法: python scripts/bulk_ingest.py <md目录> [--backend milvus|chroma]")
        sys.exit(1)
    dir_path = sys.argv[1]
    backend = "milvus"
    if "--backend" in sys.argv:
        backend = sys.argv[sys.argv.index("--backend") + 1]

    os.environ.setdefault("RAG_STORE", backend)
    # 注意：Milvus Lite 单文件同一时刻只允许一个进程打开——
    # 父进程不得连接，由 writer 子进程独占打开（ensure_collection 在 writer 内完成）。

    q: Queue = Queue(maxsize=20)  # 防内存溢出
    t0 = time.time()
    p1 = multiprocessing.Process(target=file_parser_process, args=(dir_path, q))
    p2 = multiprocessing.Process(target=writer_process, args=(q, backend))
    p1.start()
    p2.start()
    p1.join()
    p2.join()
    print(f"全部完成，耗时 {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
