# 功能：核心读接口容量压测——QPS + p50/p95/p99（数字卡素材）
# 用法（先起 Java，压测期间须 RATE_LIMIT_ENABLED=false，否则 120/min 限流打不出容量）：
#   python scripts/load_test.py [--conc 10] [--n 100]
# 数据流向：登录拿 JWT → 三档接口并发打 → 统计延迟分布与 QPS
# 数据形状：输出 {endpoint, n, ok, qps, p50_ms, p95_ms, p99_ms}
import argparse
import statistics
import time

import httpx

BASE = "http://127.0.0.1:8081"
ENDPOINTS = [
    ("GET", "/api/product"),            # 列表读
    ("GET", "/api/todo"),               # 6 类聚合读
    ("GET", "/api/stock/abc"),          # 计算型读（ABC 分类）
]


def login(client: httpx.Client) -> str:
    r = client.post("/api/auth/login", json={"username": "operator", "password": "op123"})
    r.raise_for_status()
    return r.json()["data"]["token"]


def run_endpoint(client, token, method, path, n, conc):
    lat, ok, fail = [], 0, 0
    lock_free = {"i": 0}

    def worker():
        while True:
            i = lock_free["i"]
            if i >= n:
                return
            lock_free["i"] = i + 1
            t0 = time.perf_counter()
            try:
                r = client.request(method, path,
                                   headers={"Authorization": f"Bearer {token}"})
                if r.status_code == 200 and r.json().get("code") == 0:
                    lat.append((time.perf_counter() - t0) * 1000)
                    nonlocal_ok()
                else:
                    nonlocal_fail()
            except Exception:
                nonlocal_fail()

    # 用简单计数闭包
    state = {"ok": 0, "fail": 0}

    def nonlocal_ok():
        state["ok"] += 1

    def nonlocal_fail():
        state["fail"] += 1

    from concurrent.futures import ThreadPoolExecutor
    t_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=conc) as ex:
        list(ex.map(lambda _: worker(), range(conc)))
    elapsed = time.perf_counter() - t_start
    lat.sort()
    def pct(p):
        if not lat:
            return 0.0
        return lat[min(len(lat) - 1, int(len(lat) * p))]
    return {
        "endpoint": f"{method} {path}",
        "n": state["ok"] + state["fail"],
        "ok": state["ok"],
        "fail": state["fail"],
        "qps": round(state["ok"] / elapsed, 1) if elapsed > 0 else 0,
        "p50_ms": round(pct(0.50), 2),
        "p95_ms": round(pct(0.95), 2),
        "p99_ms": round(pct(0.99), 2),
        "elapsed_s": round(elapsed, 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conc", type=int, default=10)
    ap.add_argument("--n", type=int, default=100)
    args = ap.parse_args()

    with httpx.Client(base_url=BASE, timeout=30, trust_env=False) as client:
        token = login(client)
        # 预热一轮
        for m, p in ENDPOINTS:
            client.request(m, p, headers={"Authorization": f"Bearer {token}"})
        print(f"conc={args.conc} n={args.n} per endpoint\n")
        results = []
        for m, p in ENDPOINTS:
            r = run_endpoint(client, token, m, p, args.n, args.conc)
            results.append(r)
            print(f"{r['endpoint']:28s} ok={r['ok']:3d} fail={r['fail']:3d} "
                  f"QPS={r['qps']:7.1f}  p50={r['p50_ms']:6.1f}ms  "
                  f"p95={r['p95_ms']:6.1f}ms  p99={r['p99_ms']:6.1f}ms")

        # LLM 端到端（问数，串行 3 发，只报时延不报 QPS）
        print("\nLLM 端到端（含模型推理，串行）:")
        for q in ("上月毛利多少", "现在库存还有多少", "采购超过多少钱需要审批"):
            t0 = time.perf_counter()
            r = client.post("/api/ai/nl2query", json={"question": q},
                            headers={"Authorization": f"Bearer {token}"}, timeout=120)
            ms = (time.perf_counter() - t0) * 1000
            code = r.json().get("code") if r.status_code == 200 else r.status_code
            print(f"  {q:20s} {ms:7.0f}ms  code={code}")


if __name__ == "__main__":
    main()
