# 功能：语义向量化——本地 BAAI/bge-m3（1024 维，中英双语；D 盘 HF 缓存，离线）
# 数据流向：文本 str → SentenceTransformer.encode(normalize) → List[float]（1024 维）
# 数据形状示例：
#   in: "安全库存低于20要补货"
#   out: [0.012, -0.034, ...]  # len=1024, 已 L2 归一化
# 模型史：v1 bge-small-zh-v1.5(512) → v2 bge-m3(1024)——效果优先换型（2026-12-11）；
#   换型必须同步 RAG_DENSE_DIM + drop 重建 Milvus collection（schema dim 固定）。

import os

# 必须在 import sentence_transformers 前设好缓存与离线开关。
# 注意：HUGGINGFACE_HUB_CACHE 优先级高于 HF_HOME——只在 Windows 本机注入 D 盘路径；
# 容器/Linux 由镜像 ENV HF_HOME 决定，误设 Windows 路径会导致缓存找不到 → 索引 500。
if os.name == "nt":
    os.environ.setdefault("HF_HOME", r"D:/huggingface_cache")
    os.environ.setdefault("HUGGINGFACE_HUB_CACHE", r"D:/huggingface_cache/hub")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


_MODEL = None
_MODEL_NAME = os.getenv("EMBED_MODEL", "BAAI/bge-m3")
# 查询侧前缀：bge-m3 官方无需 instruction（默认空）；换回 bge-zh 系可在 .env 配 EMBED_QUERY_PREFIX
QUERY_INSTRUCTION = os.getenv("EMBED_QUERY_PREFIX", "")


def _pick_device() -> str:
    """优先 GPU（RTX 3050 4GB 用 FP16 跑 bge-m3），无 CUDA 回落 CPU。
    RAG_EMBED_DEVICE 可强制覆盖（cpu/cuda）。"""
    forced = os.getenv("RAG_EMBED_DEVICE", "")
    if forced:
        return forced
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"


def _get_model():
    global _MODEL
    if _MODEL is None:
        from sentence_transformers import SentenceTransformer
        device = _pick_device()
        kwargs = {}
        if device == "cuda":
            # 4GB 显存跑 bge-m3：FP16 权重约 1.1GB，留足激活空间
            kwargs["model_kwargs"] = {"torch_dtype": "float16"}
        _MODEL = SentenceTransformer(_MODEL_NAME, device=device, **kwargs)
        import logging
        logging.getLogger(__name__).info("embedder loaded: %s on %s", _MODEL_NAME, device)
    return _MODEL


def embed_documents(texts: list[str]) -> list[list[float]]:
    """文档向量化（不加前缀）。"""
    if not texts:
        return []
    vecs = _get_model().encode(texts, normalize_embeddings=True, show_progress_bar=False)
    return [v.tolist() for v in vecs]


def embed_query(text: str) -> list[float]:
    """查询向量化（加 bge 检索前缀）。"""
    prefixed = QUERY_INSTRUCTION + text
    v = _get_model().encode([prefixed], normalize_embeddings=True, show_progress_bar=False)[0]
    return v.tolist()


def embedding_dim() -> int:
    """向量维度（动态实测；bge-m3 = 1024）。"""
    return len(embed_query("维度"))
