"""The harness controls what the model can do; the graph is built from metadata only."""

import json
import os
import unittest
from unittest import mock
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import PropertyMock, patch

import streamlit as st
from streamlit import config
from streamlit.testing.v1 import AppTest

from rag_core.agent.graph import build
from rag_core.workspaces import results_limit, save_results_limit
from rag_core.agent.harness import Agent, impact_evidence, involved, load_agents, relevant_tools, plan, route, run, save_agent, team
from rag_core.bigdata.source import BigSource
from rag_core.bigdata.store import BigTable
from rag_evidence_app.graph_view import page

APP = Path(__file__).resolve().parents[1] / "rag_evidence_app" / "app.py"
AGENT = Agent("Test agent", ("Demo",), "", ("cell_logic", "query_data", "impact", "search_documents"), "")


class AgentsPage(unittest.TestCase):
    def test_an_agent_with_two_spellings_of_a_target_can_be_edited(self):
        agent = Agent("Both", ("MAS610", "mas610"), "", ("impact",), "", ("x",), "assistant")
        empty = self.enterContext(TemporaryDirectory())  # no saved datasets or workspaces
        self.enterContext(patch.dict(os.environ, {"RAG_INDEX_DIR": empty, "RAG_SOURCE_PATH": ""}))
        # AppTest supplies a mock client address; a real local session returns None.
        self.addCleanup(config.set_option, "server.address", config.get_option("server.address"))
        config.set_option("server.address", "127.0.0.1")
        self.enterContext(patch.object(type(st.context), "ip_address", new_callable=PropertyMock, return_value=None))
        self.enterContext(patch("rag_core.workspaces.saved_workspaces", return_value={"MAS610": []}))
        with patch("rag_core.agent.harness.load_agents", return_value=[agent]):
            app = AppTest.from_file(str(APP), default_timeout=30).run()
            app.switch_page("pages/5_Agents.py").run()
            self.assertEqual(app.selectbox(key="agent_place").value, "MAS610", [str(e.value) for e in app.exception])
            app.selectbox(key="agent_edit_0_MAS610").select("Both").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.multiselect(key="agent_targets_Both_0").value, ["MAS610"])
        with patch("rag_core.agent.harness.load_agents", return_value=[Agent("Elsewhere", ("Other",), "", ("impact",), "")]):
            app.run()
        self.assertEqual(len(app.dataframe), 0)  # only the chosen workspace's agents are listed


class Retrieval(unittest.TestCase):
    def test_the_count_is_kept_per_workspace_and_bounded(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"RAG_INDEX_DIR": folder}))
        self.assertIsNone(results_limit("W"))
        save_results_limit("W", 9)
        self.assertEqual(results_limit("W"), 9)
        with self.assertRaises(ValueError):
            save_results_limit("W", 40)


class RelevantTools(unittest.TestCase):
    def test_documents_alone_offer_no_table_tools(self):
        rows = [{"connector": "pdf_text", "path": "a.pdf", "label": "a.pdf"}]
        self.assertEqual(relevant_tools(rows), ["search_documents", "write_spec"])


class Harness(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = root

        def source(name, text):
            file = root / f"{name}.csv"
            file.write_text(text)
            return BigSource({"path": str(file), "label": f"{name}.csv",
                              "tables": [vars(BigTable(name, str(file), str(file)))]})

        class Collection:
            big = [source("cells", "report,cell,dimensions\nB1,C8,Bk_Days=1\nB1,C9,Other\nF1,C2,Bk_Days=2\n"),
                   source("forms", "report,cell,formula\nB1,C29,=C8+C9\n")]
            pipelines, native = [], []
            sources = [1]
            generator = type("Model", (), {})()

            def require_ready(self):
                pass

            def sql_evidence(self, question):
                raise RuntimeError("database is busy")

            def documents(self, question, limit):
                return []

        self.collection = Collection()

    def test_plan_keeps_only_allowed_tools_and_forces_the_cell_lookup(self):
        reply = "1. impact: Bk_Days\ndelete_everything: now\n- query_data: how many"
        steps = plan("Explain cell C8 and Bk_Days", AGENT, lambda prompt: reply)
        self.assertEqual([s[0] for s in steps], ["cell_logic", "impact", "query_data"])
        self.assertEqual([s[0] for s in plan("hello", AGENT, lambda prompt: "no idea")],
                         ["search_documents", "query_data"])

    def test_a_request_for_a_list_always_queries_the_tables(self):
        steps = plan("Which annexes are under B2 and when are they due?", AGENT, lambda p: "search_documents: x")
        self.assertEqual([s[0] for s in steps], ["query_data", "search_documents"])

    def test_impact_counts_rows_per_report(self):
        text = impact_evidence("what uses Bk_Days?", self.collection)[0]["text"]
        self.assertIn("cells: 2 rows in 2 reports: B1 (1), F1 (1)", text)
        self.assertEqual(impact_evidence("Bk_Nothing", self.collection), [])

    def test_a_failing_tool_is_recorded_and_the_rest_run(self):
        self.collection.generator.complete = lambda prompt: "query_data: count\nimpact: Bk_Days"
        evidence, steps = run("what uses Bk_Days", AGENT, self.collection)
        self.assertIn("database is busy", steps[0]["error"])
        self.assertEqual([s["found"] for s in steps], [0, 1])
        self.assertEqual(len(evidence), 1)

    def test_agent_is_locked_to_its_scope(self):
        (self.root / "a.json").write_text(json.dumps({"name": "A", "targets": ["Demo"], "tools": ["impact", "rm"]}))
        self.assertEqual(team("Workspace · demo", self.root)[0].tools, ("impact",))
        self.assertEqual(team("Other", self.root), (None, []))

    def test_assistants_are_invoked_by_keyword_or_cell_name(self):
        lead = Agent("Lead", ("Demo",), "", ("search_documents",), "", ("deadline",))
        trace = Agent("Trace", ("Demo",), "", ("trace_lineage",), "", ("sql", "L0"), "assistant")
        other = Agent("Impact", ("Demo",), "", ("impact",), "", ("impacted",), "assistant")
        ask = lambda q: route(q, lead, [trace, other], ["x_EUR_LA_SG_col1"])
        self.assertEqual((ask("show the SQL").lineage, ask("show the SQL").ask_primary), (trace, False))
        self.assertTrue(ask("SQL and deadline for it").ask_primary)
        self.assertEqual(ask("Trace x_EUR_LA_SG_col1 and what is the deadline?").question, "what is the deadline?")
        self.assertEqual(ask("explain x_EUR_LA_SG_col1").lineage, trace)
        self.assertEqual((ask("what is impacted?").invoked, ask("what is impacted?").ask_primary), ((other,), True))
        self.assertIsNone(ask("when is the L01 deadline?").lineage)

    def test_the_agents_taking_part_are_named(self):
        lead = Agent("Lead", ("Demo",), "", ("search_documents",), "")
        helper = Agent("Helper", ("Demo",), "", ("impact",), "", ("impacted",), "assistant")
        self.assertEqual(involved(route("hello", lead, [helper]), lead), "Lead")
        self.assertEqual(involved(route("what is impacted", lead, [helper]), lead), "Lead · called in Helper")

    def test_invoked_assistant_tools_run_and_are_named(self):
        self.collection.generator.complete = lambda prompt: "search_documents: x"
        helper = Agent("Helper", ("Demo",), "", ("impact",), "", ("impacted",), "assistant")
        _, steps = run("what is impacted by Bk_Days", AGENT, self.collection, (helper,))
        self.assertEqual([(s["agent"], s["tool"]) for s in steps][:2],
                         [("Helper", "impact"), ("Test agent", "search_documents")])

    def test_a_cell_value_from_the_knowledge_layer_skips_slow_repeats(self):
        """After get_cell_value found the value, the lead's planned SQL and impact search are skipped."""
        self.collection.generator.complete = lambda prompt: "query_data: count\nimpact: Bk_Days\nsearch_documents: x"
        explainer = Agent("Explainer", ("Demo",), "", ("get_cell_value",), "", ("makes up",), "assistant")
        lead = Agent("Lead", ("Demo",), "", ("query_data", "impact", "search_documents"), "")
        value = [{"location": "kl::v", "source_file": "Knowledge layer", "text": "J9 = 76"}]
        with mock.patch("rag_core.knowledge.tools.run_tool", return_value=value):
            _, steps = run("what makes up J9", lead, self.collection, (explainer,))
        self.assertEqual([s["tool"] for s in steps], ["get_cell_value", "search_documents"])

    def test_without_a_cell_value_the_plan_runs_in_full(self):
        self.collection.generator.complete = lambda prompt: "query_data: count\nimpact: Bk_Days"
        explainer = Agent("Explainer", ("Demo",), "", ("get_cell_value",), "", ("makes up",), "assistant")
        lead = Agent("Lead", ("Demo",), "", ("query_data", "impact"), "")
        with mock.patch("rag_core.knowledge.tools.run_tool", return_value=[]):
            _, steps = run("what makes up J9", lead, self.collection, (explainer,))
        self.assertEqual([s["tool"] for s in steps], ["get_cell_value", "query_data", "impact"])

    def test_saving_checks_the_definition(self):
        base = {"name": "A", "role": "primary", "targets": ["W"], "tools": ["impact"], "keywords": []}
        save_agent(base, folder=self.root)
        for bad in ({**base, "name": "B"}, {**base, "name": "C", "role": "assistant"}, {**base, "tools": ["rm"]},
                    {**base, "targets": []}, {**base, "name": "../"}, base):
            with self.assertRaises(ValueError):
                save_agent(bad, folder=self.root)
        self.assertEqual([a.name for a in load_agents(self.root)], ["A"])

    def test_graph_links_tables_and_escapes_names(self):
        graph = build("Demo", self.collection, AGENT)
        labels = {link["label"] for link in graph["links"]}
        self.assertIn("joins on cell, report", labels)
        self.assertIn("uses", labels)
        self.assertNotIn("</script><b>", page({"nodes": [{"label": "</script><b>"}], "links": []}))


if __name__ == "__main__":
    unittest.main()
