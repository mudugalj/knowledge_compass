"""Typed-text narration for big tables, and one query over files that share a key."""

import csv
import random
import tempfile
from pathlib import Path
from unittest import TestCase

from rag_core.bigdata.source import BigSource
from rag_core.bigdata.store import BigTable
from rag_core.connectors.table_text import TextTableConnector, chosen_columns, text_columns


def write(path: Path, rows: list[list]) -> Path:
    with path.open("w", newline="") as stream:
        csv.writer(stream).writerows(rows)
    return path


def tickets(n: int) -> list[list]:
    rng = random.Random(1)
    causes = ["db connection pool exhausted after the batch job", "expired ssl certificate on load balancer today"]
    return [["ticket_id", "severity", "opened_by", "root_cause"]] + [
        [f"INC{i}", rng.choice(["P1", "P2"]), rng.choice(["Ana", "Bo"]), rng.choice(causes)] for i in range(40)]


class TypedText(TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_big_tables_narrate_only_the_typed_text_and_keep_the_first_column(self):
        rows = tickets(40)
        names, body = rows[0], rows[1:]
        self.assertEqual(text_columns(names, body), [0, 3])
        path = write(self.dir / "t.csv", rows)
        self.assertEqual(chosen_columns(path, names, body), list(range(4)))  # small: every column

    def test_a_sidecar_file_overrides_the_guess(self):
        rows = tickets(40)
        path = write(self.dir / "t.csv", rows)
        (self.dir / "t.narrate.txt").write_text("severity\n")
        self.assertEqual(chosen_columns(path, rows[0], rows[1:]), [0, 1])

    def test_pages_show_only_the_chosen_columns(self):
        import rag_core.connectors.table_text as module
        old, module.TEXT_ONLY_ABOVE = module.TEXT_ONLY_ABOVE, 10
        self.addCleanup(setattr, module, "TEXT_ONLY_ABOVE", old)
        path = write(self.dir / "t.csv", tickets(40))
        page = TextTableConnector().read_pages(path)[0]
        self.assertIn("columns: ticket_id, root_cause", page["text"])
        self.assertNotIn("severity:", page["text"])


class JoinedSources(TestCase):
    def test_one_query_can_join_two_files(self):
        folder = Path(tempfile.mkdtemp())
        a = write(folder / "incidents.csv", [["ticket_id", "related_change"], ["INC1", "CHG9"], ["INC2", ""]])
        b = write(folder / "changes.csv", [["related_change", "raised_by"], ["CHG9", "Mei"]])
        first = BigSource({"label": "incidents.csv", "path": str(a), "tables": [vars(BigTable("incidents", str(a), str(a)))],
                           "glossary": "related_change is the change request id"})
        second = BigSource({"label": "changes.csv", "path": str(b), "tables": [vars(BigTable("changes", str(b), str(b)))],
                            "glossary": "related_change is the change request id"})
        self.assertEqual(first.columns() & second.columns(), {"related_change"})
        joined = BigSource.joined([first, second])
        self.assertEqual(joined.glossary.count("change request id"), 1)  # a shared glossary appears once
        from rag_core.bigdata.store import connect
        db = connect(joined.tables)
        row = db.execute("select i.ticket_id, c.raised_by from incidents i join changes c using (related_change)").fetchall()
        self.assertEqual(row, [("INC1", "Mei")])


class Diversity(TestCase):
    def test_rows_of_one_table_do_not_crowd_out_a_policy(self):
        from rag_core.collection import diversify
        rows = [{"source_file": "incidents (rows)", "source_type": "table_text", "score": 1 - i / 100} for i in range(8)]
        policy = {"source_file": "policy.pdf", "source_type": "pdf_text", "score": 0.1}
        top = diversify(rows + [policy], 6)
        self.assertIn(policy, top)
        self.assertEqual(len(top), 6)
        self.assertEqual(len(diversify(rows, 4)), 4)  # a single source still fills the list
