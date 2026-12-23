"""Temporary files only. Exercise persistent membership, human review and safe removal."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, PropertyMock

import streamlit as st
from streamlit import config
from streamlit.testing.v1 import AppTest

from rag_core.collection import RAGCollection, discover_sources
from rag_core.dataset_removal import plan_removal, delete_dataset
from rag_core.datasets import Dataset, existing_indexes, index_dir, saved_datasets
from rag_core.local_models import configured
from rag_core.retrieval.selection import approved_evidence, question_filters

APP = Path(__file__).resolve().parents[1] / "rag_evidence_app/app.py"
MODELS = "pages/2_Datasets_and_models.py"


class Datasets(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.docs = root / "sources"
        self.docs.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "RAG_INDEX_DIR": str(root / "cache"), "RAG_SOURCE_PATH": "",
            "RAG_SOURCE_ROOTS": str(self.docs), "RAG_ENV_FILE": str(root / "empty"),
            "RAG_INFERENCE": "ollama", "RAG_MYSQL_HOST": "",
        }))
        self.addCleanup(config.set_option, "server.address", config.get_option("server.address"))
        config.set_option("server.address", "127.0.0.1")
        self.enterContext(patch.object(type(st.context), "ip_address", new_callable=PropertyMock, return_value=None))
        self.embedding = self.enterContext(patch(
            "rag_core.embeddings.ollama_embedder.OllamaEmbedder.embed", return_value=[1., 0.]))
        self.answer = self.enterContext(patch(
            "rag_core.generation.ollama_chat.OllamaChat.answer", return_value="Example [guide.md::document]"))
        self.log = self.enterContext(patch("rag_core.observability.append_jsonl"))
        self.guide = self.docs / "guide.md"
        self.guide.write_text("---\njurisdiction: SG\ntags: [alpha]\n---\nExample rule for Report A1.")
        (self.docs / "codes.csv").write_text("code,name\nB2,Example item\n")
        self.rows, _ = discover_sources(str(self.docs))
        self.method = "fixed+metadata"

    def save(self, name, sources):
        item = Dataset.capture(name, str(self.docs), sources, configured(True), [self.method], "memory")
        item.save()
        return item

    def use_two_documents(self):
        # Sharing, Chroma and passage evaluation need two indexable documents.
        (self.docs / "codes.csv").rename(self.docs / "codes.md")
        self.rows, _ = discover_sources(str(self.docs))

    def build(self, backend="memory"):
        collection = RAGCollection(self.rows, self.method, configured(True), configured(False),
                                   cache_dir=index_dir(), vector_backend=backend)
        collection.index()
        return collection

    def app(self):
        return AppTest.from_file(str(APP), default_timeout=15).run()

    def click(self, app, label):
        button = next(btn for btn in app.button if btn.label == label)
        self.assertFalse(button.disabled)
        button.click().run()
        self.assertFalse(app.exception or app.error)

    def test_online_model_on_ask_never_falls_back_to_offline(self):
        self.build()
        self.save("Demo", self.rows)
        online = "anthropic:haiku"
        with patch.dict(os.environ, {"RAG_ALLOW_HOSTED_ANSWER": "", "ANTHROPIC_API_KEY": "test-key"}):
            app = self.app()
            app.selectbox(key="rag_answer_model").select(online).run()
            self.assertTrue(next(b for b in app.button if b.label == "Find evidence").disabled)
            self.assertTrue(any("RAG_ALLOW_HOSTED_ANSWER" in w.value for w in app.warning))
            os.environ["RAG_ALLOW_HOSTED_ANSWER"] = "1"
            app.run().run()
            self.assertEqual(app.selectbox(key="rag_answer_model").value, online)
            self.assertEqual(app.session_state["answer_settings"][0], online)
            self.assertFalse(next(b for b in app.button if b.label == "Find evidence").disabled)

    def test_fresh_session_mixed_dataset_review_and_switch(self):
        self.build()
        self.save("Retail", self.rows)
        self.save("Other", self.rows[:1])
        (self.docs / "new.md").write_text("Later addition")
        self.embedding.reset_mock()
        with patch("rag_core.index_cache.read", side_effect=AssertionError("Unexpected eager vector load")):
            app = self.app()
            app.selectbox(key="ask_dataset").select("Retail").run()
        self.assertFalse(app.exception or app.error)
        self.assertFalse(app.dataframe)
        self.assertTrue(any(t.value == "2 files" for t in app.caption))
        self.assertFalse(any(w.label == "Load vectors into" for w in app.radio))
        self.assertEqual({m["label"] for m in app.session_state["collection"].sources}, {"guide.md", "codes.csv"})
        self.assertFalse(app.multiselect)
        self.embedding.assert_not_called()
        app.text_area[0].input("Example rule jurisdiction=SG")
        self.click(app, "Find evidence")
        self.answer.assert_not_called()
        self.assertEqual(app.session_state["review"][2].fields, {"frontmatter.jurisdiction": ["SG"]})
        self.assertEqual(len(app.session_state["review"][1]), 1)
        self.click(app, "Generate answer")
        self.assertEqual(self.log.call_args.args[1]["dataset"], "Retail")
        self.assertFalse(app.get("json"))
        self.assertTrue(any("#evidence-1" in m.value for m in app.markdown))
        self.answer.assert_called_once()
        app.selectbox(key="ask_dataset").select("Other").run()
        self.assertFalse(app.exception or app.error)
        self.assertEqual(app.text_area[0].value, "")
        self.assertNotIn("result", app.session_state)
        self.assertNotIn("review", app.session_state)
        self.assertFalse(app.dataframe)
        self.assertTrue(any(t.value == "1 file" for t in app.caption))
        self.assertEqual([m["label"] for m in app.session_state["collection"].sources], ["codes.csv"])
        app.switch_page("pages/1_Build_Index.py").run()
        self.assertEqual(app.metric[0].value, "1")
        self.assertEqual(app.text_input(key="dataset_name").value, "Other")
        self.click(app, "New dataset")
        self.assertEqual(app.text_input(key="rag_source_path").value, "")
        self.assertEqual(set(saved_datasets()), {"Retail", "Other"})

    def test_store_from_ui_and_reopen_with_no_model_calls(self):
        app = self.app()
        app.switch_page("pages/1_Build_Index.py").run()
        app.text_input(key="rag_source_path").input(str(self.docs)).run()
        app.text_input(key="dataset_name").input("Quarterly reporting").run()
        app.checkbox(key="bulk_direct_csv").check().run()
        self.click(app, "Index new or changed sources")
        if "index_job" in app.session_state:
            self.assertTrue(app.session_state["index_job"].done.wait(10))
            app.run()
        self.assertEqual(app.metric[3].value, "0")
        self.embedding.reset_mock()
        app = self.app()
        self.assertEqual(app.selectbox(key="ask_dataset").value, "Quarterly reporting")
        self.assertFalse(app.dataframe)
        self.assertEqual(len(app.session_state["collection"].sources), 2)
        self.embedding.assert_not_called()
        self.guide.write_text("Revised")
        app.run()
        self.assertTrue(any("need attention" in t.value for t in app.warning))
        self.assertFalse(app.dataframe)
        self.assertFalse(app.text_area)
        self.assertFalse(app.exception)
        self.guide.unlink()
        app.run()
        self.assertTrue(any("not ready" in t.value for t in app.info))
        self.assertFalse(app.dataframe)

    def test_checklist_human_scores_and_model_gate(self):
        self.use_two_documents()
        self.build()
        self.save("Demo", self.rows)
        app = self.app()
        app.switch_page("pages/4_Evaluation.py").run()
        app.radio[0].set_value("Reference questions").run()
        self.click(app, "Load source inventory")
        app.text_input[0].input("Example rule?")
        app.text_area[0].input("An example rule\nOne other requirement")
        app.multiselect[0].select("guide.md | document")
        self.click(app, "Save reference")
        app.switch_page("app.py").run()
        graded = {"overall": "supported", "rationale": "The rule matches the guide.",
                  "correctness": 5, "groundedness": 5, "citation_support": 5,
                  "reasons": {"correctness": "The rule addresses A1.", "groundedness": "The guide states the rule.",
                              "citation_support": "The link refers to the rule in guide.md."},
                  "correction_required": False, "likely_issue": "none", "unsupported_claims": [], "recommendations": []}
        with patch("rag_core.local_models.ready", return_value=True), patch(
                "rag_core.judging.LLMAsJudge._ask", return_value=json.dumps(graded)) as judge:
            app.selectbox(key="judge_choice").select("disk:qwen3-8b").run()
            app.text_area[0].input("Example rule?")
            self.click(app, "Find evidence")
            judge.assert_not_called()
            self.answer.assert_not_called()
            self.click(app, "Generate answer")
            judge.assert_called_once()
            self.assertTrue(any(x.value == "Judge evaluation" for x in app.subheader))
            self.assertEqual([m.label for m in app.metric][:3], ["Accuracy", "Grounding", "Citation support"])
            self.assertTrue(all(m.proto.help for m in app.metric))
            self.assertTrue(set(graded["reasons"].values()).issubset({x.value for x in app.text}))
            self.assertTrue(any("1 of 2 retrieved locations" in c.value for c in app.caption))
            self.assertEqual([m.value for m in app.metric][-4:], ["50%", "100%", "N/A", "N/A"])
            app.switch_page("pages/4_Evaluation.py").run()
            self.assertFalse(app.exception or app.error)
            app.multiselect[0].select("E1").run()
            app.multiselect[1].select(1).run()
            app.checkbox[-1].check().run()
            self.assertEqual([m.value for m in app.metric], ["50%", "100%", "100%", "50%"])
            self.click(app, "Save human review")
            self.assertTrue((index_dir() / "data/evaluation_scores.jsonl").exists())
            app.switch_page("app.py").run()
            next(x for x in app.radio if x.label == "Answer style").set_value("writing").run()
            app.text_area[0].input("Draft documentation")
            self.click(app, "Find evidence")
            self.click(app, "Generate answer")
            judge.assert_called_once()
            self.assertFalse(any(x.value == "Judge evaluation" for x in app.subheader))

    def test_reject_duplicate_and_protect_shared_index_on_removal(self):
        self.use_two_documents()
        self.build()
        self.assertEqual(len(existing_indexes({})), 2)
        self.save("Both", self.rows)
        self.assertFalse(existing_indexes(saved_datasets()))
        with self.assertRaises(ValueError):
            self.save("BOTH", self.rows[:1])
        before = plan_removal("Both")
        self.save("Shared", self.rows[1:])
        with self.assertRaises(ValueError):
            delete_dataset(before)
        plan = plan_removal("Both")
        self.assertEqual((len(plan.exclusive), plan.shared), (1, 1))
        delete_dataset(plan)
        self.assertEqual(list(saved_datasets()), ["Shared"])
        self.assertEqual(len(list(index_dir().glob("rag_index*.json"))), 1)
        self.assertEqual(len(list(index_dir().glob("rag_index*.status"))), 1)
        delete_dataset(plan_removal("Shared"))
        self.assertFalse(list(index_dir().glob("rag_index*")))
        self.assertTrue(all(Path(src["path"]).is_file() for src in self.rows))

    def test_discovered_index_from_older_release_and_source_roots(self):
        self.use_two_documents()
        self.build()
        for stamp in index_dir().glob("*.status"):
            payload = json.loads(stamp.read_text())
            del payload["source"], payload["chunking_strategy"]
            stamp.write_text(json.dumps(payload))
        self.assertEqual(len(existing_indexes({})), 2)
        self.save("Reports", self.rows)
        with patch.dict(os.environ, {"RAG_SOURCE_ROOTS": str(self.docs / "unrelated")}):
            self.assertFalse(saved_datasets())
            self.assertFalse(existing_indexes({}))

    def test_faq_and_delete_only_after_confirmation(self):
        self.build()
        self.save("Demo", self.rows)
        app = self.app()
        app.switch_page("pages/3_FAQ.py").run()
        self.assertGreater(len(app.expander), 5)
        app.switch_page(MODELS).run()
        next(box for box in app.selectbox if box.label == "Dataset to delete").select("Demo").run()
        self.assertTrue(next(b for b in app.button if b.label == "Delete dataset and embeddings").disabled)
        self.assertIn("Demo", saved_datasets())
        next(box for box in app.checkbox if box.label.startswith("I understand")).check().run()
        self.click(app, "Delete dataset and embeddings")
        self.assertFalse(saved_datasets())
        self.assertTrue(self.guide.exists())
        self.assertFalse(list(index_dir().glob("rag_index*")))
        app.switch_page("app.py").run()
        self.assertFalse(app.text_area)

    def test_chroma_cleanup_preserves_other_dataset(self):
        try:
            import chromadb  # noqa: F401
        except ImportError:
            self.skipTest("Optional Chroma dependency")
        self.use_two_documents()
        group = self.build("chroma")
        for _, pipeline in group.pipelines:
            pipeline.load_vectors()
        self.save("Reports", self.rows)
        self.save("One", self.rows[:1])
        client = group.pipelines[0][1]._engine.client
        self.assertEqual(len(client.list_collections()), 2)
        delete_dataset(plan_removal("Reports"))
        self.assertEqual(len(client.list_collections()), 1)
        delete_dataset(plan_removal("One"))
        self.assertEqual(len(client.list_collections()), 0)

    def test_approval_excludes_parent_and_pdf_page(self):
        rows = [{"source_file": "manual.pdf", "page": 4, "parent_text": "a and b"}] * 2
        kept = approved_evidence(rows, [True, False])
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0]["partial_page"])
        self.assertIsNone(kept[0]["parent_text"])
        options = {"source": ["manual.pdf"], "page": ["4", "5"]}
        self.assertEqual(question_filters("See page 4 in manual.pdf", options).fields,
                         {"source": ["manual.pdf"], "page": ["4"]})
