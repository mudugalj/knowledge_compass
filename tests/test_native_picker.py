"""Test desktop selection and cancellation without opening GUI windows."""

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from rag_evidence_app.browser import _browse, _start_folder
from rag_evidence_app.native_picker import pick_path


class NativePicker(TestCase):
    @patch("rag_evidence_app.native_picker.sys.platform", "darwin")
    @patch("rag_evidence_app.native_picker.subprocess.run")
    def test_mac_paths_are_arguments_and_cancel_returns_none(self, run):
        folder = Path('/Users/Example/Team "π" & Research')
        file = folder / "Q1 report.pdf"
        run.return_value.stdout = f"{file}\n"
        self.assertEqual(pick_path("file", folder), file)
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["/usr/bin/osascript", "-e"])
        self.assertEqual(command[-2:], ["file", str(folder)])
        self.assertNotIn(str(folder), command[2])
        run.return_value.stdout = f"{folder}/\n"
        self.assertEqual(pick_path("folder", folder), folder)
        self.assertEqual(run.call_args.args[0][-2:], ["folder", str(folder)])
        run.return_value.stdout = "\n"
        self.assertIsNone(pick_path("folder", folder))

    def test_invalid_selection_or_picker_failure_keeps_the_active_source(self):
        with TemporaryDirectory() as tmp, patch("rag_evidence_app.browser.st") as ui:
            root = Path(tmp) / "allowed"
            root.mkdir()
            active = root / "current.pdf"
            active.touch()
            other = root / "other.bin"
            other.touch()
            ui.session_state.rag_source_path = str(active)
            with patch.dict(os.environ, {"RAG_SOURCE_ROOTS": str(root)}):
                self.assertEqual(_start_folder(str(tmp)).resolve(), root.resolve())
                for result in (Path(tmp), other, root / "deleted.pdf", subprocess.TimeoutExpired("picker", 300)):
                    with self.subTest(result=result), patch("rag_evidence_app.browser.pick_path",
                                                            side_effect=[result]):
                        ui.warning.reset_mock()
                        _browse("folder" if result == Path(tmp) else "file")
                        ui.warning.assert_called_once()
                        self.assertEqual(ui.session_state.rag_source_path, str(active))
