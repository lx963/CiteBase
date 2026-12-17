"""CiteBase 文档问答的 FastAPI 入口。"""

from dataclasses import dataclass, field
from functools import lru_cache
from threading import Lock
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, StringConstraints
from requests import HTTPError, RequestException, Timeout

from api.embed.config import EmbeddingConfig
from api.llm import ConversationTurn as HistoryTurn
from backend.documents import (
    DEFAULT_INDEX,
    DEFAULT_SOURCE,
    DocumentService,
    IndexNotReady,
    initialize_index,
)


class SessionInput(BaseModel):
    role: str = ""
    context: str = ""


class SessionInfo(BaseModel):
    session_id: UUID


class QuestionInput(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ConversationTurn(BaseModel):
    question: str
    answer: str


class SessionHistory(SessionInfo):
    history: list[ConversationTurn]


class IndexInfo(BaseModel):
    model: str
    chunk_count: int
    reused: bool


@dataclass
class Session:
    role: str = ""
    context: str = ""
    history: list[HistoryTurn] = field(default_factory=list)
    lock: Lock = field(default_factory=Lock)


app = FastAPI(title="CiteBase")
sessions: dict[UUID, Session] = {}
initialization_lock = Lock()


@lru_cache(maxsize=1)
def get_document_service() -> DocumentService:
    """复用后端文档问答服务及其模型配置。"""
    return DocumentService(DEFAULT_SOURCE, index_path=DEFAULT_INDEX)


def get_session(session_id: UUID) -> Session:
    session = sessions.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return session


@app.post("/initialize")
def initialize_documents() -> IndexInfo:
    """将默认文档的全部文本块向量化，并保存到本地索引。"""
    with initialization_lock:
        try:
            config = EmbeddingConfig.from_settings()
            chunk_count, reused = initialize_index(DEFAULT_SOURCE, DEFAULT_INDEX, config)
        except Timeout as error:
            raise HTTPException(status_code=504, detail="向量化请求超时") from error
        except HTTPError as error:
            status = error.response.status_code if error.response is not None else None
            detail = f"向量服务返回 HTTP {status}" if status is not None else "向量服务请求失败"
            raise HTTPException(status_code=502, detail=detail) from error
        except RequestException as error:
            raise HTTPException(status_code=502, detail="向量服务请求失败") from error
        except ValueError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except OSError as error:
            raise HTTPException(status_code=503, detail="无法读取文档或保存向量索引") from error
    return IndexInfo(model=config.model, chunk_count=chunk_count, reused=reused)


@app.post("/sessions", status_code=201)
def create_session(payload: SessionInput) -> SessionInfo:
    """创建独立会话，可设置回答角色和背景。"""
    try:
        get_document_service()
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="无法初始化文档问答") from error
    session_id = uuid4()
    sessions[session_id] = Session(role=payload.role, context=payload.context)
    return SessionInfo(session_id=session_id)


@app.post("/sessions/{session_id}/questions")
def ask_question(session_id: UUID, payload: QuestionInput) -> ConversationTurn:
    """提交问题，按会话顺序生成回答并记录本轮问答。"""
    session = get_session(session_id)
    with session.lock:
        try:
            answer = get_document_service().answer(
                payload.question, role=session.role, context=session.context,
                history=tuple(session.history),
            )
        except IndexNotReady as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except Timeout as error:
            raise HTTPException(status_code=504, detail="上游问答请求超时") from error
        except (RequestException, ValueError) as error:
            raise HTTPException(status_code=502, detail="上游问答请求失败") from error
        except OSError as error:
            raise HTTPException(status_code=503, detail="无法读取文档或向量索引") from error
        session.history.append((payload.question, answer))
    return ConversationTurn(question=payload.question, answer=answer)


@app.get("/sessions/{session_id}/history")
def read_history(session_id: UUID) -> SessionHistory:
    """按提问顺序返回会话已完成的问答。"""
    session = get_session(session_id)
    with session.lock:
        return SessionHistory(
            session_id=session_id,
            history=[
                ConversationTurn(question=question, answer=answer)
                for question, answer in session.history
            ],
        )
