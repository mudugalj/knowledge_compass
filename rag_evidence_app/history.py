"""Refresh the Judge Scores tab in the one project workbook, only on demand."""

from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
import os
import json
import subprocess

from rag_core.policy import enabled

ROOT = Path(__file__).resolve().parents[1]
RUN_LOG = Path(__file__).with_name("rag_runs.jsonl")
SCORE_XLSX = ROOT / "docs" / "RAG_Tracker.xlsx"


def rebuild_score_workbook():
    if not enabled("RAG_KEEP_EVIDENCE"):
        raise ValueError("Full run retention is disabled.")
    if not SCORE_XLSX.is_file():
        raise ValueError("Place the consolidated RAG_Tracker.xlsx in docs before refreshing scores.")
    base = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node"
    node = base / "bin/node"
    executable = str(node) if node.exists() else which("node")
    if not executable:
        raise ValueError("Refreshing the tracker requires Node.js and @oai/artifact-tool.")
    rows = []
    for path in [RUN_LOG, ROOT / "rag_runs_base.jsonl"]:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            run = json.loads(line)
            judge = run.get("judge")
            if not judge:
                continue
            notes = judge.get("recommendations", []) + judge.get("unsupported_claims", [])
            rows.append([run["timestamp_utc"], run["question"], run.get("answer_model"), run.get("judge_model"),
                         judge.get("overall"), judge.get("correctness"), judge.get("groundedness"),
                         judge.get("citation_support"), judge.get("correction_required"),
                         judge.get("likely_issue"), "\n".join(notes)])
    modified = SCORE_XLSX.stat().st_mtime_ns
    with TemporaryDirectory(dir=SCORE_XLSX.parent) as folder:
        output = Path(folder) / SCORE_XLSX.name
        script = Path(__file__).with_name("refresh_scores.mjs")
        package = os.getenv("RAG_NODE_MODULES", str(base / "node_modules"))
        job = subprocess.run([executable, str(script), str(SCORE_XLSX), str(output), package],
                             text=True, input=json.dumps(rows), capture_output=True, timeout=90)
        if job.returncode:
            raise ValueError("Tracker update failed. Check the workbook and local @oai/artifact-tool installation.")
        if SCORE_XLSX.stat().st_mtime_ns != modified:
            raise ValueError("The tracker changed during refresh. Save and retry.")
        if output.is_file():
            output.replace(SCORE_XLSX)
