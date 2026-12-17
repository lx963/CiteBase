"""旧版 Python 调用的兼容入口；业务实现位于 backend.documents。"""

from api.llm import ConversationTurn
from backend.documents import (
    DocumentService as DocumentRouter,
    DEFAULT_SOURCE,
    DEFAULT_INDEX,
    EMBEDDING_MODEL,
    EMBEDDING_BATCH_SIZE,
    RERANK_CANDIDATE_COUNT,
    ANSWER_EXCERPT_COUNT,
    DEFAULT_MIN_SIMILARITY,
    INSUFFICIENT_EVIDENCE,
    IndexNotReady,
    RankedChunk,
    rank_query,
    rank_records,
    load_chunks,
    source_digest,
    load_index,
    initialize_index,
)

__all__ = [
    "DocumentRouter",
    "ConversationTurn",
    "DEFAULT_SOURCE",
    "DEFAULT_INDEX",
    "EMBEDDING_MODEL",
    "EMBEDDING_BATCH_SIZE",
    "RERANK_CANDIDATE_COUNT",
    "ANSWER_EXCERPT_COUNT",
    "DEFAULT_MIN_SIMILARITY",
    "INSUFFICIENT_EVIDENCE",
    "IndexNotReady",
    "RankedChunk",
    "rank_query",
    "rank_records",
    "load_chunks",
    "source_digest",
    "load_index",
    "initialize_index",
]
