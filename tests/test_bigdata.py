import tempfile
import unittest
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from rag_core.bigdata.routing import BOTH, NARRATE, SQL, route
from rag_core.bigdata.source import BigSource
from rag_core.bigdata.store import connect, glossary_for, prepare
from rag_core.bigdata.text2sql import SqlResult, ask, check, extract_sql, split_text, without_repeated_rows

ORDERS = pd.DataFrame({"region": ["APAC", "APAC", "EMEA"], "value": [10, 20, 5]})


class Folder(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def write_csv(self, rows=3, name="orders.csv"):
        path = self.root / name
        ORDERS.iloc[:rows].to_csv(path, index=False)
        return path


class RoutingTests(Folder):
    def test_small_tables_are_narrated_and_queryable(self):
        self.assertEqual(route(self.write_csv()), BOTH)

    def test_files_over_the_limit_go_to_sql(self):
        self.assertEqual(route(self.write_csv(), limit=2), SQL)

    def test_parquet_is_always_sql(self):
        path = self.root / "t.parquet"
        ORDERS.to_parquet(path)
        self.assertEqual(route(path), SQL)

    def test_a_small_xml_is_narrated_and_a_big_one_is_sql(self):
        path = self.root / "s.xml"
        path.write_text("<a>\n<b>1</b>\n<b>2</b>\n</a>\n")
        self.assertEqual(route(path), NARRATE)
        self.assertEqual(route(path, limit=2), SQL)

    def test_other_files_are_narrated(self):
        path = self.root / "n.md"
        path.write_text("# hi")
        self.assertEqual(route(path), NARRATE)


class StoreTests(Folder):
    def test_a_workbook_becomes_one_table_per_populated_sheet(self):
        book = Workbook()
        book.active.title = "Sales Q1"
        book.active.append(["region", "value"])
        book.active.append(["APAC", 5])
        book.create_sheet("Empty")
        path = self.root / "book.xlsx"
        book.save(path)
        tables = prepare(path, self.root / "out")
        self.assertEqual([t.name for t in tables], ["book_sales_q1"])
        self.assertEqual(connect(tables).execute('SELECT value FROM "book_sales_q1"').fetchone()[0], 5)

    def test_xml_leaves_stream_to_rows(self):
        path = self.root / "s.xml"
        path.write_text("<r><g><c>5</c></g><g><c>7</c></g></r>")
        table = prepare(path, self.root / "out")[0]
        total = connect([table]).execute(f'SELECT count(*) FROM "{table.name}" WHERE element = \'c\'').fetchone()[0]
        self.assertEqual(total, 2)

    def test_glossary_is_found_next_to_the_file(self):
        path = self.write_csv()
        (self.root / "orders.glossary.md").write_text("value: US dollars")
        self.assertEqual(glossary_for(path), "value: US dollars")

    def test_an_unsupported_file_says_what_is_supported(self):
        with self.assertRaisesRegex(ValueError, "Supported"):
            prepare(self.root / "x.docx", self.root / "out")


class Text2SqlTests(Folder):
    def setUp(self):
        super().setUp()
        self.tables = prepare(self.write_csv(), self.root / "out")
        self.db = connect(self.tables)

    def test_the_query_is_taken_from_a_fenced_block(self):
        self.assertEqual(extract_sql("Here:\n```sql\nSELECT 1;\n```"), "SELECT 1")

    def test_only_a_single_read_query_passes_the_check(self):
        for bad in ["DROP TABLE orders", "SELECT 1; SELECT 2", "SELECT * FROM read_csv('/etc/passwd')",
                    "WITH x AS (SELECT 1) INSERT INTO t SELECT * FROM x", ""]:
            with self.assertRaises(ValueError, msg=bad):
                check(bad)
        self.assertEqual(check("SELECT 'drop' AS word"), "SELECT 'drop' AS word")

    def test_a_good_answer_returns_rows(self):
        result = ask("total?", self.db, ["orders"], lambda p: '```sql\nSELECT sum(value) AS total FROM "orders"\n```')
        self.assertEqual((result.columns, result.rows, result.error), (["total"], [(35,)], ""))
        self.assertIn("| total |", result.as_text())

    def test_a_failed_query_is_retried_with_the_error(self):
        prompts = []

        def model(prompt):
            prompts.append(prompt)
            return "SELECT nope FROM orders" if len(prompts) == 1 else 'SELECT count(*) FROM "orders"'

        result = ask("how many?", self.db, ["orders"], model)
        self.assertEqual(result.rows, [(3,)])
        self.assertIn("It failed with", prompts[1])

    def test_a_query_that_never_works_reports_the_error_instead_of_raising(self):
        result = ask("x", self.db, ["orders"], lambda p: "DROP TABLE orders")
        self.assertTrue(result.error)

    def test_the_prompt_carries_schema_and_glossary(self):
        seen = []
        ask("q", self.db, ["orders"], lambda p: seen.append(p) or 'SELECT 1', glossary="value: US dollars")
        self.assertIn('Table "orders" (3 rows)', seen[0])
        self.assertIn("value: US dollars", seen[0])


class SourceTests(Folder):
    def member(self):
        path = self.write_csv()
        tables = prepare(path, self.root / "out")
        return {"label": "orders.csv", "path": str(path), "glossary": "region: sales area",
                "tables": [t.__dict__ for t in tables]}

    def test_relevance_uses_column_and_glossary_words(self):
        source = BigSource(self.member())
        self.assertTrue(source.relevant("What was the total value by region?"))
        self.assertFalse(source.relevant("Who wrote the policy?"))

    def test_evidence_is_a_sql_row_with_the_query_attached(self):
        row = BigSource(self.member()).evidence("total?", lambda p: 'SELECT sum(value) AS total FROM "orders"')[0]
        self.assertEqual(row["metadata"]["operation"], "sql")
        self.assertIn("35", row["text"])
        self.assertEqual(row["source_file"], "orders.csv")
        self.assertTrue(row["evidence_id"].startswith("E"))  # the Ask page keys approval on this
        self.assertEqual(row["location"], "orders.csv::sql")

    def test_no_result_means_no_evidence(self):
        self.assertEqual(BigSource(self.member()).evidence("x", lambda p: "SELECT 1 WHERE false"), [])


class SplitText(unittest.TestCase):
    def test_round_trip_of_a_result(self):
        result = SqlResult("SELECT region, total FROM t", ["region", "total"], [("APAC", 30), ("EMEA", 5)])
        sql, rows, note = split_text(result.as_text())
        self.assertEqual(sql, "SELECT region, total FROM t")
        self.assertEqual(rows, [{"region": "APAC", "total": "30"}, {"region": "EMEA", "total": "5"}])
        self.assertEqual(note, "")

    def test_repeated_table_is_dropped_but_other_tables_stay(self):
        shown = SqlResult("SELECT 1", ["region", "total"], [("APAC", 30), ("EMEA", 5)]).as_text()
        copy = "| Region | Total |\n| --- | --- |\n| APAC | 30 |\n| EMEA | 5 |"
        other = "| Region | Share |\n| --- | --- |\n| APAC | 86% |"
        out = without_repeated_rows(f"Totals:\n{copy}\nNote.\n\n{other}", [shown])
        self.assertNotIn("| 30 |", out)
        self.assertIn("86%", out)
        self.assertIn("Totals:", out)
        self.assertEqual(without_repeated_rows(copy, []), copy)

    def test_empty_and_foreign_text(self):
        self.assertEqual(split_text(SqlResult("SELECT 1", ["a"], []).as_text()), ("SELECT 1", [], ""))
        self.assertIsNone(split_text("Some other passage"))


class MultiLineSql(unittest.TestCase):
    def test_the_whole_query_is_shown_not_just_its_first_line(self):
        sql = "SELECT sum(v) AS total\nFROM t\nWHERE quarter = 'Q2'"
        self.assertEqual(split_text(SqlResult(sql, ["total"], [(5,)]).as_text())[:2], (sql, [{"total": "5"}]))
        self.assertEqual(split_text(SqlResult(sql, ["total"], []).as_text()), (sql, [], ""))


if __name__ == "__main__":
    unittest.main()
