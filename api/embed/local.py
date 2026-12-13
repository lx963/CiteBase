"""在本机运行 Hugging Face Sentence Transformers 文本向量模型。"""

from functools import lru_cache
from threading import Lock
from typing import Any


_model_lock = Lock()


@lru_cache(maxsize=1)
def _load_model(model: str, device: str, local_files_only: bool, revision: str | None):
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as error:
        raise ValueError("本地向量模型需要安装可选依赖：uv sync --extra local") from error
    try:
        return SentenceTransformer(
            model, device=device, local_files_only=local_files_only,
            revision=revision, trust_remote_code=False,
        )
    except (OSError, RuntimeError) as error:
        raise ValueError("无法加载本地向量模型，请检查模型路径、缓存及设备配置") from error


class HuggingFaceEmbeddings:
    """返回与远程客户端兼容的 data/index/embedding 响应。"""

    def __init__(
        self, model: str, *, device: str = "cpu", local_files_only: bool = True,
        revision: str | None = None,
    ) -> None:
        self.model = model
        self.device = device
        self.local_files_only = local_files_only
        self.revision = revision

    def embed(self, input: str | list[str]) -> dict[str, Any]:
        texts = [input] if isinstance(input, str) else input
        if not isinstance(texts, list) or any(
            not isinstance(text, str) or not text.strip() for text in texts
        ):
            raise ValueError("本地向量模型的输入必须是非空文本或文本数组")
        if not texts:
            return {"model": self.model, "data": []}
        # 串行加载和推理，供多个 FastAPI 会话安全复用同一模型。
        with _model_lock:
            model = _load_model(
                self.model, self.device, self.local_files_only, self.revision
            )
            try:
                vectors = model.encode(
                    texts, batch_size=32, normalize_embeddings=True,
                    convert_to_numpy=True, show_progress_bar=False,
                ).tolist()
            except RuntimeError as error:
                raise ValueError("本地向量推理失败，请检查设备及可用内存") from error
        return {
            "model": self.model,
            "data": [
                {"index": index, "embedding": vector}
                for index, vector in enumerate(vectors)
            ],
        }
