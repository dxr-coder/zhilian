# 功能：AI 服务 HTTP 路由
# 数据流向：POST /api/nl2query {question,user_role,request_id} → graph.query_pipeline.run_query → 响应
# 数据形状：入 {"question":"上月毛利多少","user_role":"viewer"}；出 {status,answer,sql,rows,trace,elapsed_ms}

import logging
import re

from app.graph.query_pipeline import run_query
from app.rag.llm import sanitize_user_text  # B6 入口净化
from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter()
log = logging.getLogger("ai.routes")


class NlQueryIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=500, description="用户的自然语言问题")
    user_role: str = Field(default="viewer", description="角色，由 Java JWT 下发")
    request_id: str = Field(default="", description="链路 ID，Java 透传")
    store_id: int | None = Field(default=None, description="门店行级范围，Java 下发")


@router.post("/nl2query")
def nl2query(body: NlQueryIn):
    """问数主接口（LangGraph）。"""
    q = sanitize_user_text(body.question, 500)
    r = run_query(q, user_role=body.user_role, store_id=body.store_id)
    log.info("nl2query q=%r role=%s store=%s status=%s metric=%s ms=%s",
             q[:40], body.user_role, body.store_id, r.get("status"),
             r.get("metric"), r.get("elapsed_ms"))
    return r


from app.ocr.extract import extract_fields
from app.suggest.engine import build_demo_items, evaluate_stock


class OcrIn(BaseModel):
    raw_text: str = Field(default="", description="单据文本（P4 可换图片）")
    target: str = Field(default="purchase", description="目标单据类型")


@router.post("/ocr")
def ocr(body: OcrIn):
    """单据字段抽取（文本）。"""
    return extract_fields(body.raw_text, target=body.target)


class OcrImageIn(BaseModel):
    image_base64: str = Field(..., description="PNG/JPEG base64，可带 data: 前缀")
    target: str = Field(default="purchase", description="目标单据类型")


@router.post("/ocr/image")
def ocr_image(body: OcrImageIn):
    """图片 OCR（rapidocr 视觉识别）→ 字段抽取。"""
    from app.ocr.vision import extract_from_image
    r = extract_from_image(body.image_base64, target=body.target)
    log.info("ocr image engine=%s ok=%s conf=%s", r.get("engine"), r.get("required_ok"), r.get("confidence"))
    return r


class SuggestIn(BaseModel):
    items: list = Field(default_factory=list, description="库存列表；空则用演示数据")


@router.post("/suggest")
def suggest(body: SuggestIn):
    """补货/呆滞/高库存建议。items 为空时用演示数据并标 demo=true。"""
    items = body.items or build_demo_items()
    demo = not body.items
    return {
        "suggestions": evaluate_stock(items),
        "count": len(items),
        "demo": demo,
        "source": "demo_seed" if demo else "caller_items",
    }


from app.rag import service as rag_service  # noqa: E402


class RagIndexIn(BaseModel):
    doc_id: str = Field(..., description="Java 侧知识文档 ID")
    title: str = Field(default="", max_length=200)
    category: str = Field(default="通用", max_length=50)
    content: str = Field(..., min_length=1, max_length=200_000, description="Markdown 正文")
    scope: str = Field(default="GLOBAL", description="GLOBAL 或门店 id 字符串")


class HistoryTurn(BaseModel):
    question: str = Field(default="", max_length=500)
    answer: str = Field(default="", max_length=2000)


class RagAskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    top_k: int = Field(default=4, ge=1, le=10)
    scope: str = Field(default="", description="门店范围；空=不过滤(管理员)")
    history: list[HistoryTurn] = Field(default_factory=list, description="多轮对话历史(近3轮)")
    session_id: str = Field(default="", max_length=64,
                            description="会话id；带则服务端持久化+摘要压缩")


@router.post("/rag/index")
def rag_index(body: RagIndexIn):
    """Java 发布/更新知识文档 → 切块 → bge-m3 向量化 → Milvus（异常降级 Chroma）。"""
    r = rag_service.reindex({
        "doc_id": body.doc_id,
        "title": body.title,
        "category": body.category,
        "content": body.content,
        "scope": body.scope or "GLOBAL",
    })
    log.info("rag index doc=%s chunks=%s", body.doc_id, r.get("chunks"))
    return r


class PdfIndexIn(BaseModel):
    filename: str = Field(default="document.pdf", max_length=255)
    content_b64: str = Field(..., min_length=1, description="PDF 文件 base64")
    scope: str = Field(default="GLOBAL", description="GLOBAL 或门店 id")
    category: str = Field(default="导入", max_length=50)
    title: str = Field(default="", max_length=200)


@router.post("/rag/index-pdf")
def rag_index_pdf(body: PdfIndexIn):
    """文件入库（多格式）：
    - .pdf → PyMuPDF 抽文本；扫描页(文本过少) → rapidocr 逐页 OCR
    - .docx/.xlsx/.xls/.pptx → 二进制交 parser._partition_bytes（python-docx/openpyxl/python-pptx）
    - .md/.txt → 直接解码文本
    → 切块（800字/120重叠 + breadcrumb）→ 入库。doc_id 维持 pdf- 前缀（兼容已入库文档）。"""
    import base64
    import os as _os

    from app.rag import store as rag_store

    raw = base64.b64decode(body.content_b64)
    title = body.title or _os.path.splitext(body.filename)[0]
    ext = _os.path.splitext(body.filename)[1].lower()

    doc: dict = {"doc_id": f"pdf-{title}", "title": title,
                 "category": body.category, "scope": body.scope}
    if ext in (".docx", ".xlsx", ".xls", ".pptx"):
        # 二进制格式：交 parser 分区（表格→markdown 结构保留）
        doc["data"] = raw
        doc["filename"] = body.filename
        doc["content"] = ""
        chars = len(raw)
    elif ext in (".md", ".markdown", ".txt"):
        doc["content"] = raw.decode("utf-8", errors="replace")
        chars = len(doc["content"])
    else:
        # .pdf 及未知扩展：走 PDF 文本/OCR 路径（fitz 对非 pdf 会抛错→报错返回）
        try:
            content = _pdf_to_text(raw)
        except Exception as e:
            return {"status": "error", "error": f"文件解析失败: {type(e).__name__}: {e}"}
        if not content.strip():
            return {"status": "error", "error": "未提取到任何文本"}
        doc["content"] = content
        chars = len(content)

    n = rag_store.index_document(doc)
    st = rag_store.stats()
    log.info("file index %s ext=%s chunks=%s", body.filename, ext, n)
    return {"status": "ok", "doc_id": doc["doc_id"], "chunks": n, "chars": chars, **st}


def _pdf_to_text(raw: bytes) -> str:
    """PyMuPDF 抽文本；整页文本 < 20 字视为扫描页 → rapidocr OCR。"""
    import fitz
    doc = fitz.open(stream=raw, filetype="pdf")
    parts = []
    ocr = None
    for page in doc:
        text = page.get_text("text") or ""
        if len(text.strip()) >= 20:
            parts.append(text)
            continue
        # 扫描页：渲染 2x 后 OCR
        try:
            if ocr is None:
                from rapidocr_onnxruntime import RapidOCR
                ocr = RapidOCR()
            import numpy as np
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            if pix.n == 4:
                img = img[:, :, :3]
            result, _ = ocr(img)
            if result:
                parts.append("\n".join(line[1] for line in result))
        except Exception as e:
            log.warning("OCR page failed: %s", e)
    doc.close()
    return "\n\n".join(parts)


@router.delete("/rag/index/{doc_id}")
def rag_delete(doc_id: str):
    """文档下线 → 删切块。"""
    return rag_service.remove(doc_id)


@router.post("/rag/ask")
def rag_ask(body: RagAskIn):
    """知识库问答（LangGraph RAG）。top_k 透传进图。
    带 session_id → 服务端持久化轮次 + 摘要压缩（超6轮压前段）。"""
    q = sanitize_user_text(body.question, 500)
    # 内容安全：入口违禁词直接拒（输出侧在 generate 后同查）
    from app.rag.llm import is_sensitive
    if is_sensitive(q):
        return {"status": "refused", "reason": "sensitive",
                "answer": "该问题涉及敏感内容，无法回答。", "sources": []}
    sid = (body.session_id or "").strip()
    # 有 sid：优先用服务端会话（摘要+近2轮），否则回退客户端 history
    if sid:
        from app.rag import session as rag_session
        history = rag_session.build_history(
            sid, [{"question": sanitize_user_text(h.question, 500),
                   "answer": h.answer} for h in (body.history or [])])
    else:
        history = [{"question": sanitize_user_text(h.question, 500),
                    "answer": h.answer} for h in (body.history or [])]
    r = rag_service.ask(q, top_k=body.top_k,
                        scope=(body.scope or None), history=history)
    # 出口侧：答案命中违禁词 → 覆盖为拒答
    if isinstance(r, dict) and is_sensitive(r.get("answer") or ""):
        r = {"status": "refused", "reason": "sensitive_out",
             "answer": "该回答涉及敏感内容，已拦截。", "sources": []}
    if sid and isinstance(r, dict):
        from app.rag import session as rag_session
        rag_session.save_turn(sid, q, r.get("answer") or "",
                             r.get("citations") or [])
    log.info("rag ask q=%r top_k=%s sid=%s status=%s ms=%s trace=%s",
             q[:40], body.top_k, sid or "-", r.get("status"),
             r.get("elapsed_ms"), r.get("trace"))
    return r


@router.get("/rag/session/{sid}")
def rag_session_get(sid: str):
    """取会话历史（摘要+近2轮）——前端刷新恢复用。"""
    from app.rag import session as rag_session
    return {"session_id": sid, **rag_session.get_session(sid)}


@router.get("/rag/sessions")
def rag_session_list():
    """最近会话列表（前端侧栏/历史入口）。"""
    from app.rag import session as rag_session
    return {"sessions": rag_session.list_sessions()}


class RagStreamIn(RagAskIn):
    pass


@router.post("/rag/ask_stream")
def rag_ask_stream(body: RagStreamIn):
    """SSE 真流式问答：路由/检索/打分同步完成后，generate 逐 token 推送。
    事件：{"type":"meta"} → {"type":"stage","stage":...} → {"type":"delta","text":...}×N
          → {"type":"correction"}(幻觉拦截时) → {"type":"done",sources,citations}
    手动编排（不走 LangGraph 引擎）：图的节点函数复用，但 generate 换 chat_stream。"""
    import json as _json

    from app.rag import session as rag_session
    from app.rag.embedder import embed_query  # noqa: F401  (warm)
    from app.rag.graph import _expand_queries, _node_grade_documents
    from app.rag.llm import chat, chat_stream
    from app.rag.store import search as _search
    from fastapi.responses import StreamingResponse

    q = sanitize_user_text(body.question, 500)
    sid = (body.session_id or "").strip()
    history = [{"question": sanitize_user_text(h.question, 500),
                "answer": h.answer} for h in (body.history or [])]

    def gen():
        yield _json.dumps({"type": "meta", "question": q}, ensure_ascii=False) + "\n"

        # ① 语义缓存（带 history 不走）
        if not history:
            from app.rag.service import _sem_cache_get
            hit = _sem_cache_get(q)
            if hit:
                for s in re.split(r"(?<=[。！？；!?])", hit.get("answer") or ""):
                    if s:
                        yield _json.dumps({"type": "delta", "text": s},
                                          ensure_ascii=False) + "\n"
                yield _json.dumps({"type": "done", "status": "ok",
                                   "sources": hit.get("sources") or [],
                                   "citations": hit.get("citations") or [],
                                   "cache": hit.get("cache")},
                                  ensure_ascii=False) + "\n"
                return

        # ② 多轮改写（历史存在时）
        rq = q
        if history:
            try:
                hist_txt = "\n".join(
                    f"问：{h.get('question','')}\n答：{str(h.get('answer',''))[:300]}"
                    for h in history[-3:])
                rw = chat(
                    system="根据对话历史把追问改写成独立完整问题，保留实体与数字。"
                           "只输出改写后的一句话。",
                    user=f"历史：\n{hist_txt}\n\n追问：{q}\n改写：")
                if rw and rw.strip():
                    rq = rw.strip()
            except Exception:
                pass

        # ③ 检索（含查询扩展）
        yield _json.dumps({"type": "stage", "stage": "retrieve"},
                          ensure_ascii=False) + "\n"
        k = body.top_k or 4
        docs = _search(rq, top_k=k, scope=(body.scope or None))
        for v in _expand_queries(rq):
            seen = {(d.get("doc_id"), d.get("chunk_index")) for d in docs}
            for d in _search(v, top_k=k, scope=(body.scope or None)):
                key = (d.get("doc_id"), d.get("chunk_index"))
                if key not in seen:
                    seen.add(key)
                    docs.append(d)
        docs = docs[: max(k * 2, 8)]

        # ④ 相关性打分（同步，逐块 yes/no）
        yield _json.dumps({"type": "stage", "stage": "grade"},
                          ensure_ascii=False) + "\n"
        grade_state = {"question": rq, "documents": docs, "trace": []}
        _node_grade_documents(grade_state)
        filtered = grade_state.get("filtered") or []

        # 无料：拒答
        if not filtered and not history:
            ans = "资料中未找到可靠答案，换个问法或先发布相关制度文档。"
            yield _json.dumps({"type": "delta", "text": ans},
                              ensure_ascii=False) + "\n"
            yield _json.dumps({"type": "done", "status": "refused",
                               "sources": [], "citations": []},
                              ensure_ascii=False) + "\n"
            return

        # ⑤ generate——真流式：逐 token 推
        yield _json.dumps({"type": "stage", "stage": "generate"},
                          ensure_ascii=False) + "\n"
        ctx = "\n\n---\n\n".join(
            f"[{d.get('title')}] {d.get('text')}" for d in filtered) or "（无参考文档）"
        hist = ""
        for h in history[-3:]:
            hist += f"问：{h.get('question','')}\n答：{str(h.get('answer',''))[:300]}\n"
        system = ("你是企业制度问答助手。只依据【资料】回答；资料没有的明确说未找到；"
                  "答案简洁并引用出处标题。")
        user = f"【资料】\n{ctx}\n{'-' * 20}\n【问题】{rq}"
        if hist:
            user = f"【对话历史】\n{hist}{user}"
        parts = []
        try:
            for tok in chat_stream(system, user, temperature=0.2, max_tokens=800):
                parts.append(tok)
                yield _json.dumps({"type": "delta", "text": tok},
                                  ensure_ascii=False) + "\n"
        except Exception as e:
            yield _json.dumps({"type": "delta",
                               "text": f"（生成失败：{type(e).__name__}，请重试）"},
                              ensure_ascii=False) + "\n"
        answer = "".join(parts)

        # ⑥ 双评（同步；幻觉 → correction 覆盖）
        citations = []
        status = "ok"
        if filtered:
            try:
                from app.rag.llm import binary_score as _bs
                hallucinated = not _bs(
                    system="你是幻觉检测器。只回答 yes 或 no。",
                    user=f"资料：{ctx[:1500]}\n\n答案：{answer[:800]}\n\n"
                         f"答案是否完全基于资料、没有编造资料外的信息？")
                if hallucinated:
                    status = "error"
                    corr = "生成内容未通过忠实性校验，请换个问法。"
                    yield _json.dumps({"type": "correction", "text": corr},
                                      ensure_ascii=False) + "\n"
                    answer = corr
            except Exception:
                pass
        if status == "ok":
            from app.rag.service import _citations as _cit
            citations = _cit(answer, filtered)

        # ⑦ 存会话 + 写缓存 + done（缓存与 ask() 同语义：无 history 且 ok 才写）
        if sid:
            rag_session.save_turn(sid, q, answer, citations)
        sources = [{"title": d.get("title"), "score": d.get("score")}
                   for d in filtered[:4]]
        if status == "ok" and not history:
            from app.rag.service import _sem_cache_put
            _sem_cache_put(q, {"status": "ok", "answer": answer,
                               "sources": sources, "citations": citations})
        yield _json.dumps({"type": "done", "status": status,
                           "sources": sources,
                           "citations": citations},
                          ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@router.delete("/rag/session/{sid}")
def rag_session_delete(sid: str):
    from app.rag import session as rag_session
    ok = rag_session.delete_session(sid)
    return {"session_id": sid, "deleted": ok}


@router.post("/rag/retrieve")
def rag_retrieve(body: RagAskIn):
    """只检索不生成（演示召回/调试）。"""
    return {"hits": rag_service.peek(body.question, top_k=body.top_k,
                                     scope=(body.scope or None)),
            **rag_service.index_status()}


@router.get("/rag/status")
def rag_status():
    """索引状态。"""
    return rag_service.index_status()


from app.agent.react import run_agent  # noqa: E402


class AgentAskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")
    store_id: int | None = Field(default=None, description="门店行级范围，Java 下发")


@router.post("/agent/ask")
def agent_ask(body: AgentAskIn):
    """多工具 ReAct Agent：LLM 自选 nl2query/knowledge/ocr/suggest。"""
    q = sanitize_user_text(body.question, 500)
    r = run_agent(q, user_role=body.user_role, store_id=body.store_id)
    log.info("agent ask q=%r role=%s store=%s status=%s tools=%s rounds=%s ms=%s",
             q[:40], body.user_role, body.store_id, r.get("status"),
             r.get("tools_used"), r.get("rounds"), r.get("elapsed_ms"))
    return r


from app.risk.engine import assess_risk  # noqa: E402


class RiskIn(BaseModel):
    biz_type: str = Field(default="PURCHASE")
    biz_no: str = Field(default="")
    amount: float = Field(..., ge=0)
    threshold: float = Field(default=0, ge=0)
    supplier: str = Field(default="")
    avg_amt: float = Field(default=0, ge=0)
    supplier_cnt: int = Field(default=0, ge=0)
    created_by: str = Field(default="")
    need_approval: bool = Field(default=False)


@router.post("/risk/assess")
def risk_assess(body: RiskIn):
    """审批风险：规则定级；可选 LLM 一句话（失败不影响结果）。"""
    from app.rag.llm import chat

    def _llm(amount, threshold, avg_amt, supplier, supplier_cnt, reasons, level):
        sys = (
            "你是采购审批助手。根据风险原因，用一句中文给审批人，"
            "不超过60字，不要编造数字，不要用 markdown。"
        )
        user = (
            f"级别={level} 金额={amount:g} 阈值={threshold:g} "
            f"均值={avg_amt:g} 供应商={supplier} 供应商历史单数={supplier_cnt}。"
            f"原因：{'；'.join(reasons)}"
        )
        return chat(sys, user, temperature=0)

    r = assess_risk(body.model_dump(), llm_fn=_llm)
    log.info("risk assess biz=%s level=%s score=%s source=%s",
             body.biz_no or body.biz_type, r["level"], r["score"], r["source"])
    return r


from app.risk.engine import assess_risk as _assess  # noqa: E402


class AgentRiskIn(BaseModel):
    """审批风险走 Agent：结构化字段 + user_role。"""
    biz_type: str = Field(default="PURCHASE")
    biz_no: str = Field(default="")
    amount: float = Field(..., ge=0)
    threshold: float = Field(default=0, ge=0)
    supplier: str = Field(default="")
    avg_amt: float = Field(default=0, ge=0)
    supplier_cnt: int = Field(default=0, ge=0)
    created_by: str = Field(default="")
    need_approval: bool = Field(default=False)
    user_role: str = Field(default="admin", description="JWT 角色，Java 下发")


@router.post("/agent/risk")
def agent_risk(body: AgentRiskIn):
    """审批助手（Agent 核心）：多工具 ReAct，不是单点规则。
    计划：risk_assess 异常打分 → knowledge 制度 → stock_snapshot 库存上下文 → FINISH 建议。
    结构化 level/score/reasons 保底；summary/recommendation 来自 Agent；前端展示工具链。
    """
    structured = _assess(body.model_dump(exclude={"user_role"}), llm_fn=None)

    policy_q = "采购超过多少钱需要审批？审批流程是什么？安全库存和采购有什么关系？"
    q = (
        "你是采购审批助手，请按计划依次调用工具后给出最终建议。\n"
        f"第一步 risk_assess（参数必须带）：amount={body.amount:g}, "
        f"threshold={body.threshold:g}, avg_amt={body.avg_amt:g}, "
        f"supplier_cnt={body.supplier_cnt}, supplier={body.supplier}, "
        f"biz_no={body.biz_no}, created_by={body.created_by}, "
        f"need_approval={'true' if body.need_approval else 'false'}。\n"
        f"第二步 knowledge，问题：{policy_q}\n"
        "第三步 stock_snapshot，看当前库存是否已积压、再采购是否合理。\n"
        "最后 FINISH：用中文给审批人一段话，必须包含——"
        "①风险等级 ②制度依据（若 knowledge 有结果）"
        "③库存是否支持再进货 ④明确建议：建议通过 / 建议核实后通过 / 建议驳回。"
        "数字只能来自工具 observation，禁止编造。"
    )
    agent = run_agent(
        q,
        user_role=body.user_role,
        initial_plan=["risk_assess", "knowledge", "stock_snapshot"],
    )

    answer = str(agent.get("answer") or "").strip()
    tools_used = agent.get("tools_used") or []
    # _summarize 可能拼出 JSON 块 → 改用规则中文摘要，保证人话
    if not answer or answer.startswith("{") or answer.lstrip().startswith('{"level"'):
        answer = str(structured.get("summary") or "")

    # 决策建议：等级为主，工具链佐证
    level = structured.get("level") or "low"
    if level == "high":
        recommendation = "reject"
        rec_cn = "建议驳回或要求补充报价与说明"
    elif level == "medium":
        recommendation = "verify"
        rec_cn = "建议核实后通过"
    else:
        recommendation = "approve"
        rec_cn = "建议通过"

    # Agent 没答好 → 用规则摘要，绝不空
    if not answer:
        answer = (structured.get("summary") or "") + " " + rec_cn
    elif rec_cn not in answer:
        answer = answer.rstrip("。") + "。" + rec_cn + "。"

    if agent.get("status") == "ok" and len(tools_used) >= 2:
        source = "agent+multi"
    elif "risk_assess" in tools_used:
        source = "agent+risk_tool"
    elif agent.get("status") == "ok":
        source = "agent"
    else:
        source = "rules"

    out = dict(structured)
    out.update({
        "status": "ok",
        "summary": answer,
        "recommendation": recommendation,
        "recommendation_cn": rec_cn,
        "source": source,
        "need_approval": structured.get("need_approval"),
        "agent": {
            "status": agent.get("status"),
            "plan": agent.get("plan") or [],
            "plan_reason": agent.get("plan_reason") or "",
            "tools_used": tools_used,
            "rounds": agent.get("rounds"),
            "trace": agent.get("trace") or [],
            "steps": [
                {
                    "action": s.get("action"),
                    "thought": (s.get("thought") or "")[:80],
                    "ok": (s.get("observation") or {}).get("status") != "error"
                    if isinstance(s.get("observation"), dict) else True,
                }
                for s in (agent.get("steps") or [])
            ],
        },
    })
    log.info(
        "agent risk biz=%s level=%s rec=%s source=%s tools=%s rounds=%s",
        body.biz_no, level, recommendation, source, tools_used, agent.get("rounds"),
    )
    return out


# ========== 批次① 专用 Agent：比价 / 付款计划 / 催收 ==========

class AgentCompareIn(BaseModel):
    sku: str = Field(default="", max_length=64)
    kw: str = Field(default="", max_length=64)
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")


@router.post("/agent/compare")
def agent_compare(body: AgentCompareIn):
    """采购比价 Agent：supplier_quotes 报价升序 → supplier_search 账期 → contract_clause 违约/返点。"""
    kw = body.kw or body.sku
    q = (
        "采购比价任务，按计划调用工具后给出建议。\n"
        f"supplier_quotes：sku={body.sku or 'SKU-001'}。\n"
        f"supplier_search：kw={kw or ''}。\n"
        f"contract_clause：supplier={kw or ''}。\n"
        "最后 FINISH：中文给出——①哪家最便宜（价格必须来自 observation）"
        "②账期/结算方式对比 ③合同里的违约或返点要点 ④明确推荐哪家并说明理由。"
    )
    agent = run_agent(
        q, user_role=body.user_role,
        initial_plan=["supplier_quotes", "supplier_search", "contract_clause"],
    )
    tools_used = agent.get("tools_used") or []
    quotes = []
    for s in agent.get("steps") or []:
        if s.get("action") == "supplier_quotes" and isinstance(s.get("observation"), dict):
            quotes = s["observation"].get("items") or []
    best = quotes[0] if quotes else None
    answer = str(agent.get("answer") or "").strip()
    if best and (not answer or answer.startswith("{")):
        answer = (
            f"推荐 {best.get('supplier')}：报价 {best.get('price')} 元"
            f"（交期 {best.get('lead_days')} 天，{best.get('settlement_mode')}，"
            f"账期 {best.get('credit_days')} 天）。共 {len(quotes)} 家报价，详见步骤。"
        )
    return {
        "status": agent.get("status"),
        "answer": answer,
        "best": best,
        "quote_count": len(quotes),
        "tools_used": tools_used,
        "plan": agent.get("plan") or [],
        "rounds": agent.get("rounds"),
        "trace": agent.get("trace") or [],
        "elapsed_ms": agent.get("elapsed_ms"),
    }


class AgentPayplanIn(BaseModel):
    days: int = Field(default=7, ge=0, le=90)
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")


@router.post("/agent/payplan")
def agent_payplan(body: AgentPayplanIn):
    """付款计划 Agent：payable_list 到期未付 → 给本周付款建议。"""
    q = (
        "付款计划任务，按计划调用工具后给出建议。\n"
        f"payable_list：days={body.days}。\n"
        "最后 FINISH：中文汇总——①未来几天到期/已逾期的应付有几笔、合计多少"
        "②哪几笔最紧急（逾期优先）③建议本周付款顺序。数字必须来自 observation。"
    )
    agent = run_agent(
        q, user_role=body.user_role, initial_plan=["payable_list"],
    )
    items = []
    for s in agent.get("steps") or []:
        if s.get("action") == "payable_list" and isinstance(s.get("observation"), dict):
            items = s["observation"].get("items") or []
    overdue = [i for i in items if (i.get("days_to_due") or 0) < 0]
    total_left = sum(float(i.get("left_amt") or 0) for i in items)
    answer = str(agent.get("answer") or "").strip()
    if items and (not answer or answer.startswith("{")):
        answer = (
            f"未来 {body.days} 天到期应付 {len(items)} 笔，未付合计 {total_left:.2f} 元"
            + (f"，其中已逾期 {len(overdue)} 笔" if overdue else "")
            + "。建议先付逾期与最近到期的单子，详见步骤明细。"
        )
    return {
        "status": agent.get("status"),
        "answer": answer,
        "due_count": len(items),
        "overdue_count": len(overdue),
        "total_left": round(total_left, 2),
        "items": items[:10],
        "tools_used": agent.get("tools_used") or [],
        "plan": agent.get("plan") or [],
        "rounds": agent.get("rounds"),
        "trace": agent.get("trace") or [],
        "elapsed_ms": agent.get("elapsed_ms"),
    }


class AgentCollectIn(BaseModel):
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")


@router.post("/agent/collect")
def agent_collect(body: AgentCollectIn):
    """催收 Agent：overdue_list 逾期清单 → finance_summary 回款背景 → 生成催收建议。"""
    q = (
        "应收催收任务，按计划调用工具后给出建议。\n"
        "overdue_list：拉取全部逾期应收。\n"
        "finance_summary：看整体回款率背景。\n"
        "最后 FINISH：中文输出——①逾期几笔、欠款合计、最长逾期多少天"
        "②按紧急度排序的催收名单（客户+金额+逾期天数）"
        "③给每家一句催收话术要点。数字必须来自 observation，禁止编造。"
    )
    agent = run_agent(
        q, user_role=body.user_role, initial_plan=["overdue_list", "finance_summary"],
    )
    items = []
    for s in agent.get("steps") or []:
        if s.get("action") == "overdue_list" and isinstance(s.get("observation"), dict):
            items = s["observation"].get("items") or []
    total_left = sum(float(i.get("left_amt") or 0) for i in items)
    max_days = max([int(i.get("days_overdue") or 0) for i in items], default=0)
    answer = str(agent.get("answer") or "").strip()
    if items and (not answer or answer.startswith("{")):
        lines = [
            f"逾期 {len(items)} 笔，欠款合计 {total_left:.2f} 元，最长逾期 {max_days} 天。"
        ]
        for i in sorted(items, key=lambda x: -int(x.get("days_overdue") or 0))[:5]:
            lines.append(
                f"- {i.get('customer')}：欠 {i.get('left_amt')} 元，逾期 {i.get('days_overdue')} 天"
                f"（单号 {i.get('sale_order_no')}）"
            )
        lines.append("建议：先催逾期最久、金额最大的客户，电话+书面函并行。")
        answer = "\n".join(lines)
    return {
        "status": agent.get("status"),
        "answer": answer,
        "overdue_count": len(items),
        "total_left": round(total_left, 2),
        "max_days_overdue": max_days,
        "items": items[:10],
        "tools_used": agent.get("tools_used") or [],
        "plan": agent.get("plan") or [],
        "rounds": agent.get("rounds"),
        "trace": agent.get("trace") or [],
        "elapsed_ms": agent.get("elapsed_ms"),
    }


class AgentWarrantyIn(BaseModel):
    serial_no: str = Field(..., min_length=1, max_length=64)
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")


@router.post("/agent/warranty")
def agent_warranty(body: AgentWarrantyIn):
    """在保判断 Agent：warranty_query 查序列号 → 给在保结论与工单状态。"""
    q = (
        "保修查询任务，按计划调用工具后给出结论。\n"
        f"warranty_query：serial={body.serial_no}。\n"
        "最后 FINISH：中文输出——①是否在保（in_warranty）②保修到期日"
        "③该序列号的工单状态（如有）④下一步建议（在保→报修流程 / 过保→有偿维修）。"
        "数字必须来自 observation，禁止编造。"
    )
    agent = run_agent(
        q, user_role=body.user_role, initial_plan=["warranty_query"],
    )
    check = {}
    for s in agent.get("steps") or []:
        if s.get("action") == "warranty_query" and isinstance(s.get("observation"), dict):
            check = s["observation"]
    answer = str(agent.get("answer") or "").strip()
    if check and (not answer or answer.startswith("{")):
        if check.get("found") is False:
            answer = (
                f"序列号 {body.serial_no} 无工单记录。"
                f"{check.get('note') or '请先补登购买日期再判断在保。'}"
            )
        else:
            in_w = check.get("in_warranty")
            expire = check.get("expire_date")
            tks = check.get("tickets") or []
            t_status = tks[0].get("status") if tks else "无"
            answer = (
                f"序列号 {body.serial_no}："
                + ("【在保】" if in_w else "【已过保】")
                + f"，保修到期 {expire}，工单状态 {t_status}。"
                + ("走免费报修流程。" if in_w else "提供有偿维修方案。")
            )
    return {
        "status": agent.get("status"),
        "answer": answer,
        "check": check,
        "tools_used": agent.get("tools_used") or [],
        "plan": agent.get("plan") or [],
        "rounds": agent.get("rounds"),
        "trace": agent.get("trace") or [],
        "elapsed_ms": agent.get("elapsed_ms"),
    }


class AgentQuoteIn(BaseModel):
    sku: str = Field(default="SKU-001", max_length=64)
    customer_level: str = Field(default="NORMAL", max_length=16)
    qty: int = Field(default=1, ge=1, le=100000)
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")


@router.post("/agent/quote")
def agent_quote(body: AgentQuoteIn):
    """智能报价 Agent：quote_price 等级价+促销 → 给报价建议。"""
    q = (
        "报价任务，按计划调用工具后给出建议。\n"
        f"quote_price：sku={body.sku}, level={body.customer_level}, qty={body.qty}。\n"
        "最后 FINISH：中文输出——①适用单价与等级 ②命中了哪些促销（满减/赠品）"
        "③应付总额 ④报价有效期提醒。数字必须来自 observation，禁止编造。"
    )
    agent = run_agent(q, user_role=body.user_role, initial_plan=["quote_price"])
    quote = {}
    for s in agent.get("steps") or []:
        if s.get("action") == "quote_price" and isinstance(s.get("observation"), dict):
            quote = s["observation"]
    answer = str(agent.get("answer") or "").strip()
    if quote and quote.get("status") == "ok" and (not answer or answer.startswith("{")):
        promos = quote.get("promos") or []
        promo_txt = ("；命中 " + "、".join(str(p.get("name")) for p in promos)) if promos else "无促销"
        answer = (
            f"{quote.get('sku')}（{quote.get('product_name')}）："
            f"{quote.get('customer_level')} 等级单价 {quote.get('unit_price')} 元"
            f" × {quote.get('qty')} = {quote.get('gross')} 元，"
            f"优惠 {quote.get('discount_total')} 元{promo_txt}，"
            f"应付 {quote.get('final_amt')} 元。"
        )
    return {
        "status": agent.get("status"),
        "answer": answer,
        "quote": quote,
        "tools_used": agent.get("tools_used") or [],
        "plan": agent.get("plan") or [],
        "rounds": agent.get("rounds"),
        "trace": agent.get("trace") or [],
        "elapsed_ms": agent.get("elapsed_ms"),
    }


class AgentDeliveryIn(BaseModel):
    kw: str = Field(default="", max_length=64, description="配送单号或销售单号")
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")


@router.post("/agent/delivery")
def agent_delivery(body: AgentDeliveryIn):
    """在途查询 Agent：delivery_status → 人话汇报货到哪了。"""
    q = (
        "配送查询任务，按计划调用工具后给出结论。\n"
        f"delivery_status：kw={body.kw or '最新'}。\n"
        "最后 FINISH：中文输出——①配送单号与承运方式 ②当前状态（已揽收/运输中/已签收）"
        "③发出与签收时间（如有）④给客户的预计话术。数字必须来自 observation。"
    )
    agent = run_agent(q, user_role=body.user_role, initial_plan=["delivery_status"])
    delivery = {}
    for s in agent.get("steps") or []:
        if s.get("action") == "delivery_status" and isinstance(s.get("observation"), dict):
            delivery = s["observation"]
    answer = str(agent.get("answer") or "").strip()
    items = delivery.get("items") or []
    if items and (not answer or answer.startswith("{")):
        d = items[0]
        st_cn = {"PICKED": "已揽收", "IN_TRANSIT": "运输中",
                 "SIGNED": "已签收", "CANCELLED": "已取消"}.get(
            str(d.get("status")), str(d.get("status")))
        answer = (
            f"配送单 {d.get('delivery_no')}（销售单 {d.get('sale_order_no')}，"
            f"承运 {d.get('carrier')}）当前【{st_cn}】。"
            + (f"发出 {d.get('shipped_at')}。" if d.get("shipped_at") else "")
            + (f"签收 {d.get('signed_at')}。" if d.get("signed_at") else "请提醒客户注意查收。")
        )
    return {
        "status": agent.get("status"),
        "answer": answer,
        "delivery": delivery,
        "tools_used": agent.get("tools_used") or [],
        "plan": agent.get("plan") or [],
        "rounds": agent.get("rounds"),
        "trace": agent.get("trace") or [],
        "elapsed_ms": agent.get("elapsed_ms"),
    }


class AgentSlowmovIn(BaseModel):
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")


@router.post("/agent/slowmov")
def agent_slowmov(body: AgentSlowmovIn):
    """滞销清理 Agent：slow_moving 呆滞清单 → abc_classify 重要度 → 清理建议。"""
    q = (
        "呆滞库存清理任务，按计划调用工具后给出建议。\n"
        "slow_moving：拉取 90 天无流水的呆滞品。\n"
        "abc_classify：看这些品的库存金额重要度。\n"
        "最后 FINISH：中文输出——①呆滞几笔、占用资金合计"
        "②逐个建议：促销清仓 / 退供应商 / 继续观察（结合 ABC 类别）"
        "③优先处理顺序。数字必须来自 observation，禁止编造。"
    )
    agent = run_agent(q, user_role=body.user_role,
                      initial_plan=["slow_moving", "abc_classify"])
    slow = {}
    for s in agent.get("steps") or []:
        if s.get("action") == "slow_moving" and isinstance(s.get("observation"), dict):
            slow = s["observation"]
    items = slow.get("items") or []
    total = sum(float(i.get("value") or 0) for i in items)
    answer = str(agent.get("answer") or "").strip()
    if items and (not answer or answer.startswith("{")):
        lines = [f"呆滞品 {len(items)} 笔，占用资金 {total:.2f} 元。"]
        for i in items[:5]:
            lines.append(
                f"- {i.get('sku')} {i.get('name')}：库存 {i.get('qty')}，"
                f"资金 {i.get('value')}，最后动销 {str(i.get('last_move'))[:10]}"
            )
        lines.append("建议：金额大的先促销清仓，长尾品评估退供；每月复查一次。")
        answer = "\n".join(lines)
    return {
        "status": agent.get("status"),
        "answer": answer,
        "slow_count": len(items),
        "total_value": round(total, 2),
        "tools_used": agent.get("tools_used") or [],
        "plan": agent.get("plan") or [],
        "rounds": agent.get("rounds"),
        "trace": agent.get("trace") or [],
        "elapsed_ms": agent.get("elapsed_ms"),
    }


class AgentDiagnosisIn(BaseModel):
    user_role: str = Field(default="viewer", description="JWT 角色，Java 下发")
    store_id: int | None = Field(default=None, description="门店行级范围")


@router.post("/agent/diagnosis")
def agent_diagnosis(body: AgentDiagnosisIn):
    """压轴：经营诊断报告 Agent——LangGraph 扇出 6 工具采集 → 汇总报告。"""
    from app.agent.diagnosis import run_diagnosis
    r = run_diagnosis(user_role=body.user_role, store_id=body.store_id, use_llm=True)
    log.info("diagnosis status=%s source=%s trace=%s ms=%s",
             r.get("status"), r.get("source"), r.get("trace"), r.get("elapsed_ms"))
    return r
