"""The FAQ and Guidelines converter: tables, SSIC rows, empty headings and the word check (no PDFs needed)."""

import unittest

from prep.mas610_docs import fold_empty_headings, markdown_table, ssic_sections, tidy, tokens, without_flattened_table


class Converter(unittest.TestCase):
    def test_wrapped_lines_join_and_list_items_stay_apart(self):
        self.assertEqual(tidy("The bank should\nreport:\n(a) loans\n(b) deposits"),
                         "The bank should report:\n\n(a) loans\n\n(b) deposits")

    def test_a_header_over_several_rows_becomes_one(self):
        table = markdown_table([["", "Approved limit", "Outstanding"], ["", "established in the", ""],
                                ["Committed", "$3,000,000", "$1,000,000"]])
        self.assertEqual(table[0], "|   | Approved limit established in the | Outstanding |")
        self.assertEqual(table[2], "| Committed | $3,000,000 | $1,000,000 |")

    def test_a_data_row_is_never_folded_into_the_header(self):
        table = markdown_table([["Citizenship", "Residency"], ["Singaporean", "US"]])
        self.assertEqual(table[2], "| Singaporean | US |")

    def test_ssic_rows_are_read_in_order_whatever_their_column(self):
        rows = [["S/N", None, "Industry", "SSIC 2020"], [None, "8", None, "Transport and Storage", "49 to 53"],
                [None, None, "of which: Aviation", None, "51"]]
        text = "\n".join(ssic_sections(rows, 8))
        self.assertIn("### SSIC mapping 8. Transport and Storage (Guidelines page 8)", text)
        self.assertIn("**SSIC 2020 codes:** 49 to 53", text)
        self.assertIn("- of which: Aviation: SSIC 51", text)

    def test_an_empty_heading_is_named_under_the_next_one(self):
        lines = fold_empty_headings(["## Guidelines", "", "### Guideline 1. Assets", "", "Text"])
        self.assertEqual(lines, ["### Guideline 1. Assets", "", "Part of: Guidelines", "", "Text"])

    def test_the_run_on_copy_of_an_example_table_is_cut(self):
        text = "Residency follows where the person lives. An example is as follows: Citizenship Living in Thai"
        kept = without_flattened_table(text, [("row", ["Citizenship", "Living in"]), ("row", ["Thai", "Thailand"])])
        self.assertEqual(kept, "Residency follows where the person lives. An example is as follows:")

    def test_question_numbers_count_as_words(self):
        self.assertEqual(tokens("Q24 (FAQ page 50)")["24"], 1)


if __name__ == "__main__":
    unittest.main()
