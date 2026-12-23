"""The glossary's example queries are what the SQL writer copies, so each must run and give the right figures."""

import re
import unittest
from pathlib import Path

import duckdb

from rag_core.bigdata.store import BigTable
from rag_core.bigdata.source import BigSource
from rag_core.bigdata.text2sql import ask, run

REFERENCE = Path(__file__).resolve().parents[1] / "data" / "mas610" / "reference"


class Glossary(unittest.TestCase):
    def setUp(self):
        self.db = duckdb.connect()
        self.addCleanup(self.db.close)
        for name in ("report_overview", "taxonomy", "template_formulas"):
            self.db.execute(f"CREATE VIEW {name} AS SELECT * FROM '{(REFERENCE / f'{name}.parquet').as_posix()}'")
        text = (REFERENCE / "glossary.md").read_text()
        self.examples = [s.strip() for s in re.findall(r"```sql\n(.*?)```", text, re.S)]

    def test_every_example_runs_and_fits(self):
        for sql in self.examples:
            result = run(self.db, sql)
            self.assertTrue(result.rows and not result.truncated, sql)

    def test_workload_counts_forms_not_report_codes(self):
        sql = next(s for s in self.examples if "submissions_in_a_quarter" in s)
        rows = {r[0]: r[1:] for r in run(self.db, sql).rows}
        self.assertEqual(rows["Monthly"], (40, 26, 12857, 120, 38571))
        self.assertEqual(rows["Quarterly"], (30, 22, 7096, 30, 7096))
        self.assertEqual(rows["Annual"][3:], (None, None))

    def test_model_can_decline_and_no_query_is_run(self):
        result = ask("When is it due?", self.db, ["report_overview"], lambda prompt: "NONE")
        self.assertEqual((result.sql, result.rows, result.error), ("", [], ""))

    def test_a_query_that_reads_no_table_is_dropped(self):
        result = ask("When is it due?", self.db, ["report_overview"], lambda prompt: "SELECT '30th' AS deadline")
        self.assertEqual((result.sql, result.rows), ("", []))

    def test_joined_evidence_has_a_short_label_naming_the_tables_used(self):
        tables = [vars(BigTable(n, str(REFERENCE / f"{n}.parquet"), str(REFERENCE))) for n in ("taxonomy", "report_overview")]
        source = BigSource({"label": "a/very + long/label", "path": str(REFERENCE / "taxonomy.parquet"), "tables": tables})
        row = source.evidence("q", lambda prompt: "SELECT count(*) FROM report_overview")[0]
        self.assertEqual(row["location"], "Data tables report_overview::sql")


if __name__ == "__main__":
    unittest.main()
