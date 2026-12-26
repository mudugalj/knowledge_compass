"""A project opened for questions: search every file, ask its tables in SQL, choose the evidence, answer."""

from contextlib import contextmanager
from pathlib import Path

from . import retrieval, tracing
from .answer import budget, respond
from .chunking import DEFAULT_STRATEGY, embedding_text
from .config import EMBEDDER, checksum
from .index import Index
from .models import chat, embed
from .readers import SQL
from .retrieval import ScoringContext, expand, for_scope, scoring_context, synonym_groups
from .tables import MAX_DATASETS_QUERIED, MAX_JOINED_TABLES, BigSource, cell_evidence

TOP_K = 5


def diversify(ranked: list[dict], k: int) -> list[dict]:
    """Top k passages, best first, but no one file fills more than half and narrated table rows no more than two thirds.

    Thousands of near-identical rows would otherwise push a policy or a slide out of the results. Unused room is refilled
    from the skipped passages, so a collection with a single source still returns k."""
    per_file, tables = -(-k // 2), -(-2 * k // 3)
    chosen, skipped, files, table_rows = [], [], {}, 0
    for item in ranked:
        name, is_table = item.get("source_file"), item.get("source_type") == "table_text"
        if len(chosen) >= k:
            break
        if files.get(name, 0) >= per_file or (is_table and table_rows >= tables):
            skipped.append(item)
            continue
        chosen.append(item)
        files[name] = files.get(name, 0) + 1
        table_rows += is_table
    return chosen + skipped[:k - len(chosen)]


class Collection:
    """`sources` are dataset members; `scope` is the project name, which picks its profile in profiles.json."""

    def __init__(self, sources: list[dict], model: str | None = None, *, strategy: str = DEFAULT_STRATEGY,
                 embedding: str = EMBEDDER, folder: Path | None = None, scope: str = "", think: bool | None = None):
        self.sources, self.scope, self.embedding = sources, scope, embedding
        self.generator = chat(model, think=think)
        self.big = [BigSource(s) for s in sources if s["connector"] == SQL]
        self.indexes = [(s, Index(Path(s["path"]), s["connector"], s.get("chunking") or strategy, embedding, folder))
                        for s in sources if s["connector"] != SQL]
        self._scoring = (None, None)

    # ---- retrieval --------------------------------------------------------------------------------------------
    def require_ready(self) -> None:
        stale = [s["label"] for s, index in self.indexes if not index.load()]
        if stale or not self.sources:
            if len(stale) == len(self.indexes):  # every index at once: most likely the embedding model was moved or replaced
                raise ValueError("Build this project again on the Data page: its files or the embedding model changed.")
            raise ValueError(f"Build this project again on the Data page. New or changed: {', '.join(stale[:5])}.")

    def scope_names(self) -> list[str]:
        return [self.scope, *dict.fromkeys(s["dataset"] for s in self.sources if s.get("dataset"))]

    def scoring(self) -> ScoringContext:
        """Word statistics over every passage, built once per index snapshot."""
        key = tuple(index.snapshot for _, index in self.indexes)
        if self._scoring[0] != key:
            texts = [embedding_text(r) for _, index in self.indexes for r in index.records]
            self._scoring = key, ScoringContext(texts, synonym_groups(*self.scope_names()))
        return self._scoring[1]

    @contextmanager
    def _settings(self):
        """The caller's retrieval settings, or else this project's profile."""
        chosen = retrieval.explicit()
        source = "chosen for this run" if chosen else "project profile"
        chosen = chosen or for_scope(*self.scope_names())
        with retrieval.using(chosen), scoring_context(self.scoring()):
            with tracing.span("retrieval.settings", "check", applied=chosen.label(), source=source):
                pass
            yield chosen

    def retrieve(self, question: str, limit: int | None = None) -> list[dict]:
        """Evidence for a question, best first: exact table results, then passages."""
        limit = limit or TOP_K
        self.require_ready()
        with self._settings() as config:
            with tracing.span("retrieve.documents", "stage") as step:
                documents = self.documents(question, limit, config)
                step.set(passages=len(documents), sources=sorted({r["source_file"] for r in documents}))
            with tracing.span("cells.lookup", "tool") as step:
                try:
                    data = cell_evidence(question, self.big)
                except Exception as exc:  # an unreadable table must never break the answer
                    data = []
                    step.set(failed=type(exc).__name__)
                step.set(found=len(data), skipped=not data)
            if not data:  # an exact cell lookup beats a model-written query, so it replaces it
                with tracing.span("sql", "tool") as step:
                    data = self.sql_evidence(question)
                    step.set(found=len(data), skipped=not data, sql=data[0]["metadata"].get("sql", "") if data else "")
            if config.supersede:
                with tracing.span("supersede", "check") as step:
                    kept = self.superseded(documents, data)
                    step.set(dropped=len(documents) - len(kept), skipped=len(kept) == len(documents))
                    documents = kept
            with tracing.span("budget", "check", limit=limit) as step:
                chosen = budget(data + documents, limit)
                step.set(kept=len(chosen), evidence=[r["location"] for r in chosen])
        return chosen

    def documents(self, question: str, k: int, config: retrieval.Settings) -> list[dict]:
        """Ranked passages. With rewrite or decomposition on, a passage keeps its best score over all queries."""
        best: dict = {}
        queries = expand(question, config, getattr(self.generator, "complete", None))
        for number, query in enumerate(queries, 1):
            with tracing.span("query.search", "stage", query=query, number=number) as step:
                found = self._search(query, k, config)
                step.set(found=len(found))
            for row in found:
                key = (row["location"], row["chunk_id"])
                if key not in best or row["score"] > best[key]["score"]:
                    best[key] = dict(row, matched_query=query) if len(queries) > 1 else row
        candidates = sorted(best.values(), key=lambda item: item["score"], reverse=True)
        if not config.diversify:
            return candidates[:k]
        with tracing.span("diversify", "stage", candidates=len(candidates), limit=k) as step:
            chosen = diversify(candidates, k)
            step.set(kept=len(chosen), files=sorted({r["source_file"] for r in chosen}))
        return chosen

    def _search(self, question: str, k: int, config: retrieval.Settings) -> list[dict]:
        if not self.indexes:
            return []
        with tracing.span("embed.query", "model", model=self.embedding):
            vector = embed(question, self.embedding)
        rows = []
        for source, index in self.indexes:
            with tracing.span("search", "stage", source=source["label"], eligible=len(index.records), dense=config.dense,
                              lexical=config.lexical, acronym=config.acronym, metadata=config.metadata) as step:
                found = index.search(question, vector, k)
                step.set(found=len(found), top=[f"{r['location']} · {r['score']:.2f}" for r in found[:3]])
            rows += [dict(r, location=f"{source['label']}::{r['location']}", source_file=source["label"],
                          source_connector=source["connector"]) for r in found]
        return rows

    def superseded(self, documents: list[dict], data: list[dict]) -> list[dict]:
        """Drop narrated rows of a table that a complete SQL query has just read.

        The query saw every row; a narrated passage is a sample. Side by side, a small model takes a number from the sample."""
        files = {f for row in data if not row["metadata"].get("truncated") for f in row["metadata"].get("files", [])}
        twins = {s["label"] for s, _ in self.indexes if s["connector"] == "table_text" and s["path"] in files}
        return [d for d in documents if d["source_file"] not in twins]

    def sql_evidence(self, question: str) -> list[dict]:
        """Text-to-SQL over the big data files the question seems to be about. Silent when it cannot help.

        In a workspace each dataset is queried on its own, best match first. Files join within a dataset only."""
        complete = getattr(self.generator, "complete", None)
        if not complete:
            return []
        groups: dict[str, list] = {}
        for source in self.big:
            groups.setdefault(source.dataset, []).append(source)
        ranked = []
        for members in groups.values():
            try:
                scores = {id(s): s.score(question) for s in members}
            except Exception:  # an unreadable table only loses its own dataset
                continue
            if best := max(scores.values()):
                ranked.append((best, [s for s in members if scores[id(s)]], members))
        ranked.sort(key=lambda item: -item[0])
        rows = []
        for best, about, members in ranked[:MAX_DATASETS_QUERIED]:
            if best * 2 < ranked[0][0]:  # far weaker than the best match
                continue
            try:
                # Files that share a column with the ones asked about can be joined to them (ticket to change).
                keys = set().union(*(s.columns() for s in about))
                linked = [s for s in members if s not in about and s.columns() & keys]
                rows += BigSource.joined((about + linked)[:MAX_JOINED_TABLES]).evidence(question, complete)
            except Exception:  # a failed side query must never break the answer
                continue
        return rows

    # ---- answer -----------------------------------------------------------------------------------------------
    def answer(self, question: str, evidence: list[dict]) -> dict:
        """One answer from approved evidence. Refuses when a source changed after it was retrieved."""
        if not evidence:
            raise ValueError("No retrieved evidence to answer from.")
        for path, revision in {(r["source"], r["revision"]) for r in evidence}:
            if checksum(Path(path)) != revision:
                raise ValueError(f"{Path(path).name} changed after it was retrieved. Build the project and ask again.")
        return respond(self.generator, question, evidence)
