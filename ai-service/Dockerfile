# 功能：AI 服务镜像——torch CPU + 依赖 + 构建期预热 bge 模型（启动不联网）
# 数据流向：requirements → pip install → SentenceTransformer(bge) 缓存进镜像 → uvicorn :8000
# 环境变量：XIAOMI_API_KEY · TAVILY_API_KEY · JAVA_BASE_URL · JAVA_SERVICE_TOKEN · RAG_STORE
FROM docker.m.daocloud.io/library/python:3.12-slim
WORKDIR /app
ENV HF_HOME=/data/huggingface \
    HF_HUB_OFFLINE=1 \
    HF_ENDPOINT=https://hf-mirror.com \
    PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install -U pip -q \
    && pip install torch --index-url https://download.pytorch.org/whl/cpu -q \
    && pip install -r requirements.txt pytest "pymilvus[milvus_lite]" jieba python-dotenv -q

# 构建期预热运行期真用的两个模型（走 hf-mirror），运行期离线加载（HF_HUB_OFFLINE=1）
# bge-m3(1024d) 嵌入 + bge-reranker-v2-m3 精排——与 .env 的 EMBED_MODEL/RAG_RERANK_MODEL 一致
RUN HF_HUB_OFFLINE=0 python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('BAAI/bge-m3'); CrossEncoder('BAAI/bge-reranker-v2-m3')"

COPY app ./app
COPY scripts ./scripts
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
