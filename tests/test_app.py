"""Exercise browser navigation, method separation and search with local test data."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import PropertyMock, patch

import streamlit as st
from streamlit import config
from streamlit.testing.v1 import AppTest

from tests.second_encoder import SECOND, second_encoder
from rag_evidence_app.browser import require_local_session

APP = Path(__file__).resolve().parents[1] / "rag_evidence_app" / "app.py"
SETTINGS = "pages/2_Datasets_and_models.py"


class LocalSession(TestCase):
    def test_loopback_server_allows_streamlit_local_clients(self):
        for address, peer in (("127.0.0.1", None), ("::1", None), ("127.0.0.1", "::ffff:127.0.0.1")):
            with self.subTest(address=address, peer=peer), patch("rag_evidence_app.browser.st") as ui:
                ui.get_option.return_value = address
                ui.context.ip_address = peer
                require_local_session()
                ui.get_option.assert_called_once_with("server.address")
                ui.stop.assert_not_called()

    def test_unverified_server_or_nonlocal_peer_stops_before_file_access(self):
        for address, peer in (
            (None, None), ("0.0.0.0", None), ("::", "127.0.0.1"), ("192.0.2.1", None),
            ("127.0.0.1", "192.0.2.1"), ("::1", "::ffff:192.0.2.1"), ("127.0.0.1", "invalid"),
        ):
            with self.subTest(address=address, peer=peer), patch("rag_evidence_app.browser.st") as ui:
                ui.get_option.return_value = address
                ui.context.ip_address = peer
                ui.stop.side_effect = StopIteration
                with self.assertRaises(StopIteration):
                    require_local_session()
                ui.error.assert_called_once()


class Viewer(TestCase):
    def setUp(self):
        indexes = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"RAG_INDEX_DIR": indexes, "RAG_SOURCE_ROOTS": ""}))
        # AppTest supplies a MagicMock for the IP. A real localhost session returns None.
        self.addCleanup(config.set_option, "server.address", config.get_option("server.address"))
        config.set_option("server.address", "127.0.0.1")
        self.enterContext(patch.object(type(st.context), "ip_address", new_callable=PropertyMock, return_value=None))

    def finish_job(self, app):
        # A cold library import can still be running after the first Streamlit tick.
        if "index_job" in app.session_state:
            job = app.session_state["index_job"]
            self.assertTrue(job.done.wait(15))
            self.assertIsNone(job.error)
            app.run()

    def test_browser_and_search(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "RAG_INFERENCE": "ollama", "RAG_SOURCE_PATH": directory, "RAG_ENV_FILE": str(Path(directory) / "empty.env")
        }), \
            patch("rag_core.embeddings.ollama_embedder.OllamaEmbedder.embed", return_value=[1, 0]), \
            patch("rag_core.generation.ollama_chat.OllamaChat.answer", return_value="Test [notes.md::document]"), \
            patch("rag_core.observability.append_jsonl") as log, \
            patch("rag_core.pipeline.RAGPipeline._cache_path", lambda p: Path(directory) / (p.chunking_version + ".json")):
            path = Path(directory) / "notes.md"
            path.write_text("---\ntags: [alpha, beta]\n---\nTest document")
            app = AppTest.from_file(str(APP), default_timeout=20).run()
            self.assertFalse(app.exception or app.error)
            self.assertEqual(app.title[0].value, "Ask your sources")
            def click(label):
                next(b for b in app.button if b.label == label).click().run()
                self.assertFalse(app.exception or app.error)
            app.switch_page("pages/1_Build_Index.py").run()
            self.assertEqual(app.title[0].value, "Manage indexes")
            with patch("rag_evidence_app.browser.pick_path", side_effect=[path, None, Path(directory)]) as pick:
                click("Browse file")
                pick.assert_called_with("file", Path(directory))
                self.assertEqual(Path(app.text_input[0].value), path)
                click("Browse folder")  # Cancel keeps the previous file.
                pick.assert_called_with("folder", path.parent)
                self.assertEqual(Path(app.text_input[0].value), path)
                extra = path.parent / "another file.md"
                extra.write_text("Another source")
                click("Browse folder")
                self.assertEqual(Path(app.text_input[0].value), Path(directory))
                self.assertEqual(app.metric[0].value, "2")
                self.assertEqual(pick.call_count, 3)
                # The text field also works independently of the desktop picker.
                app.text_input(key="rag_source_path").input(str(path)).run()
                self.assertEqual(app.metric[0].value, "1")
                pick.assert_called_with("folder", path.parent)
                extra.unlink()
                app.text_input(key="rag_source_path").input(directory).run()
            app.checkbox(key="rag_format_Markdown").check().run()
            app.checkbox(key="core_fixed").uncheck().run()
            self.assertTrue(app.warning)
            app.checkbox(key="core_fixed").check().run()
            app.checkbox(key="core_hierarchical").check().run()
            self.assertTrue(app.checkbox(key="rag_addon_metadata").value)
            app.checkbox(key="rag_addon_metadata").uncheck().run()
            self.assertIn("filtering", app.warning[0].value)
            app.checkbox(key="rag_addon_metadata").check().run()
            click("Index new or changed sources")
            self.finish_job(app)
            self.assertEqual(app.metric[1].value, "2")
            self.assertFalse(any(b.label == "Index new or changed sources" for b in app.button))
            self.assertEqual(app.metric[3].value, "0")
            app.switch_page("app.py").run()
            app.selectbox(key="search_method").select_index(1).run()
            self.assertFalse(app.multiselect)
            app.text_area[0].input("Test?")
            click("Find evidence")
            log.assert_not_called()
            app.multiselect(key="filter_fields").select("frontmatter.tags").run()
            app.multiselect(key="filter_value_frontmatter.tags").select("alpha").run()
            click("Apply and retrieve again")
            click("Generate answer")
            record = log.call_args.args[1]
            self.assertEqual(record["chunking_strategy"], "hierarchical+metadata")
            self.assertFalse(record["citations_not_retrieved"])
            self.assertEqual(len(record["evidence"]), 1)
            self.assertEqual(record["filters"]["fields"], {"frontmatter.tags": ["alpha"]})
            self.assertTrue(any("#evidence-1" in x.value for x in app.markdown))
            self.assertEqual(len([m for m in app.metric if m.value == "N/A"]), 4)
            app.switch_page("pages/4_Evaluation.py").run()
            self.assertFalse(app.error or app.exception)
            next(w for w in app.checkbox if w.label == "Review relevance manually").check().run()
            next(w for w in app.multiselect if w.label == "Relevant retrieved locations").select(
                record["retrieved_locations"][0]).run()
            next(w for w in app.multiselect if w.label == "Supporting citations for C1").set_value(["E1"]).run()
            next(w for w in app.checkbox if w.label.startswith("I checked all claims")).check().run()
            click("Save human review")
            self.assertEqual([m.value for m in app.metric], ["100%", "N/A", "100%", "N/A"])
            app.switch_page("app.py").run()
            self.assertFalse(app.error or app.exception)
            self.assertEqual([m.value for m in app.metric], ["100%", "N/A", "100%", "N/A"])
            click("Clear filters")
            self.assertFalse(app.multiselect(key="filter_fields").value)
            app.switch_page("pages/1_Build_Index.py").run()
            self.assertEqual(app.text_input(key="rag_source_path").value, directory)
            path.write_text("Now the source has changed.")
            click("Refresh status")
            self.assertEqual(app.metric[3].value, "2")
            self.assertTrue(any(b.label == "Index new or changed sources" for b in app.button))

    def test_import_thinking_and_answer_links(self):
        """Exercise the form without opening a browser or touching real data or models."""
        from rag_core.tables.storage import recalled
        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "RAG_INFERENCE": "ollama", "RAG_SOURCE_PATH": directory, "RAG_ENV_FILE": str(Path(directory) / "empty.env"),
            "RAG_ANSWER_MODEL": "qwen3.5:4b", "RAG_SQLITE_PATH": str(Path(directory) / ".local/test.sqlite")
        }), \
            patch("rag_core.generation.ollama_chat.OllamaChat.answer", return_value="20 [records.csv::row=2]"), \
            patch("rag_core.observability.append_jsonl") as log:
            path = Path(directory) / "records.csv"
            path.write_text("report,cell,amount\nA1,C4,20\n")
            app = AppTest.from_file(str(APP), default_timeout=20).run()
            def get(kind, label):
                return next(x for x in getattr(app, kind) if x.label == label)
            def click(label):
                get("button", label).click().run()
                self.assertFalse(app.exception or app.error)
            app.switch_page("pages/1_Build_Index.py").run()
            self.assertNotIn("Data file", [w.label for w in app.selectbox])
            self.assertNotIn("Preferred table name", [w.label for w in app.text_input])
            get("radio", "Destination database").set_value("sqlite").run()
            click("Load data files")
            self.assertEqual(app.metric[3].value, "0")
            self.assertEqual(recalled(path)["table"], "rag_records")
            app.switch_page("app.py").run()
            for label, flag in [("/think", True), ("/no_think", False)]:
                app.switch_page(SETTINGS).run()
                get("radio", "Qwen thinking").set_value(label).run()
                app.switch_page("app.py").run()
                app.text_area[0].input("rag_records report=A1 cell=C4")
                click("Find evidence")
                click("Generate answer")
                record = log.call_args.args[1]
                self.assertIs(record["think"], flag)
                self.assertIs(app.session_state["collection"].generator.think, flag)
                self.assertNotIn("binding", record["sources"][0])
                self.assertEqual(record["evidence"][0]["metadata"]["table"], "rag_records")
                self.assertTrue(any("[1](#evidence-1" in x.value for x in app.markdown))
                self.assertTrue(any("#answer-top" in x.value for x in app.markdown))
            app.switch_page("pages/1_Build_Index.py").run()
            get("checkbox", "Keep CSV files in place").check().run()
            self.assertEqual(app.metric[2].value, "0")
            self.assertEqual(app.metric[3].value, "0")
            self.assertFalse(any(x.label == "Load vectors into" for x in app.radio))
            get("checkbox", "Keep CSV files in place").uncheck().run()
            self.assertEqual(app.metric[2].value, "1")
            self.assertEqual(app.metric[3].value, "0")

    def test_bulk_load_one_hundred_files_and_retry(self):
        """One click loads the folder. A retry after cleanup touches only the bad file."""
        from rag_core.datasets import saved_datasets, resolve_sources
        from rag_core.tables.storage import recalled
        import sqlite3

        folder = Path(self.enterContext(TemporaryDirectory()))
        db = folder / ".output" / "batch.sqlite"
        db.parent.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "RAG_SOURCE_PATH": str(folder), "RAG_ENV_FILE": str(folder / "empty.env"),
            "RAG_SQLITE_PATH": str(db), "RAG_MYSQL_HOST": "", "RAG_INFERENCE": "ollama",
        }))
        for i in range(98):
            path = folder / str(i // 49) / f"data_{i % 49}.csv"
            path.parent.mkdir(exist_ok=True)
            path.write_text(f"id,amount\nA{i},{i}\n")
        broken = folder / "bad.json"
        broken.write_text("{bad}")
        (folder / "data.xml").write_text('<items><item id="7"/></items>')
        with sqlite3.connect(db) as connection:
            connection.execute("CREATE TABLE rag_data_0 (original TEXT)")
        connection.close()
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        app.switch_page("pages/1_Build_Index.py").run()
        app.radio(key="bulk_engine").set_value("sqlite").run()
        self.assertEqual(app.metric[3].value, "100")

        def click(label):
            next(b for b in app.button if b.label == label).click().run()
            self.assertFalse(app.exception or app.error)

        click("Load data files")
        self.assertEqual(app.metric[2].value, "99")
        self.assertEqual(app.metric[3].value, "1")
        self.assertTrue(any("re-upload" in w.value for w in app.warning))
        self.assertNotIn("Save dataset", [b.label for b in app.button])
        previous = recalled(folder / "0" / "data_0.csv")
        self.assertEqual(previous["table"], "rag_data_0_2")
        broken.write_text('[{"fixed":true}]')
        click("Load data files")
        self.assertEqual(app.metric[2].value, "100")
        self.assertEqual(recalled(folder / "0" / "data_0.csv"), previous)
        self.assertNotIn("Load data files", [b.label for b in app.button])
        click("Save dataset")
        files = resolve_sources(saved_datasets()[folder.name])
        self.assertEqual(len(files), 100)
        self.assertEqual(len({f["binding"]["table"] for f in files}), 100)
        self.assertEqual({f["binding"]["target"] for f in files}, {str(db.resolve())})
        with sqlite3.connect(db) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0], 101)
        connection.close()

    def test_disk_models_switch_without_server_or_index_mix(self):
        from rag_core.local_models import QWEN_EMBED, QWEN_TEXT, QWEN_VISION
        self.enterContext(second_encoder())
        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "RAG_INFERENCE": "disk", "RAG_SOURCE_PATH": directory, "RAG_ENV_FILE": str(Path(directory) / "empty"),
            "RAG_MODELS_DIR": str(Path(directory) / ".models"),
        }), \
            patch("rag_core.embeddings.local.LocalEmbedder.embed", return_value=[1, 0]), \
            patch("rag_core.generation.local.LocalChat.answer", return_value="Example [rules.md::document]"), \
            patch("rag_core.observability.append_jsonl") as log, \
            patch("rag_core.pipeline.RAGPipeline._cache_path",
                  lambda p: Path(directory) / (p.config.embedding_model.replace(":", "_") + ".json")):
            root = Path(directory)
            (root / "rules.md").write_text("Example rules")
            with patch("rag_core.local_models.ready", return_value=True):
                app = AppTest.from_file(str(APP), default_timeout=20).run()
                app.switch_page(SETTINGS).run()
                self.assertFalse(app.exception or app.error)
                self.assertEqual(app.selectbox(key="embedding_picker").value, QWEN_EMBED)
                app.selectbox(key="embedding_picker").set_value(SECOND).run()
                app.switch_page("pages/1_Build_Index.py").run()
                next(b for b in app.button if b.label == "Index new or changed sources").click().run()
                self.finish_job(app)
                self.assertEqual(app.metric[3].value, "0")
                app.switch_page(SETTINGS).run()
                self.assertFalse(app.exception or app.error)
                self.assertEqual(app.selectbox(key="rag_answer_model").value, QWEN_TEXT)
                app.selectbox(key="rag_answer_model").set_value(QWEN_VISION).run()
                app.switch_page("app.py").run()
                app.text_area[0].input("Example?")
                next(b for b in app.button if b.label == "Find evidence").click().run()
                next(b for b in app.button if b.label == "Generate answer").click().run()
                self.assertFalse(app.exception or app.error)
                record = log.call_args.args[1]
                self.assertEqual((record["embedding_model"], record["answer_model"]), (SECOND, QWEN_VISION))
                app.switch_page(SETTINGS).run()
                app.selectbox(key="embedding_picker").set_value(QWEN_EMBED).run()
                app.switch_page("pages/1_Build_Index.py").run()
                self.assertEqual(app.metric[3].value, "1")
                app.switch_page(SETTINGS).run()
                app.selectbox(key="embedding_picker").set_value(SECOND).run()
                app.switch_page("pages/1_Build_Index.py").run()
                self.assertEqual(app.metric[3].value, "0")
