import unittest

from rag_core.generation.prompt import without_echoed_sql

RAW = 'SQL: SELECT "module", COUNT(*) FROM jobs GROUP BY 1\n| module | count |\n| --- | --- |\n| hr | 2 |'
TABLE = "| Module | Count |\n| --- | --- |\n| hr | 2 |"


class EchoedSql(unittest.TestCase):
    def test_copy_dropped_when_answer_has_its_own_table(self):
        out = without_echoed_sql(f"Jobs per module [x::sql]:\n{RAW}\n\n{TABLE}\n\nSource: 1")
        self.assertNotIn("SQL:", out)
        self.assertEqual(out.count("| --- | --- |"), 1)
        self.assertIn("Jobs per module", out)
        self.assertIn("Source: 1", out)

    def test_rows_kept_as_a_table_when_there_is_no_other(self):
        out = without_echoed_sql(f"Jobs per module:\n{RAW}\nDone.")
        self.assertNotIn("SQL:", out)
        self.assertIn("\n\n| module | count |", out)
        self.assertIn("| hr | 2 |", out)

    def test_text_without_sql_is_unchanged(self):
        self.assertEqual(without_echoed_sql("Plain answer [a.md::1]"), "Plain answer [a.md::1]")


if __name__ == "__main__":
    unittest.main()
