# 功能：检索侧门店权限过滤补丁（Java 下发 scope → Python Chroma metadata 过滤）
# 一次性迁移脚本：幂等（锚点找不到会报错提示已打过）
import io
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")


def patch(rel, pairs, must=True):
    p = os.path.join(ROOT, rel)
    s = io.open(p, encoding="utf-8").read()
    for old, new in pairs:
        if new in s and old not in s:
            print(f"  skip (already): {rel}")
            continue
        if old not in s:
            if must:
                print(f"ANCHOR MISS in {rel}:\n---\n{old[:120]}")
                sys.exit(1)
            continue
        s = s.replace(old, new, 1)
    io.open(p, "w", encoding="utf-8").write(s)
    print(f"patched {rel}")


# 1) yml: load corpus.sql
patch("backend/src/main/resources/application.yml", [(
    "schema-locations: classpath:schema.sql",
    "schema-locations: classpath:schema.sql,classpath:corpus.sql",
)])

# 2) KnowledgeService.pushIndex: scope
patch("backend/src/main/java/com/jxc/knowledge/KnowledgeService.java", [(
    '''        Map<String, Object> body = Map.of(
                "doc_id", String.valueOf(doc.get("id")),
                "title", String.valueOf(doc.get("title")),
                "category", String.valueOf(doc.get("category")),
                "content", String.valueOf(doc.get("content")));''',
    '''        Map<String, Object> body = new java.util.HashMap<>();
        body.put("doc_id", String.valueOf(doc.get("id")));
        body.put("title", String.valueOf(doc.get("title")));
        body.put("category", String.valueOf(doc.get("category")));
        body.put("content", String.valueOf(doc.get("content")));
        // 检索侧门店权限：NULL=GLOBAL；非 NULL=门店私有（Python scope 过滤）
        Object storeId = doc.get("store_id");
        body.put("scope", storeId == null ? "GLOBAL" : String.valueOf(storeId));''',
)])

# 3) AiProxy knowledge ask + retrieve: 下发 scope
patch("backend/src/main/java/com/jxc/api/AiProxyController.java", [
    (
        '''            Map<String, Object> body = Map.of("question", req.question());
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/rag/ask",''',
        '''            Map<String, Object> body = new HashMap<>();
            body.put("question", req.question());
            Long kid = storeScope.currentStoreId();
            if (kid != null) {
                body.put("scope", String.valueOf(kid));
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/rag/ask",''',
    ),
    (
        '''            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/rag/retrieve",
                    new HttpEntity<>(Map.of("question", req.question()), headers),
                    Map.class);''',
        '''            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            Map<String, Object> rbody = new HashMap<>();
            rbody.put("question", req.question());
            Long rsid = storeScope.currentStoreId();
            if (rsid != null) {
                rbody.put("scope", String.valueOf(rsid));
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> aiResp = rest.postForObject(
                    aiBaseUrl + "/api/rag/retrieve",
                    new HttpEntity<>(rbody, headers),
                    Map.class);''',
    ),
])

# 4) routes.py
patch("ai-service/app/api/routes.py", [
    (
        '''class RagIndexIn(BaseModel):
    doc_id: str = Field(..., description="Java 侧知识文档 ID")
    title: str = Field(default="", max_length=200)
    category: str = Field(default="通用", max_length=50)
    content: str = Field(..., min_length=1, max_length=200_000, description="Markdown 正文")''',
        '''class RagIndexIn(BaseModel):
    doc_id: str = Field(..., description="Java 侧知识文档 ID")
    title: str = Field(default="", max_length=200)
    category: str = Field(default="通用", max_length=50)
    content: str = Field(..., min_length=1, max_length=200_000, description="Markdown 正文")
    scope: str = Field(default="GLOBAL", description="GLOBAL 或门店 id 字符串")''',
    ),
    (
        '''class RagAskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    top_k: int = Field(default=4, ge=1, le=10)''',
        '''class RagAskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    top_k: int = Field(default=4, ge=1, le=10)
    scope: str = Field(default="", description="门店范围；空=不过滤(管理员)")''',
    ),
    (
        '''    r = rag_service.reindex({
        "doc_id": body.doc_id,
        "title": body.title,
        "category": body.category,
        "content": body.content,
    })''',
        '''    r = rag_service.reindex({
        "doc_id": body.doc_id,
        "title": body.title,
        "category": body.category,
        "content": body.content,
        "scope": body.scope or "GLOBAL",
    })''',
    ),
    (
        '''    r = rag_service.ask(body.question, top_k=body.top_k)''',
        '''    r = rag_service.ask(body.question, top_k=body.top_k,
                        scope=(body.scope or None))''',
    ),
    (
        '''    return {"hits": rag_service.peek(body.question, top_k=body.top_k),
            **rag_service.index_status()}''',
        '''    return {"hits": rag_service.peek(body.question, top_k=body.top_k,
                                     scope=(body.scope or None)),
            **rag_service.index_status()}''',
    ),
])

# 5) store.py
patch("ai-service/app/rag/store.py", [
    (
        '''        metadatas=[{
            "doc_id": c["doc_id"],
            "title": c["title"],
            "category": c["category"],
            "chunk_index": c["chunk_index"],
        } for c in chunks],''',
        '''        metadatas=[{
            "doc_id": c["doc_id"],
            "title": c["title"],
            "category": c["category"],
            "chunk_index": c["chunk_index"],
            "scope": str(doc.get("scope") or "GLOBAL"),
        } for c in chunks],''',
    ),
    (
        '''def search(query: str, top_k: int = 5, category: Optional[str] = None) -> List[Dict[str, Any]]:
    """语义检索 top_k。category 过滤可选。"""
    coll = _get_collection()
    if coll.count() == 0:
        return []
    qvec = embed_query(query)
    where = {"category": category} if category else None''',
        '''def search(query: str, top_k: int = 5, category: Optional[str] = None,
           scope: Optional[str] = None) -> List[Dict[str, Any]]:
    """语义检索 top_k。scope=门店权限过滤（None=不过滤；
    否则只召回 GLOBAL + 本店私有——无权数据物理进不了上下文）。"""
    coll = _get_collection()
    if coll.count() == 0:
        return []
    qvec = embed_query(query)
    conds = []
    if category:
        conds.append({"category": category})
    if scope:
        conds.append({"$or": [{"scope": "GLOBAL"}, {"scope": str(scope)}]})
    if not conds:
        where = None
    elif len(conds) == 1:
        where = conds[0]
    else:
        where = {"$and": conds}''',
    ),
])

# 6) graph.py
patch("ai-service/app/rag/graph.py", [
    (
        '''class RagState(TypedDict, total=False):
    question: str
    top_k: int''',
        '''class RagState(TypedDict, total=False):
    question: str
    top_k: int
    scope: Optional[str]''',
    ),
    (
        '''    docs = search(s["question"], top_k=k)''',
        '''    docs = search(s["question"], top_k=k, scope=s.get("scope"))''',
    ),
    (
        '''def run_rag(question: str, top_k: int = TOP_K) -> Dict[str, Any]:
    """跑一次完整 RAG。top_k 由路由透传（不再写死）。"""
    t0 = time.time()
    init: RagState = {
        "question": question,
        "top_k": max(1, min(int(top_k or TOP_K), 10)),''',
        '''def run_rag(question: str, top_k: int = TOP_K,
            scope: Optional[str] = None) -> Dict[str, Any]:
    """跑一次完整 RAG。top_k 透传；scope=门店检索过滤。"""
    t0 = time.time()
    init: RagState = {
        "question": question,
        "top_k": max(1, min(int(top_k or TOP_K), 10)),
        "scope": scope,''',
    ),
])

# 7) service.py
patch("ai-service/app/rag/service.py", [
    (
        '''def ask(question: str, top_k: int = 4) -> Dict[str, Any]:
    return run_rag(question, top_k=top_k)


def peek(query: str, top_k: int = 5) -> List[Dict[str, Any]]:
    """只检索不生成（调试/演示「先看召回」）。"""
    return search(query, top_k=top_k)''',
        '''def ask(question: str, top_k: int = 4, scope: Optional[str] = None) -> Dict[str, Any]:
    return run_rag(question, top_k=top_k, scope=scope)


def peek(query: str, top_k: int = 5, scope: Optional[str] = None) -> List[Dict[str, Any]]:
    """只检索不生成（调试/演示「先看召回」）。scope=门店过滤。"""
    return search(query, top_k=top_k, scope=scope)''',
    ),
])

print("ALL PATCHED")
