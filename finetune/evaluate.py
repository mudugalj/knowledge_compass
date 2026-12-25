"""Evaluate mas610 adapters without touching the app's configuration (models.json is not read or changed).

    python -m finetune.evaluate test --adapters run2 run3        # held-out test split of the run's data
    python -m finetune.evaluate retrieve                         # cache the app's evidence for the question files
    python -m finetune.evaluate app --adapters run2 run3         # answer the cached evidence, score with rag_core.suite
    python -m finetune.evaluate report                           # <reports>/<run>_eval.md

The run (FT_RUN), base model (FT_BASE) and adapters folder (FT_ADAPTERS) come from finetune/settings.py. For a new
run, e.g. FT_RUN=run4, the test split is finetune/data/run4, results go to finetune/reports/run4/, and --adapters
accepts base plus every trained run in the adapters folder.

Decoding is the app's own: `rag_core.generation.local.generate_mlx` (greedy, thinking off, repetition penalty 1.15,
768 tokens), the prompt is `prompt()` with `<|` escaped, and the answer goes through `rag_core.evidence.respond`
(numbered evidence, citation mapping) and `without_echoed_sql`, exactly as LocalChat does for an MLX model.

`retrieve` loads the embedding model and, for questions that need SQL, Qwen3 8B as the SQL writer (through the
collection's own generator). Run it once: the evidence is cached in finetune/reports/app_evidence.json so run2 and
run3 answer the same passages.
"""

from __future__ import annotations

import argparse
import gc
import json
import re
import time
from pathlib import Path

from . import settings

ROOT = Path(__file__).resolve().parents[1]
RUN = settings.run()
BASE = str(settings.base())
ADAPTERS = settings.known_adapters()
DATA = settings.data_dir()
REPORTS = settings.reports_dir()
QUESTION_FILES = [ROOT / "data/questions/mas610_fundamentals.json", ROOT / "data/questions/mas610.json"]
EVIDENCE = ROOT / "finetune/reports/app_evidence.json"  # the app's evidence, shared by every run
NUMBER = re.compile(r"(?<![\w.,])\d+(?:,\d{3})*(?:\.\d+)?(?![\w])")


# ---------------------------------------------------------------- model

def load(adapter: str):
    from mlx_lm import load as mlx_load
    path = ADAPTERS[adapter]
    return mlx_load(BASE, adapter_path=str(path)) if path else mlx_load(BASE)


def generate(pair, content: str) -> str:
    """LocalChat.answer for an MLX model, after the prompt is built."""
    from rag_core.generation.local import final_text, generate_mlx
    from rag_core.generation.prompt import without_echoed_sql
    return without_echoed_sql(final_text(generate_mlx(pair, content, False), False))


class Generator:
    """The `generator.answer(question, evidence_text, images)` interface rag_core.evidence.respond calls."""
    def __init__(self, pair, name):
        self.pair, self.model = pair, name

    def answer(self, question, evidence_text, images=None):
        from rag_core.generation.prompt import prompt
        return generate(self.pair, prompt(question, evidence_text, images or []).replace("<|", "‹|"))


def free(pair) -> None:
    import mlx.core as mx
    del pair
    gc.collect()
    mx.clear_cache()


# ---------------------------------------------------------------- (i) held-out test split

def score_test(record: dict, meta: dict, answer: str) -> dict:
    from rag_core.evidence import ungrounded
    from rag_core.suite import abstained, squash
    user, gold = record["messages"][1]["content"], record["messages"][2]["content"]
    passages = len(re.findall(r"^\[S\d+\] \(source: ", user, re.M))
    cited = {int(n) for n in re.findall(r"\[S(\d+)\]", answer)}
    gold_cited = {int(n) for n in re.findall(r"\[S(\d+)\]", gold)}
    question = user.rsplit("\nQuestion: ", 1)[-1].split("\nAttached source images")[0]
    evidence = user.split("Evidence:\n", 1)[-1].rsplit("\n\nQuestion: ", 1)[0]
    flat = squash(re.sub(r"\[S\d+\]", "", answer))
    gold_numbers = [n for n in NUMBER.findall(re.sub(r"\[S\d+\]", "", gold)) if len(n.replace(",", "")) >= 2]
    negative = bool(meta.get("negative"))
    # the bold values of the target answer (XML element, data type, count, verdict): the facts it must state
    keys = [b for b in re.findall(r"\*\*(.+?)\*\*", gold) if not b.endswith(":") and not negative]
    return {
        "family": meta["family"], "negative": negative,
        "citation_present": bool(cited) if gold_cited else None,
        "citation_valid": bool(cited) and all(1 <= n <= passages for n in cited) if gold_cited else None,
        "right_passage": bool(cited & gold_cited) if gold_cited else None,
        "key_facts": all(squash(k.rstrip(".")) in flat for k in keys) if keys else None,
        "numbers_copied": all(squash(n) in flat for n in gold_numbers) if gold_numbers else None,
        "grounded": not ungrounded(answer, [{"text": evidence, "location": ""}], question),
        "refused": abstained(answer) if negative else None,
        "false_refusal": abstained(answer) and not abstained(gold) if not negative else None,
        "chars": len(answer),
    }


def run_test(adapters: list[str], limit: int | None) -> None:
    records = [json.loads(l) for l in (DATA / "test.jsonl").read_text().splitlines()]
    metas = [json.loads(l) for l in (DATA / "test.meta.jsonl").read_text().splitlines()]
    if limit:
        records, metas = records[:limit], metas[:limit]
    for name in adapters:
        pair = load(name)
        results, start = [], time.time()
        for i, (record, meta) in enumerate(zip(records, metas)):
            try:
                answer = generate(pair, record["messages"][1]["content"])
            except ValueError as exc:
                answer = f"[error] {exc}"
            results.append({"i": i, "answer": answer, **score_test(record, meta, answer)})
        (REPORTS / f"test_{name}.json").write_text(json.dumps(results, indent=1, ensure_ascii=False))
        print(f"{name}: {len(results)} test answers in {time.time() - start:.0f}s")
        free(pair)


# ---------------------------------------------------------------- (ii) the app's question files

def run_retrieve() -> None:
    from rag_core.ingest import open_collection
    from rag_core.suite import load_queries
    collection = open_collection("mas610")
    cached = {}
    for path in QUESTION_FILES:
        for case in load_queries(path):
            try:
                rows, error = collection.retrieve(case["query"], 6), ""
            except Exception as exc:  # as suite.evaluate does: record and continue
                rows, error = [], f"{type(exc).__name__}: {exc}"
            cached[case["id"]] = {"query": case["query"], "rows": rows, "error": error}
            print(case["id"], len(rows), error[:80])
    EVIDENCE.write_text(json.dumps(cached, ensure_ascii=False, default=str))


def run_app(adapters: list[str]) -> None:
    from rag_core.evidence import respond
    from rag_core.suite import evaluate, load_queries, summary
    cached = json.loads(EVIDENCE.read_text())
    for name in adapters:
        pair = load(name)
        generator = Generator(pair, name)

        def retrieve(query, _cache={c["query"]: c for c in cached.values()}):
            item = _cache[query]
            if item["error"]:
                raise RuntimeError(item["error"])
            return item["rows"]

        def answer(query, rows):
            try:
                return respond(generator, query, rows, "", [], "document")["answer"]
            except ValueError as exc:
                return f"[error] {exc}"

        out = {}
        for path in QUESTION_FILES:
            results = evaluate(load_queries(path), retrieve, answer)
            out[path.stem] = {"summary": summary(results), "results": results}
            print(name, path.stem, summary(results))
        (REPORTS / f"app_{name}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str))
        free(pair)


# ---------------------------------------------------------------- report

def _rate(items, key):
    vals = [r[key] for r in items if r.get(key) is not None]
    return (sum(vals), len(vals))


def _fmt(pair):
    n, d = pair
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "–"


def run_report() -> None:
    names = [n for n in ADAPTERS if (REPORTS / f"test_{n}.json").exists() or (REPORTS / f"app_{n}.json").exists()]
    lines = [f"# mas610-{RUN} evaluation", "", "Generated by `python -m finetune.evaluate report`. Decoding as the app: "
             "greedy, thinking off, repetition penalty 1.15, 768 tokens.", ""]
    tests = {n: json.loads((REPORTS / f"test_{n}.json").read_text()) for n in names if (REPORTS / f"test_{n}.json").exists()}
    if tests:
        keys = [("citation_present", "Cites a passage"), ("citation_valid", "Every [S#] exists"),
                ("right_passage", "Cites the right passage"), ("key_facts", "States the key facts (bold values of the target)"),
                ("numbers_copied", "Numbers copied exactly"),
                ("grounded", "No number or code outside the evidence"), ("refused", "Refuses when it should"),
                ("false_refusal", "Refuses when it should not (lower is better)")]
        size = len(next(iter(tests.values())))
        lines += [f"## Held-out test split ({size} examples, 6 unseen reports + held-out sections and variants)", "",
                  "| Measure | " + " | ".join(tests) + " |", "| --- |" + " --- |" * len(tests)]
        lines += [f"| {label} | " + " | ".join(_fmt(_rate(tests[n], k)) for n in tests) + " |" for k, label in keys]
        chars = {n: sorted(r["chars"] for r in t) for n, t in tests.items()}
        lines.append("| Median answer length (chars) | " + " | ".join(str(c[len(c) // 2]) for c in chars.values()) + " |")
        fams = sorted({r["family"] for t in tests.values() for r in t})
        lines += ["", "By family (states the key facts; for refusals, refuses):", "",
                  "| Family | n | " + " | ".join(tests) + " |", "| --- | --- |" + " --- |" * len(tests)]
        for f in fams:
            cells = []
            for n, t in tests.items():
                items = [r for r in t if r["family"] == f]
                key = "refused" if f == "refusal" else "key_facts"
                cells.append(_fmt(_rate(items, key)))
            lines.append(f"| {f} | {sum(1 for r in next(iter(tests.values())) if r['family'] == f)} | " + " | ".join(cells) + " |")
    apps = {n: json.loads((REPORTS / f"app_{n}.json").read_text()) for n in names if (REPORTS / f"app_{n}.json").exists()}
    if apps:
        lines += ["", "## The app's question files (same cached evidence for every model, scored by rag_core.suite)", "",
                  "| File | Measure | " + " | ".join(apps) + " |", "| --- | --- |" + " --- |" * len(apps)]
        for stem in next(iter(apps.values())):
            res = {n: a[stem]["results"] for n, a in apps.items()}
            lines.append(f"| {stem} | answers correct (facts or refusal) | " + " | ".join(
                a[stem]["summary"]["answer_ok"] for a in apps.values()) + " |")
            lines.append(f"| {stem} | answers with ungrounded numbers or codes | " + " | ".join(
                str(sum(1 for r in res[n] if r["ungrounded"])) for n in apps) + " |")
            negs = {n: [r for r in res[n] if r["id"] in NEGATIVE_IDS] for n in apps}
            if any(negs.values()):
                from rag_core.suite import abstained
                lines.append(f"| {stem} | refuses mas610-55, 56, 58, 59, 60 | " + " | ".join(
                    f"{sum(1 for r in negs[n] if abstained(r['answer']))}/{len(negs[n])}" for n in apps) + " |")
        lines += ["", "### Per question (fundamentals)", "", "| id | expected | " + " | ".join(apps) + " |",
                  "| --- | --- |" + " --- |" * len(apps)]
        stem = "mas610_fundamentals"
        if all(stem in a for a in apps.values()):
            first = next(iter(apps.values()))[stem]["results"]
            for i, r in enumerate(first):
                marks = []
                for n, a in apps.items():
                    x = a[stem]["results"][i]
                    marks.append({True: "pass", False: "FAIL", None: "–"}[x["answer_ok"]] + (" ⚠" if x["ungrounded"] else ""))
                lines.append(f"| {r['id']} | {r['expected'][:40]} | " + " | ".join(marks) + " |")
    (REPORTS / f"{RUN}_eval.md").write_text("\n".join(lines) + "\n")
    print(REPORTS / f"{RUN}_eval.md")


NEGATIVE_IDS = {"mas610-55", "mas610-56", "mas610-58", "mas610-59", "mas610-60"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=["test", "retrieve", "app", "report"])
    default = ["run2", "run3"] if RUN == "run3" else ["run3", RUN]
    parser.add_argument("--adapters", nargs="+", default=[a for a in default if a in ADAPTERS], choices=list(ADAPTERS))
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    REPORTS.mkdir(parents=True, exist_ok=True)
    if args.step == "test":
        run_test(args.adapters, args.limit)
    elif args.step == "retrieve":
        run_retrieve()
    elif args.step == "app":
        run_app(args.adapters)
    run_report()


if __name__ == "__main__":
    main()
