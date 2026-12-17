"""后端的文档载入、索引、向量召回、重排序和证据问答。"""

import json
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import TypedDict
from zipfile import BadZipFile

from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError
from pypdf.errors import PyPdfError

from api._common import PROJECT_ROOT
from api.embed.config import DEFAULT_EMBEDDING_MODEL, EmbeddingConfig, Embeddings
from api.embed.embedding_parser import EmbeddingResponseParser, TextEmbedding
from api.embed.embedding_similarity import cosine_similarity
from api.llm import ChatCompletions, ConversationTurn
from api.rerank import OpenRouterReranker
from document_parser import parse_document


DEFAULT_SOURCE = PROJECT_ROOT / "md_lines.json"
DEFAULT_INDEX = PROJECT_ROOT / "backend" / "document_index.json"
EMBEDDING_MODEL = DEFAULT_EMBEDDING_MODEL
EMBEDDING_BATCH_SIZE = 32
RERANK_CANDIDATE_COUNT = 20
ANSWER_EXCERPT_COUNT = 3
DEFAULT_MIN_SIMILARITY = 0.4
INSUFFICIENT_EVIDENCE = "没有找到达到相似度阈值的文档片段，证据不足，无法回答。"
_index_file_lock = Lock()


class IndexNotReady(RuntimeError):
    """文档向量索引缺失、失效或无法解析。"""


class RankedChunk(TypedDict):
    text: str
    similarity: float
    relevance_score: float


def rank_query(
    query: str,
    texts: Sequence[str],
    client: Embeddings,
    *,
    min_similarity: float = -1.0,
) -> list[RankedChunk]:
    """计算文本块相似度，仅对达到阈值的候选重排序。"""
    if not texts:
        return []

    inputs = [query, *texts]
    records = EmbeddingResponseParser.parse(inputs, client.embed(inputs))
    return rank_records(query, records[0]["embedding"], records[1:], min_similarity=min_similarity)


def rank_records(
    query: str,
    query_vector: list[float],
    records: Sequence[TextEmbedding],
    *,
    min_similarity: float,
    candidate_limit: int | None = None,
) -> list[RankedChunk]:
    """先按余弦相似度筛选，再重排得分最高的候选。"""
    candidates = []
    for record in records:
        similarity = cosine_similarity(query_vector, record["embedding"])
        if similarity >= min_similarity:
            candidates.append((record["text"], similarity))
    if not candidates:
        return []
    candidates.sort(key=lambda candidate: candidate[1], reverse=True)
    candidates = candidates[:candidate_limit]

    candidate_texts = [text for text, _ in candidates]
    reranked = OpenRouterReranker().rerank(query, candidate_texts, top_n=len(candidates))
    results: list[RankedChunk] = []
    for item in reranked:
        text, similarity = candidates[item["index"]]
        results.append({
            "text": text,
            "similarity": similarity,
            "relevance_score": item["relevance_score"],
        })
    return results


def load_chunks(source: str | Path) -> list[str]:
    """载入已分块的 JSON，或直接解析 PDF、DOCX。"""
    path = Path(source)
    if path.suffix.lower() == ".json":
        with path.open(encoding="utf-8") as file:
            texts = json.load(file)
        if not isinstance(texts, list) or any(not isinstance(text, str) for text in texts):
            raise ValueError(f"{path.name} 必须是文本字符串数组")
        return texts

    try:
        return parse_document(path)
    except (PyPdfError, PackageNotFoundError, BadZipFile, XMLSyntaxError) as error:
        raise ValueError(f"无法解析 {path.name}：{error}") from error


def source_digest(texts: Sequence[str]) -> str:
    return sha256(json.dumps(texts, ensure_ascii=False).encode("utf-8")).hexdigest()


def load_index(
    path: Path, texts: Sequence[str], config: EmbeddingConfig | None = None,
) -> list[TextEmbedding]:
    """读取与当前文本和模型匹配的索引，并按原文顺序配对。"""
    config = config or EmbeddingConfig.from_settings()
    try:
        with _index_file_lock:
            payload = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(payload, dict)
            or payload.get("model") != config.model
            or payload.get("embedding_config", EmbeddingConfig().index_identity())
            != config.index_identity()
            or payload.get("source_sha256") != source_digest(texts)
        ):
            raise ValueError("索引与当前文档或模型不匹配")
        return EmbeddingResponseParser.parse(texts, payload)
    except (FileNotFoundError, ValueError) as error:
        raise IndexNotReady("文档向量索引未初始化或已过期，请先调用 POST /initialize") from error


def initialize_index(
    source: Path, index_path: Path, config: EmbeddingConfig | None = None,
) -> tuple[int, bool]:
    """分批生成全量向量，全部成功后原子替换索引。"""
    config = config or EmbeddingConfig.from_settings()
    texts = load_chunks(source)
    if not texts or any(not text.strip() for text in texts):
        raise ValueError("待索引文档必须包含文本，且不能有空白文本块")
    try:
        return len(load_index(index_path, texts, config)), True
    except IndexNotReady:
        pass

    client = config.create_client()
    data = []
    for offset in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        batch = texts[offset:offset + EMBEDDING_BATCH_SIZE]
        records = EmbeddingResponseParser.parse(batch, client.embed(batch))
        data.extend(
            {"index": offset + index, "embedding": record["embedding"]}
            for index, record in enumerate(records)
        )
    payload = {
        "model": config.model, "embedding_config": config.index_identity(),
        "source_sha256": source_digest(texts), "data": data,
    }
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=index_path.parent,
            prefix=f".{index_path.name}.", suffix=".tmp", delete=False,
        ) as file:
            temporary_path = Path(file.name)
            json.dump(payload, file, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        with _index_file_lock:
            temporary_path.replace(index_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return len(data), False


class DocumentService:
    """载入文档一次，为用户的每轮提问执行检索和回答。"""

    def __init__(
        self,
        source: str | Path = DEFAULT_SOURCE,
        *,
        min_similarity: float = DEFAULT_MIN_SIMILARITY,
        model: str | None = None,
        index_path: Path | None = None,
    ) -> None:
        if not -1 <= min_similarity <= 1:
            raise ValueError("最低余弦相似度必须介于 -1 和 1 之间")
        self._embedding_config = EmbeddingConfig.from_settings()
        self._llm = ChatCompletions(model=model)
        self._source = source
        self._index_path = index_path
        self._texts = load_chunks(source) if index_path is None else []
        self._min_similarity = min_similarity

    def _rank(self, question: str) -> list[RankedChunk]:
        if self._index_path is None and not self._texts:
            return []
        if self._index_path is not None:
            records = load_index(self._index_path, load_chunks(self._source), self._embedding_config)
            client = self._embedding_config.create_client()
            query_vector = EmbeddingResponseParser.parse(question, client.embed(question))[0]["embedding"]
            return rank_records(
                question, query_vector, records,
                min_similarity=self._min_similarity, candidate_limit=RERANK_CANDIDATE_COUNT,
            )
        client = self._embedding_config.create_client()
        return rank_query(question, self._texts, client, min_similarity=self._min_similarity)

    def answer(
        self,
        question: str,
        *,
        role: str = "",
        context: str = "",
        history: Sequence[ConversationTurn] = (),
    ) -> str:
        """独立检索当前问题，并用排名前三的达标片段生成回答。"""
        question = question.strip()
        if not question:
            raise ValueError("问题不能为空")
        ranked = self._rank(question)
        if not ranked:
            return INSUFFICIENT_EVIDENCE

        excerpts = [item["text"] for item in ranked[:ANSWER_EXCERPT_COUNT]]
        return self._llm.answer(
            question, excerpts, role=role, context=context, history=history
        )
