# 功能：向量库门面——双后端分发（Milvus 混合检索主力 / Chroma 降级）
# 数据流向：chunk →(parser 解析切块)→ 活跃后端 index/search；Milvus 异常自动降级 Chroma
# 数据形状示例：
#   add in: {"doc_id":3,"title":"盘点制度","category":"库存","content":"# ...","scope":"GLOBAL"}
#   query out: [{"text":"...","doc_id":"3","title":"盘点制度","score":0.83,"category":"库存"}]
# 环境变量：RAG_STORE=milvus|chroma（默认 milvus）；RAG_MILVUS_URI；CHROMA_DIR
import logging
import os
from typing import Any

from app.rag.parser import chunk_document as parse_chunks

log = logging.getLogger("rag.store")

CHROMA_DIR = os.getenv(
    "CHROMA_DIR",
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data", "chroma")),
)
COLLECTION = "jxc_knowledge"

_client = None
_collection = None


def _prefer_milvus() -> bool:
    return os.getenv("RAG_STORE", "milvus").lower() != "chroma"


# ---------------- Chroma 后端（降级路径，原有实现） ----------------

def _get_collection():
    global _client, _collection
    if _collection is None:
        import chromadb
        os.makedirs(CHROMA_DIR, exist_ok=True)
        _client = chromadb.PersistentClient(path=os.path.abspath(CHROMA_DIR))
        _collection = _client.get_or_create_collection(
            name=COLLECTION,
            metadata={"hnsw:space": "cosine"},
        )
    return _collection


def _chroma_index(doc: dict[str, Any], chunks: list[dict[str, Any]]) -> int:
    from app.rag.embedder import embed_documents
    if not chunks:
        return 0
    coll = _get_collection()
    embeddings = embed_documents([c["text"] for c in chunks])
    ids = [f"d{doc.get('doc_id')}_c{c['chunk_index']}" for c in chunks]
    coll.add(
        ids=ids,
        documents=[c["text"] for c in chunks],
        embeddings=embeddings,
        metadatas=[{
            "doc_id": c["doc_id"],
            "title": c["title"],
            "category": c["category"],
            "chunk_index": c["chunk_index"],
            "scope": str(doc.get("scope") or "GLOBAL"),
        } for c in chunks],
    )
    return len(chunks)


def _chroma_delete(doc_id: str) -> int:
    coll = _get_collection()
    try:
        got = coll.get(where={"doc_id": str(doc_id)})
        n = len(got.get("ids") or [])
    except Exception:
        n = 0
    coll.delete(where={"doc_id": str(doc_id)})
    return n


def _chroma_search(query: str, top_k: int = 5, category: str | None = None,
                   scope: str | None = None) -> list[dict[str, Any]]:
    from app.rag.embedder import embed_query
    coll = _get_collection()
    if coll.count() == 0:
        return []
    qvec = embed_query(query)
    conds = []
    if category:
        conds.append({"category": category})
    if scope:
        conds.append({"$or": [{"scope": "GLOBAL"}, {"scope": str(scope)}]})
    if not conds:
        where = None
    elif len(conds) == 1:
        where = conds[0]
    else:
        where = {"$and": conds}
    res = coll.query(
        query_embeddings=[qvec],
        n_results=min(top_k, coll.count()),
        include=["documents", "metadatas", "distances"],
        where=where,
    )
    hits: list[dict[str, Any]] = []
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]
    for text, meta, dist in zip(docs, metas, dists, strict=False):
        hits.append({
            "text": text,
            "doc_id": meta.get("doc_id"),
            "title": meta.get("title"),
            "category": meta.get("category"),
            "chunk_index": meta.get("chunk_index"),
            "score": round(1.0 - float(dist), 4),
        })
    return hits


# ---------------- 对外门面（自动分发） ----------------

def index_document(doc: dict[str, Any]) -> int:
    """索引一篇文档：parser 解析切块 → 活跃后端写入（先删后写，幂等）。"""
    chunks = parse_chunks(doc)
    if not chunks:
        return 0
    if _prefer_milvus():
        try:
            from app.rag import milvus_store
            milvus_store.delete_document(str(doc.get("doc_id")))
            return milvus_store.index_document(doc, chunks)
        except Exception as e:
            log.warning("milvus index 失败，降级 Chroma: %s", e)
    try:
        _chroma_delete(str(doc.get("doc_id")))
    except Exception:
        pass
    return _chroma_index(doc, chunks)


def delete_document(doc_id: str) -> int:
    n = 0
    try:
        from app.rag import milvus_store
        n += milvus_store.delete_document(str(doc_id))
    except Exception:
        pass
    try:
        n += _chroma_delete(str(doc_id))
    except Exception:
        pass
    return n


def search(query: str, top_k: int = 5, category: str | None = None,
           scope: str | None = None) -> list[dict[str, Any]]:
    """语义检索 top_k。scope=门店权限（GLOBAL+本店）。
    Milvus 混合检索（dense+BM25+RRF）优先，失败降级 Chroma。"""
    if _prefer_milvus():
        try:
            from app.rag import milvus_store
            return milvus_store.search(query, top_k=top_k, category=category, scope=scope)
        except Exception as e:
            log.warning("milvus search 失败，降级 Chroma: %s", e)
    return _chroma_search(query, top_k=top_k, category=category, scope=scope)


def stats() -> dict[str, Any]:
    """库状态（可观测）：报告活跃后端。"""
    if _prefer_milvus():
        try:
            from app.rag import milvus_store
            st = milvus_store.stats()
            if "error" not in st:
                return st
        except Exception:
            pass
    coll = _get_collection()
    return {"backend": "chroma", "collection": COLLECTION, "chunks": coll.count(),
            "dir": os.path.abspath(CHROMA_DIR)}
