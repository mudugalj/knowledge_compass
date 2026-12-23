"""A cut-off query must be visible and must not be judged complete. Plus the MAS610 Loans and Advances case."""

import re
import unittest
from pathlib import Path

import duckdb

from rag_core.bigdata.source import BigSource
from rag_core.bigdata.text2sql import CUT_OFF, run
from rag_core.judging.llm_as_judge import flag_cut_off

REFERENCE = Path(__file__).resolve().parents[1] / "data" / "mas610" / "reference"
SCORE = {"overall": "supported", "correctness": 5, "groundedness": 5, "citation_support": 5,
         "correction_required": False, "likely_issue": "none", "rationale": "All rows match.", "reasons": {}}


class Completeness(unittest.TestCase):
    def setUp(self):
        self.db = duckdb.connect()
        self.addCleanup(self.db.close)

    def test_the_models_own_limit_cannot_hide_dropped_rows(self):
        result = run(self.db, "SELECT * FROM range(65) LIMIT 50")
        self.assertEqual((len(result.rows), result.truncated), (50, True))
        self.assertIn(CUT_OFF, result.as_text())

    def test_a_smaller_limit_is_kept(self):
        result = run(self.db, "SELECT * FROM range(65) LIMIT 5")
        self.assertEqual((len(result.rows), result.truncated), (5, False))

    def test_a_semicolon_is_only_refused_outside_quotes(self):
        self.assertEqual(run(self.db, "SELECT string_split('a;b', ';')").rows[0][0], ["a", "b"])
        with self.assertRaises(ValueError):
            run(self.db, "SELECT ';'; SELECT 2")

    def test_judge_cannot_pass_a_cut_off_result(self):
        score = flag_cut_off(dict(SCORE), [{"text": "SQL: q\\n" + CUT_OFF}])
        self.assertEqual((score["overall"], score["correctness"], score["correction_required"]),
                         ("partly_supported", 3, True))
        self.assertEqual(flag_cut_off(dict(SCORE), [{"text": "all rows"}]), SCORE)

    def test_mas610_loans_and_advances_reports_and_dimensions(self):
        glossary = (REFERENCE / "glossary.md").read_text()
        sql = next(s for s in re.findall(r"```sql\n(.*?)```", glossary, re.S) if "loans" in s)
        self.db.execute(f"CREATE VIEW taxonomy AS SELECT * FROM '{(REFERENCE / 'taxonomy.parquet').as_posix()}'")
        result = run(self.db, sql.strip())
        self.assertFalse(result.truncated)
        self.assertEqual({row[0]: row[1] for row in result.rows}, {
            "Bk_Assetcontinitemco": 252, "Bk_Assconcomloc": 192, "Bk_OtherCurrencies": 192, "Bk_Days": 60,
            "Bk_Sfp_Assets": 14, "Bk_FairValueHierarchy": 7, "Bk_Assettype": 1, "Bk_AssetsPledged": 1})
        reports = {report for row in result.rows for report in row[2].split(", ")}
        self.assertEqual(reports, {"B1", "B1_2", "B3_6", "D1", "D2_I", "D2_II", "E_1", "E_3_I_II", "G1_1"})

    def test_edited_glossary_applies_without_rebuilding_the_dataset(self):
        member = {"label": "taxonomy.parquet", "path": str(REFERENCE / "taxonomy.parquet"), "tables": [],
                  "glossary": "stale copy"}
        self.assertIn("Loans and Advances", BigSource(member).glossary)


if __name__ == "__main__":
    unittest.main()
