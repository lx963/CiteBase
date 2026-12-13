"""统一命令行与服务端的向量模型配置。"""

from dataclasses import dataclass
from typing import Any, Protocol

from .._common import read_setting
from .client import SiliconFlowEmbeddings
from .local import HuggingFaceEmbeddings


DEFAULT_EMBEDDING_MODEL = "BAAI/bge-m3"


class Embeddings(Protocol):
    def embed(self, input: str | list[str]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class EmbeddingConfig:
    provider: str = "siliconflow"
    model: str = DEFAULT_EMBEDDING_MODEL
    device: str = "cpu"
    local_files_only: bool = True
    revision: str | None = None

    @classmethod
    def from_settings(cls) -> "EmbeddingConfig":
        provider = (read_setting("EMBEDDING_PROVIDER") or "siliconflow").lower()
        if provider not in {"siliconflow", "huggingface"}:
            raise ValueError("EMBEDDING_PROVIDER 必须为 siliconflow 或 huggingface")
        offline = (read_setting("EMBEDDING_LOCAL_FILES_ONLY") or "true").lower()
        if offline not in {"true", "false"}:
            raise ValueError("EMBEDDING_LOCAL_FILES_ONLY 必须为 true 或 false")
        return cls(
            provider=provider,
            model=read_setting("EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL,
            device=read_setting("EMBEDDING_DEVICE") or "cpu",
            local_files_only=offline == "true",
            revision=read_setting("EMBEDDING_REVISION") or None,
        )

    def index_identity(self) -> dict[str, str | None]:
        return {
            "provider": self.provider, "model": self.model,
            "revision": self.revision if self.provider == "huggingface" else None,
        }

    def create_client(self) -> Embeddings:
        if self.provider == "huggingface":
            return HuggingFaceEmbeddings(
                self.model, device=self.device,
                local_files_only=self.local_files_only, revision=self.revision,
            )
        if self.provider == "siliconflow":
            return SiliconFlowEmbeddings(model=self.model)
        raise ValueError("未知向量模型提供方")
