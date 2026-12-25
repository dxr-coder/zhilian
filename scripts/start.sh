#!/usr/bin/env bash
# 功能：一键启动 Java(8081) + Python AI(8000，researchflow 含 RAG 依赖)
# 用法：bash scripts/start.sh
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "[1/2] 启动 Java backend :8081"
cd "$ROOT/backend"
mvn -q spring-boot:run &
JAVA_PID=$!

echo "[2/2] 启动 Python ai-service :8000 (researchflow + bge/Chroma/LangGraph)"
cd "$ROOT/ai-service"
# researchflow：chromadb + sentence-transformers + langgraph；模型走 D 盘 HF 缓存
export HF_HOME="${HF_HOME:-D:/huggingface_cache}"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
PY="D:/Anaconda/envs/researchflow/python.exe"
"$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 &
PY_PID=$!

echo "Java PID=$JAVA_PID  Python PID=$PY_PID"
echo "前端：浏览器打开 web/index.html（先登录 admin/admin123）"
echo "健康：curl localhost:8081/api/auth/login  ·  curl localhost:8000/health"
wait
