"""The MAS610 lineage samples: five connected query levels per cell, joined on cell_id, mapped to XML cells."""

from pathlib import Path
import tempfile
import unittest

import pandas as pd
import yaml

from prep import mas610_lineage as sample
from rag_core.lineage.load import load_file
from rag_core.lineage.reconcile import LAYERS, build, reads, reconcile
from rag_core.lineage.trace import trace

HAVE_TAXONOMY = sample.TAXONOMY.exists()


def flat(cell: dict) -> dict:
    return {"cell_id": cell["cell_id"], "expected_value": cell["expected_value"], **cell["queries"]}


@unittest.skipUnless(HAVE_TAXONOMY, "needs data/mas610/reference/taxonomy.parquet")
class Mas610LineageSamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name)
        cls.spec = sample.build(cls.out)
        cls.db = build(cls.spec, cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_sample_cell_adds_up_from_source_to_report(self):
        for cell in self.spec["cells"]:
            with self.subTest(cell=cell["cell_ref"]):
                check = reconcile(self.db, flat(cell))
                self.assertEqual(check.findings, [])
                self.assertEqual([lv.level for lv in check.levels], ["L4", "L3", "L2", "L1", "L0"])

    def test_report_values_match_the_knowledge_layer(self):
        expected = yaml.safe_load((sample.SYNTHETIC / "expected.yaml").read_text())["cells"]
        got = {c["cell_ref"]: c for c in self.spec["cells"]}
        for ref, want in expected.items():
            with self.subTest(cell=ref):
                l4 = next(lv for lv in reconcile(self.db, flat(got[ref])).levels if lv.level == "L4")
                self.assertEqual(l4.amount, want["value"])
                l0 = next(lv for lv in reconcile(self.db, flat(got[ref])).levels if lv.level == "L0")
                self.assertEqual(l0.ids, sorted(want["deposits"]))

    def test_a_closed_account_never_reaches_any_level(self):
        rows = self.db.execute("SELECT count(*) FROM rpt.b2_2_i").fetchone()[0]
        self.assertEqual(rows, len(self.spec["cells"]))
        self.assertEqual(self.db.execute("SELECT count(*) FROM stg.deposit_account WHERE deposit_id = 'D9'")
                         .fetchone()[0], 0)

    def test_a_break_between_levels_is_reported(self):
        cell = flat(next(c for c in self.spec["cells"] if c["template_cell"] == "J9"))
        cell["L2_SQL"] += "\n  AND currency = 'SGD'"  # a mapping that loses the USD deposit
        findings = reconcile(self.db, cell).findings
        self.assertTrue(any("records differ" in f for f in findings))
        self.assertTrue(any("amounts differ" in f for f in findings))

    def test_each_layer_is_built_only_from_the_layer_below(self):
        schemas = {layer: info["schema"] for layer, info in self.spec["layers"].items()}
        for i, layer in enumerate(LAYERS[1:], start=1):
            below, own = schemas[LAYERS[i - 1]], schemas[layer]
            for name, select in self.spec["pipeline"][layer].items():
                with self.subTest(table=name):
                    self.assertTrue(name.startswith(own + "."))
                    used = reads(select, set(schemas.values()))
                    self.assertIn(below, used)
                    self.assertLessEqual(used, {below, own})  # own = reference tables of that layer

    def test_each_cell_query_reads_its_own_layer(self):
        schemas = {info["schema"] for info in self.spec["layers"].values()}
        for cell in self.spec["cells"]:
            for layer in LAYERS:
                with self.subTest(cell=cell["cell_id"], level=layer):
                    used = reads(cell["queries"][f"{layer}_SQL"], schemas)
                    self.assertEqual(used, {self.spec["layers"][layer]["schema"]})

    def test_the_app_loader_reads_the_file(self):
        target = self.out / "loaded"
        notes = load_file(self.out / "returns" / "B2_2_I.json", target)
        self.assertIn("8 cells, 40 SQL queries.", notes)
        cells = pd.read_parquet(target / "lineage_cells.parquet")
        self.assertIn("xml_cell_key", cells.columns)
        self.assertTrue(cells["cell_id"].is_unique)
        data = {"lineage_cells": cells.to_dict("records"),
                "lineage_sql": pd.read_parquet(target / "lineage_sql.parquet").to_dict("records")}
        found = trace("How is B2_2_I!J20 built?", data)
        self.assertEqual(found["kind"], "trace")
        self.assertEqual(found["cell"]["cell_id"], "B2_2_I_J20")
        self.assertIn("currency = 'SGD'", found["levels"][2]["sql"])

    def test_every_taxonomy_cell_maps_to_an_xml_cell(self):
        mapping = pd.read_csv(self.out / "cell_xml_map.csv")
        taxonomy = pd.read_parquet(sample.TAXONOMY, columns=["report", "cell"])
        self.assertEqual(len(mapping), len(taxonomy))
        self.assertTrue(mapping["cell_id"].is_unique)
        self.assertFalse(mapping["xml_element"].isna().any())
        shared = mapping[~mapping["unique"]]
        self.assertEqual(set(shared["report"]), {"D4_I"})  # the 9 known pairs: assumption A8
        self.assertEqual(len(shared), 18)
        b22 = mapping[mapping["report"] == "B2_2_I"].set_index("cell")
        self.assertEqual(len({b22.loc[c, "xml_element"] for c in ("J9", "J20", "H30")}), 1)
        self.assertEqual(len({b22.loc[c, "xml_cell_key"] for c in ("J9", "J20", "H30")}), 3)

    def test_the_xml_fragment_carries_the_value_and_every_dimension(self):
        j9 = next(c for c in self.spec["cells"] if c["template_cell"] == "J9")["xml_cell"]
        self.assertIn("<B2_2_I_NatPersons_Amount>76</B2_2_I_NatPersons_Amount>", j9["xml_fragment"])
        for name, member in j9["xml_context"].items():
            self.assertIn(f"<{name}>{member}</{name}>", j9["xml_fragment"])


class ReconcileGuards(unittest.TestCase):
    def test_table_names_must_be_qualified(self):
        spec = {"layers": {"L0": {"schema": "src"}}, "sources": {"bad name; DROP": "x.csv"}, "pipeline": {}}
        with self.assertRaises(ValueError):
            build(spec, Path(tempfile.gettempdir()))

    def test_source_files_stay_inside_the_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = {"layers": {"L0": {"schema": "src"}}, "sources": {"src.t": "../outside.csv"}, "pipeline": {}}
            with self.assertRaises(ValueError):
                build(spec, Path(tmp))


if __name__ == "__main__":
    unittest.main()
