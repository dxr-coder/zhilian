# 功能：生产级 RAG 评测 harness——200问评测集 → 并发跑 RAG → 三层指标 → 报表
# 用法（项目根目录执行）：
#   python scripts/rag_eval.py --set ai-service/data/rag_eval_set.json --workers 6
#   python scripts/rag_eval.py --smoke          # 抽10问快速验证（试跑用）
# 评测集格式（JSON 数组）：
#   {"id","question","ground_truth","type","qtype","category","source_doc"}
#   type: positive | refuse(库内未覆盖→期望拒答) | out_of_scope(库外→期望路由网络并作答)
#   qtype: fact | process | concept | compare | multi
# 三层指标：
#   1) 检索层（客观零噪声）：Hit@1 / Hit@5 —— source_doc 是否进召回
#   2) 生成层：RAGAS faithfulness/answer_relevancy/context_precision/answer_correctness（仅正例）
#   3) 行为层：refuse_rate（拒答类）+ route_ok_rate（库外路由类）
import argparse
import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "ai-service"))


def _hit_at(hits, source_doc, k):
    """检索层：source_doc 是否出现在 top-k（按 title 精确匹配，零 LLM 噪声）。
    source_doc 支持 `A|B|C` 可接受文档集：跨文档题命中任一即算（候选均经语料内容核验）。"""
    if not source_doc:
        return None
    acceptable = {t.strip() for t in str(source_doc).split("|") if t.strip()}
    top = hits[:k]
    return any((h.get("title") or "") in acceptable for h in top)


def _run_one(item, cli_timeout_note=None):
    from app.rag.service import ask
    from app.rag.store import search

    q = item["question"]
    t0 = time.time()
    # 召回（用于 Hit@k）
    try:
        hits = search(q, top_k=5)
    except Exception as e:
        hits = []
        hit_err = f"{type(e).__name__}"
    else:
        hit_err = None
    # 端到端问答
    try:
        r = ask(q, top_k=4)
    except Exception as e:
        r = {"status": "error", "answer": "", "trace": [], "error": str(e)}

    ans = r.get("answer") or ""
    trace = r.get("trace") or []
    t = item.get("type", "positive")

    row = {
        "id": item.get("id"),
        "question": q,
        "type": t,
        "qtype": item.get("qtype", ""),
        "category": item.get("category", ""),
        "source_doc": item.get("source_doc", ""),
        "ground_truth": item.get("ground_truth", ""),
        "answer": ans,
        "status": r.get("status"),
        "trace": trace,
        "elapsed_ms": int((time.time() - t0) * 1000),
        "hit1": _hit_at(hits, item.get("source_doc"), 1),
        "hit5": _hit_at(hits, item.get("source_doc"), 5),
        "hit_error": hit_err,
        # 行为判定（2026-12-13 泛化升级）：refuse 题的「正确行为」=
        #   ① 诚实拒答（无料话术/非ok状态） ② 网搜有据作答（route到web且实际执行了搜索、
        #   答案通过生成校验）——有据 ≠ 编造；只有「凭空硬答」才算 fail
        "refused": (t == "refuse" and (
            r.get("status") != "ok" or "未找到" in ans or "未覆盖" in ans or "换个问法" in ans
            or "暂无结果" in ans
            or (any("web_search" in x for x in trace) and bool(ans.strip())
                and r.get("status") == "ok"))),
        "routed_web": any("route:web_search" in x for x in trace),
        "answered": bool(ans.strip()) and r.get("status") == "ok",
    }
    return row


def run_all(items, workers, tag=""):
    rows = []
    total = len(items)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_run_one, it): it for it in items}
        done = 0
        for fut in as_completed(futs):
            it = futs[fut]
            try:
                rows.append(fut.result())
            except Exception as e:
                rows.append({"id": it.get("id"), "question": it.get("question"),
                             "type": it.get("type"), "status": "harness_error",
                             "error": str(e), "answer": "", "trace": [],
                             "qtype": it.get("qtype", ""), "category": it.get("category", ""),
                             "source_doc": it.get("source_doc", ""),
                             "ground_truth": it.get("ground_truth", ""),
                             "hit1": None, "hit5": None, "elapsed_ms": 0,
                             "refused": False, "routed_web": False, "answered": False})
            done += 1
            if done % 10 == 0 or done == total:
                el = time.time() - t0
                print(f"  [{tag}] {done}/{total}  用时 {el:.0f}s  "
                      f"({el / done:.1f}s/问，预计剩余 {el / done * (total - done):.0f}s)",
                      flush=True)
    return rows


def _agg(rows, key):
    vals = [r.get(key) for r in rows if r.get(key) is not None]
    if not vals:
        return None
    return round(sum(1 for v in vals if v) / len(vals), 4)


def ragas_block(pos_rows):
    """仅正例进 RAGAS（需要 ground_truth）。
    LLM 接 mimo（langchain_openai ChatOpenAI），Embeddings 接本地 bge（embedder）——
    ragas 默认连 OpenAI，不接线必挂。
    断点续跑：按 40 条/批分批 evaluate，每批完成即写 ragas_checkpoint.json；
    中途断网/Ctrl+C 后重跑同命令自动跳过已完成批次（题集指纹不匹配则作废重来）。"""
    if not pos_rows:
        return {}
    try:
        # bge 走本地 D 盘缓存，禁止联网校验（hf-mirror SSL 抖动会污染模型加载）
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        import hashlib
        from datasets import Dataset
        from ragas import evaluate
        from ragas.metrics import (answer_correctness, answer_relevancy,
                                   context_precision, faithfulness)
        from langchain_core.embeddings import Embeddings as LCEmbeddings
        from langchain_openai import ChatOpenAI
        from app.rag import llm as _llm
        from app.rag import embedder as _emb
        from app.rag.store import search as _s, stats as _stats

        st = _stats()
        if "milvus" not in str(st.get("backend", "")):
            return {"error": f"检索后端非 Milvus（{st}），上下文会失真，先修复后端再跑"}

        chat = ChatOpenAI(
            base_url=_llm.BASE_URL,
            api_key=_llm.API_KEY,
            model=_llm.MODEL,
            temperature=0,
            max_tokens=2048,
        )
        # mimo 不支持 n 参数：ragas LangchainLLMWrapper 默认把 n=3 塞进请求 → 400，
        # bypass_n=True 改为多次单发；同时它就是 ragas 原生 BaseRagasLLM 接口
        from ragas.llms.base import LangchainLLMWrapper
        chat = LangchainLLMWrapper(chat, bypass_n=True)

        class _Bge(LCEmbeddings):
            def embed_documents(self, texts):
                return _emb.embed_documents(list(texts))

            def embed_query(self, text):
                return _emb.embed_query(text)

        kwargs = dict(metrics=[faithfulness, answer_relevancy,
                               context_precision, answer_correctness],
                      llm=chat, embeddings=_Bge())
        try:
            from ragas.run_config import RunConfig
            kwargs["run_config"] = RunConfig(max_workers=6)
        except Exception:
            pass

        # ---- 断点：题集指纹 + 分批状态落盘 ----
        ckpt_path = os.path.join(ROOT, "ai-service", "data", "ragas_checkpoint.json")
        BATCH = 40
        batches = [pos_rows[i:i + BATCH] for i in range(0, len(pos_rows), BATCH)]
        key = hashlib.sha1(
            "\n".join(r["question"] for r in pos_rows).encode("utf-8")
        ).hexdigest()[:16]
        done = {}  # batch_id -> list[逐行指标分数 dict]
        if os.path.exists(ckpt_path):
            try:
                ck = json.load(open(ckpt_path, encoding="utf-8"))
                if ck.get("key") == key:
                    done = {b["id"]: b["scores"] for b in ck.get("batches", [])}
                    print(f"[ragas] 断点续跑：已完成 {len(done)}/{len(batches)} 批"
                          f"（{ckpt_path}）", flush=True)
                else:
                    print("[ragas] 断点指纹不匹配（题集已变），作废重跑", flush=True)
            except Exception as e:
                print(f"[ragas] 断点读取失败，重跑: {e}", flush=True)
                done = {}

        def _save_ckpt():
            payload = {"key": key,
                       "batches": [{"id": i, "scores": s}
                                   for i, s in sorted(done.items())]}
            with open(ckpt_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)

        all_scores = []  # 逐行分数（含已完成批次）
        for bi, batch in enumerate(batches):
            if bi in done:
                all_scores.extend(done[bi])
                continue
            ds_rows = []
            for r in batch:
                hits = _s(r["question"], top_k=4)
                ds_rows.append({
                    "question": r["question"],
                    "answer": r.get("answer") or "",
                    "contexts": [h.get("text", "") for h in hits],
                    "ground_truth": r.get("ground_truth") or "",
                })
            ds = Dataset.from_list(ds_rows)
            res = evaluate(ds, **kwargs)
            row_scores = getattr(res, "scores", None) or []
            done[bi] = row_scores
            all_scores.extend(row_scores)
            _save_ckpt()
            print(f"[ragas] 批次 {bi + 1}/{len(batches)} 完成并落盘"
                  f"（累计 {sum(len(v) for v in done.values())}/{len(pos_rows)} 条）",
                  flush=True)

        # ---- 合并全部逐行分数 → 指标均值（对 None 跳过，与旧口径一致）----
        out = {}
        if all_scores:
            keys = set()
            for row in all_scores:
                keys.update(row.keys())
            for k in sorted(keys):
                vals = [float(row[k]) for row in all_scores
                        if row.get(k) is not None]
                vals = [v for v in vals if v == v]  # 过 NaN
                if vals:
                    out[k] = sum(vals) / len(vals)
        try:
            os.remove(ckpt_path)  # 全部完成 → 清断点
        except OSError:
            pass
        return out
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def report(rows):
    pos = [r for r in rows if r.get("type") == "positive"]
    refuse = [r for r in rows if r.get("type") == "refuse"]
    oos = [r for r in rows if r.get("type") == "out_of_scope"]

    rep = {
        "total": len(rows),
        "positive": len(pos),
        "refuse": len(refuse),
        "out_of_scope": len(oos),
        # 检索层（客观）
        "hit1": _agg(pos, "hit1"),
        "hit5": _agg(pos, "hit5"),
        # 行为层
        "refuse_rate": _agg(refuse, "refused"),
        "route_web_rate": _agg(oos, "routed_web"),
        "oos_answered_rate": _agg(oos, "answered"),
        # 端到端
        "pos_answer_rate": _agg(pos, "answered"),
    }
    # 分题型
    by_q = {}
    for qt in sorted({r.get("qtype") or "?" for r in pos}):
        sub = [r for r in pos if (r.get("qtype") or "?") == qt]
        by_q[qt] = {"n": len(sub), "hit1": _agg(sub, "hit1"),
                    "hit5": _agg(sub, "hit5"), "answered": _agg(sub, "answered")}
    rep["by_qtype"] = by_q
    # 分类
    by_c = {}
    for c in sorted({r.get("category") or "?" for r in pos}):
        sub = [r for r in pos if (r.get("category") or "?") == c]
        by_c[c] = {"n": len(sub), "hit5": _agg(sub, "hit5")}
    rep["by_category"] = by_c
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=os.path.join(ROOT, "ai-service", "data", "rag_eval_set.json"))
    ap.add_argument("--out", default=os.path.join(ROOT, "ai-service", "data", "rag_eval_result.json"))
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--smoke", action="store_true", help="只抽前10问验证")
    ap.add_argument("--skip-ragas", action="store_true", help="只跑行为层+检索层（快速）")
    ap.add_argument("--rerun-failed", action="store_true",
                    help="增量重跑：只跑上一次结果中有问题的题（hit5失败/该拒答没拒/该路由没路由/正例没答出）")
    ap.add_argument("--only-ids", default="", help="逗号分隔的题号，只跑这些（如 P001,R005）")
    ap.add_argument("--ragas-only", action="store_true",
                    help="只对上次结果里已有的答案跑 RAGAS 打分（不重新提问，秒级复用）")
    args = ap.parse_args()

    # 预检：Milvus Lite 单进程锁——AI 服务(uvicorn)占锁时本 harness 无法用 Milvus
    try:
        from app.rag import milvus_store
        c = milvus_store.ensure_collection()
        milvus_store._ensure_loaded(c)
        print("Milvus 预检: OK（独占访问）", flush=True)
    except Exception as e:
        print(f"Milvus 预检失败: {type(e).__name__}: {e}")
        print("→ 请先停止 AI 服务再跑评测（uvicorn 占用 Lite 锁）：")
        print("   停止后重跑本命令；评测结束后我再帮你把服务拉起来。")
        sys.exit(3)

    items = json.load(io.open(args.set, encoding="utf-8"))

    prev_rows_by_id = []
    # RAGAS-only：复用上次答案，只打分
    if args.ragas_only:
        if not os.path.exists(args.out):
            print(f"找不到上次结果: {args.out}")
            sys.exit(2)
        prev = json.load(io.open(args.out, encoding="utf-8"))
        rows = prev.get("rows", [])
        pos = [r for r in rows if r.get("type") == "positive" and r.get("answer")]
        print(f"RAGAS-only: 复用 {len(rows)} 题旧答案，对 {len(pos)} 条正例打分...", flush=True)
        ragas = ragas_block(pos)
        print("RAGAS:", json.dumps(ragas, ensure_ascii=False), flush=True)
        rep = prev.get("report") or report(rows)
        rep["ragas"] = ragas
        rep["generated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        rep["mode"] = "ragas-only"
        io.open(args.out, "w", encoding="utf-8").write(
            json.dumps({"report": rep, "rows": rows}, ensure_ascii=False, indent=2))
        print("\n========== 报表 ==========")
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        print(f"\n已更新: {args.out}")
        sys.exit(0)

    # 增量重跑：从上次结果挑问题题
    if args.only_ids:
        want = {x.strip() for x in args.only_ids.split(",") if x.strip()}
        items = [x for x in items if x.get("id") in want]
        print(f"--only-ids: 取 {len(items)} 题", flush=True)
        # 单题补跑也走合并，避免覆盖全量结果
        prev_rows_by_id = []
        if os.path.exists(args.out):
            prev_rows_by_id = json.load(io.open(args.out, encoding="utf-8")).get("rows", [])
    elif args.rerun_failed:
        prev_path = args.out
        if not os.path.exists(prev_path):
            print(f"找不到上次结果: {prev_path}")
            sys.exit(2)
        prev = json.load(io.open(prev_path, encoding="utf-8"))
        bad_ids = set()
        for r in prev.get("rows", []):
            t = r.get("type")
            if t == "positive" and (not r.get("hit5") or not r.get("answered")):
                bad_ids.add(r.get("id"))
            elif t == "refuse" and not r.get("refused"):
                bad_ids.add(r.get("id"))
            elif t == "out_of_scope" and not (r.get("routed_web") and r.get("answered")):
                bad_ids.add(r.get("id"))
            elif r.get("status") in ("error", "harness_error") and t == "positive":
                bad_ids.add(r.get("id"))
        prev_ids = {r.get("id") for r in prev.get("rows", [])}
        bad_ids |= {x.get("id") for x in items if x.get("id") not in prev_ids}
        items = [x for x in items if x.get("id") in bad_ids]
        print(f"--rerun-failed: 上次 {prev.get('report',{}).get('total')} 题中有问题 "
              f"{len(bad_ids)} 题，本次重跑", flush=True)
        prev_rows_by_id = prev.get("rows", [])
        if not items:
            print("没有需要重跑的题 ✓")
            sys.exit(0)

    if args.smoke:
        # 每类抽一点
        picked = []
        for t in ("positive", "refuse", "out_of_scope"):
            picked += [x for x in items if x.get("type") == t][:4]
        items = picked[:12]
    print(f"评测集: {args.set}  本次运行 {len(items)} 问  workers={args.workers}",
          flush=True)

    rows = run_all(items, args.workers, tag="eval")

    # 增量重跑：新结果按 id 合并回上次全量（未重跑的题保留旧结果）
    if (args.rerun_failed or args.only_ids) and prev_rows_by_id:
        merged = []
        seen = set()
        for r in rows:
            merged.append(r)
            seen.add(r.get("id"))
        for r in prev_rows_by_id:
            if r.get("id") not in seen:
                merged.append(r)
        print(f"合并完成：本次重跑 {len(rows)} + 保留旧结果 {len(merged) - len(rows)} "
              f"= {len(merged)} 题", flush=True)
        rows = merged

    # RAGAS（仅正例；smoke/skip 可关）
    ragas = {}
    if not args.skip_ragas and not args.smoke:
        pos = [r for r in rows if r.get("type") == "positive" and r.get("answer")]
        print(f"RAGAS 评估 {len(pos)} 条正例（LLM judge，较慢）...", flush=True)
        ragas = ragas_block(pos)
        print("RAGAS:", json.dumps(ragas, ensure_ascii=False), flush=True)
    elif args.smoke:
        print("(smoke 模式跳过 RAGAS)", flush=True)

    rep = report(rows)
    rep["ragas"] = ragas
    rep["generated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    rep["workers"] = args.workers
    rep["smoke"] = args.smoke

    result = {"report": rep, "rows": rows}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    io.open(args.out, "w", encoding="utf-8").write(
        json.dumps(result, ensure_ascii=False, indent=2))

    print("\n========== 报表 ==========")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    print(f"\n结果已写入: {args.out}")


if __name__ == "__main__":
    main()
