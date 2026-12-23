"""Select a path on the local desktop without uploading or copying the source."""

import subprocess
import sys
from pathlib import Path
from typing import Literal

Kind = Literal["file", "folder"]

# Pass the starting directory as an argument so spaces and quotes stay literal.
# macOS reports Cancel as error -128. Return an empty selection only in that case.
_MAC_PICKER = """
on run argv
    set startFolder to (POSIX file (item 2 of argv)) as alias
    try
        activate
        if item 1 of argv is "folder" then
            set picked to choose folder with prompt "Choose a source folder" default location startFolder
        else
            set picked to choose file with prompt "Choose a source file" default location startFolder
        end if
        return POSIX path of picked
    on error number -128
        return ""
    end try
end run
"""


def pick_path(kind: Kind, start: Path) -> Path | None:
    """Open the chooser in its own process, outside Streamlit's worker thread."""
    if sys.platform == "darwin":
        command = ["/usr/bin/osascript", "-e", _MAC_PICKER]
    else:
        command = [sys.executable, "-I", str(Path(__file__).resolve())]
    result = subprocess.run(
        [*command, kind, str(start)], capture_output=True, text=True, encoding="utf-8",
        check=True, timeout=300,
    )
    selection = result.stdout.removesuffix("\n")
    return Path(selection) if selection else None


if __name__ == "__main__":
    # Other desktops can use Python's optional Tk file dialogs.
    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    try:
        dialog = filedialog.askdirectory if sys.argv[1] == "folder" else filedialog.askopenfilename
        path = dialog(parent=root, initialdir=sys.argv[2])
        if path:
            sys.stdout.buffer.write(path.encode("utf-8"))
    finally:
        root.destroy()
