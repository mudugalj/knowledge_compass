"""Sequential indexing and joint retrieval across selected local sources."""

from __future__ import annotations

import json
from contextvars import ContextVar
from pathlib import Path

from rag_chunking import context_text, embedding_text
from rag_core import RAGConfig, RAGPipeline
from rag_core.generation import get_generator
from rag_core.policy import permitted
from rag_core.evidence import budget, check_revision, respond
from rag_core.csv_evidence import table_evidence
from rag_core.retrieval.filters import Filters, choices, select
from rag_core.retrieval import settings as retrieval_settings
from rag_core.retrieval.queries import expand
from rag_core.retrieval import ScoringContext, scoring_context
from rag_core.retrieval.corpus import synonym_groups
from contextlib import contextmanager
from rag_core import tracing

from rag_core.bigdata.cells import cell_evidence
from rag_core.bigdata.source import MAX_DATASETS_QUERIED, MAX_JOINED_TABLES, BigSource
from rag_core.connectors.capabilities import detect as _connector_for, is_table, NATIVE, needs_import
from rag_core.tables.storage import checksum
from rag_core.tables.bulk import expand_tables
from rag_core.tables.xsd import is_schema
from rag_core.tables.families import check_inputs, family_query
MAX_DISCOVERED_FILES = 5_000


def discover_sources(location: str, pdf_connector: str = "pdf_images") -> tuple[list[dict], list[str]]:
    """Detect supported files in one selected file or a folder tree."""
    if not location.strip():
        return [], []
    root = Path(location).expanduser().absolute()
    if not permitted(root):
        return [], ["Select a path inside the configured source roots."]
    if root.is_file():
        candidates = [root]
        label_root = root.parent
    elif root.is_dir():
        candidates = []
        ignored = {".git", "__pycache__", "node_modules", ".venv", "venv", "vendor", "build", "dist", "models", "generated"}
        for path in root.rglob("*"):
            if not path.is_file() or not permitted(path) or any(part.startswith(".") or part in ignored for part in path.relative_to(root).parts):
                continue
            candidates.append(path)
            if len(candidates) > MAX_DISCOVERED_FILES:
                return [], [f"Folder contains more than {MAX_DISCOVERED_FILES:,} files; choose a narrower folder."]
        label_root = root
    else:
        return [], [f"Path does not exist: {root}"]

    sources = []
    skipped = []
    for path in sorted(candidates):
        if path.name.startswith(("~$", "rag_index_", "rag_runs")):
            continue
        try:
            detected = _connector_for(path)
        except Exception:
            skipped.append(f"Cannot parse {path.name}. Clean up the file and re-upload it.")
            continue
        if not detected:
            skipped.append(f"Unsupported format · {path.relative_to(label_root)}")
            continue
        connector, format_name = detected
        if format_name == "PDF":
            connector = pdf_connector
        try:
            label = str(path.relative_to(label_root))
        except ValueError:
            label = path.name
        sources.append({
            "path": str(path), "label": label, "connector": connector,
            "format": format_name, "size_bytes": path.stat().st_size,
        })
    return sources, skipped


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


# retrieve() records the retrieval settings once; documents() called inside it does not repeat them.
_SETTINGS_SHOWN: ContextVar[bool] = ContextVar("rag_settings_shown", default=False)

class RAGCollection:
    """Compose per-source cached indexes behind one retrieval/answer interface."""

    def __init__(self, sources: list[dict], chunking_strategy: str,
                 embedding_model: str, answer_model: str, top_k: int | None = None,
                 rag_version: int = 20, cache_dir: Path | None = None, vector_backend="memory", think=None,
                 scope: str = ""):
        self.scope = scope  # workspace or dataset name: picks its profile in retrieval_profiles.json
        self._scoring_cache = (None, None)
        self.sources = sources
        self.generator = get_generator("auto", answer_model, think)
        self.tables = expand_tables([s for s in sources if is_table(s)])
        self.native = []
        self.big = [BigSource(s) for s in sources if s["connector"] == "sql_big"]
        self.chunking_strategy = chunking_strategy
        self.top_k = top_k if top_k is not None else (8 if any(map(is_schema, self.tables)) else 5)
        self.pipelines: list[tuple[dict, RAGPipeline]] = []
        for source in sources:
            if is_table(source) or source["connector"] == "sql_big":
                continue
            config = RAGConfig(
                source_path=Path(source["path"]), connector=source["connector"],
                chunking_strategy=source.get("chunking") or chunking_strategy, embedding_model=embedding_model,
                answer_model=answer_model, top_k=self.top_k, rag_version=rag_version,
                cache_dir=cache_dir, vector_backend=vector_backend, think=think,
                metadata=json.dumps(source["metadata"], sort_keys=True) if source.get("metadata") else "",
            )
            target = self.native if source["connector"] in NATIVE else self.pipelines
            target.append((source, RAGPipeline(config)))

    def cache_status(self) -> list[tuple[dict, bool]]:
        return [(source, pipeline.load_cached_index()) for source, pipeline in self.pipelines]

    def index(self, progress=None, rebuild: bool = False) -> list[dict]:
        """Build/reuse indexes one source at a time, reporting nested progress."""
        summaries = []
        total_sources = len(self.pipelines)
        for source_no, (source, pipeline) in enumerate(self.pipelines, start=1):
            if progress:
                progress(source, source_no, total_sources, "start", 0, 0)

            def chunk_progress(done: int, total: int) -> None:
                if progress:
                    progress(source, source_no, total_sources, "embed", done, total)

            def stage(message: str) -> None:
                if progress:
                    progress(source, source_no, total_sources, message, 0, 0)

            try:
                records = pipeline.index(progress=chunk_progress, rebuild=rebuild, stage=stage)
            except ValueError as error:  # one unreadable file must not stop the others
                summaries.append({"source": source, "stats": {}, "chunk_count": 0, "error": str(error)})
                continue
            summaries.append({
                "source": source, "stats": pipeline.index_stats,
                "chunk_count": len(records),
            })
            if progress:
                progress(source, source_no, total_sources, "complete", len(records), len(records))
        return summaries

    def filter_choices(self):
        options = choices((s["label"], p.records) for s, p in self.pipelines)
        if self.native:
            options.setdefault("source", []).extend(s["label"] for s, _ in self.native)
            options.setdefault("source_type", []).extend(sorted({s["connector"] for s, _ in self.native}))
        if self.tables:
            options.setdefault("source", []).extend(s["label"] for s in self.tables)
            options.setdefault("revision", []).extend(checksum(Path(s["path"])) for s in self.tables)
            kinds = {"sql_table" if s.get("binding") else "csv_large" for s in self.tables}
            options.setdefault("source_type", []).extend(sorted(kinds))
        return options

    def require_ready(self):
        if not self.sources or not all(ok for _, ok in self.cache_status()):
            raise ValueError("Review missing or changed sources before asking a question.")

    def scope_names(self) -> list[str]:
        return [self.scope, *dict.fromkeys(s.get("dataset", "") for s in self.sources if s.get("dataset"))]

    def scoring(self) -> ScoringContext | None:
        """Word statistics over every passage of the collection, built once per index snapshot."""
        try:
            key = tuple(p.snapshot for _, p in self.pipelines)
            if self._scoring_cache[0] != key:
                texts = [embedding_text(r) for _, p in self.pipelines for r in p.records]
                self._scoring_cache = (key, ScoringContext(texts, synonym_groups(*self.scope_names())))
            return self._scoring_cache[1]
        except Exception:  # statistics are an improvement, never a requirement
            return None

    @contextmanager
    def retrieval_scope(self):
        """Use the caller's retrieval settings, or else this dataset's profile; and the dataset-wide statistics."""
        chosen = retrieval_settings.explicit() or retrieval_settings.for_scope(*self.scope_names())
        with retrieval_settings.using(chosen), scoring_context(self.scoring()):
            yield chosen

    def documents(self, question: str, limit=None, filters: Filters | None = None) -> list[dict]:
        # Agents call this directly: record the settings here too, unless retrieve() already did.
        announce = not _SETTINGS_SHOWN.get()
        came_from = "chosen for this run" if retrieval_settings.explicit() else "dataset profile"
        with self.retrieval_scope() as chosen:
            if announce:
                with tracing.span("retrieval.settings", "check", applied=chosen.label(), source=came_from):
                    pass
            return self._documents(question, limit, filters)

    def _documents(self, question: str, limit=None, filters: Filters | None = None) -> list[dict]:
        """Ranked passages from documents and code files only.

        With query rewrite or decomposition on (retrieval settings), each query is searched and a passage keeps its
        best score over all of them; diversity is applied once, at the end."""
        config = retrieval_settings.current()
        k = limit or self.top_k
        queries = expand(question, config, getattr(self.generator, "complete", None)) if config.uses_model or \
            config.decompose != "off" else [question]
        if len(queries) == 1:
            candidates = self._candidates(question, k, filters)
        else:
            best: dict = {}
            for number, query in enumerate(queries):
                with tracing.span("query.search", "stage", query=query, number=number + 1) as step:
                    found = self._candidates(query, k, filters)
                    step.set(found=len(found))
                for row in found:
                    key = (row["location"], row.get("chunk_id"))
                    if key not in best or row["score"] > best[key]["score"]:
                        best[key] = dict(row, matched_query=query)
            candidates = sorted(best.values(), key=lambda item: item["score"], reverse=True)
        if not config.diversify:
            return candidates[:k]
        with tracing.span("diversify", "stage", candidates=len(candidates), limit=k) as step:
            chosen = diversify(candidates, k)
            step.set(kept=len(chosen), files=sorted({r["source_file"] for r in chosen}))
        return chosen

    def _candidates(self, question: str, k: int, filters: Filters | None) -> list[dict]:
        """Every source's best passages for one query, merged and sorted by score."""
        filters = filters or Filters()
        self.eligible_count = 0
        embed = self.pipelines[0][1].embedder.embed if self.pipelines else None
        topic = embed(filters.topic) if filters.topic.strip() and embed else None
        query_vector = None
        candidates = []
        config = retrieval_settings.current()
        for source, pipeline in self.pipelines:
            rows = select(pipeline.records, source["label"], filters, topic)
            if not rows:
                continue
            self.eligible_count += len(rows)
            if query_vector is None:
                with tracing.span("embed.query", "model", model=pipeline.config.embedding_model):
                    query_vector = embed(question)
            with tracing.span("search", "stage", source=source["label"], eligible=len(rows),
                              dense=config.dense, lexical=config.lexical, acronym=config.acronym,
                              metadata=config.metadata) as step:
                found = pipeline.search(question, query_vector, rows, k)
                step.set(found=len(found), top=[f"{r.get('location', '')} · {r['score']:.2f}" for r in found[:3]])
            for item in found:
                item = dict(item)
                local_location = item.get("location", f"page={item['page']}")
                item["local_location"] = local_location
                item["location"] = f"{source['label']}::{local_location}"
                item["source_file"] = source["label"]
                item["source_connector"] = source["connector"]
                candidates.append(item)
        for source, pipeline in self.native:
            if filters.topic or source["label"] not in filters.fields.get("source", [source["label"]]):
                continue
            # File-level filters use the dataset-relative label, also for nested code folders.
            scoped = Filters({k: v for k, v in filters.fields.items() if k != "source"})
            for hit in pipeline.retrieve(question, k, scoped):
                candidates.append(dict(hit, local_location=hit["location"], source_file=source["label"],
                                       location=f"{source['label']}::{hit['location']}"))
        candidates.sort(key=lambda item: item["score"], reverse=True)
        return candidates

    def retrieve(self, question: str, limit=None, filters: Filters | None = None, csv_plans=None) -> list[dict]:
        """Filter first, embed each query once, then rank across sources."""
        came_from = "chosen for this run" if retrieval_settings.explicit() else "dataset profile"
        with self.retrieval_scope() as chosen:
            with tracing.span("retrieval.settings", "check", applied=chosen.label(), source=came_from):
                pass
            shown = _SETTINGS_SHOWN.set(True)
            try:
                return self._retrieve(question, limit, filters, csv_plans)
            finally:
                _SETTINGS_SHOWN.reset(shown)

    def _retrieve(self, question: str, limit=None, filters: Filters | None = None, csv_plans=None) -> list[dict]:
        self.require_ready()
        filters = filters or Filters()
        self.eligible_count = 0
        missing = [s["label"] for s in self.tables if needs_import(s)]
        if missing and csv_plans is None:
            raise ValueError("Load these data files into a table on Index or exclude them first. " + ", ".join(missing))
        # An all-family count must cover every mapped cell. Restricting it to
        # whichever Markdown sections rank in the first few results loses families.
        for source in self.tables:
            catalog = source.get("binding", {}).get("family_catalog")
            if catalog:
                check_inputs(catalog)
                if csv_plans is None and not filters.topic and family_query(question, catalog):
                    return table_evidence(self.tables, question, [], None, filters, limit or self.top_k)
        with tracing.span("retrieve.documents", "stage") as step:
            documents = self.documents(question, limit, filters)
            step.set(passages=len(documents), sources=sorted({r["source_file"] for r in documents}))
        if self.tables:
            with tracing.span("tables", "store") as step:
                data = table_evidence(self.tables, question, documents, csv_plans, filters, limit or self.top_k)
                step.set(rows=len(data))
        else:
            data = table_evidence(self.tables, question, documents, csv_plans, filters, limit or self.top_k)
        with tracing.span("cells.lookup", "tool") as step:
            try:
                cells = cell_evidence(question, self.big)
            except Exception as exc:  # an unreadable table must never break the answer
                cells = []
                step.set(failed=f"{type(exc).__name__}")
            step.set(found=len(cells), skipped=not cells)
        # An exact cell lookup beats a model-written query, so it replaces it.
        if cells:
            data = cells + data
        else:
            with tracing.span("sql", "tool") as step:
                rows = self.sql_evidence(question)
                step.set(found=len(rows), skipped=not rows,
                         sql=rows[0]["metadata"].get("sql", "") if rows else "")
            data = data + rows
        if retrieval_settings.current().supersede:
            with tracing.span("supersede", "check") as step:
                kept = self.superseded(documents, data)
                step.set(dropped=len(documents) - len(kept), skipped=len(kept) == len(documents))
        else:
            kept = documents
        with tracing.span("budget", "check", limit=limit or self.top_k) as step:
            chosen = budget(data + kept, limit or self.top_k)
            step.set(kept=len(chosen), evidence=[r["location"] for r in chosen])
        return chosen

    def superseded(self, documents: list[dict], data: list[dict]) -> list[dict]:
        """Drop narrated rows of a table that a complete SQL query has just read.

        The query saw every row; a narrated passage is a sample of a few. Left side by side, a small model
        takes a number from the sample (one report's 368 rows) instead of the exact answer (2,140)."""
        files = {str(Path(f)) for row in data if not row["metadata"].get("truncated")
                 for f in row["metadata"].get("files", [])}
        if not files:
            return documents
        twins = {s["label"] for s, _ in self.pipelines if s["connector"] == "table_text" and str(Path(s["path"])) in files}
        return [d for d in documents if d.get("source_file") not in twins]

    def sql_evidence(self, question: str) -> list[dict]:
        """Text-to-SQL over the big data files the question seems to be about. Silent when it cannot help.

        In a workspace each dataset is queried on its own, best match first. Files join within a dataset only."""
        complete = getattr(self.generator, "complete", None)
        if not complete:
            return []
        groups: dict[str, list] = {}
        for source in self.big:
            if not source.private:  # lineage SQL never goes into a model prompt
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

    def answer(self, question: str, evidence: list[dict], include_images: bool = True, profile="document") -> dict:
        """Generate one answer with evidence and any retrieved PDF page images."""
        if not evidence:
            raise ValueError("No retrieved evidence to answer from.")
        contexts = [context_text(item) for item in evidence]
        images: list[tuple[str, bytes]] = []
        for src in self.tables:
            if catalog := src.get("binding", {}).get("family_catalog"):
                check_inputs(catalog)
            approved = [r for r in evidence if r["source_file"] == src["label"]]
            if approved and any(r["revision"] != checksum(Path(src["path"])) for r in approved):
                raise ValueError("The data changed after retrieval. Check the table and find evidence again.")
        for source, pipeline in self.pipelines + self.native:
            check_revision(pipeline, [r for r in evidence if r["source_file"] == source["label"]])
        if include_images and profile == "document":
            # Spend the three-image budget in retrieval rank order across files.
            by_label = {s["label"]: p for s, p in self.pipelines if s["connector"] == "pdf_images"}
            seen = set()
            for item in evidence:
                pipeline = by_label.get(item["source_file"])
                key = (item["source_file"], item["page"])
                if pipeline and not item.get("partial_page") and key not in seen:
                    seen.add(key)
                    check_revision(pipeline, [item])
                    for _, png in pipeline.connector.render_pages(pipeline.source_path, [item["page"]]):
                        images.append((item["location"], png))
                    if len(images) == 3:
                        break
        answer = respond(self.generator, question, evidence, "\n\n".join(contexts), images, profile)
        locations = list(dict.fromkeys(item["location"] for item in evidence))
        return {**answer, "pages": locations, "page_images": images}
