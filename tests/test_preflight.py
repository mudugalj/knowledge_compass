"""Local checks using disposable data. Run from work with python -m unittest discover -s tests."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, MagicMock

from rag_chunking import chunk_page, version_for
from rag_core import RAGPipeline, RAGConfig
from rag_core.connectors import get_connector
from rag_core.retrieval import cosine
from rag_core.connectors.csv_large import CSVQuery
from rag_evidence_app.collection import discover_sources, RAGCollection


class Preflight(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / 'notes.md'
        self.file.write_text('First paragraph. A second sentence.')

    def test_methods(self):
        for core in ('fixed', 'structure', 'hierarchical', 'semantic'):
            for suffix in ('', '+metadata'):
                rows = chunk_page('SECTION ONE\nFirst sentence. A second sentence.', 7,
                                  core + suffix, 24, 4, lambda _: [1, 2])
                self.assertTrue(rows)
                self.assertTrue(all(r['page'] == 7 and len(r['text']) <= 24 for r in rows))
                self.assertEqual(bool(rows[0]['metadata']), bool(suffix))
                if core == 'hierarchical':
                    self.assertIn('First sentence', rows[0]['parent_text'])
        for invalid in ('metadata', 'fixed+semantic', 'fixed+metadata+metadata', ''):
            with self.assertRaises(ValueError):
                version_for(invalid)
        self.assertEqual(cosine([1, 0], [0, 1]), 0)
        with self.assertRaises(ValueError):
            cosine([1, 0], [1])

    def test_cache(self):
        pipeline = RAGPipeline(RAGConfig(self.file, 'markdown', cache_dir=self.root))
        pipeline.embedder.embed = MagicMock(return_value=[1, 0])
        pipeline.index()
        pipeline.index()
        pipeline.embedder.embed.assert_called_once()
        self.file.write_text('Changed')
        self.assertFalse(pipeline.load_cached_index())
        pipeline.index()
        pipeline._cache_path().write_text('{')
        self.assertFalse(pipeline.load_cached_index())
        pipeline.index()
        self.assertEqual(pipeline.embedder.embed.call_count, 3)
        self.file.write_text(' ')
        with self.assertRaisesRegex(ValueError, 'no extractable'):
            pipeline.index()

    def test_collection(self):
        (self.root / 'sample.xml').write_text('<bank><id>1</id><id>2</id></bank>')
        (self.root / 'small.csv').write_text('id,amount\n001,42\n')
        (self.root / 'large.csv').write_text('id\n' + '1234567890\n' * 95000)
        sources, errors = discover_sources(str(self.root))
        self.assertFalse(errors)
        self.assertEqual(len(sources), 4)
        self.assertFalse(discover_sources('')[0])
        def collection(method):
            return RAGCollection(sources, method, 'test', 'test', cache_dir=self.root)
        with patch('rag_core.embeddings.ollama_embedder.OllamaEmbedder.embed', return_value=[1, 0]) as embed:
            for method in ('fixed', 'hierarchical+metadata'):
                group = collection(method)
                self.assertFalse(any(ok for _, ok in group.cache_status()))
                indexed = group.index()
                self.assertEqual(len(indexed), 1)  # Only the document is embedded.
                self.assertEqual(len(group.tables), 3)
                with self.assertRaisesRegex(ValueError, "Load these data files"):
                    collection(method).retrieve("id=1")
                embed.reset_mock()
                results = collection(method).retrieve('id', 10, csv_plans={'large.csv': CSVQuery('count')})
                embed.assert_called_once_with('id')
                self.assertEqual(len(set(r['location'] for r in results)), 2)
                self.assertFalse(any('001' in r['text'] for r in results))
                self.assertTrue(any('95000' in r['text'] for r in results))

    def test_workbook_and_pdf(self):
        import openpyxl
        import pymupdf
        book = openpyxl.Workbook()
        book.create_sheet('Totals')
        for sheet in book:
            sheet.append(['amount'])
            sheet.append([12])
        book.save(self.root / 'book.xlsx')
        sheets = get_connector('excel').read_pages(self.root / 'book.xlsx')
        self.assertEqual([s['location'] for s in sheets], ['sheet=Sheet', 'sheet=Totals'])
        path = self.root / 'sample.pdf'
        with pymupdf.open() as doc:
            doc.new_page().insert_text((45, 65), 'Test heading')
            doc.save(path)
        for name in ('pdf_text', 'pdf_images'):
            reader = get_connector(name)
            self.assertIn('Test heading', reader.read_pages(path)[0]['text'])
            self.assertEqual(bool(reader.render_pages(path, [1])), name == 'pdf_images')

    def test_database_schemas(self):
        import duckdb
        for name, connect in [('sqlite', sqlite3.connect), ('duckdb', duckdb.connect)]:
            path = self.root / ('bank.' + name)
            db = connect(str(path))
            db.execute('CREATE TABLE balances (amount INTEGER)')
            db.close()
            self.assertIn('amount', get_connector(name).read_pages(path)[0]['text'])
        with patch('pymysql.connect') as connect, patch('rag_core.connectors.db_config.DatabaseConfig.require_mysql', return_value={}):
            cursor = connect.return_value.cursor.return_value
            cursor.__enter__.return_value.fetchall.return_value = [('balances',)]
            cursor.description = [('amount',)]
            self.assertIn('amount', get_connector('mysql').read_pages(self.file)[0]['text'])
