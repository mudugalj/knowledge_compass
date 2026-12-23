"""The specification: facts come from code, and uncited narrative is reported."""

from pathlib import Path
import unittest
from unittest.mock import patch

from types import SimpleNamespace

from rag_core.agent.harness import Agent, route
from rag_core.spec import SECTIONS, coverage, data_map, format_sections, logic, parse_sections, scope_of, sections_of, subject, table
from rag_core.lineage.sqltree import analyse


class Spec(unittest.TestCase):
    def test_the_term_is_what_remains_after_the_request_words(self):
        for question in ("write the spec for loans and advances logic", "Can you create a detailed specification of "
                         "loans and advances with lineage?", "spec for loans and advances"):
            self.assertEqual(subject(question), "loans and advances")

    def test_a_spec_request_goes_to_the_writer_alone(self):
        lead = Agent("Lead", ("W",), "", ("search_documents",), "")
        writer = Agent("Writer", ("W",), "", ("write_spec",), "", ("spec",), "assistant")
        way = route("write the spec and SQL for loans", lead, [writer], ["x_col1"])
        self.assertEqual((way.spec, way.ask_primary, way.lineage), (writer, False, None))
        asked = route("What does the spec say about deadlines?", lead, [writer])  # a question, not a request
        self.assertEqual((asked.spec, asked.ask_primary, asked.invoked), (None, True, ()))

    def test_tables_are_complete_and_shortening_is_reported(self):
        rows = [{"report": "B1", "cell": f"C{i}", "row_label": f"Loans and advances {i}", "section": "A",
                 "dimensions_readable": "Currency: SGD", "rule_ids": "R1"} for i in range(20)]
        parts, gaps = coverage("loans and advances", {"taxonomy": rows, "reports": [], "formulas": []})
        self.assertIn("**20 cells** in **1 reports**", parts[0])
        self.assertTrue(any("shortened" in g for g in gaps))
        self.assertIn("a\\|b", table(["x"], [["a|b"]]))

    def test_the_owner_can_change_the_written_sections(self):
        self.assertEqual(len(sections_of({})), len(SECTIONS))
        mine = parse_sections("Controls | {t} controls; {t} checks | the controls\n")
        self.assertEqual(sections_of({"sections": mine}), [("Controls", ("{t} controls", "{t} checks"), "the controls")])
        self.assertEqual(parse_sections(format_sections({"sections": mine})), mine)
        with self.assertRaises(ValueError):
            parse_sections("only a heading")

    def test_country_scope_ignores_the_currency(self):
        self.assertEqual(scope_of({"dimensions_readable": "OtherCurrencies: Singapore Dollar"}), "Not stated")
        self.assertEqual(scope_of({"dimensions_readable": "Residency: Non - Resident"}), "Non-resident / outside Singapore")
        self.assertEqual(scope_of({"row_label": "Singapore"}), "Singapore specific")
        self.assertEqual(scope_of({"report_name": "Exposures by Country/Jurisdiction"}), "By country or jurisdiction")

    def test_columns_are_tied_to_their_tables(self):
        sql = "SELECT sum(a.amt) AS x FROM stg.loan a JOIN stg.cust c ON a.id = c.id WHERE c.cty <> 'SG'"
        rows = data_map({"level": "L0", "sql": sql, "analysis": analyse(sql)})
        self.assertIn(["L0", "stg.loan", "amt", "measure: sum"], rows)
        self.assertIn(["L0", "stg.cust", "cty", "filter: is not 'SG'"], rows)

    def test_a_with_step_is_traced_to_its_table(self):
        sql = "WITH x AS (SELECT id, amt FROM int.accounts WHERE s = 'A') SELECT sum(x.amt) AS t FROM x"
        self.assertIn(["L1", "int.accounts", "amt", "measure: sum"], data_map({"level": "L1", "sql": sql, "analysis": analyse(sql)}))

    def test_cells_with_the_same_query_shape_are_explained_once(self):
        cells = [{"cell_id": f"r_{ccy}_LA_x_col1", "product_family": "LA", "currency": ccy} for ccy in ("EUR", "USD")]
        sql = [{"cell_id": c["cell_id"], "level": "L0", "sql": f"SELECT sum(a) AS col1 FROM t WHERE ccy = '{c['currency']}'"}
               for c in cells]
        with patch("rag_core.spec.lineage_tables", return_value={"lineage_cells": cells, "lineage_sql": sql}):
            parts, _ = logic("loans and advances", "spec", SimpleNamespace(big=[]),
                             {"synonyms": {"loans and advances": "LA"}}, lambda p, s: "L0 ok")
        self.assertIn("2 cells match, with 1 distinct query pattern(s).", parts[1])


if __name__ == "__main__":
    unittest.main()
