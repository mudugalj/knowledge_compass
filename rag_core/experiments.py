"""Measure every retrieval technique: recall@k and MRR for each combination of switches, on one question file.

    python -m rag_core.experiments mas610 data/questions/mas610.json --preset ablation
    python -m rag_core.experiments mas610 data/questions/mas610.json --preset llm --k 1,3,5,8

One retrieval per question and combination at the largest k; recall@k reads its top k. Only document retrieval is
scored (the part the switches change). A question is scorable when every expected source is a chunked document of
the dataset; questions answered only from database tables are listed apart, never counted as misses.

Reports go to docs/experiments/<date>-<dataset>-<preset>.md and .json.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path
import time

from .retrieval.settings import Settings, using
from .suite import _names, load_queries, source_ok

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "experiments"
KS = (1, 3, 5, 8)
RERANKER = str(ROOT / ".models" / "bge-reranker-base") if (ROOT / ".models" / "bge-reranker-base").is_dir() \
    else "BAAI/bge-reranker-base"

NO_KEYWORDS = dict(lexical=0.0, acronym=0.0)
PRESETS = {
    # Baseline, then one technique removed or added at a time.
    "ablation": [
        ("baseline (all on today)", {}),
        ("dense only", dict(NO_KEYWORDS, metadata=0.0)),
        ("keywords only (no dense)", dict(dense=False)),
        ("without BM25", dict(lexical=0.0)),
        ("without acronym match", dict(acronym=0.0)),
        ("without metadata match", dict(metadata=0.0)),
        ("without diversity", dict(diversify=False)),
        ("+ rerank", dict(rerank=RERANKER)),
        ("+ decompose (rules)", dict(decompose="rules")),
    ],
    # Model-written queries. Slower: one model call per question and switch.
    "llm": [
        ("baseline (all on today)", {}),
        ("+ rewrite (keywords)", dict(rewrite="llm")),
        ("+ rewrite (HyDE)", dict(rewrite="hyde")),
        ("+ decompose (model)", dict(decompose="llm")),
    ],
    # Weights: how much each keyword signal should count.
    "weights": [
        ("baseline (all on today)", {}),
        ("BM25 0.2", dict(lexical=0.2)),
        ("BM25 0.6", dict(lexical=0.6)),
        ("acronym 0.4", dict(acronym=0.4)),
        ("acronym 1.2", dict(acronym=1.2)),
        ("metadata 0.4", dict(metadata=0.4)),
        ("metadata 1.2", dict(metadata=1.2)),
    ],
    # Combinations suggested by the first ablation: drop or soften the keyword signals, keep metadata.
    "combos": [
        ("baseline (all on today)", {}),
        ("dense + metadata", dict(NO_KEYWORDS)),
        ("dense + metadata + acronym", dict(lexical=0.0)),
        ("dense + metadata + BM25 0.2 + acronym 0.4", dict(lexical=0.2, acronym=0.4)),
        ("dense only", dict(NO_KEYWORDS, metadata=0.0)),
        ("baseline without diversity", dict(diversify=False)),
    ],
    # Does a model-written query add anything on top of the best keyword-free combination? Uses the model.
    "combos-llm": [
        ("dense + metadata", dict(NO_KEYWORDS)),
        ("dense + metadata + rewrite (HyDE)", dict(NO_KEYWORDS, rewrite="hyde")),
    ],
    # The BM25 fixes (docs/RARITY_WEIGHTING.md): each alone, then together, then with BM25 off.
    "bm25-fixes": [
        ("before: today's fusion (BM25 0.35)", {}),
        ("+ rarity-weighted acronyms", dict(acronym_idf=True)),
        ("+ codes kept whole", dict(keep_codes=True)),
        ("+ dataset-wide BM25 rarity", dict(bm25_scope="dataset")),
        ("+ synonyms", dict(synonyms=True)),
        ("all four fixes", dict(acronym_idf=True, keep_codes=True, bm25_scope="dataset", synonyms=True)),
        ("BM25 off (no fixes)", dict(lexical=0.0)),
        ("all four fixes, BM25 off", dict(lexical=0.0, acronym_idf=True, keep_codes=True, synonyms=True)),
        ("all four fixes, BM25 0.2", dict(lexical=0.2, acronym_idf=True, keep_codes=True, bm25_scope="dataset",
                                          synonyms=True)),
        ("rarity + synonyms only", dict(acronym_idf=True, synonyms=True)),
    ],
}


@dataclass
class Case:
    id: str
    query: str
    sources: list
    scorable: bool
    reason: str = ""


def chunked_names(collection) -> set[str]:
    names = set()
    for source, pipeline in collection.pipelines:
        names |= _names({"source_file": source["label"], "source": source["path"]})
    return names


def classify(cases: list[dict], names: set[str]) -> list[Case]:
    out = []
    for c in cases:
        if c["negative"]:
            out.append(Case(c["id"], c["query"], [], False, "should be refused"))
        elif not c["sources"]:
            out.append(Case(c["id"], c["query"], [], False, "no expected source"))
        else:
            wanted = [set(s.get("any_of") or [s.get("document")]) for s in c["sources"]]
            chunked = all(w & names for w in wanted)
            out.append(Case(c["id"], c["query"], c["sources"], chunked, "" if chunked else "database tables only"))
    return out


def ranks(case: Case, rows: list[dict]) -> tuple[int | None, int | None]:
    """(rank at which every expected source has appeared, rank of the first expected source); None if never."""
    found = []
    for spec in case.sources:
        hit = next((i for i, row in enumerate(rows, 1) if source_ok(spec, [row])), None)
        found.append(hit)
    if any(f is None for f in found):
        first = min((f for f in found if f is not None), default=None)
        return None, first
    return max(found), min(found)


def score(results: list[dict], ks=KS) -> dict:
    n = len(results)
    out = {f"recall@{k}": round(sum(r["all_at"] is not None and r["all_at"] <= k for r in results) / n, 3) if n else None
           for k in ks}
    out["mrr"] = round(sum(1 / r["first_at"] for r in results if r["first_at"]) / n, 3) if n else None
    out["ms"] = round(sum(r["ms"] for r in results) / n, 1) if n else None
    out["misses"] = [r["id"] for r in results if r["all_at"] is None or r["all_at"] > max(ks)]
    out["misses_at_5"] = [r["id"] for r in results if r["all_at"] is None or r["all_at"] > 5]
    return out


def run_combo(collection, cases: list[Case], settings: Settings, k: int) -> list[dict]:
    results = []
    for case in cases:
        start = time.perf_counter()
        error = ""
        with using(settings):
            try:
                rows = collection.documents(case.query, k)
            except Exception as exc:  # one bad question must not stop the experiment
                rows, error = [], f"{type(exc).__name__}: {exc}"[:200]
        all_at, first_at = ranks(case, rows)
        results.append({"id": case.id, "all_at": all_at, "first_at": first_at, "error": error,
                        "ms": (time.perf_counter() - start) * 1000,
                        "top": [r["location"] for r in rows[:3]]})
    return results


def experiment(dataset: str, questions: str, preset: str = "ablation", ks=KS, combos=None, progress=print) -> dict:
    from .ingest import open_collection
    collection = open_collection(dataset)
    collection.require_ready()
    cases = classify(load_queries(questions), chunked_names(collection))
    scorable = [c for c in cases if c.scorable]
    k = max(ks)
    report = {"dataset": dataset, "questions": str(questions), "preset": preset, "date": date.today().isoformat(),
              "k": list(ks), "scored": len(scorable),
              "not_scored": [{"id": c.id, "reason": c.reason} for c in cases if not c.scorable], "combinations": []}
    for name, values in combos or PRESETS[preset]:
        settings = Settings.from_dict(values)
        progress(f"{name} …")
        results = run_combo(collection, scorable, settings, k)
        summary = score(results, ks)
        report["combinations"].append({"name": name, "settings": settings.as_dict(), "label": settings.label(),
                                       **summary, "per_question": results})
        progress(f"  recall@5 {summary['recall@5']} · mrr {summary['mrr']} · {summary['ms']} ms")
    return report


def markdown(report: dict) -> str:
    ks = report["k"]
    head = "| Combination | " + " | ".join(f"recall@{k}" for k in ks) + " | MRR | ms / question | missed at 5 |"
    lines = [f"# Retrieval experiment: {report['dataset']} · {report['preset']}", "",
             f"{report['date']} · questions: `{report['questions']}` · scored: {report['scored']} · "
             f"one retrieval at k = {max(ks)} per question and combination.", "",
             head, "|" + " --- |" * (len(ks) + 4)]
    base = report["combinations"][0] if report["combinations"] else None
    for c in report["combinations"]:
        cells = []
        for key in [f"recall@{k}" for k in ks] + ["mrr"]:
            value = c[key]
            delta = "" if c is base or base is None else f" ({value - base[key]:+.3f})"
            cells.append(f"{value:.3f}{delta}")
        lines.append(f"| {c['name']} | " + " | ".join(cells) + f" | {c['ms']:.0f} | {', '.join(c['misses_at_5']) or '-'} |")
    if base:
        lines += ["", "## Questions that change against the baseline (found within 5)", ""]
        base_hit = {r["id"]: r["all_at"] is not None and r["all_at"] <= 5 for r in base["per_question"]}
        for c in report["combinations"][1:]:
            hits = {r["id"]: r["all_at"] is not None and r["all_at"] <= 5 for r in c["per_question"]}
            gained = [i for i, h in hits.items() if h and not base_hit[i]]
            lost = [i for i, h in hits.items() if base_hit[i] and not h]
            lines.append(f"- **{c['name']}**: gained {', '.join(gained) or 'none'} · lost {', '.join(lost) or 'none'}")
    lines += ["", "## Not scored", "", *(f"- {x['id']}: {x['reason']}" for x in report["not_scored"]), "",
              "Notes: recall@k = share of questions whose expected sources are all in the top k. MRR = average of "
              "1 / rank of the first expected source. With this many questions one question moves recall by "
              f"{1 / max(report['scored'], 1):.3f}; smaller differences are noise."]
    return "\n".join(lines) + "\n"


def save(report: dict, folder: Path = OUT) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder / f"{report['date']}-{report['dataset']}-{report['preset']}"
    stem.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    stem.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    return stem.with_suffix(".md")


def explain(dataset: str, questions: str, question_id: str, preset: str = "bm25-fixes", k: int = 8) -> str:
    """Markdown: for one question, the top passages under each combination with their score parts."""
    from .ingest import open_collection
    collection = open_collection(dataset)
    collection.require_ready()
    case = next(c for c in classify(load_queries(questions), chunked_names(collection)) if c.id == question_id)
    out = [f"### {case.id}: {case.query}", "",
           "Expected source: " + ", ".join(str(s.get("any_of") or s.get("document")) for s in case.sources), ""]
    for name, values in PRESETS[preset]:
        settings = Settings.from_dict(values)
        with using(settings):
            rows = collection.documents(case.query, k)
        all_at, _ = ranks(case, rows)
        out += [f"**{name}**: expected source at rank {all_at or 'not in top ' + str(k)}", "",
                "| rank | passage | score | dense | BM25 | acronym | metadata |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for i, r in enumerate(rows[:5], 1):
            hit = " ✓" if any(source_ok(s, [r]) for s in case.sources) else ""
            meta = ", ".join(r.get("metadata_match") or []) or "-"
            out.append(f"| {i}{hit} | {r['location'][:70]} | {r['score']:.3f} | {r.get('semantic') or 0:.3f} | "
                       f"{r.get('lexical') or 0:.3f} | {r.get('acronym') or 0:.3f} | {meta} |")
        out.append("")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset")
    parser.add_argument("questions")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="ablation")
    parser.add_argument("--k", default="1,3,5,8")
    parser.add_argument("--explain", metavar="QUESTION_ID",
                        help="print each passage's score parts for one question under every combination of the preset")
    args = parser.parse_args()
    ks = tuple(sorted({int(x) for x in args.k.split(",")}))
    if args.explain:
        print(explain(args.dataset, args.questions, args.explain, args.preset, max(ks)))
        return
    report = experiment(args.dataset, args.questions, args.preset, ks)
    path = save(report)
    print(markdown(report))
    print("written to", path)


if __name__ == "__main__":
    main()
