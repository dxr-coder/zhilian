# 功能：多轮会话持久化 + 摘要压缩（生产级会话三件套的后端半边）
# 数据流向：ask(带session_id) → save_turn RPUSH chat:session:{sid}
#          超 COMPRESS_AFTER 轮 → LLM 压前段 → SET chat:session:{sid}:summary
#          下轮 build_history → [summary] + 近2轮 → 注入 resolve_query
# 数据形状：
#   turn: {"q":"采购超5000要审批吗","a":"...","citations":[...],"ts":1733...}
#   GET /rag/session/{sid} → {"summary":"...", "turns":[{"q","a","ts"},...]}
# 开关：RAG_SESSION_ENABLED=0 可整体关闭（评测不带 sid 天然不触发）

import json
import os
import time
from typing import Any

from app.rag.llm import chat

SESSION_ENABLED = os.getenv("RAG_SESSION_ENABLED", "1") == "1"
COMPRESS_AFTER = int(os.getenv("RAG_SESSION_COMPRESS_AFTER", "6"))  # 超过6轮压前段
KEEP_RECENT = 2  # 压缩后保留最近2轮原文
TTL_DAYS = int(os.getenv("RAG_SESSION_TTL_DAYS", "7"))
_redis = None


def _r():
    global _redis
    if not SESSION_ENABLED:
        return None
    if _redis is not None:
        return _redis
    try:
        import redis as _r2
        _redis = _r2.Redis(
            host=os.getenv("REDIS_HOST", "localhost"),
            port=int(os.getenv("REDIS_PORT", "6379")),
            decode_responses=True, socket_connect_timeout=1, socket_timeout=2,
            protocol=2)  # redis-py 8.x 默认发 HELLO，Redis 5 不支持
        _redis.ping()
    except Exception:
        _redis = None
    return _redis


def _key(sid: str) -> str:
    return f"chat:session:{sid}"


def _sum_key(sid: str) -> str:
    return f"chat:session:{sid}:summary"


def save_turn(sid: str, q: str, a: str, citations: list | None = None) -> None:
    """追加一轮（RPUSH）。失败静默——会话是增强不是主链路。"""
    r = _r()
    if r is None or not sid:
        return
    try:
        turn = {"q": q, "a": (a or "")[:4000],
                "citations": citations or [], "ts": int(time.time())}
        pipe = r.pipeline()
        pipe.rpush(_key(sid), json.dumps(turn, ensure_ascii=False))
        pipe.expire(_key(sid), TTL_DAYS * 86400)
        pipe.expire(_sum_key(sid), TTL_DAYS * 86400)
        pipe.execute()
        _maybe_compress(r, sid)
    except Exception:
        pass


def _maybe_compress(r, sid: str) -> None:
    """超 COMPRESS_AFTER 轮：把较早的轮次压成摘要存 summary 键，删除原文防膨胀。"""
    try:
        raw = r.lrange(_key(sid), 0, -1) or []
        turns = []
        for x in raw:
            try:
                turns.append(json.loads(x))
            except Exception:
                continue
        if len(turns) <= COMPRESS_AFTER:
            return
        # 已有摘要则跳过（只压一次，之后靠增量）
        if r.exists(_sum_key(sid)):
            return
        head = turns[:-KEEP_RECENT]
        convo = "\n".join(f"问：{t.get('q','')}\n答：{str(t.get('a',''))[:500]}" for t in head)
        summary = chat(
            system="你是对话摘要器。把以下多轮对话压缩成300字以内的中文摘要，"
                   "保留关键事实、数字、用户偏好与未决问题。只输出摘要。",
            user=convo, temperature=0.2)
        if summary:
            r.set(_sum_key(sid), summary.strip(), ex=TTL_DAYS * 86400)
            # 清掉已压缩的头部原文，只留近2轮
            r.ltrim(_key(sid), len(turns) - KEEP_RECENT, -1)
    except Exception:
        pass  # 压缩失败保留原文，不影响使用


def get_session(sid: str) -> dict[str, Any]:
    r = _r()
    if r is None or not sid:
        return {"summary": "", "turns": []}
    try:
        summary = r.get(_sum_key(sid)) or ""
        raw = r.lrange(_key(sid), 0, -1) or []
        turns = []
        for x in raw:
            try:
                t = json.loads(x)
                turns.append({"q": t.get("q", ""), "a": t.get("a", ""),
                              "ts": t.get("ts", 0)})
            except Exception:
                continue
        return {"summary": summary, "turns": turns}
    except Exception:
        return {"summary": "", "turns": []}


def build_history(sid: str, client_history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    """给 RAG 用的上下文：服务端有记录 → [摘要轮] + 近2轮原文；
    否则回退客户端传来的 history（向后兼容）。"""
    r = _r()
    if r is None or not sid:
        return client_history or []
    try:
        sess = get_session(sid)
        hist: list[dict[str, str]] = []
        if sess.get("summary"):
            hist.append({"question": "（此前对话摘要）", "answer": sess["summary"]})
        for t in sess.get("turns", [])[-KEEP_RECENT:]:
            hist.append({"question": t.get("q", ""), "answer": t.get("a", "")})
        if hist:
            return hist
    except Exception:
        pass
    return client_history or []


def delete_session(sid: str) -> bool:
    r = _r()
    if r is None or not sid:
        return False
    try:
        pipe = r.pipeline()
        pipe.delete(_key(sid))
        pipe.delete(_sum_key(sid))
        pipe.execute()
        return True
    except Exception:
        return False


def list_sessions(limit: int = 20) -> list[dict[str, Any]]:
    """最近会话列表：遍历 chat:session:* 取首个问题+轮数+更新时间（演示规模够用）。"""
    r = _r()
    if r is None:
        return []
    try:
        out = []
        keys = list(r.scan_iter(match="chat:session:*", count=200))
        for k in keys:
            if k.endswith(":summary"):
                continue
            sid = k.split(":", 2)[-1]
            try:
                raw = r.lrange(k, 0, 0)  # 首轮问题当标题
                turns_n = r.llen(k)
                if not raw:
                    continue
                first = json.loads(raw[0])
                ts = first.get("ts", 0)
                out.append({"session_id": sid,
                            "preview": (first.get("q") or "")[:60],
                            "turns": turns_n, "ts": ts})
            except Exception:
                continue
        out.sort(key=lambda x: x.get("ts", 0), reverse=True)
        return out[:limit]
    except Exception:
        return []
