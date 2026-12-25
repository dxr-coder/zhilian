# 功能：前端全站走查（第一层）——抽取 src 里全部 api() 调用，只读接口实打验证契约
# 用法：python scripts/fe_walkthrough.py            # 打印报告
# 分类：GET 与只读 POST（ai/agent/knowledge/quote 等查询型）真发请求；
#       改数据的 POST 不在此脚本（第二层静态比对字段），防污染演示数据。
import json
import re
import sys

import httpx

BASE = "http://localhost:5173"

# 查询型 POST（发了也不改数据）
READONLY_POST_PREFIX = (
    "/api/ai/",            # nl2query / knowledge/ask / retrieve / agent/* / suggest / ocr
    "/api/quote",
    "/api/geo/",
    "/api/hot/",
    "/api/stock/search",
    "/api/delivery/search",
    "/api/warranty/check",
)

MUTATING_BODIES = {
    # 改操作：最小合法 payload（只用于第二层契约存在性，不在本脚本发送）
}


def extract_calls():
    """扫描 frontend/src → [{page, method, path, body_keys, raw}]"""
    import pathlib

    calls = []
    pat = re.compile(
        r"""api(?:<[^>]*>)?\(\s*[`'"]([^`'"]+)[`'"]\s*(?:,\s*['"](\w+)['"])?\s*(?:,\s*(\{|\[[^\]]*\]|[\w.]+))?"""
    )
    for f in pathlib.Path("frontend/src").rglob("*.tsx"):
        src = f.read_text(encoding="utf-8")
        for m in pat.finditer(src):
            path, method, body = m.group(1), (m.group(2) or "GET"), m.group(3)
            line = src[: m.start()].count("\n") + 1
            # body 是对象字面量时抽 key
            keys = []
            if body == "{":
                # 抓到匹配的 } 为止（粗略，够用）
                seg = src[m.end() - 1 : m.end() + 400]
                depth = 0
                end = 0
                for i, ch in enumerate(seg):
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            end = i
                            break
                obj = seg[: end + 1]
                keys = re.findall(r"(\w+)\s*:", obj)
            calls.append(
                {
                    "page": f.name,
                    "line": line,
                    "method": method.upper(),
                    "path": re.sub(r"\$\{[^}]+\}", "*", path),
                    "raw_path": path,
                    "body_keys": keys,
                }
            )
    return calls


def main():
    calls = extract_calls()
    # 去重
    seen = set()
    uniq = []
    for c in calls:
        k = (c["method"], c["path"], tuple(c["body_keys"]))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(c)

    client = httpx.Client(base_url=BASE, timeout=90, trust_env=False)
    tok = client.post(
        "/api/auth/login", json={"username": "admin", "password": "admin123"}
    ).json()["data"]["token"]
    h = {"Authorization": f"Bearer {tok}"}

    results = []
    for c in uniq:
        path = c["raw_path"]
        # 路径参数占位的（/api/xxx/*）用已知样例替换
        if "*/" in path or path.endswith("*"):
            # 常见样例
            samples = {
                "/api/stock/*": "/api/stock/1",
                "/api/product/*": "/api/product/1",
                "/api/notification/*/read": "/api/notification/1/read",
                "/api/sale/*/transition": None,  # 改操作，跳过
                "/api/gl/period/*/lock": None,
                "/api/gl/period/*/unlock": None,
                "/api/approval/*/*/*": None,
                "/api/approval/config/*": None,
                "/api/knowledge/*/publish": "/api/knowledge/1/publish",
                "/api/knowledge/*/reindex": None,
                "/api/serial/trace/*": None,
            }
            rep = samples.get(path, None)
            if rep is None:
                results.append({**c, "status": "SKIP_PATH"})
                continue
            path = rep

        method = c["method"]
        is_readonly = method == "GET" or (
            method == "POST" and path.startswith(READONLY_POST_PREFIX)
        )
        # 查询型 POST 的默认 body
        body = None
        if method in ("POST", "PUT"):
            if path.endswith("/knowledge/ask"):
                body = {"question": "采购超过多少钱需要审批？"}
            elif path.endswith("/knowledge/retrieve"):
                body = {"question": "采购超过多少钱需要审批？"}
            elif path.endswith("/nl2query"):
                body = {"question": "上月毛利多少"}
            elif path.endswith("/agent/ask"):
                body = {"question": "现在库存还有多少"}
            elif path.endswith("/suggest"):
                body = {}
            elif path.endswith("/quote"):
                pass  # GET actually
            elif path.endswith("/retrieve") and "knowledge" in path:
                body = {"question": "审批流程"}
            elif path.endswith("/ocr/image") or path.endswith("/ocr"):
                results.append({**c, "status": "SKIP_OCR"})
                continue
            else:
                body = {}

        if not is_readonly:
            results.append({**c, "status": "SKIP_MUTATING"})
            continue

        try:
            r = client.request(method, path, headers=h, json=body)
            try:
                j = r.json()
                code = j.get("code")
            except Exception:
                code = None
            ok = r.status_code == 200 and (code in (0, None))
            results.append(
                {**c, "status": "OK" if ok else f"FAIL http={r.status_code} code={code}",
                 "msg": str((j or {}).get("msg"))[:70] if isinstance(j, dict) else ""}
            )
        except Exception as e:
            results.append({**c, "status": f"EXC {type(e).__name__}", "msg": str(e)[:70]})

    fails = [r for r in results if not r["status"].startswith(("OK", "SKIP"))]
    ok_n = sum(1 for r in results if r["status"] == "OK")
    skip_n = sum(1 for r in results if r["status"].startswith("SKIP"))
    print(f"总计 {len(results)} 个唯一调用：OK={ok_n} SKIP(改操作/占位)={skip_n} FAIL={len(fails)}")
    print()
    for r in fails:
        print(f"  FAIL {r['method']:5s} {r['path']:42s} {r['page']}:{r['line']}  {r['status']} {r.get('msg','')}")
    if not fails:
        print("  全部通过 ✓")
    # 输出改操作清单供第二层契约比对
    mut = [r for r in results if r["status"] == "SKIP_MUTATING"]
    print(f"\n改操作（第二层静态契约比对）：{len(mut)} 个")
    for r in mut:
        print(f"  {r['method']:5s} {r['path']:42s} keys={r['body_keys']}  ← {r['page']}:{r['line']}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
