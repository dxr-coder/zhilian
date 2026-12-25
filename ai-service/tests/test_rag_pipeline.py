# 功能：RAG 管道单测——切块/索引/召回（不依赖 LLM 的部分）
# 用法：python tests/test_rag_pipeline.py  （需 researchflow 环境）
# 数据流向：种子文档 → chunk → index → search → 断言命中

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_chunker_shapes():
    from app.rag.chunker import chunk_document
    chunks = chunk_document({
        "doc_id": 1,
        "title": "安全库存制度",
        "category": "库存",
        "content": "# 总则\n安全库存低于20要补货。\n\n## 补货\n按日均×14天。",
    })
    assert chunks, "should produce chunks"
    assert chunks[0]["doc_id"] == "1"
    assert chunks[0]["title"] == "安全库存制度"
    assert all("text" in c and c["text"].strip() for c in chunks)


def test_index_and_retrieve():
    """隔离到临时 Milvus 库测试（避免与主库 51 篇语料互相干扰）。"""
    import tempfile

    from app.rag import milvus_store
    from app.rag.store import delete_document, index_document, search, stats

    tmp = tempfile.mktemp(suffix=".db", prefix="rag_pipe_")
    old_uri = os.environ.get("RAG_MILVUS_URI")
    old_store = os.environ.get("RAG_STORE")
    os.environ["RAG_MILVUS_URI"] = tmp
    os.environ["RAG_STORE"] = "milvus"
    milvus_store._reset_client()
    try:
        doc = {
            "doc_id": "test-rag-1",
            "title": "审批阈值制度",
            "category": "流程",
            "content": "采购单金额超过5000元必须管理员审批后才能下采购订单。",
        }
        n = index_document(doc)
        assert n >= 1, "index should chunk"
        hits = search("采购超过5000要审批吗", top_k=3)
        assert hits, "should recall something"
        assert any(h.get("doc_id") == "test-rag-1" for h in hits), f"hits={hits}"
        st = stats()
        assert st["chunks"] >= 1
        delete_document("test-rag-1")
    finally:
        if old_uri is None:
            os.environ.pop("RAG_MILVUS_URI", None)
        else:
            os.environ["RAG_MILVUS_URI"] = old_uri
        if old_store is None:
            os.environ.pop("RAG_STORE", None)
        else:
            os.environ["RAG_STORE"] = old_store
        milvus_store._reset_client()
        for suf in ("", "-wal", "-shm"):
            try:
                os.remove(tmp + suf)
            except OSError:
                pass


def main() -> int:
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    ok = 0
    for fn in fns:
        try:
            fn()
            ok += 1
            print(f"  [PASS] {fn.__name__}")
        except Exception as e:
            print(f"  [FAIL] {fn.__name__}: {type(e).__name__}: {e}")
    print(f"Result: {ok}/{len(fns)} pass")
    return 0 if ok == len(fns) else 1


if __name__ == "__main__":
    sys.exit(main())
