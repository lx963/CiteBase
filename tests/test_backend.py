"""通过 HTTP 验证后端自己的索引、检索、回答和会话逻辑。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from requests import RequestException, Timeout

from api.embed.config import EmbeddingConfig
from backend import main
from backend.documents import DocumentService, INSUFFICIENT_EVIDENCE, IndexNotReady


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.source = Path(self.folder.name) / 'texts.json'
        self.index = Path(self.folder.name) / 'index.json'
        self.source.write_text(json.dumps(['片段甲', '片段乙']))
        main.sessions.clear()
        main.get_document_service.cache_clear()
        self.addCleanup(main.sessions.clear)
        self.addCleanup(main.get_document_service.cache_clear)
        self.config = EmbeddingConfig(provider='huggingface', model='test')
        self.embedding = MagicMock()
        self.embedding.embed.side_effect = lambda inputs: {
            'data': [
                {'index': i, 'embedding': [1., 0.]}
                for i, _ in enumerate([inputs] if isinstance(inputs, str) else inputs)
            ]
        }
        self.llm = MagicMock()
        self.llm.answer.return_value = '有依据的回答'
        self.reranker = MagicMock()
        self.reranker.rerank.return_value = [
            {'index': 1, 'relevance_score': 0.9},
            {'index': 0, 'relevance_score': 0.8},
        ]
        patches = [
            patch.object(main, 'DEFAULT_SOURCE', self.source),
            patch.object(main, 'DEFAULT_INDEX', self.index),
            patch('backend.documents.EmbeddingConfig.from_settings', return_value=self.config),
            patch.object(EmbeddingConfig, 'create_client', return_value=self.embedding),
            patch('backend.documents.ChatCompletions', return_value=self.llm),
            patch('backend.documents.OpenRouterReranker', return_value=self.reranker),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.http = self.enterContext(TestClient(main.app))

    def create_session(self, **payload):
        response = self.http.post('/sessions', json=payload)
        self.assertEqual(response.status_code, 201)
        return response.json()['session_id']

    def test_initialize_ask_and_isolated_histories(self):
        self.assertEqual(self.http.post('/initialize').json(), {
            'model': 'test', 'chunk_count': 2, 'reused': False,
        })
        self.assertTrue(self.http.post('/initialize').json()['reused'])
        first = self.create_session(role='研究助理', context='关注结果')
        second = self.create_session()
        url = f'/sessions/{first}/questions'
        self.assertEqual(self.http.post(url, json={'question': ' 问题一 '}).json(), {
            'question': '问题一', 'answer': '有依据的回答',
        })
        self.llm.answer.assert_called_once_with(
            '问题一', ['片段乙', '片段甲'], role='研究助理', context='关注结果', history=(),
        )
        self.assertEqual(self.http.post(url, json={'question': '问题二'}).status_code, 200)
        self.assertEqual(self.llm.answer.call_args.kwargs['history'], (('问题一', '有依据的回答'),))
        self.assertEqual(len(self.http.get(f'/sessions/{first}/history').json()['history']), 2)
        self.assertEqual(self.http.get(f'/sessions/{second}/history').json()['history'], [])
        self.assertEqual(self.embedding.embed.call_count, 3)  # 一次索引，两次问题向量化

    def test_missing_or_stale_index_returns_conflict(self):
        session = self.create_session()
        url = f'/sessions/{session}/questions'
        self.assertEqual(self.http.post(url, json={'question': '问题'}).status_code, 409)
        self.http.post('/initialize')
        self.source.write_text(json.dumps(['新文档']))
        self.assertEqual(self.http.post(url, json={'question': '问题'}).status_code, 409)
        self.assertEqual(self.http.get(f'/sessions/{session}/history').json()['history'], [])
        self.llm.answer.assert_not_called()

    def test_no_evidence_is_recorded_without_calling_llm(self):
        self.http.post('/initialize')
        session = self.create_session()
        self.embedding.embed.return_value = {'data': [{'index': 0, 'embedding': [0., 1.]}]}
        self.embedding.embed.side_effect = None
        response = self.http.post(f'/sessions/{session}/questions', json={'question': '问题'})
        self.assertEqual(response.json()['answer'], INSUFFICIENT_EVIDENCE)
        self.llm.answer.assert_not_called()
        self.reranker.rerank.assert_not_called()
        self.assertEqual(len(self.http.get(f'/sessions/{session}/history').json()['history']), 1)

    def test_failed_answer_does_not_change_history(self):
        self.http.post('/initialize')
        session = self.create_session()
        for error, status in [(Timeout(), 504), (RequestException(), 502),
                              (ValueError(), 502), (OSError(), 503)]:
            with self.subTest(status=status):
                self.llm.answer.side_effect = error
                response = self.http.post(f'/sessions/{session}/questions', json={'question': '问题'})
                self.assertEqual(response.status_code, status)
                self.assertEqual(self.http.get(f'/sessions/{session}/history').json()['history'], [])

    def test_validation_and_unknown_session(self):
        session = self.create_session()
        self.assertEqual(self.http.post(f'/sessions/{session}/questions', json={'question': ' '}).status_code, 422)
        unknown = uuid4()
        self.assertEqual(self.http.get(f'/sessions/{unknown}/history').status_code, 404)
        self.assertEqual(self.http.post(f'/sessions/{unknown}/questions', json={'question': '问题'}).status_code, 404)

    def test_legacy_python_entrypoints_use_backend(self):
        from client import User
        from router import DocumentRouter, IndexNotReady as LegacyIndexNotReady
        self.assertIs(DocumentRouter, DocumentService)
        self.assertIs(LegacyIndexNotReady, IndexNotReady)
        user = User(DocumentRouter(self.source), role='研究助理')
        self.assertEqual(user.ask('问题'), '有依据的回答')
        self.assertEqual(user.history, (('问题', '有依据的回答'),))


if __name__ == '__main__':
    unittest.main()
