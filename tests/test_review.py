"""Release-review examples for the single-user preview, with disposable fixtures."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
import json
import os

from rag_core import RAGConfig, RAGPipeline
from rag_core import index_cache
from rag_core.connectors.csv_large import CSVQuery, infer_lookup, query_csv
from rag_core.evidence import excerpts, pin, respond
from rag_core.generation.local import final_text
from rag_core.local_models import QWEN_TEXT, QWEN_EMBED, configured
from rag_core.policy import diagnostics, require_source
from tests.second_encoder import SECOND, second_encoder
from rag_core.tables.query import query_table
from rag_core.tables.storage import load_table, remember, previous_imports
from rag_evidence_app.collection import discover_sources
from rag_evidence_app.jobs import IndexJob
from rag_evidence_app.citations import format_answer


class Review(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.data = self.root / "facts.csv"
        self.data.write_text("report,cell,amount\nA1,C4,9007199254740992.00\nA1,C5,9007199254740993.00\nA1,C6,\n")

    def test_exact_numbers_and_typed_imports(self):
        def direct(plan):
            return query_csv(self.data, plan)
        routes = [direct]
        for engine in ("duckdb", "sqlite"):
            options = dict(metrics=["amount"], keys=["report", "cell"]) if engine == "duckdb" else {}
            entry = load_table(self.data, engine, "balances", target=self.root / f"balance.{engine}",
                               unit="USD", period="2024", **options)
            remember(entry, self.root)
            routes.append(lambda plan, saved=entry: query_table(saved, plan))
        self.assertEqual(len(previous_imports(self.data, self.root)), 2)
        for route in routes:
            for q, expected in [("How many rows match report=A1?", "Row count = 3"),
                                ("How many rows match report=Z1?", "Row count = 0"),
                                ("Average amount for report=A1", "9007199254740992.5000000000"),
                                ("Sum amount for report=A1", "18014398509481985."),
                                ("Average amount for cell=C6", "no numeric result")]:
                plan = infer_lookup(q, ["report", "cell", "amount"])
                rows = route(plan)
                self.assertIn(expected, rows[0]["text"])
                generator = Mock()
                self.assertIn(expected, respond(generator, q, rows, "", [])["answer"])
                generator.answer.assert_not_called()
        self.assertIn("USD", route(CSVQuery("count"))[0]["text"])

    def test_ambiguous_or_unsupported_operations(self):
        for text in ("sum and average amount", "total for report=A1", "median amount",
                     "sum amount for category=A1", "count report=A1 or report=A2", "sum amount > 0"):
            with self.subTest(question=text), self.assertRaises(ValueError):
                infer_lookup(text, ["amount", "report"])
        self.assertEqual(infer_lookup("What does report=A1 mean?", ["report"]).operation, "rows")

    def test_specifications_scope_and_quotes(self):
        row = dict(source="a.md", location="line=2", text="Report A1 settles in five days.",
                   chunk_id="c1", metadata={"frontmatter.version": "1"})
        rows = pin([row], "revision-one")
        generator = Mock()
        def select(key, quote):
            generator.answer.return_value = json.dumps({"claims": [{"id": key, "quote": quote}]})
            return excerpts(generator, "When does Report A1 settle?", rows)
        self.assertEqual(select(row["evidence_id"], row["text"])["status"], "extracted")
        self.assertEqual(select("stale", row["text"])["status"], "insufficient")
        self.assertEqual(select(row["evidence_id"], "Report A1 settles in two days.")["status"], "insufficient")
        rows += pin([dict(row, metadata={"frontmatter.version": "2"})], "revision-two")
        self.assertEqual(excerpts(generator, "Which revision?", rows)["status"], "conflicting_scope")

    def test_validation_and_lightweight_status(self):
        path = self.root / "notes.md"
        path.write_text("Sample policy")
        pipeline = RAGPipeline(RAGConfig(path, "markdown", cache_dir=self.root, embedding_model="fake"))
        pipeline.embedder.embed = Mock(return_value=[1.0, 0.0])
        rows = pipeline.index()
        with patch("rag_core.index_cache.read", side_effect=AssertionError("Unexpected JSON decode")):
            fresh = RAGPipeline(pipeline.config)
            self.assertEqual(fresh.inspect_index(summary_only=True), index_cache.Status.READY)
            self.assertEqual(fresh.index_stats["chunk_count"], 1)
        for invalid in (rows + rows, [dict(rows[0], vector=[float("nan")])]):
            with self.assertRaises(ValueError):
                index_cache.validate_rows(invalid)
        evidence = pipeline.retrieve("sample policy")
        path.write_text("Changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            pipeline.answer("policy", evidence)

    def test_local_capabilities_and_no_disclosure(self):
        with patch.dict(os.environ, {"RAG_SOURCE_ROOTS": str(self.root), "RAG_KEEP_EVIDENCE": "0"}):
            require_source(self.data)
            with self.assertRaises(ValueError):
                require_source(self.root.parent / "outside")
            self.assertNotIn("secret", str(diagnostics({"question": "secret", "evidence": ["secret"]})))
        path = self.root / "file.docx"
        path.touch()
        self.assertTrue(any("Unsupported" in line for line in discover_sources(str(self.root))[1]))
        self.enterContext(second_encoder())
        with patch.dict(os.environ, {"RAG_INFERENCE": "disk", "RAG_DISK_EMBED_MODEL": "Test/Second-Encoder",
                                     "RAG_DISK_ANSWER_MODEL": "qwen3-8b", "RAG_MODELS_DIR": str(self.root)}):
            self.assertEqual((configured(True), configured(False)), (SECOND, QWEN_TEXT))
            self.assertNotEqual(index_cache.embedding_identity(SECOND), index_cache.embedding_identity(QWEN_EMBED))
        self.assertEqual(final_text("private</think>ok", True), "ok")
        with self.assertRaises(ValueError):
            final_text("unfinished", True)

    def test_worker_keeps_other_sources_and_code_citations_are_clickable(self):
        broken, ok = Mock(), Mock()
        broken.index.side_effect = ValueError("bad file")
        job = IndexJob([("bad", "fixed", broken), ("good", "fixed", ok)])
        job.run()
        self.assertEqual((job.completed, len(job.failures)), (1, 1))
        ok.load_vectors.assert_called_once()
        row = {"source_file": "sample.pdf", "location": "sample.pdf::page=1"}
        text, cited, unknown = format_answer("Value `[sample.pdf::page=1] (passage 1)`", [row])
        self.assertIn("#evidence-1", text)
        self.assertNotIn("`", text)
        self.assertTrue(cited and not unknown)
        text, cited, unknown = format_answer("K20 [Cite: sample.pdf::page=1] [Source: sample.pdf::page=2]", [row])
        self.assertEqual(cited, {"sample.pdf::page=1"})
        self.assertEqual(unknown, {"Source: sample.pdf::page=2"})

    def test_code_snapshot_and_source_spans(self):
        path = self.root / "demo.py"
        path.write_text("raise RuntimeError()\nclass Ledger:\n    def amount(self):\n        return 23")
        pipeline = RAGPipeline(RAGConfig(path, "python_code", embedding_model="fake", cache_dir=self.root))
        pipeline.embedder.embed = Mock(return_value=[1, 0])
        rows = pipeline.index()
        self.assertEqual(rows[-1]["location"], "symbol=Ledger.amount;lines=3-4")
        self.assertEqual(rows[-1]["metadata"]["qualified_name"], "Ledger.amount")
        self.assertTrue(rows[-1]["revision"])
