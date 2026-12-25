# 功能：检索侧门店权限过滤测试——GLOBAL 可见、他人门店不可见、管理员不过滤
# 用法：python tests/test_rag_scope.py（直接写入 Chroma 测试目录后清理）
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))




def _use_backend(name):
    """切换活跃后端：chroma=临时目录 / milvus=临时库文件；返回还原函数。"""
    import os as _os

    from app.rag import store as st
    old_store = _os.environ.get("RAG_STORE", "milvus")
    old_chroma = st.CHROMA_DIR
    if name == "chroma":
        import tempfile
        tmp = tempfile.mkdtemp(prefix="chroma_scope_")
        st.CHROMA_DIR = tmp
        st._client = None
        st._collection = None
        _os.environ["RAG_STORE"] = "chroma"
    else:
        import tempfile
        tmp = tempfile.mktemp(suffix=".db", prefix="milvus_scope_")
        _os.environ["RAG_MILVUS_URI"] = tmp
        _os.environ["RAG_STORE"] = "milvus"
        from app.rag import milvus_store
        milvus_store._reset_client()

    def restore():
        import shutil
        _os.environ["RAG_STORE"] = old_store
        if name == "chroma":
            st.CHROMA_DIR = old_chroma
            st._client = None
            st._collection = None
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            from app.rag import milvus_store
            milvus_store._reset_client()
            for suf in ("", "-wal", "-shm"):
                try:
                    _os.remove(tmp + suf)
                except OSError:
                    pass
    return restore


def _scope_roundtrip_core():
    from app.rag import store as st
    try:
        # 索引三篇：GLOBAL ×1、门店101 ×1、门店202 ×1
        st.index_document({
            "doc_id": "g1", "title": "全局盘点制度", "category": "库存",
            "scope": "GLOBAL",
            "content": "# 盘点管理制度\n月度盘点、抽盘、差异复盘流程全公司适用。",
        })
        st.index_document({
            "doc_id": "s101", "title": "101店盘点差异", "category": "门店",
            "scope": "101",
            "content": "# 101店盘点差异\n101门店11月差异2件，样机出样未录单。",
        })
        st.index_document({
            "doc_id": "s202", "title": "202店促销细则", "category": "门店",
            "scope": "202",
            "content": "# 202店促销细则\n202门店冬季满减加码赠品细则。",
        })

        # 管理员（无 scope）：全部可见
        all_hits = st.search("盘点", top_k=10, scope=None)
        ids = {h["doc_id"] for h in all_hits}
        assert {"g1", "s101", "s202"} <= ids, f"admin should see all: {ids}"

        # 门店 101：只 GLOBAL + 自己，绝不能看到 202
        h101 = st.search("盘点 促销", top_k=10, scope="101")
        ids101 = {h["doc_id"] for h in h101}
        assert "s202" not in ids101, f"101 must NOT see 202: {ids101}"
        assert "s101" in ids101 and "g1" in ids101, ids101

        # 门店 202：看不到 101
        h202 = st.search("盘点 差异", top_k=10, scope="202")
        ids202 = {h["doc_id"] for h in h202}
        assert "s101" not in ids202, f"202 must NOT see 101: {ids202}"

        # 私有文档对「其他门店」物理不可见（无权数据进不了上下文）
        h_other = st.search("样机出样 未录单", top_k=5, scope="999")
        assert all(h["doc_id"] != "s101" for h in h_other), h_other
    finally:
        pass


def test_scope_filter_roundtrip_chroma():
    restore = _use_backend("chroma")
    try:
        _scope_roundtrip_core()
    finally:
        restore()


def test_scope_filter_roundtrip_milvus():
    restore = _use_backend("milvus")
    try:
        _scope_roundtrip_core()
    finally:
        restore()


def _peek_core():
    from app.rag import store as st
    try:
        st.index_document({
            "doc_id": "only101", "title": "101店专属", "category": "门店",
            "scope": "101",
            "content": "# 101店专属制度\n本店赠品每日限30份。",
        })
        from app.rag.service import peek
        assert peek("赠品 限30份", scope="101"), "101 should see own doc"
        assert peek("赠品 限30份", scope="202") == [], "202 must see nothing"
        assert peek("赠品 限30份", scope=None), "admin sees all"
    finally:
        pass


def test_scope_peek_chroma():
    restore = _use_backend("chroma")
    try:
        _peek_core()
    finally:
        restore()


def test_scope_peek_milvus():
    restore = _use_backend("milvus")
    try:
        _peek_core()
    finally:
        restore()
