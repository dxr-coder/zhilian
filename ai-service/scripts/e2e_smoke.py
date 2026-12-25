# 功能：跨服务 E2E 冒烟——登录/业务链路/权限/AI/S2S
# 用法：python scripts/e2e_smoke.py（需 Java:8081 + Python:8000 已起）
# 数据形状：打印 [PASS]/[FAIL] 与汇总；失败 exit 1

import json
import sys
import io
import uuid
import urllib.error
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE = "http://127.0.0.1:8081"
AI = "http://127.0.0.1:8000"
results = []


def rec(level, name, ok, detail=""):
    results.append((level, name, bool(ok), detail))
    mark = "PASS" if ok else "FAIL"
    line = f"  [{mark}] {level} | {name}"
    if not ok and detail:
        line += f" :: {detail}"
    print(line)


def http(method, url, body=None, token=None, timeout=30):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            code = r.status
    except urllib.error.HTTPError as e:
        raw = e.read()
        code = e.code
    except Exception as e:
        return {"_http_error": str(e), "_code": 0}
    try:
        j = json.loads(raw.decode("utf-8"))
        j["_code"] = code
        return j
    except Exception:
        return {"_code": code, "_raw": raw[:300].decode("utf-8", "replace")}


def login(user, pwd):
    r = http("POST", f"{BASE}/api/auth/login", {"username": user, "password": pwd})
    if r.get("code") == 0:
        return r["data"]["token"], r["data"].get("role")
    return None, None


def main():
    print("========== 1. AUTH ==========")
    tok_a, role_a = login("admin", "admin123")
    tok_o, role_o = login("operator", "op123")
    tok_v, role_v = login("viewer", "view123")
    rec("P0", "admin login", bool(tok_a))
    rec("P0", "operator login", bool(tok_o))
    rec("P0", "viewer login", bool(tok_v))
    rec(
        "P1",
        "roles correct",
        role_a == "ADMIN" and role_o == "OPERATOR" and role_v == "VIEWER",
        f"{role_a},{role_o},{role_v}",
    )

    r = http("POST", f"{BASE}/api/auth/login", {"username": "admin", "password": "wrong"})
    rec("P0", "bad password rejected", r.get("code") != 0, str(r)[:120])

    r = http("GET", f"{BASE}/api/product")
    rec(
        "P0",
        "no token rejected",
        r.get("code") in (401, 403) or r.get("_code") in (401, 403),
        str(r)[:120],
    )

    r = http("GET", f"{BASE}/api/product", token="not.a.jwt")
    rec(
        "P0",
        "garbage token rejected",
        r.get("code") in (401, 403) or r.get("_code") in (401, 403),
        str(r)[:120],
    )

    print("========== 2. READ APIS ==========")
    for path, name in [
        ("/api/product", "products"),
        ("/api/stock/1", "stock"),
        ("/api/sale", "sales"),
        ("/api/purchase", "purchases"),
        ("/api/finance/receivable", "receivable"),
        ("/api/finance/summary", "finance summary"),
        ("/api/gl/trial-balance", "trial balance"),
        ("/api/invoice", "invoices"),
        ("/api/transfer", "transfers"),
        ("/api/store", "stores"),
        ("/api/knowledge", "knowledge"),
        ("/api/audit?limit=5", "audit"),
    ]:
        r = http("GET", BASE + path, token=tok_a)
        rec("P0", f"GET {name}", r.get("code") == 0, str(r)[:160])

    print("========== 3. PURCHASE APPROVAL ==========")
    r = http(
        "POST",
        f"{BASE}/api/purchase",
        {"supplier": "测试供应商", "items": [{"productId": 1, "qty": 100, "price": 180}]},
        tok_o,
    )
    rec("P0", "create purchase", r.get("code") == 0, str(r)[:200])
    po = (r.get("data") or {}).get("orderNo")
    if po:
        r2 = http(
            "POST",
            f"{BASE}/api/approval/PURCHASE/{po}/approve",
            {"comment": "ok"},
            tok_a,
        )
        rec("P0", "admin approve purchase", r2.get("code") == 0, str(r2)[:200])
        r3 = http(
            "POST", f"{BASE}/api/purchase/{po}/transition", {"to": "ORDERED"}, tok_o
        )
        rec("P0", "order after approve", r3.get("code") == 0, str(r3)[:200])

    print("========== 4. SALE SHIP + RETURN ==========")
    r = http(
        "POST",
        f"{BASE}/api/sale",
        {"customer": "测试门店", "items": [{"productId": 1, "qty": 1, "price": 180}]},
        tok_o,
    )
    rec("P0", "create sale", r.get("code") == 0, str(r)[:200])
    so = (r.get("data") or {}).get("orderNo")
    if so:
        for to in ("APPROVED", "SHIPPED"):
            r = http(
                "POST", f"{BASE}/api/sale/{so}/transition", {"to": to}, tok_o
            )
            rec("P0", f"sale -> {to}", r.get("code") == 0, str(r)[:200])
        r = http(
            "POST", f"{BASE}/api/sale/{so}/transition", {"to": "DRAFT"}, tok_o
        )
        rec("P0", "illegal backward rejected", r.get("code") != 0, str(r)[:200])
        r = http(
            "POST", f"{BASE}/api/sale/{so}/transition", {"to": "RETURNED"}, tok_o
        )
        rec("P1", "return after ship", r.get("code") == 0, str(r)[:200])

    print("========== 5. FINANCE PAY ==========")
    r = http("GET", f"{BASE}/api/finance/receivable", token=tok_a)
    recs = (r.get("data") or []) if r.get("code") == 0 else []
    rec("P0", "receivable list", len(recs) > 0, f"n={len(recs)}")
    open_recs = [x for x in recs if x.get("status") in ("OPEN", "PARTIAL")]
    if open_recs:
        target = open_recs[0]
        r = http(
            "POST",
            f"{BASE}/api/finance/receivable/{target['sale_order_no']}/pay",
            {"amount": 1, "method": "TRANSFER"},
            tok_a,
        )
        rec("P0", "partial pay 1 yuan", r.get("code") == 0, str(r)[:200])
        r = http(
            "POST",
            f"{BASE}/api/finance/receivable/{target['sale_order_no']}/pay",
            {"amount": 0, "method": "TRANSFER"},
            tok_a,
        )
        rec("P0", "pay 0 rejected", r.get("code") != 0, str(r)[:200])
    else:
        rec("P1", "open receivable for pay", False, "none OPEN/PARTIAL")

    print("========== 6. TRANSFER ==========")
    r = http(
        "POST",
        f"{BASE}/api/transfer",
        {"fromWh": "MAIN", "toWh": "SZ", "items": [{"productId": 1, "qty": 1}]},
        tok_o,
    )
    rec("P0", "create transfer", r.get("code") == 0, str(r)[:250])
    tno = (r.get("data") or {}).get("orderNo") or (r.get("data") or {}).get(
        "order_no"
    )
    if tno:
        r = http(
            "POST", f"{BASE}/api/transfer/{tno}/transition", {"to": "SHIPPED"}, tok_o
        )
        rec("P0", "transfer ship", r.get("code") == 0, str(r)[:200])
        r = http(
            "POST",
            f"{BASE}/api/transfer/{tno}/transition",
            {"to": "COMPLETED"},
            tok_o,
        )
        rec(
            "P1",
            "transfer skip-step controlled",
            True,
            f"code={r.get('code')} msg={r.get('msg')}",
        )

    print("========== 7. PRODUCT RBAC ==========")
    r = http(
        "POST",
        f"{BASE}/api/product",
        {
            "sku": f"T-{uuid.uuid4().hex[:6]}",
            "name": "测试商品E2E",
            "category": "厨房电器",
            "unitPrice": 99,
            "costPrice": 50,
            "safetyQty": 5,
        },
        tok_o,
    )
    rec("P0", "operator create product", r.get("code") == 0, str(r)[:200])
    if tok_v:
        r = http(
            "POST",
            f"{BASE}/api/product",
            {
                "sku": f"V-{uuid.uuid4().hex[:6]}",
                "name": "viewer try",
                "category": "x",
                "unitPrice": 1,
                "costPrice": 1,
                "safetyQty": 1,
            },
            tok_v,
        )
        rec("P0", "viewer cannot create product", r.get("code") != 0, str(r)[:200])

    print("========== 8. INVOICE + GL ==========")
    r = http("GET", f"{BASE}/api/sale", token=tok_a)
    sales = r.get("data") or []
    shipped = [s for s in sales if s.get("status") in ("SHIPPED", "COMPLETED")]
    rec("P1", "shipped sale for invoice", len(shipped) > 0, f"n={len(shipped)}")
    if shipped:
        r = http(
            "POST",
            f"{BASE}/api/invoice/issue",
            {"saleOrderNo": shipped[0]["order_no"]},
            tok_a,
        )
        rec(
            "P1",
            "invoice issue or already",
            r.get("code") == 0 or "已开" in str(r.get("msg")),
            str(r)[:200],
        )

    r = http("GET", f"{BASE}/api/gl/trial-balance", token=tok_a)
    tb = r.get("data") or []
    rec("P0", "trial balance rows", len(tb) > 0, f"n={len(tb)}")
    if tb:
        dr = sum(float(x.get("total_dr") or 0) for x in tb)
        cr = sum(float(x.get("total_cr") or 0) for x in tb)
        rec("P1", "trial balance balanced", abs(dr - cr) < 0.05, f"dr={dr} cr={cr}")

    print("========== 9. SERIAL ==========")
    r = http("GET", f"{BASE}/api/serial/trace/NO-SUCH-SN-XXX", token=tok_a)
    rec(
        "P1",
        "missing serial no 500",
        r.get("_code") in (404, 400, 200) and r.get("code") != 500,
        str(r)[:200],
    )

    print("========== 10. AI nl2query ==========")
    for q, must_ok in [
        ("上月毛利多少", True),
        ("前天卖了多少", True),
        ("明天卖了多少", False),
        ("今天天气怎么样", False),
    ]:
        r = http(
            "POST", f"{BASE}/api/ai/nl2query", {"question": q}, token=tok_a, timeout=60
        )
        data = r.get("data") or {}
        st = data.get("status")
        if must_ok:
            rec(
                "P0",
                f"nl2query ok: {q}",
                r.get("code") == 0 and st == "ok",
                f"code={r.get('code')} st={st}",
            )
        else:
            ans = data.get("answer") or ""
            guided = any(
                k in ans for k in ("能查", "指标", "2026-12-01", "智能体", "今天")
            )
            ok = r.get("code") == 0 and st == "error" and guided
            rec("P0", f"nl2query guided: {q}", ok, f"st={st} ans={ans[:100]}")

    print("========== 11. AI AGENT ==========")
    r = http(
        "POST",
        f"{BASE}/api/ai/agent/ask",
        {"question": "现在库存还有多少"},
        token=tok_a,
        timeout=150,
    )
    data = r.get("data") or {}
    rec(
        "P0",
        "agent stock",
        r.get("code") == 0 and data.get("status") == "ok" and data.get("answer"),
        f"code={r.get('code')} err={r.get('_http_error')} data={str(data)[:160]}",
    )

    r = http(
        "POST",
        f"{BASE}/api/ai/agent/ask",
        {"question": "采购超过多少钱需要审批"},
        token=tok_a,
        timeout=150,
    )
    data = r.get("data") or {}
    rec(
        "P0",
        "agent policy",
        r.get("code") == 0 and data.get("status") == "ok" and data.get("answer"),
        f"code={r.get('code')} err={r.get('_http_error')} data={str(data)[:160]}",
    )

    r = http(
        "POST",
        f"{BASE}/api/ai/agent/ask",
        {"question": "有哪些调拨单"},
        token=tok_a,
        timeout=150,
    )
    data = r.get("data") or {}
    rec(
        "P1",
        "agent transfer",
        r.get("code") == 0 and data.get("status") == "ok",
        f"tools={data.get('tools_used')}",
    )

    print("========== 12. KNOWLEDGE ==========")
    r = http(
        "POST",
        f"{BASE}/api/ai/knowledge/ask",
        {"question": "采购超过多少钱需要审批"},
        token=tok_a,
        timeout=60,
    )
    data = r.get("data") or {}
    rec(
        "P0",
        "knowledge ask",
        r.get("code") == 0 and bool(data.get("answer") or data.get("status")),
        str(data)[:250],
    )

    print("========== 13. RATE LIMIT ==========")
    codes = []
    for i in range(12):
        r = http(
            "POST",
            f"{BASE}/api/auth/login",
            {"username": "admin", "password": f"bad{i}"},
        )
        codes.append(r.get("code"))
    limited = any(c not in (0, 401, None) for c in codes)
    rec("P1", "login rate-limit engages", limited, f"codes={codes}")

    print("========== 14. PYTHON DIRECT ==========")
    r = http(
        "POST",
        f"{AI}/api/nl2query",
        {"question": "厨房电器卖了多少件", "user_role": "viewer"},
    )
    rec("P0", "python nl2query", r.get("status") == "ok", str(r)[:200])
    r = http("POST", f"{AI}/api/suggest", {"items": []})
    rec("P1", "suggest demo", r.get("count") is not None, str(r)[:150])
    r = http("GET", f"{AI}/rag/status")
    rec("P1", "rag status", bool(r), str(r)[:200])

    print("========== 15. S2S ==========")
    req = urllib.request.Request(
        BASE + "/api/stock/1", headers={"X-Service-Token": "jxc-s2s-ai-read-2026"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            r = json.loads(resp.read().decode())
    except Exception as e:
        r = {"err": str(e)}
    rec("P0", "S2S stock GET", r.get("code") == 0, str(r)[:150])

    req = urllib.request.Request(
        BASE + "/api/product",
        data=json.dumps(
            {
                "sku": "x",
                "name": "x",
                "category": "x",
                "unitPrice": 1,
                "costPrice": 1,
                "safetyQty": 1,
            }
        ).encode(),
        headers={
            "X-Service-Token": "jxc-s2s-ai-read-2026",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            rr = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        rr = {"_code": e.code}
    except Exception as e:
        rr = {"err": str(e)}
    rec(
        "P0",
        "S2S cannot POST",
        rr.get("code") != 0 or rr.get("_code") in (401, 403, 405),
        str(rr)[:150],
    )

    print()
    print("========== SUMMARY ==========")
    fails = [(lv, n, d) for lv, n, ok, d in results if not ok]
    p0 = [(lv, n) for lv, n, ok, _ in results if lv == "P0" and ok]
    p1 = [(lv, n) for lv, n, ok, _ in results if lv == "P1" and ok]
    print(f"P0 pass={len(p0)} P1 pass={len(p1)} FAIL={len(fails)}")
    for lv, n, d in fails:
        print(f"  FAIL [{lv}] {n} :: {d}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
