# 功能：评测集 v2——基于【重写后新语料】全量重出（v1 GT 与新语料 70% 字面失配，作废）
# 数据流向：MySQL 51篇新语料 → LLM 逐篇出4题（GT强制=原文原句）→ 滑窗校验GT存在于原文
#          + LLM 出20道拒答题 + 沿用v1库外10题 → rag_eval_set.json（v1已备份 _v1_legacy）
# 硬校验：GT 归一化后 8 字滑窗 ≥50% 命中原文，否则重抽1次；仍失败丢该题（宁缺毋滥）
# 用法：python scripts/gen_eval_v2.py   （约60次LLM，10~15分钟）
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "ai-service"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from app.rag.llm import chat  # noqa: E402

OUT = os.path.join(ROOT, "ai-service", "data", "rag_eval_set.json")
LEGACY = os.path.join(ROOT, "ai-service", "data", "rag_eval_set_v1_legacy.json")
QTYPES = ["fact", "process", "concept", "compare", "multi"]


def load_docs() -> list[tuple[str, str, str]]:
    env = dict(os.environ)
    env["PATH"] = r"D:\MySql\MySqll\bin;" + env.get("PATH", "")
    q = subprocess.run(
        ["mysql", "-uroot", "-p123456", "--default-character-set=utf8mb4",
         "-N", "-e", "SELECT title, category, content FROM jxc.knowledge_doc "
                     "WHERE status='PUBLISHED' ORDER BY id"],
        capture_output=True, env=env)
    docs = []
    for line in q.stdout.decode("utf-8", errors="replace").split("\n"):
        if "\t" not in line:
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        title, cat = parts[0], parts[1]
        content = "\t".join(parts[2:]).replace("\\n", "\n")
        # 跳过9篇导入文件（它们走 multiformat 专项集）
        if cat == "导入":
            continue
        docs.append((title, cat, content))
    return docs


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def gt_in_corpus(gt: str, content: str) -> bool:
    """GT 必须是新语料原文：8字滑窗 ≥50% 命中（归一化后）。"""
    g, c = norm(gt), norm(content)
    if len(g) < 6:
        return False
    frags = [g[i:i + 8] for i in range(0, max(len(g) - 7, 1), 4)]
    if not frags:
        return False
    return sum(1 for f in frags if f in c) / len(frags) >= 0.5


def gen_questions(title: str, cat: str, content: str, n: int = 4) -> list[dict]:
    """对单篇出 n 道正例题；GT 必须抄原文原句，校验不过重抽1次。"""
    prompt = (
        f"你是企业制度评测出题人。阅读下面《{title}》的正文，出 {n} 道问答题。"
        "硬性要求：\n"
        "1. 题型覆盖 fact/process/concept 中至少2种\n"
        "2. ground_truth 必须是【正文里的原句子串】（一字不差抄原文的句子），"
        "不得改写、不得归纳——否则无法判分\n"
        "3. 每题的 source_doc 固定为本文档标题\n"
        "4. 只输出 JSON 数组，不要任何解释：\n"
        '[{"question":"...","ground_truth":"...","qtype":"fact"}]\n\n'
        f"正文：\n{content[:6000]}"
    )
    out_rows = []
    for attempt in range(2):
        try:
            raw = chat("你是严谨的评测集出题专家。只输出 JSON。", prompt,
                       temperature=0.3, max_tokens=6000)
            m = re.search(r"\[.*\]", raw or "", re.S)
            if not m:
                continue
            rows = json.loads(m.group(0))
        except Exception:
            continue
        for r in rows:
            q = (r.get("question") or "").strip()
            gt = (r.get("ground_truth") or "").strip()
            qt = r.get("qtype") if r.get("qtype") in QTYPES else "fact"
            if not q or not gt:
                continue
            if gt_in_corpus(gt, content):
                out_rows.append({"question": q, "ground_truth": gt, "qtype": qt})
        if len(out_rows) >= n:
            break
    return out_rows[:n]


def gen_refuse(n: int = 20) -> list[dict]:
    """拒答题：库内未覆盖的常见业务问题（边界主题+库内确实没有的）。"""
    prompt = (
        f"进销存公司的知识库只覆盖：采购/销售/库存/审批/财务/发票/合同/售后/"
        "物流/人事制度等内部文档。请出 {n} 道【知识库肯定没覆盖】的问题，"
        "例如：劳动仲裁流程、股票投资、食品经营许可办理、商标注册、"
        "个税汇算清缴、社保异地转移、出口退税实操、网络安全等级保护备案。"
        '只输出 JSON 数组：[{"question":"...","qtype":"concept"}]，每题不同主题。'
    )
    try:
        raw = chat("你是评测出题专家。只输出 JSON。", prompt, temperature=0.5, max_tokens=3000)
        m = re.search(r"\[.*\]", raw or "", re.S)
        rows = json.loads(m.group(0)) if m else []
        return [{"question": r["question"].strip(), "ground_truth": "",
                 "qtype": r.get("qtype", "concept")}
                for r in rows if r.get("question")][:n]
    except Exception:
        return []


def main() -> int:
    t0 = time.time()
    legacy = json.load(open(LEGACY, encoding="utf-8"))
    oos = [r for r in legacy if r.get("type") == "out_of_scope"]
    print(f"legacy={len(legacy)} oos_reuse={len(oos)}", flush=True)

    docs = load_docs()
    print(f"docs(制度)={len(docs)}", flush=True)

    positives = []
    for i, (title, cat, content) in enumerate(docs, 1):
        rows = gen_questions(title, cat, content, n=4)
        for r in rows:
            positives.append({
                "id": "",  # 稍后统一编号
                "question": r["question"],
                "ground_truth": r["ground_truth"],
                "type": "positive",
                "qtype": r["qtype"],
                "category": cat,
                "source_doc": title,
            })
        print(f"[{i}/{len(docs)}] +{len(rows)} → total_pos={len(positives)}  {title}",
              flush=True)

    refuses = gen_refuse(20)
    print(f"refuse={len(refuses)}", flush=True)

    # 组装：P 编号 + R 编号 + O沿用
    out = []
    for i, r in enumerate(positives, 1):
        r = dict(r)
        r["id"] = f"P{i:03d}"
        out.append(r)
    for i, r in enumerate(refuses, 1):
        r = dict(r)
        r["id"] = f"R{i:02d}"
        r["type"] = "refuse"
        r["category"] = "拒答"
        r["source_doc"] = ""
        out.append(r)
    for i, r in enumerate(oos, 1):
        r = dict(r)
        r["id"] = f"O{i:02d}"
        out.append(r)

    json.dump(out, open(OUT, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    from collections import Counter
    c = Counter(r["type"] for r in out)
    print(f"DONE {time.time()-t0:.0f}s total={len(out)} {dict(c)} → {OUT}",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
