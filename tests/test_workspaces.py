"""Workspaces group datasets; questions search all of them without new indexes."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rag_core.bigdata.store import BigTable
from rag_core.collection import RAGCollection
from rag_core.datasets import Dataset, resolve_sources
from rag_core.workspaces import delete_workspace, open_workspaces, save_workspace, saved_workspaces


class Workspaces(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"RAG_INDEX_DIR": str(root / "cache"), "RAG_SOURCE_ROOTS": str(root),
                                                  "RAG_MYSQL_HOST": ""}))
        for name, value in (("sales", 30), ("support", 7)):
            folder = root / name
            folder.mkdir()
            (folder / "notes.md").write_text(f"{name} notes")
            (folder / "items.csv").write_text(f"amount\n{value}\n")
            members = [
                {"path": str(folder / "notes.md"), "label": "notes.md", "format": "Markdown", "connector": "markdown"},
                {"path": str(folder / "items.csv"), "label": "items.csv", "format": "Big data", "connector": "sql_big",
                 "tables": [vars(BigTable("items", str(folder / "items.csv"), str(folder / "items.csv")))]}]
            Dataset(name, str(folder), members, "model-a", ["fixed+metadata"], "memory").save()

    def test_save_resolve_and_delete(self):
        save_workspace("Company", ["sales", "support"])
        space = open_workspaces()["Company"]
        rows = resolve_sources(space)
        self.assertEqual([r["label"] for r in rows],
                         ["sales/notes.md", "sales/items.csv", "support/notes.md", "support/items.csv"])
        self.assertEqual({r["chunking"] for r in rows}, {"fixed+metadata"})
        delete_workspace("Company")
        self.assertEqual(saved_workspaces(), {})

    def test_different_embedding_models_are_refused(self):
        other = Dataset("sales", "", [], "model-a", ["fixed"], "memory")
        with patch("rag_core.workspaces.saved_datasets", return_value={
                "a": other, "b": Dataset("b", "", [], "model-b", ["fixed"], "memory")}):
            with self.assertRaisesRegex(ValueError, "different embedding models"):
                save_workspace("Mixed", ["a", "b"])

    def test_tables_are_queried_in_every_matching_dataset_even_with_the_same_name(self):
        save_workspace("Company", ["sales", "support"])
        rows = [r for r in resolve_sources(open_workspaces()["Company"]) if r["connector"] == "sql_big"]
        collection = RAGCollection.__new__(RAGCollection)
        from rag_core.bigdata.source import BigSource
        collection.big = [BigSource(r) for r in rows]
        collection.generator = type("Model", (), {"complete": staticmethod(lambda prompt: "SELECT sum(amount) FROM items")})()
        found = collection.sql_evidence("total amount of items")
        self.assertEqual(sorted(r["source_file"] for r in found), ["sales/items.csv", "support/items.csv"])
        self.assertEqual(sorted(r["text"].split("| ")[-1].strip(" |") for r in found), ["30", "7"])


if __name__ == "__main__":
    unittest.main()
