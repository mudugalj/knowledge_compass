"""The judge's context rating: which retrieved passages help, and whether they are enough."""
import unittest

from rag_core.judging.llm_as_judge import parse_context


class ParseContext(unittest.TestCase):
    def test_precision_is_the_share_of_relevant_passages(self):
        out = parse_context('Sure: {"relevant": [3, 1, "2", 9], "sufficient": "partly", "reason": " covers J9 "}', 4)
        self.assertEqual(out, {"relevant": [1, 2, 3], "precision": 0.75, "first_relevant": 1,
                               "sufficient": "partly", "reason": "covers J9"})

    def test_nothing_relevant(self):
        out = parse_context('{"relevant": [], "sufficient": "no", "reason": "off topic"}', 3)
        self.assertEqual((out["precision"], out["first_relevant"]), (0.0, None))

    def test_malformed_ratings_are_refused(self):
        for raw in ('{"relevant": "1", "sufficient": "yes", "reason": ""}',
                    '{"relevant": [1], "sufficient": "maybe", "reason": ""}',
                    '{"relevant": [1], "sufficient": "yes"}', "no json"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_context(raw, 2)


if __name__ == "__main__":
    unittest.main()
