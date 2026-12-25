"""A cell reference is answered from the data itself, including a second dataset that adds an organisation's logic."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rag_core.bigdata.cells import asked, cell_evidence, formula_refs, mentions
from rag_core.bigdata.source import BigSource
from rag_core.bigdata.store import BigTable


class CellLookup(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        def source(dataset, name, text):
            file = root / f"{name}.csv"
            file.write_text(text)
            return BigSource({"path": str(file), "label": f"{name}.csv", "dataset": dataset,
                              "tables": [vars(BigTable(name, str(file), str(file)))]})

        self.sources = [
            source("rules", "formulas", "report,cell,label,formula\nB1,C8,Cash,\nB1,C9,Repo,\nB1,C19,Other,\n"
                                        "B1,C29,TOTAL,=SUM(C8:C9)+C19\nF1,C29,Else,\n"),
            source("bank", "logic", "Report,Cell,system_field,rule\nB1,C8,GL.cash_bal,Sum of till and vault\n")]

    def text(self, question):
        rows = cell_evidence(question, self.sources)
        return rows[0]["text"] if rows else ""

    def test_formula_inputs_and_dependents(self):
        text = self.text("What is the logic of cell C29 in report B1?")
        for part in ("=SUM(C8:C9)+C19", "- C8: Cash", "- C9: Repo", "- C19: Other"):
            self.assertIn(part, text)
        self.assertIn("Used by: C29 TOTAL", self.text("How is B1!C8 used?"))

    def test_another_dataset_adds_its_own_logic(self):
        text = self.text("explain B1!C8")
        self.assertIn("From bank/logic:\n  - system_field: GL.cash_bal\n  - rule: Sum of till and vault", text)
        self.assertIn("From rules/formulas", text)

    def test_report_is_asked_for_when_ambiguous(self):
        self.assertIn("exists in 2 reports: B1, F1", self.text("explain cell C29"))

    def test_only_cell_questions_trigger(self):
        self.assertEqual(self.text("What is in report B1?"), "")
        self.assertEqual(asked("What is Appendix B1 about?", {"B1"}), ([], []))
        self.assertEqual(self.text("What is cell Z999 of report B1?"), "")

    def test_references(self):
        refs = formula_refs("=SUM($C$8:C18)+Sheet2!D4+E5")
        self.assertTrue(mentions(refs, "C10"))
        self.assertTrue(mentions(refs, "E5"))
        self.assertFalse(mentions(refs, "D4"))


if __name__ == "__main__":
    unittest.main()
