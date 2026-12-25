"""A dataset member backed by DuckDB tables. Turns a question into one evidence row."""

import re
from pathlib import Path

from ..evidence import pin
from ..tables.storage import checksum
from .store import BigTable, connect, glossary_for
from .text2sql import Complete, ask

MIN_WORD = 4  # shorter words are too common to show that a question is about this data
GENERIC = {"id", "name", "date", "type", "status", "value", "description", "notes", "count", "total", "year", "month", "code"}
MAX_JOINED_TABLES = 8  # the prompt lists every table, so the joined set stays small
MAX_DATASETS_QUERIED = 3  # one SQL query per dataset; each is a model call


def words(text: str) -> set[str]:
    found = {w for w in re.findall(r"[a-z0-9]+", text.casefold().replace("_", " ")) if len(w) >= MIN_WORD}
    return found | {w[:-1] for w in found if w.endswith("s") and len(w) > MIN_WORD}  # incident matches incidents


class BigSource:
    def __init__(self, member: dict):
        self.label = member["label"]
        self.dataset = member.get("dataset", "")  # set when searched as part of a workspace
        self.path = Path(member["path"])
        self.tables = [BigTable(**t) for t in member["tables"]]
        # Read the file as it is now; the saved dataset's copy is only a fallback.
        self.glossary = glossary_for(self.path) or member.get("glossary", "")

    def columns(self) -> set[str]:
        """Lower-cased column names, minus the generic ones that say nothing about how files link."""
        db = connect(self.tables)
        names = {c[0].casefold() for t in self.tables for c in db.execute(f'DESCRIBE "{t.name}"').fetchall()}
        return names - GENERIC

    @classmethod
    def joined(cls, sources: list["BigSource"]) -> "BigSource":
        """One source over the tables of several files, so a single query can join them."""
        if len(sources) == 1:
            return sources[0]
        seen, tables, notes = set(), [], []
        for source in sources:
            tables += [t for t in source.tables if t.name not in seen and not seen.add(t.name)]
            if source.glossary and source.glossary not in notes:  # a project glossary is shared by every file next to it
                notes.append(source.glossary)
        merged = cls({"label": " + ".join(s.label for s in sources)[:120], "path": str(sources[0].path),
                      "tables": [vars(t) for t in tables], "dataset": sources[0].dataset})
        merged.glossary = "\n\n".join(notes)
        return merged

    def vocabulary(self) -> set[str]:
        """Words that identify this data: table and column names, and the glossary terms."""
        db = connect(self.tables)
        found = set()
        for table in self.tables:
            found |= words(table.name)
            for column in db.execute(f'DESCRIBE "{table.name}"').fetchall():
                found |= words(column[0])
        return found | words(self.glossary)

    @property
    def private(self) -> bool:
        return any(t.name.startswith("lineage_") for t in self.tables)

    def score(self, question: str) -> int:
        return len(words(question) & self.vocabulary())

    def relevant(self, question: str) -> bool:
        return self.score(question) > 0

    def evidence(self, question: str, complete: Complete) -> list[dict]:
        """Run text-to-SQL and return it as evidence. No result means no evidence, never an error."""
        db = connect(self.tables)
        result = ask(question, db, [t.name for t in self.tables], complete, self.glossary)
        if result.error or not result.rows:
            return []
        # A short label the answer model can copy. Name only the tables the query used.
        used = [t.name for t in self.tables if re.search(rf"\b{re.escape(t.name)}\b", result.sql)]
        label = f"Data tables {', '.join(used)}" if len(self.tables) > 1 and used else self.label
        if len(self.tables) > 1 and used and self.dataset:
            label = f"{self.dataset}/{label}"
        row = {
            "location": f"{label}::sql", "local_location": "sql", "page": None, "chunk": 1, "part": 1, "chunk_id": f"sql:{abs(hash(result.sql))}",
            "text": result.as_text(), "source_type": "sql_table", "source_connector": "sql_table",
            "source_file": label, "source": str(self.path), "revision": checksum(self.path),
            "chunking_strategy": "text-to-SQL", "chunking_version": "sql-v1",
            "metadata": {"operation": "sql", "sql": result.sql, "columns": result.columns, "rows": len(result.rows),
                         "truncated": result.truncated,
                         # The original files behind the tables the query read: their narrated rows are superseded.
                         "files": sorted({t.source for t in self.tables if t.name in used or len(self.tables) == 1})},
            "heading_path": [], "semantic": None, "lexical": None, "acronym": None, "score": 1.0,
        }
        return pin([row], row["revision"])  # gives the row the evidence_id the review step relies on
