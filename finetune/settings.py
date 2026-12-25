"""Where fine-tuning reads and writes. Set these environment variables instead of editing code.

    FT_RUN       name of the run, e.g. run4 (default run3). Adapter folder: $FT_ADAPTERS/mas610-<run>;
                 training data: finetune/data/<run>; reports: finetune/reports/<run>/ (run3's stay in finetune/reports).
    FT_BASE      the MLX base model folder (default ~/Documents/ChatGPT/LLM_FineTuning/models/Qwen3-4B-4bit)
    FT_ADAPTERS  the folder that holds one sub-folder per run (default ~/Documents/ChatGPT/LLM_FineTuning/adapters)

    python -m finetune.settings      # print what a run would use
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_PILOT = Path.home() / "Documents/ChatGPT/LLM_FineTuning"
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def run() -> str:
    name = os.getenv("FT_RUN", "run3").strip()
    if not _NAME.match(name):
        raise ValueError("FT_RUN must be 1-40 lower-case letters, digits, '-' or '_', e.g. run4.")
    return name


def base() -> Path:
    return Path(os.getenv("FT_BASE") or _PILOT / "models/Qwen3-4B-4bit").expanduser()


def adapters_dir() -> Path:
    return Path(os.getenv("FT_ADAPTERS") or _PILOT / "adapters").expanduser()


def adapter(name: str | None = None) -> Path:
    return adapters_dir() / f"mas610-{name or run()}"


def data_dir(name: str | None = None) -> Path:
    return ROOT / "finetune/data" / (name or run())


def reports_dir(name: str | None = None) -> Path:
    name = name or run()
    return ROOT / "finetune/reports" if name == "run3" else ROOT / "finetune/reports" / name


def known_adapters() -> dict[str, Path | None]:
    """'base' (no adapter) plus every trained run in the adapters folder, keyed by run name."""
    found: dict[str, Path | None] = {"base": None}
    folder = adapters_dir()
    if folder.is_dir():
        for path in sorted(folder.glob("mas610-*")):
            if (path / "adapters.safetensors").is_file():
                found[path.name.removeprefix("mas610-")] = path
    return found


if __name__ == "__main__":
    print(f"run       {run()}\nbase      {base()}\nadapter   {adapter()}\n"
          f"data      {data_dir()}\nreports   {reports_dir()}\ntrained   {', '.join(known_adapters())}")
