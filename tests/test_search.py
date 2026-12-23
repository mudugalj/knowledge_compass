"""Regression tests for metadata, the two vector engines and citation display."""

from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock

from rag_core import RAGConfig, RAGPipeline
from rag_core.index_cache import Status
from rag_core.retrieval.filters import Filters, choices, select
from rag_evidence_app.citations import format_answer


class SearchTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.source = root / "report.md"
        self.source.write_text(
            "---\ntags: [bank, treasury]\nyear: 2024\npage: fake\n---\n"
            "# Assets\nBonds.\n## Cash\nReserves.\n```\n# not a heading\n```\n# Liability\nLoans."
        )
        self.config = RAGConfig(self.source, "markdown", cache_dir=root)
        self.pipeline = RAGPipeline(self.config)
        self.pipeline.embedder.embed = Mock(side_effect=lambda s: [0, 1] if "Loans" in s else [1, 0])

    def test_markdown_semantic_filters(self):
        self.pipeline = RAGPipeline(replace(self.config, chunking_strategy="semantic+metadata"))
        self.pipeline.embedder.embed = Mock(return_value=[1, 0])
        rows = self.pipeline.index()
        options = choices([(self.source.name, rows)])
        self.assertEqual(options["heading_path"], ["Assets", "Cash", "Liability"])
        self.assertEqual(options["frontmatter.tags"], ["bank", "treasury"])
        self.assertEqual(options["frontmatter.year"], ["2024"])
        self.assertNotIn("page", options)
        self.assertFalse(any("tags:" in row["text"] for row in rows))
        filters = Filters({"frontmatter.tags": ["treasury", "other"], "heading_path": ["Cash"]})
        matches = self.pipeline.retrieve("Loans", filters=filters)
        self.assertTrue(matches)
        self.assertEqual({r["location"] for r in matches}, {"line=8"})
        self.pipeline.embedder.embed.reset_mock()
        self.assertEqual(self.pipeline.retrieve("test", filters=Filters({"frontmatter.tags": ["missing"]})), [])
        self.pipeline.embedder.embed.assert_not_called()
        with self.assertRaises(ValueError):
            self.pipeline.answer("test", [])

    def test_topic_and_partial_page(self):
        rows = self.pipeline.index()
        matches = self.pipeline.retrieve("Cash", filters=Filters(topic="Loans", min_similarity=0.8))
        self.assertEqual([row["page"] for row in matches], [3])
        sibling = dict(rows[0], chunk_id="p1-c2", vector=[0, 1])
        kept = select([dict(rows[0], parent_text="both"), sibling], "", Filters(topic="Cash"), [1, 0])
        self.assertTrue(kept[0]["partial_page"])
        self.assertIsNone(kept[0]["parent_text"])

    def test_file_lifecycle(self):
        p = self.pipeline
        self.assertEqual(p.inspect_index(), Status.NEW)
        p.index()
        self.assertEqual(p.inspect_index(), Status.READY)
        self.assertEqual(RAGPipeline(replace(self.config, chunk_chars=1200)).inspect_index(), Status.SETTINGS)
        self.source.write_text("Bank notes changed.")
        self.assertEqual(p.inspect_index(), Status.CHANGED)
        p.index()
        self.assertEqual(len(p.records), 1)
        self.source.unlink()
        self.assertEqual(p.inspect_index(), Status.MISSING)

    def test_pdf_upgrade_without_reembedding(self):
        cfg = replace(self.config, connector="pdf_text", chunking_strategy="fixed")
        p = RAGPipeline(cfg)
        p.connector.read_pages = Mock(return_value=[{"page": 225, "text": "Urea cycle"}])
        p.embedder.embed = Mock(return_value=[1, 0])
        p.index()
        tagged = RAGPipeline(replace(cfg, chunking_strategy="fixed+metadata"))
        tagged.embedder.embed = Mock(side_effect=AssertionError("Already embedded"))
        self.assertEqual(tagged.index()[0]["metadata"]["page"], 225)
        self.assertTrue(tagged.index_stats["reused_vectors"])

    @skipUnless(find_spec("chromadb"), "optional local Chroma package")
    def test_chroma_persistence_and_filter_parity(self):
        self.pipeline.index()
        for backend in ["memory", "chroma", "chroma"]:
            p = RAGPipeline(replace(self.config, vector_backend=backend))
            p.embedder.embed = Mock(return_value=[1, 0])
            rows = p.retrieve("Bonds", filters=Filters({"heading_path": ["Liability"]}))
            self.assertEqual([r["page"] for r in rows], [3])
            p.embedder.embed.assert_called_once_with("Bonds")

    def test_citation_matching(self):
        evidence = [{"source_file": name, "location": f"{name}::page=225"}
                    for name in ("Book [1].pdf", "Book 2.pdf")]
        text, cited, unknown = format_answer(
            "**A** [Book [1].pdf::page=225] and [Book 2.pdf::page=225]. [page=225] [bad::page=6]", evidence)
        self.assertEqual(len(cited), 2)
        self.assertEqual(unknown, {"page=225", "bad::page=6"})
        self.assertIn("#evidence-1", text)
        self.assertIn("#evidence-2", text)
        self.assertNotIn("::", text)
        self.assertIn("**A**", text)
