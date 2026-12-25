"""Build a MAS610 training set in MLX chat JSONL: {"messages": [system, user, assistant]}.

    python -m finetune.build_data                  # run3 data: phase 1 + phase 2 families
    python -m finetune.build_data --phase 1        # taxonomy, reference tables and documents only
    FT_RUN=run4 python -m finetune.build_data      # a new run: also reads your own examples (below)

Your own examples: one JSON object per line in finetune/my_examples/*.jsonl (format in
finetune/my_examples_sample.jsonl and docs/MAS610_FINETUNE_GUIDE.md). They go through the same checks as the built-in
families: leakage, citations in range, every number in the evidence. They are added to every run except run3, so
run3's data can be rebuilt exactly; pass --examples to choose another folder, or --no-examples to leave them out.

The user turn is exactly what the app sends the answer model: `prompt(question, numbered_evidence(rows), [])` from
rag_core/generation/prompt.py, with `<|` escaped as LocalChat.answer does, and the system turn is `SYSTEM`.
Writes finetune/data/<run>/{train,valid,test}.jsonl, a parallel *.meta.jsonl per split (family, template, reports,
cells, whether the evidence is synthetic), and leakage.md and data_stats.md in the run's reports folder. The split
seeds stay "run3-…" for every run, so all runs hold out the same reports and their test results can be compared.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

from rag_core.evidence import ungrounded
from rag_core.generation.prompt import SYSTEM, numbered_evidence, prompt

from . import families as fam
from . import leakage, settings

ROOT = Path(__file__).resolve().parents[1]
RUN = settings.run()
OUT = settings.data_dir()
REPORTS = settings.reports_dir()
EXAMPLES = ROOT / "finetune/my_examples"
SEED = 610
TEMPLATE_CAP = 0.10
VALID_REPORTS = 3
TEST_REPORTS = 6        # about 10% of the 57 taxonomy reports, held out entirely


def stable(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:12], 16)


def eval_reports() -> set[str]:
    """Reports any evaluation question names: they never go into the held-out test split (they are excluded or
    reserved already), so the test split measures reports the model has not seen."""
    from .sources import table
    known = set(table("taxonomy")["report"]) | set(table("report_overview")["report"])
    named = set()
    for _, q in leakage.eval_questions():
        named |= {t for t in re.findall(r"\b[A-Z][A-Z0-9_]*\b", q) if t in known}
    for scope, _ in leakage.RESERVED_FACTS:
        if scope in known:
            named.add(scope)
    return named | {"B2_2_I"}  # B2_2_I is the pilot cell's report: keep it in training on purpose


def split_reports() -> tuple[set[str], set[str]]:
    from .sources import table
    reports = sorted(set(table("taxonomy")["report"]) - eval_reports() - leakage.RESERVED_REPORTS)
    ranked = sorted(reports, key=lambda r: stable("run3-split:" + r))
    return set(ranked[:TEST_REPORTS]), set(ranked[TEST_REPORTS:TEST_REPORTS + VALID_REPORTS])


def assign(meta: dict, test: set[str], valid: set[str]) -> str:
    if meta.get("force_split"):  # knowledge-layer examples split by synthetic data variant
        return meta["force_split"]
    reports = set(meta.get("reports") or [])
    if reports & test:
        return "test"
    if reports & valid:
        return "valid"
    if reports:
        return "train"
    bucket = stable("run3-key:" + str(meta.get("split_key") or meta["question"])) % 100
    return "test" if bucket < 8 else "valid" if bucket < 13 else "train"


def render(example: dict) -> tuple[dict, list[dict]]:
    """Number the passages, resolve [[key]] citations and build the exact prompt the app sends."""
    rows = example["rows"]
    text, labels = numbered_evidence(rows)
    keys = {row["_key"]: f"S{i}" for i, row in enumerate(rows, 1) if row.get("_key")}
    answer = re.sub(r"\[\[(\w+)\]\]", lambda m: f"[{keys[m[1]]}]", example["answer"])
    content = prompt(example["question"], text, []).replace("<|", "‹|")
    return {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content},
                         {"role": "assistant", "content": answer}]}, rows


def own_examples(folder: Path) -> list[dict]:
    """Read finetune/my_examples/*.jsonl. Each line:
    {"question": str, "evidence": [{"source": str, "text": str}, ...], "answer": str citing [S1], [S2] ...,
     optional "reports": [str], "cells": [[report, cell]], "refusal": bool, "split": "train"|"valid"|"test"}."""
    out = []
    for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            where = f"{path.name} line {number}"
            try:
                item = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{where}: not valid JSON ({error.msg}).") from None
            question, answer, evidence = item.get("question"), item.get("answer"), item.get("evidence")
            if not (isinstance(question, str) and question.strip() and isinstance(answer, str) and answer.strip()):
                raise ValueError(f"{where}: needs a non-empty \"question\" and \"answer\".")
            if not (isinstance(evidence, list) and evidence and all(
                    isinstance(e, dict) and str(e.get("source", "")).strip() and str(e.get("text", "")).strip()
                    for e in evidence)):
                raise ValueError(f"{where}: \"evidence\" must be a list of {{\"source\", \"text\"}} passages.")
            if item.get("split") not in (None, "train", "valid", "test"):
                raise ValueError(f"{where}: \"split\" must be train, valid or test.")
            rows = [{"location": str(e["source"]).strip(), "text": str(e["text"]).strip()} for e in evidence]
            refusal = bool(item.get("refusal"))
            meta = {"family": "own", "template": f"own_{path.stem}", "question": question.strip(),
                    "reports": sorted(set(item.get("reports") or [])), "cells": [list(c) for c in item.get("cells") or []],
                    "facts": [], "split_key": f"own:{path.stem}:{number}", "source_file": where,
                    "negative": refusal}
            if item.get("split"):
                meta["force_split"] = item["split"]
            out.append({"question": question.strip(), "rows": rows, "answer": answer.strip(), "meta": meta})
    return out


def candidates(rng: random.Random, phase: int) -> list[dict]:
    cells = fam.sample_cells(rng)
    out = []
    out += fam.cell_examples(rng, cells)
    out += fam.sql_examples(rng)
    out += fam.faq_examples(rng)
    out += fam.guideline_examples(rng)
    out += fam.overview_doc_examples(rng)
    out += fam.refusal_examples(rng)
    out += fam.distractor_examples(rng)
    if phase >= 2:
        from . import families_kl
        out += families_kl.examples(rng)
    return out


def cap_templates(items: list[dict], rng: random.Random) -> tuple[list[dict], int]:
    """No question template may exceed TEMPLATE_CAP of the training split (guide 7.3)."""
    limit = max(1, int(TEMPLATE_CAP * len(items)))
    groups = defaultdict(list)
    for item in items:
        groups[item["meta"]["template"].split(".")[0]].append(item)
    kept, dropped = [], 0
    for _, group in groups.items():
        rng.shuffle(group)
        kept += group[:limit]
        dropped += max(0, len(group) - limit)
    return kept, dropped


def build(phase: int, out: Path = OUT, reports: Path = REPORTS, examples: Path | None = None) -> dict:
    rng = random.Random(SEED)
    test_reports, valid_reports = split_reports()
    raw = candidates(rng, phase)
    own = own_examples(examples) if examples else []
    raw += own
    rejected = []  # your own examples that failed a check, with the reason, so they can be fixed
    excluded, invalid = Counter(), Counter()
    examples_by_reason = defaultdict(list)
    splits = defaultdict(list)
    for example in raw:
        meta = example["meta"]
        why = leakage.reason(meta)
        if why:
            kind = why.split(" (")[0].split(" ")[0:2]
            excluded[" ".join(kind)] += 1
            if len(examples_by_reason[" ".join(kind)]) < 4:
                examples_by_reason[" ".join(kind)].append(f"{meta['question']} → {why}")
            if meta["family"] == "own":
                rejected.append(f"{meta['source_file']}: leaks into the evaluation, {why}")
            continue
        record, rows = render(example)
        answer = record["messages"][2]["content"]
        labels = set(re.findall(r"\[(S\d+)\]", answer))
        problem = None
        if any(int(l[1:]) > len(rows) for l in labels):
            problem = "citation out of range"
        elif not meta.get("negative") and not labels and meta["family"] != "refusal":
            problem = "no citation"
        elif ungrounded(answer, rows, example["question"]):
            problem = "number or code not in evidence"
        if problem:
            invalid[problem] += 1
            if meta["family"] == "own":
                rejected.append(f"{meta['source_file']}: {problem}")
            continue
        meta = dict(meta, split=assign(meta, test_reports, valid_reports), chars=len(record["messages"][1]["content"]))
        splits[meta["split"]].append({"record": record, "meta": meta})
    own_before = sum(i["meta"]["family"] == "own" for i in splits["train"])
    splits["train"], capped = cap_templates(splits["train"], rng)
    own_capped = own_before - sum(i["meta"]["family"] == "own" for i in splits["train"])
    out.mkdir(parents=True, exist_ok=True)
    for name in ("train", "valid", "test"):
        items = splits[name]
        rng.shuffle(items)
        with (out / f"{name}.jsonl").open("w") as f, (out / f"{name}.meta.jsonl").open("w") as m:
            for item in items:
                f.write(json.dumps(item["record"], ensure_ascii=False) + "\n")
                m.write(json.dumps(item["meta"], ensure_ascii=False) + "\n")
    stats = {"run": RUN, "phase": phase, "candidates": len(raw),
             "own_examples": {"read": len(own), "rejected": rejected, "dropped_by_template_cap": own_capped}, "excluded": dict(excluded), "invalid": dict(invalid),
             "template_capped": capped, "test_reports": sorted(test_reports), "valid_reports": sorted(valid_reports),
             "splits": {k: len(v) for k, v in splits.items()},
             "families": {k: dict(Counter(i["meta"]["family"] for i in v)) for k, v in splits.items()},
             "templates_train": dict(Counter(i["meta"]["template"].split(".")[0] for i in splits["train"]))}
    (out / "stats.json").write_text(json.dumps(stats, indent=2))
    reports.mkdir(parents=True, exist_ok=True)
    write_leakage(reports / "leakage.md", stats, examples_by_reason)
    write_stats(reports / "data_stats.md", stats, splits)
    return stats


def write_leakage(path: Path, stats: dict, samples: dict) -> None:
    lines = [f"# Leakage control for mas610-{stats['run']}", "",
             "Generated by `python -m finetune.build_data`. The evaluation files `data/questions/mas610.json` (62) and "
             "`data/questions/mas610_fundamentals.json` (23) are never trained on.", "",
             "## Rules", "",
             f"1. **Near-duplicate question**: Jaccard overlap of normalised content tokens ≥ {leakage.THRESHOLD} with "
             "any evaluation question (lower-cased, filler and question words removed, light plural and -ed strip).",
             "2. **Same target cell**: the example is about a (report, cell) an evaluation question names "
             f"({', '.join(f'{r} {c}' for r, c in sorted(leakage.eval_cells()))}), or about any cell of the A1 cover "
             "sheet, which eight evaluation questions cover by element and flag names rather than addresses.",
             "3. **Same fact**: the example states a count or attribute that an evaluation question checks, for example "
             "the cell count of D3_1_II, the B2 family totals, any ranking over all reports, or B1's frequency. The full "
             "list, with the question ids, is `RESERVED_FACTS` in `finetune/leakage.py`.",
             "4. **Held-out reports**: "
             f"{len(stats['test_reports'])} reports ({', '.join(stats['test_reports'])}) are used only in the test "
             f"split and {len(stats['valid_reports'])} ({', '.join(stats['valid_reports'])}) only in validation. "
             "None of them is named by an evaluation question. Examples without a report (FAQ, Guidelines, refusals) "
             "are split by a hash of their source section, so one FAQ question never sits in two splits.", "",
             "## Counts", "", f"Candidates generated: **{stats['candidates']}**", "",
             "| Excluded because | Examples |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in sorted(stats["excluded"].items(), key=lambda x: -x[1])]
    lines += [f"| **total excluded** | **{sum(stats['excluded'].values())}** |", "",
              "Also dropped, as invalid rather than leaked: " +
              (", ".join(f"{k}: {v}" for k, v in stats["invalid"].items()) or "none") +
              f"; template cap (10% of train): {stats['template_capped']}.", "",
              "| Split | Examples |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in stats["splits"].items()]
    lines += ["", "## Examples of excluded questions", ""]
    for kind, items in samples.items():
        lines += [f"- {item}" for item in items[:3]]
    own = stats["own_examples"]
    if own["read"]:
        lines += ["", "## Your own examples", "",
                  f"Read {own['read']}; rejected {len(own['rejected'])}; dropped by the template cap "
                  f"{own['dropped_by_template_cap']}.", ""]
        lines += [f"- {item}" for item in own["rejected"]]
    path.write_text("\n".join(lines) + "\n")


def write_stats(path: Path, stats: dict, splits: dict) -> None:
    lines = [f"# mas610-{stats['run']} data statistics", "", "| Family | train | valid | test |", "| --- | --- | --- | --- |"]
    families = sorted({f for v in stats["families"].values() for f in v})
    for f in families:
        lines.append(f"| {f} | " + " | ".join(str(stats["families"].get(s, {}).get(f, 0)) for s in ("train", "valid", "test")) + " |")
    lines.append("| **total** | " + " | ".join(str(stats["splits"].get(s, 0)) for s in ("train", "valid", "test")) + " |")
    chars = sorted(i["meta"]["chars"] for i in splits["train"])
    if chars:
        lines += ["", f"Prompt length (characters, train): median {chars[len(chars) // 2]}, max {chars[-1]}."]
    lines += ["", "| Template (train) | Examples |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in sorted(stats["templates_train"].items(), key=lambda x: -x[1])]
    path.write_text("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--phase", type=int, choices=(1, 2), default=None,
                        help="1: taxonomy and documents only; 2: also the knowledge layer (default: 2 if present)")
    parser.add_argument("--examples", type=Path, default=None,
                        help="folder of your own *.jsonl examples (default finetune/my_examples, except for run3)")
    parser.add_argument("--no-examples", action="store_true", help="leave your own examples out")
    args = parser.parse_args()
    phase = args.phase
    examples = None if args.no_examples else args.examples or (EXAMPLES if RUN != "run3" else None)
    if phase is None:
        try:
            from . import families_kl  # noqa: F401
            phase = 2
        except ImportError:
            phase = 1
    stats = build(phase, examples=examples)
    print(json.dumps({k: stats[k] for k in ("run", "phase", "candidates", "excluded", "invalid", "splits",
                                            "test_reports", "own_examples")}, indent=1, ensure_ascii=False))
    print(f"Data: {OUT}\nReports: {REPORTS / 'leakage.md'}, {REPORTS / 'data_stats.md'}")


if __name__ == "__main__":
    main()
