"""The MAS610 knowledge layer pilot: B2_2_I!J9, fixed deposits of resident natural persons, all currencies.

The nine tests of docs/MAS610_CELL_AGENT.md section 5 (brief section 8 plus the Dec 2024 FAQ case), then find_cell,
get_definition, lineage and masking. Data is synthetic ([EXAMPLE]); no model is loaded.
"""

import json
from pathlib import Path
import shutil
import unittest
from tempfile import TemporaryDirectory

from rag_core import tracing
from rag_core.knowledge import (FxRateMissing, KnowledgeError, MetricNotCertified, find_cell, get_cell_value,
                                get_definition, get_lineage, verify)
from rag_core.knowledge.common import KL, METRICS, ONTOLOGY, ROOT, SYNTHETIC, read_yaml
from rag_core.knowledge.tools import (find_cell_tool, get_cell_value_tool, get_definition_tool, get_lineage_tool,
                                      run_tool)

DATE = "2025-01-31"
WRONG = "deposit_balance_sgd_thousand__nationality_as_residency"


def copy_data(root: Path) -> Path:
    target = root / "synthetic"
    shutil.copytree(SYNTHETIC, target)
    return target


class PilotValues(unittest.TestCase):
    """Section 5 of the design: the figures, computed by DuckDB from the registered metric."""

    def value(self, cell, **kwargs):
        return get_cell_value(cell, DATE, **kwargs)

    def test_1_pilot_cell_all_currencies_is_76(self):
        result = self.value("B2_2_I!J9")
        self.assertEqual(result["value"], 76)
        self.assertEqual(result["contributing_records"], 2)
        self.assertIn("SUM(d.balance * fx.rate_to_sgd) / 1000", result["sql"])
        self.assertIn("c.residency = 'RESIDENT'", result["sql_display"])
        self.assertEqual(result["metric_status"], "draft")
        self.assertFalse(result["certified"])
        self.assertTrue(any("synthetic" in w for w in result["warnings"]))

    def test_2_singapore_dollar_table_is_50(self):
        result = self.value("B2_2_I!J20")
        self.assertEqual(result["value"], 50)
        self.assertIn("d.currency = 'SGD'", result["sql_display"])

    def test_3_savings_resident_natural_persons_is_10(self):
        self.assertEqual(self.value("B2_2_I!J10")["value"], 10)

    def test_4_fixed_non_resident_natural_persons_is_100(self):
        # In the non-resident tables natural persons are column H, not J.
        self.assertEqual(self.value("B2_2_I!H30")["value"], 100)

    def test_5_fixed_resident_non_financial_corporates_is_500(self):
        self.assertEqual(self.value("B2_2_I!H9")["value"], 500)

    def test_6_nationality_used_as_residency_is_caught(self):
        wrong = verify("B2_2_I!J9", DATE, metric=WRONG)
        self.assertEqual(wrong["value"], 50)            # Raj (Indian citizen, resident) drops out
        self.assertEqual(wrong["expected"], 76)
        self.assertFalse(wrong["matches"])              # the wrong variant does not match the agreed figure
        self.assertTrue(wrong["known_wrong"])
        right = verify("B2_2_I!J9", DATE)
        self.assertTrue(right["matches"])

    def test_7_missing_fx_rate_raises(self):
        data = copy_data(Path(self.enterContext(TemporaryDirectory())))
        rates = data / "fx_rates.csv"
        rates.write_text("\n".join(l for l in rates.read_text().splitlines() if not l.startswith("USD")) + "\n")
        with self.assertRaises(FxRateMissing) as caught:
            get_cell_value("B2_2_I!J9", DATE, data_dir=data)
        self.assertIn("D2", str(caught.exception))
        with self.assertRaises(FxRateMissing):  # lineage never shows a partial picture either
            get_lineage("B2_2_I!J9", DATE, data_dir=data)
        # Without the SGD row of rate 1 the join would drop SGD deposits: also an error.
        rates.write_text("currency,rate_date,rate_to_sgd\nUSD,2025-01-31,1.30\n")
        with self.assertRaises(FxRateMissing):
            get_cell_value("B2_2_I!J9", DATE, data_dir=data)

    def test_8_missing_residency_goes_to_exception_list(self):
        data = copy_data(Path(self.enterContext(TemporaryDirectory())))
        customers = data / "customers.csv"
        customers.write_text(customers.read_text().replace("C2,Raj,NATURAL_PERSON,RESIDENT,", "C2,Raj,NATURAL_PERSON,,"))
        result = get_cell_value("B2_2_I!J9", DATE, data_dir=data)
        self.assertEqual(result["value"], 50)           # not defaulted to resident or non-resident
        self.assertEqual([(e["deposit_id"], e["customer_id"], e["reason"]) for e in result["exceptions"]],
                         [("D2", "C2", "residency missing")])
        self.assertFalse(result["complete"])
        self.assertTrue(any("exception list" in w for w in result["warnings"]))
        self.assertEqual(get_cell_value("B2_2_I!H30", DATE, data_dir=data)["value"], 100)  # nor counted as non-resident

    def test_9_works_in_singapore_lives_in_johor_is_non_resident(self):
        lineage = get_lineage("B2_2_I!J9", DATE, mask=False)
        self.assertNotIn("C5", [c["customer_id"] for c in lineage["contributors"]])
        self.assertEqual(self.value("B2_2_I!J10")["value"], 10)   # would be 40 if place of work decided residency
        johor = get_lineage("B2_2_I!H31", DATE, mask=False)
        self.assertEqual(johor["value"], 30)
        self.assertEqual([c["customer"] for c in johor["contributors"]], ["Siti"])

    def test_expected_file_agrees_with_every_cell(self):
        for cell, target in read_yaml(SYNTHETIC / "expected.yaml")["cells"].items():
            with self.subTest(cell=cell):
                result = verify(cell, DATE)
                self.assertTrue(result["matches"], (cell, result["value"], target["value"]))
                lineage = get_lineage(cell, DATE)
                self.assertEqual(sorted(c["deposit_id"] for c in lineage["contributors"]), sorted(target["deposits"]))


class Guards(unittest.TestCase):
    def test_uncertified_metric_refused_on_real_data(self):
        data = copy_data(Path(self.enterContext(TemporaryDirectory())))
        manifest = data / "manifest.yaml"
        manifest.write_text(manifest.read_text().replace("synthetic: true", "synthetic: false"))
        with self.assertRaises(MetricNotCertified):
            get_cell_value("B2_2_I!J9", DATE, data_dir=data)

    def test_unmapped_column_is_a_todo_not_a_guess(self):
        with self.assertRaises(KnowledgeError) as caught:
            get_cell_value("B2_2_I!G9", DATE)  # of which: Singapore Statutory Boards
        self.assertIn("TODO", str(caught.exception))

    def test_of_which_citizens_uses_nationality_only_there(self):
        result = get_cell_value("B2_2_I!K9", DATE)
        self.assertEqual(result["value"], 50)           # Mei only; Raj is resident but not a citizen
        self.assertIn("c.nationality = 'SG'", result["sql_display"])
        self.assertIn("c.residency = 'RESIDENT'", result["sql_display"])

    def test_no_free_form_sql(self):
        with self.assertRaises(KnowledgeError):
            get_cell_value("B2_2_I!J9", DATE, metric="SELECT 1")


class FindCell(unittest.TestCase):
    def assertFound(self, result, cell):
        self.assertEqual(result["status"], "found", result["message"])
        self.assertEqual(result["cell"]["cell_id"], cell)

    def test_pilot_resolves_from_forgiving_labels(self):
        for form in ("Appendix B2 Annex 2 Part I", "Annex 2 Part I", "B2 Annex 2", "b2 annex 2 part i", "B2_2_I"):
            with self.subTest(form=form):
                result = find_cell(form, "fixed", "natural persons", "Residents in Singapore, all currencies")
                self.assertFound(result, "B2_2_I!J9")
                self.assertEqual(result["cell"]["xml_element"], "B2_2_I_NatPersons_Amount")
                self.assertEqual(result["cell"]["data_type"], "Bk_Number 19 - 9")
        self.assertFound(find_cell("B2 Annex 2", "Fixed deposits", "Natural persons", "residents all currencies"),
                         "B2_2_I!J9")

    def test_singapore_dollar_table(self):
        result = find_cell("B2 Annex 2", "fixed", "natural persons", "Residents in Singapore, Singapore dollar")
        self.assertFound(result, "B2_2_I!J20")
        self.assertEqual(result["cell"]["xml_element"], "B2_2_I_NatPersons_Amount")

    def test_by_address_and_alias(self):
        self.assertFound(find_cell(address="B2_2_I J9"), "B2_2_I!J9")
        self.assertFound(find_cell(address="b2_2_i!j20"), "B2_2_I!J20")
        self.assertFound(find_cell(query="B2_A2_P1.RES.ALL.FIXED.NATURAL_PERSON"), "B2_2_I!J9")
        self.assertEqual(find_cell(address="B2_2_I Z99")["status"], "not_found")

    def test_free_text(self):
        self.assertFound(find_cell(query="What makes up fixed deposits of resident natural persons in B2 Annex 2, "
                                         "all currencies?"), "B2_2_I!J9")

    def test_ambiguity_returns_candidates(self):
        result = find_cell("B2 Annex 2", "fixed", "natural persons")  # no table
        self.assertEqual(result["status"], "ambiguous")
        self.assertIsNone(result["cell"])
        self.assertEqual({c["cell_id"] for c in result["candidates"]},
                         {"B2_2_I!J9", "B2_2_I!J20", "B2_2_I!H30", "B2_2_I!H40"})
        self.assertIn("table", result["message"])
        vague = find_cell("B2 Annex 2", "deposits", "natural persons", "residents all currencies")
        self.assertEqual(vague["status"], "ambiguous")
        self.assertIn("row", vague["message"])

    def test_of_which_column_only_when_asked(self):
        self.assertFound(find_cell("B2 Annex 2", "fixed", "of which singapore citizens", "residents all currencies"),
                         "B2_2_I!K9")

    def test_unknown_words(self):
        self.assertEqual(find_cell("B2 Annex 2", "gold bars", "natural persons", "residents")["status"], "not_found")


class Definition(unittest.TestCase):
    def test_pilot_rules_with_sources(self):
        d = get_definition("B2_2_I!J9")
        rules = {r["id"]: r for r in d["rules"]}
        self.assertTrue({"R1", "R2", "R2a", "R4"} <= set(rules))
        self.assertNotIn("R3", rules)                   # companies' residency does not govern natural persons
        ids = [r["id"] for r in d["rules"]]
        self.assertEqual(ids.index("R2a"), ids.index("R2") + 1)
        self.assertEqual(rules["R2a"]["refines"], "R2")
        self.assertEqual(rules["R2"]["refined_by"], ["R2a"])
        faq = rules["R2a"]["sources"][0]
        self.assertEqual(faq["location"], "Appendix A1 Annex-1 · Q15 (FAQ page 8)")
        self.assertEqual(faq["page"], 8)
        self.assertIn("not the place of work or source of income", faq["quote"])
        self.assertTrue(rules["R2"]["sources"])
        for rule in d["rules"]:
            self.assertIn(rule["provenance"], {"extracted", "inferred", "confirmed"})
            self.assertFalse(rule["reviewed"])
            self.assertTrue(rule["effective_date"])
        self.assertEqual(d["filters"], {"deposit_type": "FIXED", "counterparty_type": "NATURAL_PERSON",
                                        "residency": "RESIDENT", "currency": None})
        self.assertIn("B2_2_I!N9", [f["cell_id"] for f in d["feeds"]])
        self.assertEqual(d["cell"]["xml_element"], "B2_2_I_NatPersons_Amount")

    def test_quotes_are_verbatim_in_our_documents(self):
        data = read_yaml(ONTOLOGY)
        for rule in data["rules"]:
            for source in rule["sources"]:
                if source.get("quote"):
                    with self.subTest(rule=rule["id"], location=source["location"]):
                        text = " ".join((ROOT / data["documents"][source["document"]]["file"]).read_text().split())
                        self.assertIn(" ".join(source["quote"].split()), text)
                        self.assertIn(source["location"].split(" (")[0].split(". ")[0], text)

    def test_corporate_cell_gets_company_residency_rule(self):
        ids = [r["id"] for r in get_definition("B2_2_I!H9")["rules"]]
        self.assertIn("R3", ids)
        self.assertNotIn("R2", ids)

    def test_formula_cell(self):
        d = get_definition("B2_2_I!N9")
        self.assertEqual(d["kind"], "formula")
        self.assertIn("J9", d["inputs"])
        self.assertIn("D9:F9", d["inputs"])

    def test_registry_shape(self):
        metric = read_yaml(METRICS)["metrics"]["deposit_balance_sgd_thousand"]
        self.assertIn(metric["status"], {"draft", "reviewed", "certified"})
        self.assertEqual(metric["owner"], "TODO")
        rates = (SYNTHETIC / "fx_rates.csv").read_text()
        self.assertIn("SGD,2025-01-31,1.0", rates)
        self.assertIn("USD,2025-01-31,1.30", rates)


class Lineage(unittest.TestCase):
    def test_contributions_add_up_to_the_value(self):
        for cell in ("B2_2_I!J9", "B2_2_I!J20", "B2_2_I!H30", "B2_2_I!H9", "B2_2_I!J8"):
            with self.subTest(cell=cell):
                lineage = get_lineage(cell, DATE)
                self.assertTrue(lineage["matches"])
                self.assertAlmostEqual(sum(c["amount"] for c in lineage["contributors"]), lineage["value"], places=6)
        pilot = get_lineage("B2_2_I!J9", DATE)
        self.assertEqual([(c["deposit_id"], c["customer_id"], c["amount"]) for c in pilot["contributors"]],
                         [("D1", "C1", 50.0), ("D2", "C2", 26.0)])
        self.assertTrue({"R1", "R2", "R2a", "R4"} <= set(pilot["governed_by"]))

    def test_masking(self):
        masked = get_lineage("B2_2_I!J9", DATE)
        self.assertTrue(masked["masked"])
        names = " ".join(c["customer"] for c in masked["contributors"])
        self.assertNotIn("Mei", names)
        self.assertNotIn("Raj", names)
        self.assertIn("C1 (name masked)", names)
        shown = get_lineage("B2_2_I!J9", DATE, mask=False)
        self.assertEqual([c["customer"] for c in shown["contributors"]], ["Mei", "Raj"])
        text = get_lineage_tool("B2_2_I!J9", DATE)[0]["text"]
        self.assertNotIn("Raj", text)

    def test_graph_provenance(self):
        from rag_core.knowledge.graph import graph
        db = graph(DATE)
        kinds = {k for (k,) in db.execute("SELECT DISTINCT provenance FROM nodes UNION SELECT DISTINCT provenance "
                                          "FROM edges").fetchall()}
        self.assertTrue(kinds <= {"extracted", "inferred", "confirmed"})
        self.assertEqual(db.execute("SELECT count(*) FROM edges WHERE rel = 'REFINES' AND src = 'rule:R2a' "
                                    "AND dst = 'rule:R2'").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT count(*) FROM nodes WHERE source IS NULL").fetchone()[0], 0)


class Tools(unittest.TestCase):
    KEYS = {"location", "local_location", "chunk_id", "text", "source_type", "source_connector", "source_file",
            "source", "chunking_strategy", "metadata", "score", "page", "chunk", "part", "heading_path", "semantic",
            "lexical", "acronym", "revision", "evidence_id"}

    def test_evidence_rows_and_spans(self):
        with tracing.run("test") as trace:
            rows = (find_cell_tool("B2 Annex 2", "fixed", "natural persons", "residents all currencies")
                    + get_definition_tool("B2_2_I!J9") + get_cell_value_tool("B2_2_I!J9", DATE)
                    + get_lineage_tool("B2_2_I!J9", DATE))
        for row in rows:
            self.assertTrue(self.KEYS <= set(row), self.KEYS - set(row))
            self.assertEqual((row["source_type"], row["source_connector"], row["score"]), ("sql_table", "sql_table", 1.0))
            self.assertIsNone(row["page"])
            self.assertEqual(row["heading_path"], [])
            self.assertTrue(row["metadata"]["operation"])
            self.assertTrue(row["evidence_id"].startswith("E"))
        self.assertIn("76", rows[2]["text"])
        self.assertIn("R2a", rows[1]["text"])
        self.assertIn("FAQ page 8", rows[1]["text"])
        names = [s["name"] for s in trace.tree() if s["kind"] == "tool"]
        self.assertEqual(names, ["knowledge.find_cell", "knowledge.get_definition", "knowledge.get_cell_value",
                                 "knowledge.get_lineage"])

    def test_run_tool_from_text(self):
        self.assertIn("B2_2_I!J9", run_tool("find_cell", "form=B2 Annex 2; row=fixed; column=natural persons; "
                                                         "table=residents all currencies")[0]["text"])
        self.assertIn("ambiguous", run_tool("find_cell", "fixed deposits of natural persons in B2 Annex 2")[0]["text"])
        self.assertIn("76", run_tool("get_cell_value", "B2_2_I J9 on 2025-01-31")[0]["text"])
        self.assertIn("name masked", run_tool("get_lineage", "B2_2_I!J9")[0]["text"])

    def test_agent_draft_stays_inactive(self):
        draft = json.loads((KL / "agent_draft.json").read_text())
        self.assertEqual(draft["tools"], ["find_cell", "get_definition", "get_cell_value", "get_lineage",
                                          "search_documents"])
        self.assertFalse((ROOT / "data" / "agents" / "agent_draft.json").exists())
        self.assertTrue({"name", "role", "targets", "description", "tools", "keywords", "instructions"} <= set(draft))


if __name__ == "__main__":
    unittest.main()
