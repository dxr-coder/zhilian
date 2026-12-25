# 功能：点踩反馈 → 评测集合并（闭环：线上点踩自动进待修评测题）
# 数据流向：qa_feedback(vote=down) → Java GET /api/ai/knowledge/feedback/export
#          → 按题去重 → 追加进 ai-service/data/rag_eval_set.json（id Fxx，GT空=人工补）
# 用法：python scripts/feedback_to_eval.py          # 追加（已有题跳过）
#       python scripts/feedback_to_eval.py --dry    # 只看将追加什么不写
import json
import os
import sys

import httpx

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
EVAL_SET = os.path.join(ROOT, "ai-service", "data", "rag_eval_set.json")
JAVA = "http://127.0.0.1:8081"


def main() -> int:
    dry = "--dry" in sys.argv
    with httpx.Client(base_url=JAVA, timeout=30, trust_env=False) as c:
        tok = c.post("/api/auth/login",
                     json={"username": "admin", "password": "admin123"})
        token = tok.json()["data"]["token"]
        h = {"Authorization": f"Bearer {token}"}
        rows = c.get("/api/ai/knowledge/feedback/export", headers=h).json()["data"]

    data = json.load(open(EVAL_SET, encoding="utf-8"))
    existing = {r["question"].strip() for r in data}
    next_n = 151  # F 系列接在 P150 后（P151-180 已被 expanded_v2 占用则顺延）
    used = {r["id"] for r in data}
    added = 0
    for row in rows:
        q = (row.get("question") or "").strip()
        if not q or q in existing:
            continue
        fid = f"F{next_n}"
        while fid in used:
            next_n += 1
            fid = f"F{next_n}"
        used.add(fid)
        existing.add(q)
        data.append({
            "id": fid,
            "question": q,
            "ground_truth": row.get("answer") or "",  # 点踩时的答案作参考，GT 需人工校正
            "type": "positive",
            "qtype": "fact",
            "category": "反馈",
            "source_doc": row.get("source_doc") or "",
            "_note": "from_feedback:GT待人工校正",
        })
        added += 1
        next_n += 1

    if added == 0:
        print("无新增点踩题（或 Java 未起/无 down 记录）")
        return 0
    print(f"将追加 {added} 题" + ("（dry-run 不写盘）" if dry else ""))
    for r in data[-added:]:
        print(f"  {r['id']} {r['question'][:50]}")
    if not dry:
        json.dump(data, open(EVAL_SET, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        print(f"已写入 {EVAL_SET}（total={len(data)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
