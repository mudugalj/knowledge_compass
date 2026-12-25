"""KL-6: the Cell Explainer agent is wired into the harness and its tools run on the question as asked."""

import unittest

from rag_core.agent.harness import KNOWLEDGE, TOOLS, route, team
from rag_core.knowledge.common import split_cell_id
from rag_core.knowledge.tools import run_tool


class Wiring(unittest.TestCase):
    def test_tools_are_registered(self):
        self.assertEqual(set(KNOWLEDGE), {"find_cell", "get_definition", "get_cell_value", "get_lineage"})
        self.assertTrue(all(name in TOOLS for name in KNOWLEDGE))

    def test_the_agent_is_called_in_by_its_keywords(self):
        lead, helpers = team("MAS610")
        way = route("What makes up fixed deposits of resident natural persons in B2 Annex 2 Part I?", lead, helpers, ())
        self.assertIn("Cell Explainer agent", [a.name for a in way.invoked])
        self.assertNotIn("Cell Explainer agent", [a.name for a in route("When is B1 due?", lead, helpers, ()).invoked])


class Addresses(unittest.TestCase):
    def test_only_real_report_codes_count(self):
        self.assertIsNone(split_cell_id("fixed deposits in B2 Annex 2"))  # not report IN, cell B2
        self.assertEqual(split_cell_id("How is B2_2_I J9 calculated?"), ("B2_2_I", "J9"))


class Pilot(unittest.TestCase):
    def test_an_ambiguous_question_is_never_guessed(self):
        with self.assertRaisesRegex(Exception, "2 cells fit"):
            run_tool("get_cell_value", "What makes up fixed deposits of resident natural persons in B2 Annex 2 Part I?")

    def test_the_pilot_question_end_to_end(self):
        question = "What makes up fixed deposits of resident natural persons, all currencies, in B2 Annex 2 Part I?"
        value = run_tool("get_cell_value", question)[0]["text"]
        lineage = run_tool("get_lineage", question)[0]["text"]
        self.assertIn("B2_2_I!J9", value)
        self.assertIn("76", value)
        self.assertIn("matches the cell value", lineage)


if __name__ == "__main__":
    unittest.main()
