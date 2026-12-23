"""Small local, append-only run logging shared by both frontends."""

from __future__ import annotations

import json
from .policy import diagnostics
from pathlib import Path


def append_jsonl(path: Path, record: dict) -> None:
    """Append one JSON object per line; never log API credentials."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(diagnostics(record), ensure_ascii=False) + "\n")
