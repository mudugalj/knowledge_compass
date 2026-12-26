"""Test an installation, on a laptop or a server: python -m rag.check

Checks the packages, the models, the GPU and, when RAG_MODEL_SERVER is set, the model server; then asks one question.
"""

import importlib.util
import logging
import sys
import time

from . import config, models

PACKAGES = ("llama_cpp", "numpy", "duckdb", "pypdf", "openpyxl", "pyarrow", "defusedxml", "yaml", "flask")


def _packages():
    missing = [name for name in PACKAGES if importlib.util.find_spec(name) is None]
    if missing:
        raise RuntimeError(f"Missing: {', '.join(missing)}. Run: pip install -r requirements.txt")
    return f"Python {sys.version.split()[0]}"


def _gpu():
    from llama_cpp import llama_supports_gpu_offload
    if llama_supports_gpu_offload():
        return "llama-cpp-python was built with GPU support"
    return "no GPU support in llama-cpp-python: models in this process run on the CPU (docs/SETUP_OPTIONS.md)"


def _embedding():
    started = time.monotonic()
    size = len(models.embed("A short passage."))
    return f"{config.model_name(config.EMBEDDER)}, {size} dimensions, {time.monotonic() - started:.1f} s"


def _answer():
    key = config.default_model()
    chat, evidence = models.chat(key, think=False), "[S1] (source: check)\nThe office opens at 9:30."
    chat.complete("Reply with: ready")  # loads the model, so the time below is the speed you will see
    started = time.monotonic()
    text = chat.answer("When does the office open?", evidence)
    if "9:30" not in text:
        raise RuntimeError(f"{config.model_name(key)} answered, but not from the evidence: {text[:200]}")
    return f"{config.model_name(key)}, {time.monotonic() - started:.1f} s: {text[:80]}"


def main() -> int:
    config.load_env()
    logging.getLogger("llama-cpp-python").setLevel(logging.ERROR)  # no GPU start-up log
    failed = 0
    for name, step in (("packages", _packages), ("gpu", _gpu), ("embedding", _embedding), ("answer", _answer)):
        try:
            print(f"ok    {name:10} {step()}", flush=True)
        except Exception as exc:
            failed += 1
            print(f"FAIL  {name:10} {exc}", flush=True)
    print("Everything works." if not failed else f"{failed} problem(s) above.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
