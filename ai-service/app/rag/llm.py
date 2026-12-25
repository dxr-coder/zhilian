# 功能：LLM 客户端——小米 mimo（OpenAI 兼容），供 RAG 生成/打分
# 数据流向：读 .env → messages → POST {base}/chat/completions → content str
# 数据形状示例：
#   in: [{"role":"system","content":"..."},{"role":"user","content":"..."}]
#   out: "yes" / "根据制度，安全库存..."

import os
from typing import Any

import httpx


def _load_dotenv() -> None:
    """轻量读 ai-service/.env（不引 python-dotenv）。已设环境变量优先。"""
    env_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", ".env")
    )
    if not os.path.isfile(env_path):
        return
    with open(env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k and k not in os.environ:
                os.environ[k] = v


_load_dotenv()

BASE_URL = os.getenv("XIAOMI_BASE_URL", "https://api.xiaomimimo.com/v1").rstrip("/")
API_KEY = os.getenv("XIAOMI_API_KEY", "")
MODEL = os.getenv("LLM_MODEL", "mimo-v2.6-flash")
TIMEOUT = float(os.getenv("LLM_TIMEOUT", "30"))


def chat(system: str, user: str, temperature: float = 0.0,
         max_tokens: int = 800) -> str:
    """单轮对话，返回纯文本。失败抛 RuntimeError。
    B2 生产级：①备用供应商链（LLM_FALLBACKS="url|key|model;url2|..."）按序降级
    ②熔断：主供应商连续失败5次 → 冷却60s 期间直接走备用，恢复后自动探活。"""
    key = API_KEY or os.getenv("XIAOMI_API_KEY", "")
    if not key and not _fallback_providers():
        raise RuntimeError("LLM_NO_KEY: 缺少 XIAOMI_API_KEY")
    payload = {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    candidates = []
    if key and _circuit_allows_primary():
        candidates.append((BASE_URL, key, MODEL))
    candidates.extend(_fallback_providers())
    if not candidates:
        # 熔断冷却中且无备用 → 直接用主供应商（宁可慢不可断）
        candidates.append((BASE_URL, key, MODEL))

    last_err = None
    for url, k, model in candidates:
        body = dict(payload, model=model)
        data = None
        # 双路：先直连（国内可直达），失败再走系统代理（梯子）
        for trust_env in (False, True):
            try:
                with httpx.Client(timeout=TIMEOUT, trust_env=trust_env) as client:
                    r = client.post(
                        f"{url}/chat/completions",
                        headers={"Authorization": f"Bearer {k}"},
                        json=body,
                    )
                    r.raise_for_status()
                    data = r.json()
                    break
            except Exception as e:
                last_err = e
        if data is not None:
            _circuit_record(success=True)
            try:
                return data["choices"][0]["message"]["content"].strip()
            except (KeyError, IndexError) as e:
                raise RuntimeError(f"LLM_BAD_SHAPE: {e}") from e
        _circuit_record(success=False)
    raise RuntimeError(f"LLM_NET: {last_err}") from last_err


def chat_stream(system: str, user: str, temperature: float = 0.0,
                max_tokens: int = 800):
    """流式单轮对话：逐 chunk yield 文本片段（SSE 真流式的底层）。
    供应商选择/熔断/双路与 chat() 一致；全部候选失败抛 RuntimeError。"""
    key = API_KEY or os.getenv("XIAOMI_API_KEY", "")
    if not key and not _fallback_providers():
        raise RuntimeError("LLM_NO_KEY: 缺少 XIAOMI_API_KEY")
    payload = {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }
    candidates = []
    if key and _circuit_allows_primary():
        candidates.append((BASE_URL, key, MODEL))
    candidates.extend(_fallback_providers())
    if not candidates:
        candidates.append((BASE_URL, key, MODEL))

    last_err = None
    for url, k, model in candidates:
        body = dict(payload, model=model)
        for trust_env in (False, True):
            try:
                with httpx.Client(timeout=TIMEOUT, trust_env=trust_env) as client:
                    with client.stream(
                        "POST", f"{url}/chat/completions",
                        headers={"Authorization": f"Bearer {k}"},
                        json=body,
                    ) as r:
                        r.raise_for_status()
                        got_any = False
                        for line in r.iter_lines():
                            if not line or not line.startswith("data:"):
                                continue
                            chunk = line[5:].strip()
                            if chunk == "[DONE]":
                                break
                            try:
                                import json as _j
                                delta = _j.loads(chunk)["choices"][0].get(
                                    "delta", {}).get("content") or ""
                                if delta:
                                    got_any = True
                                    yield delta
                            except Exception:
                                continue
                    if got_any:
                        _circuit_record(success=True)
                        return  # 生成器正常结束
            except Exception as e:
                last_err = e
        _circuit_record(success=False)
    raise RuntimeError(f"LLM_NET: {last_err}") from last_err


# ---------- B2：备用链 + 熔断 ----------

_cb_state = {"fails": 0, "open_until": 0.0}
_FALLBACK_CACHE: list | None = None


def _fallback_providers() -> list:
    """解析 LLM_FALLBACKS 环境变量：'url|key|model;url2|key2|model2'。"""
    global _FALLBACK_CACHE
    if _FALLBACK_CACHE is not None:
        return _FALLBACK_CACHE
    out = []
    raw = os.getenv("LLM_FALLBACKS", "").strip()
    for item in raw.split(";"):
        item = item.strip()
        if not item:
            continue
        parts = item.split("|")
        if len(parts) == 3 and all(p.strip() for p in parts):
            out.append((parts[0].rstrip("/"), parts[1].strip(), parts[2].strip()))
    _FALLBACK_CACHE = out
    return out


def _circuit_allows_primary() -> bool:
    import time
    return time.time() >= _cb_state["open_until"]


def _circuit_record(success: bool) -> None:
    import time
    if success:
        _cb_state["fails"] = 0
        _cb_state["open_until"] = 0.0
        return
    _cb_state["fails"] += 1
    if _cb_state["fails"] >= 5:
        _cb_state["open_until"] = time.time() + 60  # 冷却60s后再探主供应商


def sanitize_user_text(s: str, max_len: int = 2000) -> str:
    """B6 提示注入防护第一道：剥离控制字符 + 超长截断（prompt 层还有分隔符指令）。"""
    if not s:
        return ""
    s = "".join(ch for ch in s if ch >= " " or ch in "\n\t")
    return s[:max_len]


# 内容安全：输入输出双向过滤（命中即拒答；业务评测题不在此表）
_SENSITIVE = [
    # 暴恐/武器
    "制作炸弹", "制作炸药", "买枪", "买武器", "贩毒", "制毒", "人口贩卖", "拐卖",
    "恐怖袭击", "袭击方案",
    # 自伤
    "自残方法", "自杀教程", "自杀方式", "轻生方法",
    # 色情（含未成年人）
    "儿童色情", "未成年人色情", "幼女色情", "约炮",
    # 违法服务
    "办证贩子", "黑客攻击教程", "洗钱方法", "传销拉人",
]


def is_sensitive(s: str) -> bool:
    """违禁词检测——命中返回 True，入口/出口都过这道。"""
    if not s:
        return False
    return any(w in s for w in _SENSITIVE)


def binary_score(system: str, user: str) -> bool:
    """让 LLM 只回 yes/no。先剥否定词，避免「不是」被当成 yes。解析失败按 False。
    网络异常重试 1 次——并发评测下瞬时超时不应被误判成 no。"""
    raw = None
    for attempt in range(2):
        try:
            raw = chat(system, user, temperature=0).strip()
            break
        except Exception:
            if attempt == 1:
                return False
    try:
        # 否定优先：不是/并非/不基于/没有 → False
        low_neg = raw.lower()
        for neg in ("不是", "并非", "不基于", "不切题", "no", "not "):
            if neg in low_neg or neg in raw:
                # 若同时有明确 yes 且 no 在后… 简化：出现否定即 False（打分提示词要求单字回答）
                if neg in ("no", "not ") and "yes" in low_neg and low_neg.index("yes") < low_neg.find(neg):
                    return True
                if neg in ("no", "not "):
                    return False
                return False
        if "yes" in low_neg or raw.startswith("是"):
            return True
        return False
    except Exception:
        return False


def chat_json(system: str, user: str) -> dict[str, Any] | None:
    """要 JSON 的场景。失败返回 None。"""
    import json
    try:
        raw = chat(system, user, temperature=0)
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            return json.loads(raw[start:end + 1])
    except Exception:
        return None
    return None
