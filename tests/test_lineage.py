"""Made-up lineage data only: the loader, the SQL reader and the trace."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rag_core.agent.harness import impact_evidence
from rag_core.bigdata.source import BigSource
from rag_core.collection import RAGCollection
from rag_core.bigdata.store import BigTable
from rag_core.lineage.load import parse, write
from rag_core.lineage.sqltree import analyse
from rag_core.lineage.explain import explain
from rag_core.lineage.trace import tables, trace

SQL = ("WITH base AS (SELECT cpty, amt FROM mart.loans WHERE country <> 'SG') "
       "SELECT sum(b.amt) AS col14 FROM base b LEFT JOIN dim.party p ON b.cpty = p.id "
       "WHERE p.kind = 'CORPORATE' GROUP BY b.cpty")


def cell(name, **extra):
    return {"cell_id": name, "row_code": "Row_LA_ALT-CTY", "col_code": "col14", "product_famil": "LA",
            "counterparty_filter": "CORPORATE", "L4_SQL": "SELECT col14 FROM rpt.cells",
            "queries": {"L0_SQL": SQL}, **extra}


DATA = {"Total Cells": 3, "product_family_counts": {"LA": [cell("Rp_Anx1_EUR_LA_ALT_CTY_Col14"),
                                                          cell("Rp_Anx1_USD_LA_ALT_CTY_Col14")]}}


class Loading(unittest.TestCase):
    def test_cells_sql_and_name_parts(self):
        cells, sql, notes = parse(DATA)
        self.assertEqual((len(cells), len(sql)), (2, 4))
        first = cells[0]
        self.assertEqual([first[k] for k in ("report", "currency", "country", "product_family")],
                         ["Rp_Anx1", "EUR", "ALT_CTY", "LA"])
        self.assertTrue(any("says 3 total cells" in n for n in notes))

    def test_cells_keyed_by_name_and_missing_details_are_reported(self):
        cells, _, notes = parse({"LA": ["a_EUR_LA_SG_col1", "a_EUR_LA_SG_col2"],
                                 "detail": {"a_EUR_LA_SG_col1": {"l0sql": "SELECT 1"}}})
        self.assertEqual([c["cell_id"] for c in cells], ["a_EUR_LA_SG_col1"])
        self.assertTrue(any("no details" in n for n in notes))


class Reading(unittest.TestCase):
    def test_sources_joins_filters_and_grouping(self):
        found = analyse(SQL)
        self.assertEqual(found["reads"], ["mart.loans", "dim.party"])
        self.assertEqual(found["steps"], ["base"])
        self.assertIn("(country != 'SG')", found["filters"])
        self.assertTrue(found["joins"][0].startswith("LEFT JOIN party ON"))
        self.assertEqual(found["group_by"], ["b.cpty"])

    def test_unreadable_sql_is_reported_not_raised(self):
        self.assertFalse(analyse("SELECT TOP 5 [a] FROM")["ok"])


class Tracing(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        write(DATA, folder)
        self.source = source = BigSource({"path": str(folder), "label": "lineage", "tables": [
            vars(BigTable(n, str(folder / f"{n}.parquet"), str(folder / f"{n}.parquet")))
            for n in ("lineage_cells", "lineage_sql")]})
        self.data = tables(type("Collection", (), {"big": [source]})())

    def test_cell_name_gives_levels_in_report_to_mart_order(self):
        result = trace("trace Rp_Anx1_EUR_LA_ALT_CTY_Col14", self.data)
        self.assertEqual([x["level"] for x in result["levels"]], ["L4", "L0"])
        self.assertIn("not written in L4", result["checks"][0])

    def test_words_narrow_the_cells(self):
        words = {"loans and advances": "LA"}
        self.assertEqual(trace("lineage for loans and advances column 14", self.data, words)["kind"], "choose")
        one = trace("SQL for loans and advances in EUR col14", self.data, words)
        self.assertEqual(one["cell"]["cell_id"], "Rp_Anx1_EUR_LA_ALT_CTY_Col14")
        self.assertEqual(trace("trace something", self.data)["kind"], "none")

    def test_model_driven_tools_skip_lineage_tables(self):
        self.assertTrue(self.source.private)
        collection = type("Collection", (), {"big": [self.source], "pipelines": []})()
        self.assertEqual(impact_evidence("Row_LA_DYN", collection), [])
        model = type("Model", (), {"complete": staticmethod(lambda prompt: self.fail("lineage sent to a model"))})()
        collection.generator = model
        self.assertEqual(RAGCollection.sql_evidence(collection, "lineage cells sql LA"), [])

    def test_a_level_the_model_drops_is_retried_then_reported(self):
        result, asked = trace("trace Rp_Anx1_EUR_LA_ALT_CTY_Col14", self.data), []
        text = explain("why?", result, lambda p, s: asked.append(p) or "only L4")
        self.assertEqual(len(asked), 2)
        self.assertIn("leaves out L0", text)

    def test_summed_columns_are_listed_by_code(self):
        checks = " ".join(trace("trace Rp_Anx1_EUR_LA_ALT_CTY_Col14", self.data)["checks"])
        self.assertIn("Summed at each level", checks)

    def test_the_model_gets_parsed_facts_from_staging_upwards(self):
        seen = []
        explain("why?", trace("trace Rp_Anx1_EUR_LA_ALT_CTY_Col14", self.data), lambda p, s: seen.append(p) or "ok")
        self.assertLess(seen[0].index("Level L0"), seen[0].index("Level L4"))
        self.assertIn("mart.loans", seen[0])

if __name__ == "__main__":
    unittest.main()
