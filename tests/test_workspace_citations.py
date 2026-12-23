"""Citations still link when the model leaves off the dataset and folder part of a path."""

import unittest

from rag_evidence_app.citations import format_answer


def row(source, location):
    return {"source_file": source, "location": f"{source}::{location}", "chunk": 1}


class ShortCitations(unittest.TestCase):
    def test_bare_file_name_links_to_the_only_match(self):
        evidence = [row("ws/notices/a.pdf", "page=2;passage=1"), row("ws/faq/b.pdf", "page=2")]
        _, cited, unknown = format_answer("Due in 30 days [a.pdf::page=2].", evidence)
        self.assertEqual((cited, unknown), ({"ws/notices/a.pdf::page=2;passage=1"}, set()))

    def test_a_name_in_two_datasets_stays_unmatched(self):
        evidence = [row("one/a.pdf", "page=2"), row("two/a.pdf", "page=2")]
        _, cited, unknown = format_answer("See [a.pdf::page=2].", evidence)
        self.assertEqual((cited, unknown), (set(), {"a.pdf::page=2"}))


if __name__ == "__main__":
    unittest.main()
