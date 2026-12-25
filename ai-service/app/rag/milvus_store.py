# 功能：Milvus 向量后端（对标参考项目 milvus_db.py · 及格线）
# 数据流向：chunk 列表 → bge 稠密向量化 + 服务端 BM25 稀疏 → Milvus(Lite)
#          query → dense+sparse 双路 AnnSearch → RRF(k=100) 融合 → hits
# schema/索引参数与参考项目一致：
#   text: jieba + cnalphanumonly 分析器；BM25 函数(text→sparse)
#   sparse: SPARSE_INVERTED_INDEX / DAAT_MAXSCORE / k1=1.2 / b=0.75
#   dense: HNSW / IP / M=16 / efConstruction=64；dim=1024(bge-m3，2026-12-11 换型)
# 部署：Milvus Lite（本地文件，免 Docker）；URI 可切 http://host:19530 上 standalone
# scope 过滤：expr = scope=='GLOBAL' or scope=='<门店id>'（无权数据物理进不了上下文）
import os
import threading
from typing import Any

from app.rag.embedder import embed_documents, embed_query

MILVUS_URI = os.getenv("RAG_MILVUS_URI", "") or os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "milvus", "jxc_rag.db")
)
COLLECTION = os.getenv("RAG_MILVUS_COLLECTION", "jxc_knowledge")
DENSE_DIM = int(os.getenv("RAG_DENSE_DIM", "1024"))  # bge-m3；换模型必须同步 + 重建 collection
RRF_K = int(os.getenv("RAG_RRF_K", "100"))  # 参考项目 ranker_params k=100
# 融合策略可调：rrf(默认排名融合) / weighted(加权分数融合，按类目调 dense/bm25 权重)
RANKER_MODE = os.getenv("RAG_RANKER", "rrf").strip().lower()
DENSE_WEIGHT = float(os.getenv("RAG_DENSE_WEIGHT", "0.7"))
SPARSE_WEIGHT = float(os.getenv("RAG_SPARSE_WEIGHT", "0.3"))

_client = None
_loaded = False
_search_lock = threading.Lock()  # Lite 并发检索串行化


def _get_client():
    global _client
    if _client is None:
        from pymilvus import MilvusClient
        os.makedirs(os.path.dirname(MILVUS_URI), exist_ok=True)
        _client = MilvusClient(uri=MILVUS_URI)
    return _client


def _reset_client():
    """测试隔离用：断开并重读 RAG_MILVUS_URI（模块常量需随 env 更新）。"""
    global _client, _loaded, MILVUS_URI
    _client = None
    _loaded = False
    MILVUS_URI = os.getenv("RAG_MILVUS_URI", "") or os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "data", "milvus", "jxc_rag.db")
    )


def ensure_collection():
    """建表（幂等）：参考项目 schema + 索引参数。"""
    from pymilvus import DataType, Function, FunctionType, IndexType
    from pymilvus.client.types import MetricType

    client = _get_client()
    if client.has_collection(COLLECTION):
        return client
    schema = client.create_schema()
    schema.add_field("id", DataType.INT64, is_primary=True, auto_id=True)
    schema.add_field("text", DataType.VARCHAR, max_length=6000, enable_analyzer=True,
                     analyzer_params={"tokenizer": "jieba", "filter": ["cnalphanumonly"]})
    schema.add_field("doc_id", DataType.VARCHAR, max_length=64)
    schema.add_field("title", DataType.VARCHAR, max_length=1000)
    schema.add_field("category", DataType.VARCHAR, max_length=256)
    schema.add_field("scope", DataType.VARCHAR, max_length=64)
    schema.add_field("chunk_index", DataType.INT64)
    schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_field("dense", DataType.FLOAT_VECTOR, dim=DENSE_DIM)
    schema.add_function(Function(
        name="text_bm25_emb",
        input_field_names=["text"],
        output_field_names=["sparse"],
        function_type=FunctionType.BM25,
    ))
    ip = client.prepare_index_params()
    ip.add_index("sparse", index_name="sparse_inverted_index",
                 index_type="SPARSE_INVERTED_INDEX", metric_type="BM25",
                 params={"inverted_index_algo": "DAAT_MAXSCORE",
                         "bm25_k1": 1.2, "bm25_b": 0.75})
    ip.add_index("dense", index_name="dense_hnsw", index_type=IndexType.HNSW,
                 metric_type=MetricType.IP,
                 params={"M": 16, "efConstruction": 64})
    client.create_collection(collection_name=COLLECTION, schema=schema, index_params=ip)
    return client


def _ensure_loaded(client):
    global _loaded
    if _loaded:
        return
    try:
        client.load_collection(COLLECTION)
    except Exception:
        # Lite 某些版本自动 load；失败不阻塞（查询时再报）
        pass
    _loaded = True


def index_document(doc: dict[str, Any], chunks: list[dict[str, Any]]) -> int:
    """写入一批 chunk（store.chunk 后调用）：dense 手动向量化，sparse 由服务端 BM25 生成。"""
    if not chunks:
        return 0
    with _search_lock:
        return _index_locked(doc, chunks)


def _index_locked(doc, chunks):
    client = ensure_collection()
    texts = [c["text"] for c in chunks]
    vectors = embed_documents(texts)
    scope = str(doc.get("scope") or "GLOBAL")
    rows = []
    for c, vec in zip(chunks, vectors, strict=False):
        rows.append({
            "text": c["text"][:6000],
            "doc_id": str(c.get("doc_id")),
            "title": (c.get("title") or "")[:1000],
            "category": (c.get("category") or "通用")[:256],
            "scope": scope,
            "chunk_index": int(c.get("chunk_index") or 0),
            "dense": vec,
        })
    # 分批插入（防单批过大）
    for i in range(0, len(rows), 32):
        client.insert(COLLECTION, rows[i:i + 32])
    _ensure_loaded(client)
    return len(rows)


def delete_document(doc_id: str) -> int:
    with _search_lock:
        return _delete_locked(doc_id)


def _delete_locked(doc_id: str) -> int:
    client = ensure_collection()
    _ensure_loaded(client)
    try:
        before = client.query(COLLECTION, filter=f'doc_id == "{doc_id}"', output_fields=["id"])
    except Exception:
        before = []
    try:
        client.delete(COLLECTION, filter=f'doc_id == "{doc_id}"')
    except Exception:
        pass
    return len(before or [])


def _scope_expr(scope: str | None, category: str | None) -> str | None:
    conds = []
    if scope:
        conds.append(f'(scope == "GLOBAL" or scope == "{scope}")')
    if category:
        conds.append(f'category == "{category}"')
    return " and ".join(conds) if conds else None


# ---- 生产级第一波：RRF 后接 Cross-Encoder Rerank（攻 Hit@1 排序短板） ----
RERANK_ENABLED = os.getenv("RAG_RERANK", "1") == "1"
RERANK_MODEL = os.getenv("RAG_RERANK_MODEL", "BAAI/bge-reranker-base")
RERANK_CANDIDATES = int(os.getenv("RAG_RERANK_CANDIDATES", "20"))
_reranker = None
_rerank_lock = threading.Lock()


def _get_reranker():
    """懒加载 CrossEncoder；加载失败返回 None（检索降级为纯 RRF，不报错）。
    GPU 可用时上 cuda+FP16（4GB 显存与 embedder 共享，失败自动回落 CPU）。"""
    global _reranker
    if not RERANK_ENABLED:
        return None
    if _reranker is not None:
        return _reranker
    with _rerank_lock:
        if _reranker is None:
            try:
                from sentence_transformers import CrossEncoder
                os.environ.setdefault("HF_HUB_OFFLINE", "1")
                os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
                device = "cpu"
                try:
                    import torch
                    if torch.cuda.is_available():
                        device = "cuda"
                except Exception:
                    pass
                if device == "cuda":
                    try:
                        _reranker = CrossEncoder(
                            RERANK_MODEL, device="cuda",
                            model_kwargs={"torch_dtype": "float16"})
                        import logging
                        logging.getLogger(__name__).info("reranker loaded: %s on cuda", RERANK_MODEL)
                    except Exception:
                        _reranker = CrossEncoder(RERANK_MODEL)  # 显存不够回落 CPU
                else:
                    _reranker = CrossEncoder(RERANK_MODEL)
            except Exception:
                _reranker = None  # 降级：无 rerank 模型照样能查
    return _reranker


def _rerank(query: str, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对 RRF 候选做精排；模型不可用/失败 → 原序返回（降级）。"""
    if not hits or not RERANK_ENABLED:
        return hits
    ce = _get_reranker()
    if ce is None:
        return hits
    try:
        pairs = [(query, (h.get("text") or "")[:2000]) for h in hits]
        scores = ce.predict(pairs)
        for h, s in zip(hits, scores, strict=False):
            h["rrf_score"] = h.get("score")
            h["score"] = round(float(s), 4)
            h["source"] = "milvus_hybrid+rerank"
        hits.sort(key=lambda x: x["score"], reverse=True)
    except Exception:
        return hits
    return hits


def search(query: str, top_k: int = 5, category: str | None = None,
           scope: str | None = None) -> list[dict[str, Any]]:
    """混合检索：dense(语义) + sparse(BM25 关键词) → RRF(k=100) → Rerank 精排。"""

    with _search_lock:  # Lite/pymilvus 线程不安全：本函数整体串行
      return _search_locked(query, top_k, category, scope)


def _search_locked(query: str, top_k: int, category, scope):
    from pymilvus import AnnSearchRequest, RRFRanker
    client = ensure_collection()
    _ensure_loaded(client)
    cnt = client.collection_count(COLLECTION) if hasattr(client, "collection_count") else None
    try:
        cnt = client.get_collection_stats(COLLECTION).get("row_count", 0)
    except Exception:
        cnt = 0
    if not cnt:
        return []

    expr = _scope_expr(scope, category)
    q_dense = embed_query(query)
    # RRF 先取更多候选（rerank 精排的原料），再由 rerank 收敛到 top_k
    cand = max(RERANK_CANDIDATES, top_k * 2) if RERANK_ENABLED else max(top_k * 2, 8)
    dense_req = AnnSearchRequest(
        data=[q_dense], anns_field="dense",
        param={"metric_type": "IP"}, limit=cand, expr=expr)
    sparse_req = AnnSearchRequest(
        data=[query], anns_field="sparse",
        param={"metric_type": "BM25"}, limit=cand, expr=expr)
    # 融合策略可配：RAG_RANKER=rrf(默认) | weighted（RAG_DENSE_WEIGHT/RAG_SPARSE_WEIGHT 调权重）
    if RANKER_MODE == "weighted":
        from pymilvus import WeightedRanker
        ranker = WeightedRanker([DENSE_WEIGHT, SPARSE_WEIGHT])
    else:
        ranker = RRFRanker(k=RRF_K)
    results = client.hybrid_search(
        COLLECTION, [dense_req, sparse_req], ranker, limit=cand)

    hits: list[dict[str, Any]] = []
    for h in results[0] if results else []:
        ent = h.entity
        hits.append({
            "text": ent.get("text") or "",
            "doc_id": ent.get("doc_id") or "",
            "title": ent.get("title") or "",
            "category": ent.get("category") or "",
            "chunk_index": ent.get("chunk_index") or 0,
            "score": round(float(h.score), 4),
            "source": "milvus_hybrid",
        })
    hits = _rerank(query, hits)
    return hits[:top_k]


def stats() -> dict[str, Any]:
    try:
        client = ensure_collection()
        try:
            n = client.get_collection_stats(COLLECTION).get("row_count", 0)
        except Exception:
            n = 0
        return {"backend": "milvus-lite", "collection": COLLECTION, "chunks": n,
                "uri": os.path.abspath(MILVUS_URI), "rrf_k": RRF_K}
    except Exception as e:
        return {"backend": "milvus", "error": f"{type(e).__name__}: {e}"}
