"""Exercise cancellation, per-file scope, saved tags, file references and real local SQL."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from threading import Event

from rag_core import RAGConfig, RAGPipeline
from rag_core.connectors.csv_large import CSVQuery, query_csv
from rag_core.index_cache import Status
from rag_core.retrieval.filters import Filters
from rag_evidence_app.collection import discover_sources, RAGCollection
from rag_evidence_app.jobs import IndexJob
from rag_evidence_app.citations import format_answer


class IndexTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "notes.md"
        self.source.write_text("---\ntags: [bank]\n---\n# Notes\nSee [facts](west/facts.csv)")
        self.pipeline = RAGPipeline(RAGConfig(self.source, "markdown", cache_dir=self.root))
        self.pipeline.embedder.embed = Mock(return_value=[1, 0])

    def test_cancel_during_rewrite_preserves_previous_index_and_skips_queue(self):
        p = self.pipeline
        p.index()
        original = p._cache_path().read_bytes()
        entered, release = Event(), Event()
        def block(_):
            entered.set()
            release.wait(3)
            return [0, 1]
        p.embedder.embed.side_effect = block
        next_file = Mock()
        job = IndexJob([("notes", "fixed", p), ("other", "fixed", next_file)], rewrite=True)
        job.start()
        self.assertTrue(entered.wait(2))
        job.cancel.set()
        release.set()
        self.assertTrue(job.done.wait(2))
        self.assertTrue(job.cancelled)
        self.assertEqual(p._cache_path().read_bytes(), original)
        next_file.index.assert_not_called()

    def test_metadata_and_load_do_not_reembed(self):
        p = self.pipeline
        p.index()
        p.embedder.embed.reset_mock()
        p.set_metadata(False)
        self.assertEqual(p.inspect_index(), Status.READY)
        self.assertEqual(p.records[0]["metadata"], {})
        self.assertEqual(p.records[0]["vector"], [1, 0])
        p.set_metadata(True)
        job = IndexJob([("notes", "fixed", p)])
        job.run()
        self.assertFalse(job.error)
        self.assertIn(("memory", p.snapshot), job.loaded)
        self.assertEqual(p.records[0]["metadata"]["frontmatter.tags"], ["bank"])
        p.embedder.embed.assert_not_called()

    def test_live_data(self):
        path = self.root / "values.csv"
        path.write_text('report,cell,amount,note\nA1,C4,1.20,"two\nlines"\nA1,C5,2.40,y\nB1,C4,8,z\n')
        query = CSVQuery("sum", "amount", {"report": "A1"})
        self.assertIn("3.6000000000", query_csv(path, query)[0]["text"])
        rows = query_csv(path, CSVQuery(equals={"cell":"C4"}, columns=("amount",)))
        self.assertEqual([r["location"] for r in rows], ["row=2", "row=4"])
        self.assertEqual(query_csv(path, CSVQuery(equals={"cell": "unknown"})), [])
        self.assertIn("Row count = 0", query_csv(path, CSVQuery("count", equals={"report": "none"}))[0]["text"])
        with self.assertRaises(ValueError):
            query_csv(path, CSVQuery("sum","unlisted"))
        with self.assertRaises(ValueError):
            query_csv(path, CSVQuery("sum","note"))
        p = RAGPipeline(RAGConfig(path, "csv_large", cache_dir=self.root))
        p.embedder.embed = Mock(side_effect=AssertionError("No CSV embedding"))
        self.assertFalse(p.index())
        self.assertEqual(p.retrieve("report A1 cell C4")[0]["location"], "values.csv::row=2")
        self.assertFalse(p._cache_path().exists())

    def test_linked_csv_in_document_evidence(self):
        for region in ("east", "west"):
            (self.root / region).mkdir()
            (self.root / region / "facts.csv").write_text(f"report,cell,area\nA1,C4,{region}\n")
        sources, _ = discover_sources(str(self.root))
        for source in sources:
            if source["format"] == "CSV":
                source["connector"] = "csv_large"
        group = RAGCollection(sources, "fixed+metadata", "test", "test", cache_dir=self.root)
        with patch("rag_core.embeddings.ollama_embedder.OllamaEmbedder.embed", return_value=[1, 0]):
            group.index()
            rows = group.retrieve("report A1 cell C4")
            self.assertEqual([r["location"] for r in rows], ["west/facts.csv::row=2","notes.md::line=4"])
            self.assertIn("area=west", rows[0]["text"])
            group.generator.answer = Mock(return_value="West [west/facts.csv::row=2]")
            answer = group.answer("which?", rows)
            self.assertIn("west/facts.csv::row=2", group.generator.answer.call_args.args[1])
            formatted, _, unmatched = format_answer(answer["answer"], rows)
            self.assertIn("Row 2", formatted)
            self.assertFalse(unmatched)
            only_docs = group.retrieve("report A1 cell C4", filters=Filters({"source":["notes.md"]}))
            self.assertEqual(len(only_docs), 1)
            skipped = RAGCollection([s for s in sources if s["label"] != "west/facts.csv"],
                                    "fixed+metadata", "test", "test", cache_dir=self.root)
            self.assertEqual(len(skipped.retrieve("report A1 cell C4")), 1)
