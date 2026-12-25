"""Checks on the mas610-run3 training data (finetune/data/run3, built by `python -m finetune.build_data`)."""

import json
import re
import unittest
from pathlib import Path

from rag_core.evidence import ungrounded
from rag_core.generation.prompt import SYSTEM, prompt

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "finetune/data/run3"
SPLITS = ("train", "valid", "test")
NUMBER = re.compile(r"(?<![\w.,])\d+(?:,\d{3})*(?:\.\d+)?(?![\w])")


def load(split):
    records = [json.loads(line) for line in (DATA / f"{split}.jsonl").read_text().splitlines()]
    metas = [json.loads(line) for line in (DATA / f"{split}.meta.jsonl").read_text().splitlines()]
    return list(zip(records, metas))


def parts(record):
    user = record["messages"][1]["content"]
    evidence = user.split("\n\nEvidence:\n", 1)[1].rsplit("\n\nQuestion: ", 1)[0]
    question = user.rsplit("\n\nQuestion: ", 1)[1].split("\nAttached source images in order: ")[0]
    return question, evidence


@unittest.skipUnless((DATA / "train.jsonl").exists(), "run python -m finetune.build_data first")
class FinetuneData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = {s: load(s) for s in SPLITS}
        cls.all = [x for s in SPLITS for x in cls.data[s]]

    def test_format_matches_the_app_prompt(self):
        for record, meta in self.all:
            messages = record["messages"]
            self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant"])
            self.assertEqual(messages[0]["content"], SYSTEM)
            question, evidence = parts(record)
            self.assertEqual(messages[1]["content"], prompt(question, evidence, []).replace("<|", "‹|"))
            self.assertTrue(evidence.startswith("[S1] (source: "), meta["question"])
            self.assertEqual(question, meta["question"])

    def test_citations_exist_in_the_evidence(self):
        for record, meta in self.all:
            question, evidence = parts(record)
            passages = len(re.findall(r"^\[S\d+\] \(source: ", evidence, re.M))
            cited = [int(n) for n in re.findall(r"\[S(\d+)\]", record["messages"][2]["content"])]
            self.assertTrue(all(1 <= n <= passages for n in cited), meta["question"])
            if meta["family"] != "refusal" and not meta.get("negative"):
                self.assertTrue(cited, f"no citation: {meta['question']}")

    def test_every_number_in_an_answer_is_in_its_evidence(self):
        for record, meta in self.all:
            question, evidence = parts(record)
            answer = record["messages"][2]["content"]
            self.assertEqual(ungrounded(answer, [{"text": evidence, "location": ""}], question), [], answer)

    def test_refusals_have_no_numbers(self):
        refusals = [(r, m) for r, m in self.all if m["family"] == "refusal"]
        self.assertGreater(len(refusals), 100)
        for record, meta in refusals:
            answer = record["messages"][2]["content"]
            self.assertEqual(NUMBER.findall(re.sub(r"\[S\d+\]", "", answer)), [], answer)

    def test_no_evaluation_question_leaks(self):
        from finetune import leakage
        evaluation = [q for _, q in leakage.eval_questions()]
        self.assertEqual(len(evaluation), 85)
        for record, meta in self.all:
            question, _ = parts(record)
            self.assertNotIn(question.strip().casefold(), {q.strip().casefold() for q in evaluation})
            score, qid = leakage.nearest(question)
            self.assertLess(score, leakage.THRESHOLD, f"{question} ~ {qid}")
            for report, cell in meta["cells"]:
                self.assertNotIn((report, cell), leakage.eval_cells())
                self.assertNotIn(report, leakage.RESERVED_REPORTS)
            for fact in meta["facts"]:
                self.assertNotIn(tuple(fact), leakage.RESERVED_FACTS)

    def test_held_out_reports_never_reach_training(self):
        stats = json.loads((DATA / "stats.json").read_text())
        held = set(stats["test_reports"]) | set(stats["valid_reports"])
        self.assertGreaterEqual(len(stats["test_reports"]), 5)
        for _, meta in self.data["train"]:
            self.assertFalse(set(meta["reports"]) & held, meta["question"])
        tested = {r for _, m in self.data["test"] for r in m["reports"]}
        self.assertTrue(set(stats["test_reports"]) <= tested)

    def test_synthetic_data_is_marked_in_metadata_not_in_answers(self):
        synthetic = [(r, m) for r, m in self.all if m.get("synthetic")]
        self.assertGreater(len(synthetic), 100)
        for record, _ in synthetic:
            answer = record["messages"][2]["content"]
            self.assertNotIn("[EXAMPLE]", answer)
            self.assertNotIn("synthetic", answer.casefold())

    def test_no_template_dominates(self):
        from collections import Counter
        train = self.data["train"]
        counts = Counter(m["template"].split(".")[0] for _, m in train)
        self.assertLessEqual(max(counts.values()), 0.10 * len(train) + 1)


if __name__ == "__main__":
    unittest.main()


class OwnExamples(unittest.TestCase):
    """finetune/my_examples/*.jsonl: read, checked, and turned into the same candidates as the built-in families."""

    def write(self, folder, lines):
        (folder / "mine.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_sample_file_reads(self):
        import tempfile
        from finetune.build_data import own_examples
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "sample.jsonl").write_text((ROOT / "finetune/my_examples_sample.jsonl").read_text())
            items = own_examples(folder)
        self.assertEqual(len(items), 3)
        self.assertEqual({i["meta"]["family"] for i in items}, {"own"})
        self.assertTrue(items[2]["meta"]["negative"])
        self.assertEqual(items[0]["rows"][0]["location"].split(" · ")[0], "FAQ_MAS610_1003_3_Dec_2024.md")

    def test_bad_lines_name_the_file_and_line(self):
        import tempfile
        from finetune.build_data import own_examples
        good = json.dumps({"question": "q", "evidence": [{"source": "s", "text": "t"}], "answer": "a [S1]"})
        for bad in ("{not json", json.dumps({"question": "q", "answer": "a"}),
                    json.dumps({"question": "q", "evidence": [{"source": "s", "text": "t"}], "answer": "a",
                                "split": "dev"})):
            with tempfile.TemporaryDirectory() as tmp, self.subTest(bad=bad):
                self.write(Path(tmp), [good, bad])
                with self.assertRaisesRegex(ValueError, "mine.jsonl line 2"):
                    own_examples(Path(tmp))

    def test_missing_folder_is_empty(self):
        from finetune.build_data import own_examples
        self.assertEqual(own_examples(ROOT / "finetune/no_such_folder"), [])


class Settings(unittest.TestCase):
    def test_run_name_is_checked_and_paths_follow_it(self):
        import os
        from unittest import mock
        from finetune import settings
        with mock.patch.dict(os.environ, {"FT_RUN": "run4", "FT_ADAPTERS": "/x/adapters"}):
            self.assertEqual(settings.adapter(), Path("/x/adapters/mas610-run4"))
            self.assertEqual(settings.data_dir(), ROOT / "finetune/data/run4")
            self.assertEqual(settings.reports_dir(), ROOT / "finetune/reports/run4")
        with mock.patch.dict(os.environ, {"FT_RUN": "../etc"}):
            with self.assertRaises(ValueError):
                settings.run()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FT_RUN", None)
            self.assertEqual(settings.reports_dir(), ROOT / "finetune/reports")
