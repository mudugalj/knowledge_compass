"""The BM25 fixes: rarity-weighted acronyms, codes kept whole, dataset-wide rarity, synonyms, dataset profiles."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rag_core.retrieval import ScoringContext, bm25, hybrid_search, scoring_context, tokens
from rag_core.retrieval import corpus
from rag_core.retrieval.corpus import CorpusStats, tokenize
from rag_core.retrieval.settings import Settings, for_scope, using


def rec(chunk_id, text):
    return {"chunk_id": chunk_id, "text": text, "vector": [1.0, 0.0], "metadata": {}, "location": chunk_id}


class Tokens(unittest.TestCase):
    def test_codes_split_by_default_and_kept_whole_on_request(self):
        self.assertEqual(tokenize("Report B2_2_I cell J9"), ["report", "b2", "2", "i", "cell", "j9"])
        self.assertEqual(tokenize("Report B2_2_I cell J9", keep_codes=True), ["report", "b2_2_i", "cell", "j9"])
        self.assertEqual(tokens("Bk_Number 19", True), ["bk_number", "19"])


class Rarity(unittest.TestCase):
    def test_a_common_term_weighs_less_than_a_rare_one(self):
        texts = ["MAS notice"] * 90 + ["SSIC code"] * 2 + ["other"] * 8
        stats = CorpusStats.build(texts)
        self.assertLess(stats.rarity(stats.df["mas"]), 0.1)
        self.assertGreater(stats.rarity(stats.df["ssic"]), 0.8)

    def test_rarity_weighting_stops_a_common_acronym_from_deciding(self):
        # Every passage but the answer says MAS; the answer uses the question's other words.
        records = [rec(str(i), "MAS notice general text") for i in range(9)] + [rec("answer", "powers to require information")]
        question = "What powers does MAS have to require information?"
        context = ScoringContext([r["text"] for r in records])
        with scoring_context(context):
            with using(Settings(lexical=0.35)):
                before = hybrid_search(question, records, [1.0, 0.0], 10)
            with using(Settings(lexical=0.35, acronym_idf=True)):
                after = hybrid_search(question, records, [1.0, 0.0], 10)
        self.assertNotEqual(before[0]["chunk_id"], "answer")  # the full MAS bonus wins
        self.assertEqual(after[0]["chunk_id"], "answer")       # MAS is everywhere, so it counts for little

    def test_dataset_wide_rarity_differs_from_per_file(self):
        small_file = [tokens("deadline for returns"), tokens("deadline for forms")]
        stats = CorpusStats.build(["deadline for returns", "deadline for forms"] + ["unrelated text"] * 98)
        per_file = bm25({"deadline"}, small_file)
        dataset = bm25({"deadline"}, small_file, stats)
        self.assertGreater(dataset[0], per_file[0])  # rare in the dataset, common inside its own small file


class Synonyms(unittest.TestCase):
    def test_a_synonym_counts_as_the_acronym(self):
        records = [rec("act", "the Authority may require any bank to furnish information"),
                   rec("faq", "banks submit returns to the regulator")]
        groups = [["MAS", "the Authority", "Monetary Authority of Singapore"]]
        context = ScoringContext([r["text"] for r in records], groups)
        with scoring_context(context):
            with using(Settings()):
                plain = {r["chunk_id"]: r["acronym"] for r in hybrid_search("Powers of MAS", records, [1.0, 0.0], 2)}
            with using(Settings(synonyms=True)):
                linked = {r["chunk_id"]: r["acronym"] for r in hybrid_search("Powers of MAS", records, [1.0, 0.0], 2)}
        self.assertEqual(plain["act"], 0)
        self.assertGreater(linked["act"], 0)
        self.assertEqual(linked["faq"], 0)


class Profiles(unittest.TestCase):
    def test_profile_applies_case_insensitively_and_strips_the_workspace_prefix(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profiles.json"
            path.write_text(json.dumps({"mas610": {"settings": {"lexical": 0}, "synonyms": [["MAS", "the Authority"]]}}))
            with mock.patch.object(corpus, "PROFILES", path):
                self.assertEqual(for_scope("Workspace · MAS610").lexical, 0)
                self.assertEqual(for_scope("other").lexical, Settings().lexical)
                self.assertEqual(corpus.synonym_groups("MAS610"), [["MAS", "the Authority"]])


if __name__ == "__main__":
    unittest.main()
