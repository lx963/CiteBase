"""文本向量客户端、响应解析和相似度计算。"""

from .client import OpenRouterEmbeddings, SiliconFlowEmbeddings
from .local import HuggingFaceEmbeddings


__all__ = ["OpenRouterEmbeddings", "SiliconFlowEmbeddings", "HuggingFaceEmbeddings"]
