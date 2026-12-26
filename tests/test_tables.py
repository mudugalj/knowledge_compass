"""Files as DuckDB tables, text-to-SQL and its guards, joins, and exact cell lookup."""

import csv
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

import duckdb
from openpyxl import Workbook

from rag.config import ROOT
from rag.tables import (CUT_OFF, BigSource, BigTable, ask, asked, cell_evidence, check, connect, count_rows, extract_sql,
                        formula_refs, glossary_for, mentions, prepare, run_sql)

REFERENCE = ROOT / "data" / "mas610" / "reference"


class Folder(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def write_csv(self, name="orders.csv"):
        path = self.root / name
        path.write_text("region,value\nAPAC,10\nAPAC,20\nEMEA,5\n")
        return path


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

    def test_json_records_and_tab_separated_files_are_tables(self):
        records = self.root / "r.json"
        records.write_text(json.dumps([{"a": 1}, {"a": 2}]))
        tabs = self.root / "t.tsv"
        tabs.write_text("a\tb\n1\t2\n")
        db = connect(prepare(records, self.root / "out") + prepare(tabs, self.root / "out"))
        self.assertEqual(db.execute("SELECT sum(a) FROM r").fetchone()[0], 3)
        self.assertEqual(db.execute("SELECT b FROM t").fetchone()[0], 2)

    def test_a_file_that_is_not_a_table_is_a_clear_error(self):
        path = self.root / "bad.json"
        path.write_text("{not json")
        with self.assertRaisesRegex(ValueError, "bad.json"):
            prepare(path, self.root / "out")

    def test_rows_are_counted_without_loading(self):
        self.assertEqual(count_rows(self.write_csv()), 4)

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
        self.assertTrue(row["evidence_id"].startswith("E"))  # the review step keys approval on this
        self.assertEqual(row["location"], "orders.csv::sql")

    def test_no_result_means_no_evidence(self):
        self.assertEqual(BigSource(self.member()).evidence("x", lambda p: "SELECT 1 WHERE false"), [])


def write_rows(path: Path, rows: list[list]) -> Path:
    with path.open("w", newline="") as stream:
        csv.writer(stream).writerows(rows)
    return path


class JoinedSources(Folder):
    def test_one_query_can_join_two_files(self):
        folder = self.root
        a = write_rows(folder / "incidents.csv", [["ticket_id", "related_change"], ["INC1", "CHG9"], ["INC2", ""]])
        b = write_rows(folder / "changes.csv", [["related_change", "raised_by"], ["CHG9", "Mei"]])
        first = BigSource({"label": "incidents.csv", "path": str(a), "tables": [vars(BigTable("incidents", str(a), str(a)))],
                           "glossary": "related_change is the change request id"})
        second = BigSource({"label": "changes.csv", "path": str(b), "tables": [vars(BigTable("changes", str(b), str(b)))],
                            "glossary": "related_change is the change request id"})
        self.assertEqual(first.columns() & second.columns(), {"related_change"})
        joined = BigSource.joined([first, second])
        self.assertEqual(joined.glossary.count("change request id"), 1)  # a shared glossary appears once
        db = connect(joined.tables)
        row = db.execute("select i.ticket_id, c.raised_by from incidents i join changes c using (related_change)").fetchall()
        self.assertEqual(row, [("INC1", "Mei")])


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


class Completeness(unittest.TestCase):
    def setUp(self):
        self.db = duckdb.connect()
        self.addCleanup(self.db.close)

    def test_the_models_own_limit_cannot_hide_dropped_rows(self):
        result = run_sql(self.db, "SELECT * FROM range(65) LIMIT 50")
        self.assertEqual((len(result.rows), result.truncated), (50, True))
        self.assertIn(CUT_OFF, result.as_text())

    def test_a_smaller_limit_is_kept(self):
        result = run_sql(self.db, "SELECT * FROM range(65) LIMIT 5")
        self.assertEqual((len(result.rows), result.truncated), (5, False))

    def test_a_semicolon_is_only_refused_outside_quotes(self):
        self.assertEqual(run_sql(self.db, "SELECT string_split('a;b', ';')").rows[0][0], ["a", "b"])
        with self.assertRaises(ValueError):
            run_sql(self.db, "SELECT ';'; SELECT 2")

    def test_mas610_loans_and_advances_reports_and_dimensions(self):
        glossary = (REFERENCE / "glossary.md").read_text()
        sql = next(s for s in re.findall(r"```sql\n(.*?)```", glossary, re.S) if "loans" in s)
        self.db.execute(f"CREATE VIEW taxonomy AS SELECT * FROM '{(REFERENCE / 'taxonomy.parquet').as_posix()}'")
        result = run_sql(self.db, sql.strip())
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


class SampleGlossary(unittest.TestCase):
    def setUp(self):
        self.db = duckdb.connect()
        self.addCleanup(self.db.close)
        for name in ("report_overview", "taxonomy", "template_formulas"):
            self.db.execute(f"CREATE VIEW {name} AS SELECT * FROM '{(REFERENCE / f'{name}.parquet').as_posix()}'")
        text = (REFERENCE / "glossary.md").read_text()
        self.examples = [s.strip() for s in re.findall(r"```sql\n(.*?)```", text, re.S)]

    def test_every_example_runs_and_fits(self):
        for sql in self.examples:
            result = run_sql(self.db, sql)
            self.assertTrue(result.rows and not result.truncated, sql)

    def test_workload_counts_forms_not_report_codes(self):
        sql = next(s for s in self.examples if "submissions_in_a_quarter" in s)
        rows = {r[0]: r[1:] for r in run_sql(self.db, sql).rows}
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
