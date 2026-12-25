# 功能：知识库服务入口——索引/删除/问答/状态（给 Java 与路由调用）
# 数据流向：Java 发布文档 → index_document；问句 → [语义缓存查] → run_rag → [句级溯源]
#          → {answer, sources, citations, cache, trace}
# 数据形状示例：
#   ask in:  {"question":"安全库存低于多少要补货？","history":[]}
#   ask out: {"status":"ok","answer":"...","sources":[{"title":"盘点制度","score":0.77}],
#             "citations":[{"sent":"低于20触发补货","title":"盘点制度"}],
#             "cache":"miss"}
# 生产级第一波新增（2026-12-12）：
#   ① 语义缓存：问题向量余弦≥0.90 直接复用缓存答案（RAG_SEMANTIC_CACHE=0 关闭，评测必关）
#   ② 句级溯源：答案句子 → 匹配命中 chunk → citations（独立字段，不污染 answer 正文）

import hashlib
import json
import os
import re
from typing import Any

from app.rag.embedder import embed_query
from app.rag.graph import run_rag
from app.rag.store import delete_document, index_document, search, stats

SEM_CACHE_ENABLED = os.getenv("RAG_SEMANTIC_CACHE", "1") == "1"
SEM_THRESHOLD = float(os.getenv("RAG_SEMANTIC_CACHE_THRESHOLD", "0.90"))
SEM_CACHE_KEY = "rag:semcache"
SEM_CACHE_MAX = int(os.getenv("RAG_SEMANTIC_CACHE_MAX", "500"))
_redis = None


def _get_redis():
    """懒连 Redis；失败返回 None（缓存降级为直查，不影响问答）。"""
    global _redis
    if not SEM_CACHE_ENABLED:
        return None
    if _redis is not None:
        return _redis
    try:
        import redis as _r
        _redis = _r.Redis(
            host=os.getenv("REDIS_HOST", "localhost"),
            port=int(os.getenv("REDIS_PORT", "6379")),
            decode_responses=True, socket_connect_timeout=1,
            socket_timeout=2,
            protocol=2)  # redis-py 8.x 默认发 HELLO，Redis 5 不支持（连不上会静默降级）
        _redis.ping()
    except Exception:
        _redis = None
    return _redis


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _sem_cache_get(question: str) -> dict[str, Any] | None:
    """语义缓存：问题向量 vs 缓存问题向量，余弦≥阈值命中。"""
    r = _get_redis()
    if r is None:
        return None
    try:
        q_vec = embed_query(question)
        entries = r.hgetall(SEM_CACHE_KEY) or {}
        best, best_sim = None, -1.0
        for field, payload in entries.items():
            if field == "__count__":
                continue
            try:
                e = json.loads(payload)
                sim = _cosine(q_vec, e.get("vec") or [])
                if sim > best_sim:
                    best, best_sim = e, sim
            except Exception:
                continue
        if best is not None and best_sim >= SEM_THRESHOLD:
            out = dict(best)
            out["cache"] = f"hit({best_sim:.2f})"
            out["trace"] = (out.get("trace") or []) + ["sem_cache_hit"]
            return out
    except Exception:
        return None
    return None


def _sem_cache_put(question: str, result: dict[str, Any]) -> None:
    """写入缓存（超上限按时间戳淘汰最老）。"""
    r = _get_redis()
    if r is None or result.get("status") != "ok":
        return
    try:
        import time as _t
        e = {
            "question": question,
            "vec": embed_query(question),
            "answer": result.get("answer"),
            "sources": result.get("sources"),
            "citations": result.get("citations"),
            "status": "ok",
            "ts": _t.time(),
        }
        field = hashlib.sha1(question.encode("utf-8")).hexdigest()
        r.hset(SEM_CACHE_KEY, field, json.dumps(e, ensure_ascii=False))
        if r.hlen(SEM_CACHE_KEY) > SEM_CACHE_MAX:
            all_e = r.hgetall(SEM_CACHE_KEY)
            scored = []
            for f, p in all_e.items():
                try:
                    scored.append((json.loads(p).get("ts", 0), f))
                except Exception:
                    scored.append((0, f))
            scored.sort()
            for _, f in scored[: len(scored) - SEM_CACHE_MAX]:
                r.hdel(SEM_CACHE_KEY, f)
    except Exception:
        pass  # 缓存写失败不影响主流程


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？；!?])", text) if s and s.strip()]


def _sent_match(sent: str, anchor: str) -> float:
    """句子-片段相似度：数字 token 全命中=强信号(1.0)，否则 4-gram 重叠率。
    LLM 措辞常与原文有差异（「超过」vs「金额超过」），纯子串匹配会漏。"""
    nums_s = set(re.findall(r"\d+", sent))
    nums_a = set(re.findall(r"\d+", anchor))
    if nums_s and nums_s <= nums_a:
        return 1.0
    ga = {sent[i:i + 4] for i in range(max(0, len(sent) - 3))}
    gb = {anchor[i:i + 4] for i in range(max(0, len(anchor) - 3))}
    if not ga:
        return 0.0
    return len(ga & gb) / len(ga)


def _citations(answer: str, sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """句级溯源：答案每句与命中 chunk 匹配 → 归属 title。
    独立字段返回，不改 answer 正文（避免污染 RAGAS 打分）。"""
    if not answer or not sources:
        return []
    anchors = []
    for src in sources:
        t = (src.get("text") or "")[:200]
        if t:
            anchors.append((src.get("title") or "", t))
    out = []
    for sent in _sentences(answer):
        if len(sent) < 6:
            continue
        best_title, best_sim = "", 0.0
        for title, anchor in anchors:
            sim = _sent_match(sent, anchor)
            if sim > best_sim:
                best_title, best_sim = title, sim
        if best_sim >= 0.35 and best_title:
            out.append({"sent": sent[:80], "title": best_title})
    return out


def reindex(doc: dict[str, Any]) -> dict[str, Any]:
    n = index_document(doc)
    st = stats()
    # doc_chunks=本篇切块数；chunks=库内总切块数（勿用同名覆盖）
    return {"doc_id": str(doc.get("doc_id")), "doc_chunks": n, **st}


def remove(doc_id: str) -> dict[str, Any]:
    n = delete_document(doc_id)  # 失败会抛，不再假成功
    return {"doc_id": str(doc_id), "deleted": True, "removed_chunks": n, **stats()}


def ask(question: str, top_k: int = 4, scope: str | None = None,
        history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    # ① 语义缓存命中 → 直接返回（带 history 不走缓存，防串多轮上下文）
    if not history:
        hit = _sem_cache_get(question)
        if hit:
            return hit
    # ② 正常 RAG 链路
    result = run_rag(question, top_k=top_k, scope=scope, history=history)
    # ③ 句级溯源 + ④ 写缓存
    if isinstance(result, dict):
        result["citations"] = _citations(result.get("answer") or "",
                                         result.get("sources") or [])
        if not history:
            _sem_cache_put(question, result)
    return result


def peek(query: str, top_k: int = 5, scope: str | None = None) -> list[dict[str, Any]]:
    """只检索不生成（调试/演示「先看召回」）。scope=门店过滤。"""
    return search(query, top_k=top_k, scope=scope)


def index_status() -> dict[str, Any]:
    return stats()
