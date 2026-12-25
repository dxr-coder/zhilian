# 功能：语料真实化重写——把「原文+补充章节」的拼接稿整篇重写为真实企业制度公文
# 数据流向：DB 现稿 → mimo 整篇重写(公文质感) → 三重校验(数字/边界/禁痕迹) → UPDATE DB
#          → corpus.sql 从 DB 重建 → uvicorn 在线逐篇 reindex
# 硬校验：①含≥2位数字的规则 token ≥92% 保留（评测 GT 依赖）②「本制度未覆盖」边界句必须原样
#        ③禁止出现「## 补充：」「作为AI」等拼接/AI痕迹；失败重试1次(带缺失清单)，再失败回退现稿
# 用法：python scripts/rewrite_realistic.py     # 约25~35分钟
import io
import os
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "ai-service"))

import gen_corpus  # noqa: E402
from app.rag.llm import API_KEY, BASE_URL, MODEL  # noqa: E402

import httpx  # noqa: E402

MAX_TOKENS = 5000
TIMEOUT = 240.0
WORKERS = 3

FORBIDDEN = ["## 补充：", "作为AI", "作为人工智能", "希望本文", "本文将为您", "值得注意的是，本文"]

# 全部真实制度标题（允许跨文档引用，防止 LLM 编造不存在的文件名）
ALL_TITLES = "、".join(
    [t for t, _c, _f in gen_corpus.REAL_DOCS] + [t for t, _c, _s, _c2 in gen_corpus.DOCS]
)


def style_prompt() -> str:
    return f"""你是企业行政部的制度文件撰写专员。把下面的制度文档【整篇重写】为一份真实存在的中国企业内部管理制度（模拟真实公司档案，读起来必须像人写的正式文件，绝不能有AI生成痕迹）。

写作要求：
1. 公文结构：标题《XX管理办法》保持原名；标题下加一行元信息（归口部门 / 版本号 V2.1 / 生效日期 2026-01-01 / 修订记录：2026-01-01 首次发布）；正文用「第一章 总则」「第二章 …」「第X章 附则」分章，章内条款用「第X条」或连贯编号，行文自然衔接
2. 事实铁律：原文所有含数字的规则句（金额/比例/时限/天数）、系统字段名（如 approval_records、ar_date）、表单与单据名称、职责分工，必须全部融入正文且数字原样保留——一条都不能丢
3. 「本制度未覆盖」的边界声明：并入「附则」或末尾，核心句原样保留（例：「出口退税、进项认证由税务会计专项处理」）
4. 语言：正式、简洁、克制的公文中文；禁止AI腔（不写"综上所述/希望本文/值得注意的是"堆砌），禁止出现「补充：」类拼接小标题
5. 公司背景：小家电分销企业，渠道含苏宁/京东/天猫/线下门店，使用进销存系统；可自然引用其他制度，但只能用这些真实标题：{ALL_TITLES[:600]}
6. 篇幅2500~4000字；只输出文档本身，不要任何解释

原文：
"""


def extract_nums(text: str) -> Counter:
    """含≥2位数字的 token（覆盖金额/比例/时限/日期/时刻）"""
    return Counter(re.findall(r"\d{2,}(?:[:.]\d+)*|\d+\.\d+", text))


def boundary_sentences(content: str) -> list[str]:
    """「本制度未覆盖」章节下的声明句（拒答评测依赖）"""
    out = []
    for m in re.finditer(r"##\s*本制度未覆盖\s*\n(.*?)(?=\n##|\Z)", content, re.S):
        for line in m.group(1).split("\n"):
            line = line.strip().lstrip("-").strip()
            if len(line) >= 8:
                out.append(line)
    return out


def normalize(s: str) -> str:
    return "".join(s.split())


def validate(orig: str, new: str) -> tuple[bool, str]:
    """返回 (是否通过, 失败原因)"""
    if not new or len(new) < 1500:
        return False, "too_short"
    for bad in FORBIDDEN:
        if bad in new:
            return False, f"forbidden:{bad}"
    # 边界句（拒答依赖）
    for sent in boundary_sentences(orig):
        if normalize(sent)[:30] not in normalize(new):
            return False, f"boundary_missing:{sent[:24]}"
    # 数字 token ≥92%
    on = extract_nums(orig)
    nn = extract_nums(new)
    missing = [k for k in on if k not in nn]
    if on and len(missing) / len(on) > 0.08:
        return False, "missing_nums:" + ",".join(missing[:12])
    return True, "ok"


def mimo(system: str, user: str, temperature: float, max_tokens: int = MAX_TOKENS) -> str:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    last = None
    for trust_env in (False, True):
        try:
            with httpx.Client(timeout=TIMEOUT, trust_env=trust_env) as hc:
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


def rewrite_one(title: str, content: str):
    """返回 (new_content, status) status: rewritten / kept"""
    prompt = style_prompt() + content
    try:
        out = mimo("你是严谨的企业制度文书。", prompt, temperature=0.3)
        ok, why = validate(content, out)
        if ok:
            return out, "rewritten"
        # 重试1次：把校验失败的缺失项喂回去
        fix = f"\n\n【校验未通过，重写时必须修复】失败原因：{why}\n上述数字/边界句必须原样出现在输出中。请重新输出完整文档。"
        out2 = mimo("你是严谨的企业制度文书。", prompt + fix, temperature=0.15)
        ok2, why2 = validate(content, out2)
        if ok2:
            return out2, "rewritten"
        return content, f"kept({why2[:30]})"
    except Exception as e:
        return content, f"kept(err:{type(e).__name__})"


def main() -> int:
    assert API_KEY, "缺少 XIAOMI_API_KEY"
    os.environ["PATH"] = r"D:\MySql\MySqll\bin;" + os.environ.get("PATH", "")

    # 从 DB 读现稿（含补充章节的完整事实）
    q = subprocess.run(
        ["mysql", "-uroot", "-p123456", "--default-character-set=utf8mb4", "-N", "-e",
         "SELECT title, content FROM jxc.knowledge_doc ORDER BY id"],
        capture_output=True, env=os.environ,
    )
    # created_by 全是 seed——直接全量取，再排除4篇真实下载
    real_titles = {t for t, _c, _f in gen_corpus.REAL_DOCS}
    rows = []
    for line in q.stdout.decode("utf-8", errors="replace").split("\n"):
        if "\t" not in line:
            continue
        # content 可能含 tab——只按第一个 tab 分割标题
        title, content = line.split("\t", 1)
        if title in real_titles:
            continue
        # mysql -N 会把换行转义为字面 \n——还原
        content = content.replace("\\n", "\n")
        rows.append((title, content))
    print(f"to_rewrite={len(rows)}", flush=True)
    if len(rows) < 40:
        print("DB 解析异常，中止", flush=True)
        return 2

    results = {}
    t0 = time.time()

    def work(row):
        title, content = row
        new_content, status = rewrite_one(title, content)
        return title, new_content, status

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(work, r) for r in rows]
        for f in as_completed(futs):
            title, new_content, status = f.result()
            results[title] = new_content
            print(f"[{len(results)}/{len(rows)}] {status:24s} {len(new_content):>5}字  {title}", flush=True)

    # UPDATE DB
    updates = []
    for title, content in rows:
        nc = results.get(title, content)
        updates.append(
            "UPDATE knowledge_doc SET content='%s' WHERE title='%s';"
            % (gen_corpus.esc(nc), gen_corpus.esc(title))
        )
    upd = os.path.join(HERE, "_realistic_update.sql")
    io.open(upd, "w", encoding="utf-8").write("\n".join(updates))
    subprocess.run(
        ["mysql", "-uroot", "-p123456", "-D", "jxc", "--default-character-set=utf8mb4"],
        stdin=io.open(upd, "rb"), check=True, capture_output=True,
    )
    print(f"db updated: {len(updates)}", flush=True)

    # corpus.sql 从 DB 重建（新装环境一致）
    q2 = subprocess.run(
        ["mysql", "-uroot", "-p123456", "--default-character-set=utf8mb4", "-N", "-e",
         "SELECT title, category, content, IFNULL(store_id,'') FROM jxc.knowledge_doc ORDER BY id"],
        capture_output=True, env=os.environ,
    )
    sq = subprocess.run(
        ["mysql", "-uroot", "-p123456", "--default-character-set=utf8mb4", "-N", "-e",
         "SELECT id, code FROM jxc.store"],
        capture_output=True, env=os.environ,
    )
    id2code = {}
    for ln in sq.stdout.decode("utf-8").split("\n"):
        if "\t" in ln:
            i, c = ln.split("\t")
            id2code[i] = c
    docs = []
    for ln in q2.stdout.decode("utf-8", errors="replace").split("\n"):
        if not ln.strip():
            continue
        parts = ln.split("\t")
        if len(parts) < 4:
            continue
        title, cat = parts[0], parts[1]
        sid = parts[-1]
        content = "\t".join(parts[2:-1]).replace("\\n", "\n")
        docs.append((title, cat, id2code.get(sid), content))
    lines = [
        "-- 功能：知识库语料（51 篇 = 4 篇真实下载 + 47 篇生成·真实公文重写版）",
        "-- 数据流向：Flyway V2 加载 → knowledge_doc → 启动时 KnowledgeIndexBootstrap 向量化",
        "",
    ]
    for title, cat, store, content in docs:
        store_expr = f"(SELECT id FROM store WHERE code='{store}')" if store else "NULL"
        lines.append(
            "INSERT INTO knowledge_doc (title, category, content, status, created_by, updated_by, store_id)\n"
            f"SELECT '{gen_corpus.esc(title)}', '{gen_corpus.esc(cat)}', '{gen_corpus.esc(content)}', 'PUBLISHED', 'seed', 'seed', {store_expr}\n"
            f"WHERE NOT EXISTS (SELECT 1 FROM knowledge_doc WHERE title='{gen_corpus.esc(title)}');"
        )
        lines.append("")
    out = os.path.abspath(gen_corpus.OUT_SQL)
    io.open(out, "w", encoding="utf-8").write("\n".join(lines))
    print(f"corpus.sql rebuilt: {len(docs)} docs", flush=True)

    # 汇总
    st = Counter()
    for title, content in rows:
        nc = results.get(title, content)
        if nc == content:
            st["kept"] += 1
        else:
            st["rewritten"] += 1
    before = sum(len(c) for _, c in rows)
    after = sum(len(results.get(t, c)) for t, c in rows)
    print(f"DONE {time.time()-t0:.0f}s | {dict(st)} | chars {before} -> {after}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
