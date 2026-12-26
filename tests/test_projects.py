"""Folder to project and back: scan, build, reuse, stale sources, workspaces, deletion. The embedder is a stub."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from rag.datasets import (Dataset, delete_dataset, delete_workspace, find, open_project, save_workspace, saved_datasets,
                          saved_workspaces)
from rag.ingest import build, scan


class Projects(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"RAG_INDEX_DIR": str(self.root / "cache"), "RAG_SOURCE_ROOTS": ""}))
        self.enterContext(mock.patch("rag.ingest.ready", return_value=True))
        self.embed = self.enterContext(mock.patch("rag.index.embed", side_effect=lambda text, model: [float(len(text)), 1.0]))
        self.enterContext(mock.patch("rag.collection.embed", return_value=[1.0, 1.0]))
        self.folder = self.project("kb", "APAC,90\nEMEA,120\n")

    def project(self, name, rows):
        folder = self.root / name
        (folder / "sub").mkdir(parents=True)
        (folder / "notes.md").write_text(f"# {name} review\nRevenue fell because of a port strike.\n")
        (folder / "sub" / "revenue.csv").write_text("region,revenue\n" + rows)
        (folder / "app.log").write_text("started\nfailed: port in use\n")
        (folder / "logo.png").write_bytes(b"\x89PNG\0")
        return folder

    def indexes(self):
        return sorted(p.name for p in (self.root / "cache").glob("rag_index_*.json"))

    def test_scan_proposes_a_use_and_changes_nothing(self):
        files, notes = scan(str(self.folder))
        self.assertEqual({f.label: f.use for f in files}, {"notes.md": "chunks", "app.log": "chunks", "sub/revenue.csv": "both"})
        self.assertIn("logo.png", notes[0])
        self.assertFalse((self.root / "cache").exists())

    def test_build_makes_passages_and_tables_and_reuses_them(self):
        steps = []
        results = {r.label: r for r in build(str(self.folder), "Demo", progress=lambda m, f: steps.append(f))}
        self.assertEqual({r.status for r in results.values()}, {"ready"})
        self.assertEqual((results["sub/revenue.csv"].tables, results["sub/revenue.csv"].passages), (1, 1))
        self.assertEqual((steps, steps[-1]), (sorted(steps), 1.0))
        self.assertEqual({m["label"] for m in saved_datasets()["Demo"].members},
                         {"notes.md", "app.log", "sub/revenue.csv", "sub/revenue.csv (rows)"})
        self.embed.reset_mock()
        build(str(self.folder), "Demo")
        self.embed.assert_not_called()

    def test_choices_are_applied_and_checked(self):
        build(str(self.folder), "Demo", {"sub/revenue.csv": {"use": "database"}, "app.log": {"use": "skip"},
                                         "notes.md": {"chunking": "structure+metadata"}})
        members = {m["label"]: m for m in saved_datasets()["Demo"].members}
        self.assertEqual(set(members), {"notes.md", "sub/revenue.csv"})
        self.assertEqual(members["notes.md"]["chunking"], "structure+metadata")
        for choice in ({"notes.md": {"use": "database"}}, {"gone.md": {}}, {"notes.md": {"chunking": "magic"}}):
            with self.subTest(choice), self.assertRaises(ValueError):
                build(str(self.folder), "Demo", choice)

    def test_one_bad_file_does_not_stop_the_others(self):
        (self.folder / "broken.pdf").write_text("not a pdf")
        (self.folder / "config.json").write_text("{not json")
        results = {r.label: r for r in build(str(self.folder), "Demo")}
        self.assertEqual(results["broken.pdf"].status, "failed")
        self.assertEqual((results["config.json"].status, results["config.json"].passages), ("text only", 1))
        self.assertEqual(results["notes.md"].status, "ready")

    def test_an_empty_folder_and_a_taken_name_are_clear_errors(self):
        (self.root / "empty").mkdir()
        with self.assertRaisesRegex(ValueError, "No readable files"):
            build(str(self.root / "empty"))
        build(str(self.folder), "Demo")
        with self.assertRaisesRegex(ValueError, "is used by"):
            build(str(self.project("other", "APAC,1\n")), "Demo")

    def test_a_changed_file_must_be_built_again_and_only_new_passages_are_embedded(self):
        build(str(self.folder), "Demo")
        (self.folder / "notes.md").write_text("# kb review\nRevenue fell because of a port strike.\n# New\nAnd rose again.\n")
        with self.assertRaisesRegex(ValueError, "New or changed: notes.md"):
            open_project("Demo").retrieve("Why?")
        self.embed.reset_mock()
        build(str(self.folder), "Demo")
        self.assertEqual(self.embed.call_count, 1)
        self.assertTrue(open_project("Demo").retrieve("Why?"))

    def test_two_projects_can_have_a_workbook_with_the_same_name(self):
        from openpyxl import Workbook
        for name, value in (("one", 1), ("two", 2)):
            folder = self.root / name
            folder.mkdir()
            book = Workbook()
            book.active.append(["amount"])
            book.active.append([value])
            book.save(folder / "data.xlsx")
            build(str(folder), name)
        for name, value in (("one", 1), ("two", 2)):
            source = open_project(name).big[0]
            from rag.tables import connect
            self.assertEqual(connect(source.tables).execute(f'SELECT amount FROM "{source.tables[0].name}"').fetchone()[0], value)

    def test_retrieval_cites_files_and_a_complete_query_replaces_sample_rows(self):
        build(str(self.folder), "Demo")
        project = open_project("Demo")
        project.generator = mock.Mock(complete=lambda prompt: 'SELECT sum(revenue) AS total FROM "revenue"')
        rows = project.retrieve("What is the total revenue by region?", 6)
        self.assertEqual(rows[0]["location"], "sub/revenue.csv::sql")
        self.assertIn("210", rows[0]["text"])
        self.assertNotIn("sub/revenue.csv (rows)", {r["source_file"] for r in rows})
        self.assertIn("notes.md::line=1", {r["location"] for r in rows})

    def test_answering_refuses_a_source_that_changed_after_retrieval(self):
        build(str(self.folder), "Demo")
        project = open_project("Demo")
        project.generator = mock.Mock(complete=lambda prompt: "NONE")
        rows = project.retrieve("port strike")
        (self.folder / "notes.md").write_text("# Something else\n")
        with self.assertRaisesRegex(ValueError, "changed after"):
            project.answer("port strike", rows)

    def test_a_workspace_searches_every_dataset_and_queries_each_table(self):
        build(str(self.folder), "sales")
        build(str(self.project("support", "APAC,7\n")), "support")
        with self.assertRaisesRegex(ValueError, "already a dataset"):
            save_workspace("sales", ["support"])
        save_workspace("Company", ["sales", "support"])
        project = open_project("Company")
        project.generator = mock.Mock(complete=lambda prompt: "SELECT sum(revenue) FROM revenue")
        found = project.sql_evidence("total revenue")
        self.assertEqual(sorted((r["source_file"], r["text"].split("| ")[-1].strip(" |")) for r in found),
                         [("sales/sub/revenue.csv", "210"), ("support/sub/revenue.csv", "7")])
        delete_workspace("Company")
        self.assertEqual((saved_workspaces(), len(saved_datasets())), ({}, 2))

    def test_different_embedding_models_cannot_be_grouped(self):
        member = {"path": str(self.folder / "notes.md"), "label": "notes.md", "format": "Markdown", "connector": "markdown"}
        for name, model in (("a", "model-a"), ("b", "model-b")):
            Dataset(name, str(self.folder), [member], model).save()
        with self.assertRaisesRegex(ValueError, "different embedding models"):
            save_workspace("Mixed", ["a", "b"])

    def test_deleting_keeps_shared_indexes_and_every_source_file(self):
        build(str(self.folder), "one")
        build(str(self.folder), "two", {"app.log": {"use": "skip"}})
        before = self.indexes()
        delete_dataset("one")
        self.assertEqual(len(self.indexes()), len(before) - 1)  # only app.log was used by "one" alone
        self.assertTrue(open_project("two").retrieve("port strike"))
        delete_dataset("two")
        self.assertEqual(self.indexes(), [])
        self.assertTrue((self.folder / "notes.md").is_file())

    def test_a_missing_file_is_named(self):
        build(str(self.folder), "Demo")
        (self.folder / "sub" / "revenue.csv").unlink()
        self.assertEqual(find("Demo").sources()[-1]["issue"], "file not found")
        with self.assertRaisesRegex(ValueError, "revenue.csv"):
            open_project("Demo")


if __name__ == "__main__":
    unittest.main()
