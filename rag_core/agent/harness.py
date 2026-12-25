"""The model picks tools and writes the answer; the harness decides what it can touch.

An agent is a JSON file in data/agents: a name, the workspace or dataset it is locked to, the tools it may use and
routing instructions. Tools only read. The plan is made once, run, and recorded step by step.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from time import perf_counter

from ..bigdata.cells import _cell_tables, cell_evidence
from ..bigdata.source import BigSource
from ..bigdata.store import connect
from ..connectors.capabilities import is_document
from ..lineage.trace import named_cell
from .. import tracing
from ..evidence import budget, pin
from ..tables.storage import checksum

AGENTS = Path(__file__).resolve().parents[2] / "data" / "agents"
TOOLS = {
    "cell_logic": "Exact definition, formula, inputs and users of a form cell. Input: the question with report and cell.",
    "query_data": "Count, list, group or filter rows in the data tables. Input: one question in plain words.",
    "impact": "Everything that uses a code, dimension, element or field name. Input: that exact identifier only.",
    "search_documents": "Rules, definitions, deadlines and guidance written in the documents. Input: the question.",
    "trace_lineage": "Trace a report cell through its SQL levels down to the source tables (L4 report … L0 source) and explain the logic.",
    "write_spec": "Write a Markdown specification for a business term from the documents, tables and lineage.",
}
# The MAS610 knowledge layer (docs/MAS610_KNOWLEDGE_LAYER.md): taxonomy, ontology, metric registry, facts graph.
KNOWLEDGE = ("find_cell", "get_definition", "get_cell_value", "get_lineage")
KNOWLEDGE_DATA = Path(__file__).resolve().parents[2] / "data" / "mas610_kl"
try:
    from ..knowledge.tools import DESCRIPTIONS as _KNOWLEDGE_DESCRIPTIONS
    TOOLS.update({name: _KNOWLEDGE_DESCRIPTIONS[name] for name in KNOWLEDGE})
except Exception:  # the knowledge layer is optional: without it these tools are simply not offered
    KNOWLEDGE = ()
ROUTED = {"trace_lineage", "write_spec"}  # chosen by the router, never by the model's plan
ROLES = ("primary", "assistant")
MAX_STEPS = 4
# Once the knowledge layer has returned a cell's value, these only repeat it more slowly (10–30 s of SQL writing
# that came back with 0 or 1 rows in testing), so the lead agent skips them.
REDUNDANT_AFTER_VALUE = {"query_data", "cell_logic", "impact"}
EVIDENCE_LIMIT = 10
IDENTIFIER = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b")


@dataclass(frozen=True)
class Agent:
    name: str
    targets: tuple[str, ...]  # workspace or dataset names this agent is locked to
    description: str
    tools: tuple[str, ...]
    instructions: str
    keywords: tuple[str, ...] = ()  # an assistant is invoked when the question has one of these
    role: str = "primary"
    options: dict = field(default_factory=dict, compare=False)  # e.g. levels, synonyms, allow_online
    path: str = ""


def load_agents(folder: Path = AGENTS) -> list[Agent]:
    found = []
    for path in sorted(folder.glob("*.json")):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            tools = tuple(t for t in d["tools"] if t in TOOLS)
            found.append(Agent(d["name"], tuple(d["targets"]), d.get("description", ""), tools,
                               "\n".join(d.get("instructions", [])), tuple(d.get("keywords", [])),
                               d.get("role", "primary"), d.get("options", {}), str(path)))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def team(scope: str, folder: Path = AGENTS) -> tuple[Agent | None, list[Agent]]:
    """The leading agent for a workspace or dataset, and the assistants it can invoke."""
    name = scope.removeprefix("Workspace · ").casefold()
    mine = [a for a in load_agents(folder) if name in {t.casefold() for t in a.targets}]
    return next((a for a in mine if a.role != "assistant"), None), [a for a in mine if a.role == "assistant"]


def hears(agent: Agent, question: str) -> bool:
    return any(re.search(rf"(?i)(?<!\w){re.escape(word)}(?!\w)", question) for word in agent.keywords if word.strip())


@dataclass(frozen=True)
class Route:
    lineage: Agent | None      # assistant that traces a cell
    invoked: tuple             # other assistants whose keywords matched
    ask_primary: bool          # whether the leading agent also answers
    question: str = ""         # the part of the question the leading agent gets
    spec: Agent | None = None  # assistant that writes the whole document by itself


def route(question: str, primary: Agent | None, assistants: list[Agent], cell_ids=()) -> Route:
    cell_ids = list(cell_ids)
    if spec := next((a for a in assistants if "write_spec" in a.tools and hears(a, question)
                     and ASKS_FOR_SPEC.search(question)), None):
        return Route(None, (), False, question, spec)  # the document covers rules, tables and lineage itself
    lineage = next((a for a in assistants if "trace_lineage" in a.tools and cell_ids
                    and (hears(a, question) or named_cell(question, cell_ids))), None)
    invoked = tuple(a for a in assistants if not ROUTED & set(a.tools) and hears(a, question))
    # A pure lineage question needs no document search. A mixed one (lineage and a deadline) gets both.
    ask_primary = bool(primary) and (lineage is None or hears(primary, question))
    own = question
    if lineage and ask_primary:  # the trace wording and cell name would mislead the other search
        clauses = re.split(r"(?i)\s+(?:and also|and|also)\s+|[?;]\s+|\.\s+", question)
        kept = [c for c in clauses if hears(primary, c) and not named_cell(c, cell_ids) and not hears(lineage, c)]
        own = " and ".join(kept) or question
    return Route(lineage, invoked, ask_primary, own)


ASKS_FOR_SPEC = re.compile(
    r"(?i)\b(write|draft|prepare|produce|create|generate|compose|build|give|need|want)\b.*"
    r"\b(specs?|specification|design document|functional document)\b|^\s*(detailed\s+)?(spec|specification)\s+(for|of)\b")


def relevant_tools(rows) -> list[str]:
    """The tools that have something to work on in these resolved sources."""
    big = [BigSource(r) for r in rows if r["connector"] == "sql_big" and not r.get("issue")]
    names = {t.name for source in big for t in source.tables}
    open_tables = any(not source.private for source in big)
    documents = any(is_document(r) for r in rows)
    has = {"cell_logic": bool(list(_cell_tables([s for s in big if not s.private]))),
           "query_data": open_tables, "impact": open_tables, "search_documents": documents,
           "trace_lineage": {"lineage_cells", "lineage_sql"} <= names, "write_spec": documents,
           # The knowledge layer explains MAS610 cells: offered only where the taxonomy table is loaded.
           **{name: KNOWLEDGE_DATA.is_dir() and "taxonomy" in names for name in KNOWLEDGE}}
    return [tool for tool in TOOLS if has.get(tool)]


def involved(way: Route, primary: Agent | None) -> str:
    """Who takes part in a question, in words."""
    helpers = [a.name for a in (way.spec, way.lineage, *way.invoked) if a]
    if not primary:
        return ", ".join(helpers)
    return primary.name + (" · called in " + ", ".join(helpers) if helpers else "")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:60]


def save_agent(definition: dict, path: str = "", folder: Path = AGENTS) -> Path:
    """Create or replace one agent file. Raises ValueError with a message for the person."""
    name = str(definition.get("name", "")).strip()
    if not _slug(name) or len(name) > 60:
        raise ValueError("Enter an agent name of up to 60 characters.")
    if not definition.get("targets"):
        raise ValueError("Attach the agent to at least one workspace or dataset.")
    if not definition.get("tools") or any(t not in TOOLS for t in definition["tools"]):
        raise ValueError("Choose at least one tool.")
    if definition.get("role") not in ROLES:
        raise ValueError("Choose a role.")
    if definition["role"] == "assistant" and not definition.get("keywords") and "trace_lineage" not in definition["tools"]:
        raise ValueError("An assistant needs keywords, or it is never invoked.")
    target = Path(path) if path else folder / f"{_slug(name)}.json"
    for other in load_agents(folder):
        if Path(other.path) == target:
            if not path:
                raise ValueError("That agent name is in use. Choose it under Edit instead.")
            continue
        clash = {t.casefold() for t in other.targets} & {t.casefold() for t in definition["targets"]}
        if clash and definition["role"] == "primary" and other.role != "assistant":
            raise ValueError(f"{other.name} already leads {', '.join(sorted(clash))}. Make this one an assistant.")
    folder.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({**definition, "name": name}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def plan(question: str, agent: Agent, complete) -> list[tuple[str, str]]:
    """Ask the model which tools to use. A cell reference always starts with the exact lookup."""
    steps = []
    if "cell_logic" in agent.tools and re.search(r"(?i)\bcells?\s+[A-Z]{1,3}[0-9]+\b|![A-Z]{1,3}[0-9]+\b", question):
        steps.append(("cell_logic", question))
    tools = [name for name in agent.tools if name not in ROUTED]
    menu = "\n".join(f"- {name}: {TOOLS[name]}" for name in tools)
    with tracing.span("agent.plan", "model", agent=agent.name, tools=list(agent.tools)) as planning:
        reply = complete(
        f"You are {agent.name}. {agent.description}\nTools:\n{menu}\n\nRouting rules:\n{agent.instructions}\n\n"
        f"Question: {question}\n\nWrite the tool calls needed, at most {MAX_STEPS}, one per line as "
        "tool_name: input\nWrite nothing else.")
        planning.set(reply=reply)
    for line in reply.splitlines():
        match = re.match(r"^[\s\-*\d.)]*\**(\w+)\**\s*:\s*(.+?)\s*$", line)
        if match and match[1] in agent.tools:
            # Documents are searched with the person's own words: a rewording often misses the passage.
            step = (match[1], question if match[1] == "search_documents" else match[2].strip("`\"' "))
            if step[1] and step not in steps and not (step[0] == "cell_logic" and any(s[0] == "cell_logic" for s in steps)):
                steps.append(step)
    listing = re.search(r"(?i)\b(which|list|how many)\b.*\b(reports?|forms?|annex(es|ures?)?)\b", question)
    if listing and "query_data" in agent.tools and not any(s[0] in ("cell_logic", "impact", "query_data") for s in steps):
        steps.insert(0, ("query_data", question))
    if not steps:  # an unreadable plan must not leave the question unanswered
        steps = [(name, question) for name in ("search_documents", "query_data") if name in agent.tools]
    steps = [s for s in steps if s[0] not in ROUTED][:MAX_STEPS]
    return steps


def impact_evidence(term: str, collection) -> list[dict]:
    """Where a name appears: rows per report in every table, and the documents that mention it. No model."""
    names = IDENTIFIER.findall(term)
    term = names[0] if names else term.strip().strip(".?")
    if not 3 <= len(term) <= 80:
        return []
    lines, first = [], None
    for source in collection.big:
        if source.private:
            continue
        db = connect(source.tables)
        for table in source.tables:
            columns = [c[0] for c in db.execute(f'DESCRIBE "{table.name}"').fetchall()]
            everything = "concat_ws(' ', " + ", ".join(f'CAST("{c}" AS VARCHAR)' for c in columns) + ")"
            where = f'FROM "{table.name}" WHERE contains(lower({everything}), lower(?))'
            total = db.execute("SELECT count(*) " + where, [term]).fetchone()[0]
            if not total:
                continue
            first = first or table
            name = f"{source.dataset}/{table.name}" if source.dataset else table.name
            line = f"- Table {name}: {total} rows"
            if "report" in columns:
                groups = db.execute(f'SELECT "report", count(*) {where} GROUP BY 1 ORDER BY 2 DESC, 1', [term]).fetchall()
                line += f" in {len(groups)} reports: " + ", ".join(f"{r} ({n})" for r, n in groups)
            lines.append(line)
    for source, pipeline in collection.pipelines:
        pages = [str(r.get("page") or "") for r in pipeline.records if term.casefold() in r["text"].casefold()]
        if pages:
            lines.append(f"- Document {source['label']}: mentioned in {len(pages)} passages")
    if not lines or first is None:
        return []
    label = f"Impact of {term}"
    row = {
        "location": f"{label}::impact", "local_location": "impact", "page": None, "chunk": 1, "part": 1,
        "chunk_id": f"impact:{term}", "text": f"Everywhere {term} appears\n" + "\n".join(lines),
        "source_type": "sql_table", "source_connector": "sql_table", "source_file": label, "source": first.source,
        "chunking_strategy": "impact search", "chunking_version": "impact-v1",
        "metadata": {"operation": "impact search", "table": first.name, "rows": len(lines)},
        "heading_path": [], "semantic": None, "lexical": None, "acronym": None, "score": 1.0,
    }
    return pin([row], checksum(Path(first.file)))


def run(question: str, agent: Agent | None, collection, assistants=(), ask_primary=True,
        limit: int = 6) -> tuple[list[dict], list[dict]]:
    """Plan, run the tools and return (evidence, steps). A failing tool is recorded and the rest continue."""
    complete = getattr(collection.generator, "complete", None)
    if not complete:
        raise ValueError("Choose Qwen3 8B or an online model to run an agent.")
    collection.require_ready()
    tools = {
        "cell_logic": lambda text: cell_evidence(text, collection.big),
        "query_data": collection.sql_evidence,
        "impact": lambda text: impact_evidence(text, collection),
        "search_documents": lambda text: [r for r in collection.documents(text, limit + 4)
                                          if not r["source_file"].endswith("glossary.md")][:limit],
    }
    if KNOWLEDGE:
        from ..knowledge.tools import run_tool
        tools.update({name: (lambda text, tool=name: run_tool(tool, text)) for name in KNOWLEDGE})
    evidence, steps = [], []

    def step(name, text, who):
        started, error, rows = perf_counter(), "", []
        with tracing.span(f"agent.tool.{name}", "tool", agent=who, input=text) as span:
            try:
                rows = tools[name](text)
            except Exception as exc:
                error = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"[:200]
            span.set(found=len(rows), failed=error, sources=list(dict.fromkeys(r["source_file"] for r in rows)))
        evidence.extend(rows)
        steps.append({"agent": who, "tool": name, "input": text, "found": len(rows), "seconds": round(perf_counter() - started, 1),
                      "sources": list(dict.fromkeys(r["source_file"] for r in rows)), "error": error})

    for helper in assistants:  # invoked by keyword: their tools run on the question as asked
        for name in helper.tools:
            if name in tools:
                step(name, question, helper.name)
    if agent and ask_primary:
        done = {(s["tool"], s["input"]) for s in steps}
        valued = any(s["tool"] == "get_cell_value" and s["found"] and not s["error"] for s in steps)
        planned = [(n, t) for n, t in plan(question, agent, complete) if (n, t) not in done]
        skipped = [n for n, _ in planned if valued and n in REDUNDANT_AFTER_VALUE]
        if skipped:
            with tracing.span("agent.skip", "check", agent=agent.name, tools=skipped,
                              reason="The knowledge layer already gave the cell's value."):
                pass
        for name, text in planned:
            if name not in skipped:
                step(name, text, agent.name)
        if not evidence and "search_documents" in agent.tools:
            step("search_documents", question, agent.name)
    return budget(evidence, max(EVIDENCE_LIMIT, limit + 4)), steps


__all__ = ["Agent", "Route", "TOOLS", "load_agents", "plan", "route", "run", "save_agent", "team"]
