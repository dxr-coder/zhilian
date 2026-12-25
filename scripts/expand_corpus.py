# 功能：语料满血扩充——用 mimo 把47 篇「要点卡」制度扩写成 2000~3000 字完整制度文件
# 数据流向：gen_corpus.DOCS → mimo 扩写(逐字保留校验) → UPDATE knowledge_doc(按标题)
#          → 重写 corpus.sql(新装环境一致) → 逐篇 POST /reindex 重建向量索引
# 硬约束：原文必须逐字保留（数字/阈值/「本制度未覆盖」不许动——评测集依赖这些事实）；
#        校验失败重试1次，再失败回退原文（宁可短不许错）。
# 用法：python scripts/expand_corpus.py            # 约10~15分钟，后台可看进度
import io
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "ai-service"))

import gen_corpus  # noqa: E402  （含 esc / load_real / main / OUT_SQL）
from app.rag.llm import BASE_URL, API_KEY, MODEL  # noqa: E402

import httpx  # noqa: E402

MIMO_TIMEOUT = 180.0
MAX_TOKENS = 4000

PROMPT_INTEGRATE = (
    "你是进销存公司的制度文档专员。把下面的「制度要点卡」扩写成一份完整的公司制度文件。\n"
    "硬性要求：\n"
    "1. 原文内容必须一字不差地保留（作为骨架嵌入对应章节）——尤其所有数字、阈值、比例，"
    "以及「本制度未覆盖」章节必须原样保留在文末；不得改写、不得删减原文任何句子\n"
    "2. 在原章节之间补充细节，使总篇幅达到 2000~3000 字：操作流程步骤（含责任人/时限/表单记录）、"
    "异常与例外处理、监督检查与违规罚则、附则（解释权/生效日期/修订记录）\n"
    "3. Markdown 格式（# 一级标题 ## 章节），语言正式，贴合中国中小企业管理实践\n"
    "4. 只输出扩写后的完整文档本身，不要任何解释或前后缀\n\n原文：\n"
)

PROMPT_APPEND = (
    "你是进销存公司的制度文档专员。对下面的制度文档做扩充。\n"
    "硬性要求：\n"
    "1. 先一字不差地输出原文全文（一个字都不能改、不能删）\n"
    "2. 然后在原文末尾追加新章节（## 补充：操作流程细化 / ## 补充：异常处理与罚则 / ## 补充：附则），"
    "补充内容合计 1000~1800 字，保持 Markdown，数字口径必须与原文一致\n"
    "3. 只输出文档本身，不要任何解释\n\n原文：\n"
)


def normalize(s: str) -> str:
    return "".join(s.split())


def mimo(system: str, user: str, temperature: float) -> str:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": MAX_TOKENS,
    }
    last = None
    for trust_env in (False, True):
        try:
            with httpx.Client(timeout=MIMO_TIMEOUT, trust_env=trust_env) as hc:
                r = hc.post(
                    f"{BASE_URL}/chat/completions",
                    headers={"Authorization": f"Bearer {API_KEY}"},
                    json=payload,
                )
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"].strip()
        except Exception as e:
            last = e
    raise RuntimeError(f"mimo: {last}")


def expand_one(title: str, content: str):
    """返回 (new_content, status)。status: integrate / append / kept"""
    orig_norm = normalize(content)
    # 尝试1：融入式扩写
    try:
        out = mimo("你是严谨的制度文档撰写者。", PROMPT_INTEGRATE + content, temperature=0.2)
        if out and orig_norm in normalize(out):
            return out, "integrate"
    except Exception:
        pass
    # 尝试2：原文+末尾追加（必然满足逐字保留）
    try:
        out = mimo("你是严谨的制度文档撰写者。", PROMPT_APPEND + content, temperature=0.1)
        if out and orig_norm in normalize(out):
            return out, "append"
    except Exception:
        pass
    return content, "kept"


def main() -> int:
    assert API_KEY, "缺少 XIAOMI_API_KEY"
    # Windows mysql 路径
    os.environ["PATH"] = r"D:\MySql\MySqll\bin;" + os.environ.get("PATH", "")

    rows = []
    for title, cat, fname in gen_corpus.REAL_DOCS:
        rows.append((title, cat, None, gen_corpus.load_real(fname), False))
    for title, cat, store, content in gen_corpus.DOCS:
        rows.append((title, cat, store, content, True))  # True = 需要扩写
    todo = [r for r in rows if r[4]]
    print(f"total={len(rows)} to_expand={len(todo)}", flush=True)

    results = {}
    t0 = time.time()
    done = 0

    def work(row):
        title, cat, store, content, _ = row
        new_content, status = expand_one(title, content)
        return title, cat, store, new_content, status

    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(work, r) for r in todo]
        for f in as_completed(futs):
            title, cat, store, new_content, status = f.result()
            results[title] = (cat, store, new_content, status)
            done += 1
            print(
                f"[{done}/{len(todo)}] {status:9s} {len(list(results[title][2])):>5}字  {title}",
                flush=True,
            )

    # 1) 重建 DOCS（原文+扩写合并）→ gen_corpus.main() 重写 corpus.sql（新装环境一致）
    new_docs = []
    for title, cat, store, content, need in todo:
        if title in results:
            _, _, new_content, _ = results[title]
            new_docs.append((title, cat, store, new_content))
        else:
            new_docs.append((title, cat, store, content))
    gen_corpus.DOCS = new_docs
    gen_corpus.main()  # 写 corpus.sql + 幂等灌库（已存在则跳过）

    # 2) UPDATE 已存在的行（按标题）
    updates = []
    for title, cat, store, new_content, need in todo:
        if title in results:
            _, _, new_content, _ = results[title]
            updates.append(
                "UPDATE knowledge_doc SET content='%s' WHERE title='%s';"
                % (gen_corpus.esc(new_content), gen_corpus.esc(title))
            )
    upd_path = os.path.join(HERE, "_expand_update.sql")
    with io.open(upd_path, "w", encoding="utf-8") as f:
        f.write("\n".join(updates))
    import subprocess

    subprocess.run(
        ["mysql", "-uroot", "-p123456", "-D", "jxc", "--default-character-set=utf8mb4"],
        stdin=io.open(upd_path, "rb"),
        check=True,
        capture_output=True,
    )
    print(f"db update: {len(updates)} docs", flush=True)

    # 3) 重建索引（Java 在线，逐篇 reindex）
    with httpx.Client(base_url="http://127.0.0.1:8081", timeout=60, trust_env=False) as jc:
        tok = jc.post(
            "/api/auth/login", json={"username": "admin", "password": "admin123"}
        ).json()["data"]["token"]
        ah = {"Authorization": f"Bearer {tok}"}
        docs = jc.get("/api/knowledge", headers=ah).json()["data"]
        pub = [d for d in docs if d["status"] == "PUBLISHED"]
        for i, d in enumerate(pub, 1):
            r = jc.post(f"/api/knowledge/{d['id']}/reindex", headers=ah)
            if r.json().get("code") != 0:
                print(f"  reindex FAIL {d['title']}: {r.json().get('msg')}", flush=True)
            if i % 10 == 0:
                print(f"  reindex {i}/{len(pub)}", flush=True)
    print(f"reindex: {len(pub)} docs", flush=True)

    # 汇总
    from collections import Counter

    st = Counter(v[3] for v in results.values())
    lens_before = sum(len(c) for *_x, c, _n in [(r[0], r[1], r[2], r[3], r[4]) for r in todo])
    lens_after = sum(len(results[t][2]) for t in results)
    print(
        f"DONE in {time.time()-t0:.0f}s | status={dict(st)} | "
        f"chars {lens_before} -> {lens_after} ({lens_after/max(lens_before,1):.1f}x)",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
