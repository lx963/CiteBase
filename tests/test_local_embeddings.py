import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from api.embed.config import EmbeddingConfig
from api.embed.embedding_parser import EmbeddingResponseParser
from api.embed.local import HuggingFaceEmbeddings, _load_model
from backend.documents import DocumentService, IndexNotReady, initialize_index, load_index, source_digest


class LocalEmbeddingTests(unittest.TestCase):
    def tearDown(self):
        _load_model.cache_clear()

    def test_local_response_and_model_cache(self):
        constructor = MagicMock()
        constructor.return_value.encode.return_value.tolist.return_value = [[1., 0.], [0., 1.]]
        module = MagicMock(SentenceTransformer=constructor)
        with patch.dict('sys.modules', sentence_transformers=module):
            client = HuggingFaceEmbeddings('/models/test')
            records = EmbeddingResponseParser.parse(['甲', '乙'], client.embed(['甲', '乙']))
            client.embed(['甲', '乙'])
        self.assertEqual([r['text'] for r in records], ['甲', '乙'])
        self.assertEqual(records[1]['embedding'], [0., 1.])
        constructor.assert_called_once_with(
            '/models/test', device='cpu', local_files_only=True,
            revision=None, trust_remote_code=False,
        )

    def test_invalid_inputs_do_not_load_model(self):
        with patch('api.embed.local._load_model') as load:
            client = HuggingFaceEmbeddings('test')
            self.assertEqual(client.embed([])['data'], [])
            for value in ['', [' '], [12], 12]:
                with self.assertRaises(ValueError):
                    client.embed(value)
            load.assert_not_called()

    def test_missing_dependency_is_actionable(self):
        with patch.dict('sys.modules', sentence_transformers=None):
            with self.assertRaisesRegex(ValueError, 'uv sync --extra local'):
                HuggingFaceEmbeddings('test').embed('甲')

    def test_settings_and_factory(self):
        settings = {'EMBEDDING_PROVIDER': 'huggingface', 'EMBEDDING_MODEL': '/models/test'}
        with patch('api.embed.config.read_setting', side_effect=lambda name: settings.get(name, '')):
            config = EmbeddingConfig.from_settings()
            self.assertTrue(config.local_files_only)
            self.assertIsInstance(config.create_client(), HuggingFaceEmbeddings)
            settings['EMBEDDING_PROVIDER'] = 'typo'
            with self.assertRaises(ValueError):
                EmbeddingConfig.from_settings()
            settings['EMBEDDING_PROVIDER'] = 'huggingface'
            settings['EMBEDDING_LOCAL_FILES_ONLY'] = 'typo'
            with self.assertRaises(ValueError):
                EmbeddingConfig.from_settings()

    def test_index_reuse_and_invalidation(self):
        with tempfile.TemporaryDirectory() as folder:
            source, index = Path(folder) / 'texts.json', Path(folder) / 'index.json'
            source.write_text(json.dumps(['甲', '乙']))
            config = EmbeddingConfig(provider='huggingface', model='test')
            client = MagicMock()
            client.embed.return_value = {'data': [
                {'index': 0, 'embedding': [1., 0.]},
                {'index': 1, 'embedding': [0., 1.]},
            ]}
            with patch.object(EmbeddingConfig, 'create_client', return_value=client):
                self.assertEqual(initialize_index(source, index, config), (2, False))
                self.assertEqual(initialize_index(source, index, config), (2, True))
                client.embed.assert_called_once()
            for changed in [EmbeddingConfig(model='test'),
                            EmbeddingConfig(provider='huggingface', model='other'),
                            EmbeddingConfig(provider='huggingface', model='test', revision='new')]:
                with self.assertRaises(IndexNotReady):
                    load_index(index, ['甲', '乙'], changed)
            with self.assertRaises(IndexNotReady):
                load_index(index, ['丙'], config)

    def test_legacy_index_only_matches_default_remote(self):
        with tempfile.TemporaryDirectory() as folder:
            index = Path(folder) / 'index.json'
            index.write_text(json.dumps({
                'model': 'BAAI/bge-m3', 'source_sha256': source_digest(['甲']),
                'data': [{'index': 0, 'embedding': [1.]}],
            }))
            self.assertEqual(len(load_index(index, ['甲'], EmbeddingConfig())), 1)
            with self.assertRaises(IndexNotReady):
                load_index(index, ['甲'], EmbeddingConfig(provider='huggingface'))

    def test_index_failure_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source, index = Path(folder) / 'texts.json', Path(folder) / 'index.json'
            source.write_text(json.dumps(['甲']))
            index.write_text('previous index')
            client = MagicMock()
            client.embed.side_effect = ValueError('inference failed')
            with patch.object(EmbeddingConfig, 'create_client', return_value=client):
                with self.assertRaises(ValueError):
                    initialize_index(source, index, EmbeddingConfig(provider='huggingface'))
            self.assertEqual(index.read_text(), 'previous index')

    def test_indexed_query_uses_configured_client(self):
        config = EmbeddingConfig(provider='huggingface', model='test')
        client = MagicMock()
        client.embed.return_value = {'data': [{'index': 0, 'embedding': [1., 0.]}]}
        with patch('backend.documents.ChatCompletions'), patch('backend.documents.EmbeddingConfig.from_settings', return_value=config):
            router = DocumentService(index_path=Path('index.json'))
        with patch('backend.documents.load_chunks', return_value=['甲']), patch('backend.documents.load_index', return_value=[]) as load, patch.object(EmbeddingConfig, 'create_client', return_value=client), patch('backend.documents.rank_records', return_value=[]) as rank:
            self.assertEqual(router._rank('问题'), [])
            load.assert_called_once_with(Path('index.json'), ['甲'], config)
            client.embed.assert_called_once_with('问题')
            self.assertEqual(rank.call_args.args[1], [1., 0.])

    def test_single_text_response(self):
        model = MagicMock()
        model.encode.return_value.tolist.return_value = [[1., 0.]]
        with patch('api.embed.local._load_model', return_value=model):
            records = EmbeddingResponseParser.parse('甲', HuggingFaceEmbeddings('test').embed('甲'))
        self.assertEqual(records, [{'text': '甲', 'embedding': [1., 0.]}])
        self.assertEqual(model.encode.call_args.args[0], ['甲'])

    def test_cli_query_uses_configured_client(self):
        config = EmbeddingConfig(provider='huggingface', model='test')
        client = MagicMock()
        with patch('backend.documents.ChatCompletions'), patch('backend.documents.load_chunks', return_value=['甲']), patch('backend.documents.EmbeddingConfig.from_settings', return_value=config):
            router = DocumentService()
        with patch.object(EmbeddingConfig, 'create_client', return_value=client), patch('backend.documents.rank_query', return_value=[]) as rank:
            self.assertEqual(router._rank('问题'), [])
            self.assertIs(rank.call_args.args[2], client)

    def test_api_reports_local_model_and_configuration_errors(self):
        from fastapi.testclient import TestClient
        from backend.main import app
        config = EmbeddingConfig(provider='huggingface', model='/models/test')
        with TestClient(app) as client:
            with patch('backend.main.EmbeddingConfig.from_settings', return_value=config), patch('backend.main.initialize_index', return_value=(2, False)) as initialize:
                response = client.post('/initialize')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {'model': '/models/test', 'chunk_count': 2, 'reused': False})
                self.assertEqual(initialize.call_args.args[2], config)
            with patch('backend.main.EmbeddingConfig.from_settings', side_effect=ValueError('invalid config')):
                self.assertEqual(client.post('/initialize').status_code, 503)


if __name__ == '__main__':
    unittest.main()
