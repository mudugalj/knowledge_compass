import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from rag_core.ingest import FileReport, IngestReport

APP = Path(__file__).parent.parent / "rag_evidence_app/app.py"
PAGE = "pages/0_Sources.py"


class SourcesPageTests(unittest.TestCase):
    @staticmethod
    def build_button(app: AppTest, label: str = "Build all"):
        return next(b for b in app.button if b.label == label)

    def open(self) -> AppTest:
        return AppTest.from_file(str(APP), default_timeout=30).run().switch_page(PAGE).run()

    def test_build_waits_for_a_folder(self):
        app = self.open()
        self.assertTrue(self.build_button(app).disabled)
        self.assertFalse(app.exception)

    def test_a_bad_folder_is_a_hint_not_an_error(self):
        app = self.open()
        app.text_input[0].set_value("/no/such/folder").run()
        self.build_button(app).click().run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertIn("Check the folder path", app.info[0].value)

    def test_scan_lists_every_file_and_waits_for_a_choice(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "notes.md").write_text("# Notes\nHello")
            (Path(folder) / "data.csv").write_text("a,b\n1,2\n")
            app = self.open()
            app.text_input[0].set_value(folder).run()
            self.build_button(app, "Scan and choose").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.subheader[0].value, f"{Path(folder).name} · 3 items")  # notes.md, data.csv, data.csv (rows)
        labels = [b.label for b in app.button]
        self.assertIn("Load 0 into database", labels)
        self.assertIn("Embed 0 documents", labels)
        self.assertTrue(self.build_button(app, "Embed 0 documents").disabled)

    def test_a_good_folder_reports_what_happened(self):
        report = IngestReport("demo", [FileReport("a.pdf", "ready"), FileReport("b.xlsx", "text only")], chunks=12)
        with tempfile.TemporaryDirectory() as folder, patch("rag_core.ingest.ingest", return_value=report):
            app = self.open()
            app.text_input[0].set_value(folder).run()
            self.build_button(app).click().run()
        self.assertFalse(app.exception)
        self.assertIn("12 searchable passages", app.success[0].value)


if __name__ == "__main__":
    unittest.main()
