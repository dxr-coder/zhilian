# 功能：AI 服务 FastAPI 入口——问数/OCR/建议 + 请求 ID 中间件
# 数据流向：HTTP → RequestId 中间件 → routes → LangGraph 问数 → 响应（带 X-Request-Id）
# 数据形状示例：POST /api/nl2query {"question":"上月毛利多少","user_role":"viewer"}
#              → {status,answer,sql,rows,trace,elapsed_ms}

import logging
import sys
import time
import uuid

from app.api.routes import router
from app.seed.metrics import GOLD_QA
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

# 结构化控制台日志（带 requestId）
logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [req=%(request_id)s] %(name)s - %(message)s",
)
# MDC 式：给每条日志注入 request_id（Filter 里塞进 LoggerAdapter 不方便，用 LoggerAdapter + contextvar）
import contextvars

_req_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


class _ReqIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _req_id.get()
        return True


for h in logging.getLogger().handlers:
    h.addFilter(_ReqIdFilter())

log = logging.getLogger("ai")

app = FastAPI(
    title="JinxiaoCun AI Service",
    description="进销存智能中台 · Python AI：LangGraph 问数 / RAG 知识库 / OCR / 库存建议",
    version="0.3.0-rag",
)

# CORS：演示允许任意来源调用，但**关闭 credentials**（鉴权走 Java JWT / Bearer 头，
# 不用 Cookie）。禁止 origins="*" 与 allow_credentials=True 同开——浏览器会拦且有安全风险。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-Id"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """入站沿用 X-Request-Id（Java 透传）否则生成；写入 contextvar 供日志；响应头回写。"""
    rid = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:16]
    _req_id.set(rid)
    t0 = time.time()
    response = await call_next(request)
    response.headers["X-Request-Id"] = rid
    log.info("%s %s -> %s %.1fms",
             request.method, request.url.path, response.status_code,
             (time.time() - t0) * 1000)
    return response


app.include_router(router, prefix="/api")


@app.get("/health")
def health():
    return {"status": "UP", "service": "ai-service", "phase": "langgraph-nl2query+rag"}


@app.get("/api/gold")
def gold():
    return {"gold": GOLD_QA, "count": len(GOLD_QA)}
