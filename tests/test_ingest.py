"""Folder to ready dataset in one call, with a stub embedder."""

import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from rag_core.datasets import index_dir, resolve_sources, saved_datasets
from rag_core.ingest import (embed, embed_cost, ingest, load, proposed_metadata, scan, set_chunking, set_metadata, set_plan,
                             table_files, table_plan)


class IngestSetup(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.folder = self.root / "kb"
        self.folder.mkdir()
        (self.folder / "notes.md").write_text("# Q3 review\nAPAC revenue fell because of a port strike.\n")
        with (self.folder / "revenue.csv").open("w", newline="") as stream:
            csv.writer(stream).writerows([["region", "quarter", "revenue"], ["APAC", "Q3", "90"], ["APAC", "Q2", "120"]])
        (self.folder / "broken.csv").write_text("a,b\n1\n")  # a row with the wrong field count
        env = patch.dict(os.environ, {"RAG_INDEX_DIR": str(self.root), "RAG_INFERENCE": "disk",
                                      "RAG_ENV_FILE": str(self.root / "none.env")})
        embed = patch("rag_core.embeddings.local.LocalEmbedder.embed", return_value=[1.0, 0.0])
        for item in (env, embed):
            item.start()
            self.addCleanup(item.stop)



class IngestTests(IngestSetup):
    def test_builds_documents_tables_and_text_twins(self):
        steps = []
        report = ingest(str(self.folder), "Demo", progress=lambda message, fraction: steps.append(fraction))
        status = {f.label: f.status for f in report.files}
        self.assertEqual(status["notes.md"], "ready")
        self.assertEqual(status["revenue.csv"], "ready")
        self.assertGreater(report.chunks, 0)
        self.assertEqual(steps[-1], 1.0)
        labels = {m["label"] for m in saved_datasets()["Demo"].members}
        self.assertIn("revenue.csv (rows)", labels)
        members = resolve_sources(saved_datasets()["Demo"])
        self.assertFalse([m for m in members if m.get("issue")])

    def test_a_file_that_fails_as_a_table_is_still_searchable(self):
        report = ingest(str(self.folder), "Demo")
        broken = next(f for f in report.files if f.label == "broken.csv")
        self.assertIn(broken.status, {"ready", "text only"})
        self.assertTrue(any(m["label"].startswith("broken.csv") for m in saved_datasets()["Demo"].members))

    def test_running_twice_reuses_the_dataset(self):
        ingest(str(self.folder), "Demo")
        again = ingest(str(self.folder), "Demo")
        self.assertEqual(again.dataset, "Demo")
        self.assertEqual(len(saved_datasets()), 1)

    def test_empty_folder_is_a_clear_error(self):
        empty = self.root / "empty"
        empty.mkdir()
        with self.assertRaisesRegex(ValueError, "No supported files"):
            ingest(str(empty))


class StagedTests(IngestSetup):
    """Scan, load and embed as separate steps, each on the files you choose."""

    def test_scan_changes_nothing_and_says_where_each_file_goes(self):
        planned = scan(str(self.folder), "Staged")
        goes = {r.label: r.goes_to for r in planned.rows}
        self.assertEqual(goes["notes.md"], "Chunks · searched by meaning")
        self.assertEqual(goes["revenue.csv"], "Database · text-to-SQL")
        self.assertEqual(goes["revenue.csv (rows)"], "Chunks · searched by meaning")
        self.assertNotIn("Staged", saved_datasets())

    def test_load_and_embed_act_only_on_the_chosen_files(self):
        planned = scan(str(self.folder), "Staged")
        load(planned, {"revenue.csv"})
        self.assertEqual({m["label"] for m in saved_datasets()["Staged"].members}, {"revenue.csv"})
        set_chunking(planned, "notes.md", "structure+metadata")
        embed(planned, {"notes.md"})
        members = {m["label"]: m for m in saved_datasets()["Staged"].members}
        self.assertEqual(set(members), {"revenue.csv", "notes.md"})  # the first save is kept
        self.assertEqual(members["notes.md"]["chunking"], "structure+metadata")
        self.assertEqual(sorted(saved_datasets()["Staged"].methods), ["structure+metadata"])

    def test_a_table_has_no_chunking_to_choose(self):
        planned = scan(str(self.folder), "Staged")
        with self.assertRaisesRegex(ValueError, "not chunked"):
            set_chunking(planned, "revenue.csv", "fixed")


    def test_metadata_is_proposed_and_a_correction_reaches_the_passages(self):
        planned = scan(str(self.folder), "Staged")
        found = proposed_metadata(planned, "notes.md")
        self.assertEqual(found["title"], "Q3 review")
        self.assertIn("title", found)
        set_metadata(planned, "notes.md", {"title": found["title"], "doc_type": found["doc_type"], "period": found["period"]})
        self.assertNotIn("metadata", planned.units["notes.md"].member)  # unchanged tags are just accepted
        set_metadata(planned, "notes.md", {"title": "Quarterly review", "doc_type": "report", "period": "2025Q2, 2025"})
        self.assertEqual(planned.units["notes.md"].member["metadata"]["period"], ["2025Q2", "2025"])
        embed(planned, {"notes.md"})
        saved = {m["label"]: m for m in saved_datasets()["Staged"].members}["notes.md"]
        self.assertEqual(saved["metadata"]["title"], "Quarterly review")
        dataset = saved_datasets()["Staged"]
        member = next(m for m in resolve_sources(dataset) if m["label"] == "notes.md")
        from rag_core.collection import RAGCollection
        pipeline = RAGCollection([member], dataset.methods[0], dataset.model, "none", cache_dir=index_dir()).pipelines[0][1]
        self.assertTrue(pipeline.load_cached_index())
        rows = pipeline.records
        self.assertEqual(rows[0]["metadata"]["title"], "Quarterly review")
        self.assertEqual(rows[0]["metadata"]["period"], ["2025Q2", "2025"])

    def test_a_table_has_no_metadata_to_review(self):
        planned = scan(str(self.folder), "Staged")
        with self.assertRaisesRegex(ValueError, "not chunked"):
            proposed_metadata(planned, "revenue.csv")

    def test_each_data_file_can_be_database_chunks_or_both(self):
        planned = scan(str(self.folder), "Staged")
        self.assertEqual(table_files(planned), ["broken.csv", "revenue.csv"])
        self.assertEqual(table_plan(planned, "revenue.csv"), "both")
        set_plan(planned, "revenue.csv", "database")
        self.assertNotIn("revenue.csv (rows)", planned.units)
        set_plan(planned, "revenue.csv", "chunks")
        self.assertEqual(list(u for u in planned.units if u.startswith("revenue")), ["revenue.csv (rows)"])
        set_plan(planned, "revenue.csv", "both")
        self.assertEqual([u for u in planned.units if u.startswith("revenue")], ["revenue.csv", "revenue.csv (rows)"])
        load(planned, {"revenue.csv"})  # the database half still loads after the round trip
        self.assertIn("revenue.csv", {m["label"] for m in saved_datasets()["Staged"].members})

    def test_a_long_embedding_run_is_flagged_and_a_bad_choice_refused(self):
        planned = scan(str(self.folder), "Staged")
        with self.assertRaisesRegex(ValueError, "not a data file"):
            set_plan(planned, "notes.md", "database")
        with self.assertRaisesRegex(ValueError, "Choose one of"):
            set_plan(planned, "revenue.csv", "nonsense")
        planned.units["revenue.csv"].rows = 80_000
        self.assertIn("about 7 min", embed_cost(planned, "revenue.csv"))
        planned.units["revenue.csv"].rows = 500
        self.assertEqual(embed_cost(planned, "revenue.csv"), "")
