"""Offline SQL, cross-file evidence, citations and model switches on synthetic data."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

import openpyxl
from importlib.util import find_spec

from rag_core import RAGConfig, RAGPipeline
from rag_core.connectors.csv_large import CSVQuery
from rag_core.csv_evidence import linked_tables
from rag_core.generation.ollama_chat import OllamaChat
from rag_core.retrieval.filters import Filters
from rag_core.tables.query import query_table
from rag_core.tables.storage import load_table, recalled, remember
from rag_evidence_app.citations import format_answer
from rag_evidence_app.collection import RAGCollection, discover_sources


class TableTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "facts.csv"
        self.path.write_text('report,cell,amount,id\nA1,C4,1.10,001\nA1,C5,2.20,002\nB1,C6,8,003\n')

    def load(self, engine="sqlite", name="balances", **kwargs):
        return load_table(self.path, engine, name, target=self.root / f"test.{engine}", **kwargs)

    def test_import_and_calculations(self):
        for db in ("duckdb", "sqlite"):
            with self.subTest(db=db):
                saved = self.load(db)
                for op, value in [("sum", "3.30"), ("avg", "1.65"), ("min", "1.10"), ("max", "2.20")]:
                    query = CSVQuery(op, "amount", {"report": "A1"})
                    result = query_table(saved, query)[0]
                    self.assertIn(value, result["text"])
                    self.assertEqual(result["metadata"]["engine"], db)
                    self.assertEqual(result["location"], "aggregate=" + op)
                rows = query_table(saved, CSVQuery(equals={"id": "001"}, columns=("cell",)))
                self.assertIn("cell=C4", rows[0]["text"])
                self.assertEqual(rows[0]["location"], "row=2")
                self.assertFalse(query_table(saved, CSVQuery(equals={"report": "a1"})))
                with self.assertRaisesRegex(Exception, "already exists"):
                    self.load(db)
                self.assertIn("count = 3", query_table(saved, CSVQuery("count"))[0]["text"])
                with self.assertRaisesRegex(ValueError, "Unknown column"):
                    query_table(saved, CSVQuery("sum", "other"))
                with self.assertRaisesRegex(ValueError, "Non-numeric"):
                    query_table(saved, CSVQuery("sum", "report"))

    def test_bad_import_rolls_back_and_multiple_batches(self):
        for engine in ("sqlite", "duckdb"):
            with self.subTest(engine=engine):
                data = "report,cell\n" + "A1,C4\n" * 10001
                self.path.write_text(data + "too,many,fields\n")
                with self.assertRaisesRegex(ValueError, "Row 10003"):
                    self.load(engine)
                self.path.write_text(data)
                progress = Mock()
                entry = self.load(engine, progress=progress)
                self.assertEqual(entry["rows"], 10001)
                progress.assert_called_with(10000)
                self.assertIn("count = 10001", query_table(entry, CSVQuery("count"))[0]["text"])
        with self.assertRaisesRegex(ValueError, "letters"):
            self.load(name="invalid name")
        self.path.write_text("a,A\n1,2")
        with self.assertRaisesRegex(ValueError, "unique"):
            self.load(name="other")

    def test_excel_selected_sheet_row_numbers_and_citations(self):
        self.path = self.root / "FY.xlsx"
        book = openpyxl.Workbook()
        book.active.append(["ignored"])
        sheet = book.create_sheet("Loans")
        sheet.append(["report", "amount"])
        sheet.append([None, None])
        sheet.append(["A1", 3])
        book.save(self.path)
        book.close()
        entry = self.load(sheet="Loans")
        self.assertEqual(entry["rows"], 1)
        result = query_table(entry, CSVQuery())[0]
        self.assertEqual(result["location"], "sheet=Loans;row=3")
        result["location"] = "FY.xlsx::" + result["location"]
        text, cited, unknown = format_answer("3 [FY.xlsx::sheet=Loans;row=3]", [result])
        self.assertIn('[1](#evidence-1 "FY.xlsx · Sheet Loans · Row 3")', text)
        self.assertEqual(cited, {result["location"]})
        self.assertFalse(unknown)

    def test_saved_import_cli_and_source_change(self):
        saved = self.load()
        remember(saved, self.root)
        self.assertEqual(recalled(self.path, self.root), saved)
        with patch("rag_core.connectors.sql_table.recalled", return_value=saved):
            pipeline = RAGPipeline(RAGConfig(self.path, "sql_table"))
        pipeline.embedder.embed = Mock(side_effect=AssertionError("Should not embed tables"))
        self.assertEqual(pipeline.index(), [])
        self.assertEqual(pipeline.retrieve("balances id=002")[0]["location"], "facts.csv::row=3")
        self.path.write_text("report,cell\nA1,C6\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            pipeline.retrieve("balances id=002")

    def test_document_relationships(self):
        docs = [self.root / "rules.md", self.root / "glossary.md"]
        for path in docs:
            path.write_text("Amounts are in thousands. Reporting instructions.")
        sources, _ = discover_sources(str(self.root))
        table = next(item for item in sources if item["format"] == "CSV")
        table["binding"] = self.load(links=list(map(str, docs)))
        group = RAGCollection(sources, "fixed+metadata", "test", "test", cache_dir=self.root)
        self.assertEqual(len(group.pipelines), 2)
        with patch("rag_core.embeddings.ollama_embedder.OllamaEmbedder.embed", return_value=[1, 0]):
            group.index()
            rows = group.retrieve("report=A1 cell=C4")
            self.assertEqual(rows[0]["location"], "facts.csv::row=2")
            self.assertEqual(set(rows[0]["metadata"]["linked_by"]),
                             {"linked to rules.md", "linked to glossary.md"})
            table["binding"]["links"] = []
            self.assertEqual(len(group.retrieve("report=A1 cell=C4")), 3)  # Two matching keys link a table directly.
            self.assertEqual(len(group.retrieve("facts.csv cell=C4")), 3)
            self.assertEqual(len(group.retrieve("balances cell=C4")), 3)
            data_only = group.retrieve("id=003", filters=Filters({"source_type": ["sql_table"]}))
            self.assertEqual(len(data_only), 1)
            self.assertEqual(data_only[0]["location"], "facts.csv::row=4")
        doc = {"source_file": "rules.md", "text": "Use fields report, cell and amount."}
        reasons = linked_tables("report=A1", [table], [doc])
        self.assertIn("headers in rules.md", reasons["facts.csv"][0])
        self.assertFalse(linked_tables("report=A1", [table], [dict(doc, text="report")]))
        self.assertFalse(linked_tables("report=A1", [table], [dict(doc, text="other.csv report cell")]))
        self.assertFalse(linked_tables("Any info?", [table], [doc]))
        tagged = dict(doc, text="", metadata={"frontmatter.data_files": ["facts.csv"]})
        self.assertEqual(linked_tables("id=003", [table], [tagged]),
                         {"facts.csv": ["file reference in rules.md"]})
        # The same table name in two databases links both. The app never asks the user to choose.
        both = linked_tables("balances cell=C4", [table, dict(table, label="other.csv")], [])
        self.assertEqual(set(both), {"facts.csv", "other.csv"})

    @skipUnless(find_spec("ollama"), "Optional Ollama adapter")
    @patch("ollama.chat")
    def test_qwen_modes_use_generation_only(self, chat):
        chat.return_value = SimpleNamespace(message=SimpleNamespace(content="final", thinking="ignored"))
        for mode in (None, True, False):
            self.assertEqual(OllamaChat("qwen3:8b", mode).answer("Where?", "test"), "final")
            args = chat.call_args.kwargs
            self.assertIn("Question: Where?\n", args["messages"][-1]["content"])
            if mode is None:
                self.assertNotIn("think", args)
            else:
                self.assertIs(args["think"], mode)
