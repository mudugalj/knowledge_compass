"""Independent references, grounded coverage and judge eligibility."""

import json
from unittest import TestCase
from unittest.mock import patch

from rag_core.evaluation import scores, validate_matches
from rag_core.evidence import judge_applicable
from rag_core.generation.prompt import prompt
from rag_core.judging import LLMAsJudge, ratings
from rag_core.judging.llm_as_judge import parse_score
from rag_evidence_app.metrics import explain_score


class Measurements(TestCase):
    def test_nine_claims_ten_required_facts(self):
        claims = [f"claim {i}" for i in range(1, 10)]
        facts = [f"fact {i}" for i in range(1, 11)]
        reviews = [{"claim": i, "evidence": ["E1"], "facts": [i, 1]} for i in range(1, 9)]
        reviews.append({"claim": 9, "evidence": [], "facts": []})
        ref = {"facts": facts, "expected": ["A", "B", "C", "D"]}
        results = scores(["A", "B", "B", "X"], ref, claims, reviews)
        self.assertAlmostEqual(results["retrieval_precision"]["value"], 2/3)
        self.assertAlmostEqual(results["retrieval_recall"]["value"], 2/4)
        self.assertEqual(results["missing_evidence"], ["C", "D"])
        self.assertEqual(round(100 * results["answer_precision"]["value"]), 89)
        self.assertEqual(results["answer_recall"]["value"], 0.8)
        self.assertEqual(results["missing_facts"], ["fact 9", "fact 10"])
        self.assertEqual(results["unsupported_claims"], ["claim 9"])
        self.assertEqual(results["uncredited_locations"], ["X"])
        self.assertIn("8 of 9", explain_score("answer_precision", results))
        self.assertIn("8 of 10", explain_score("answer_recall", results))

    def test_relevance_labels_change_precision_only(self):
        values = scores(["A", "B", "B"], {"expected": ["A", "C"]}, relevant=["A", "B"])
        self.assertEqual(values["retrieval_precision"]["value"], 1)
        self.assertEqual(values["retrieval_recall"]["value"], 0.5)
        self.assertIn("marked 2 of 2", explain_score("retrieval_precision", values))
        self.assertIn("found 1 of 2", explain_score("retrieval_recall", values))
        self.assertIn("required facts", explain_score("answer_recall", values))
        self.assertIn("Review", explain_score("answer_precision", values))

    def test_judge_preserves_per_criterion_explanations_and_legacy_scores(self):
        judge = dict(overall="partly_supported", correctness=5, groundedness=5, citation_support=2,
                     correction_required=True, likely_issue="citation", unsupported_claims=[],
                     recommendations=["Cite page 8."], rationale="The link points to the wrong page.")
        legacy = list(ratings(parse_score(json.dumps(judge))))
        self.assertIn("no separate explanation", legacy[0][-1])
        judge["reasons"] = {"correctness": "The amount matches.", "groundedness": "Page 8 states the amount.",
                            "citation_support": "The answer links to page 6."}
        parsed = list(ratings(parse_score(json.dumps(judge))))
        self.assertEqual([r[0] for r in parsed], ["Accuracy", "Grounding", "Citation support"])
        self.assertEqual(parsed[-1][-1], judge["reasons"]["citation_support"])
        with patch.object(LLMAsJudge, "_ask", return_value=json.dumps(judge)) as ask:
            LLMAsJudge("disk:qwen3-8b").evaluate("Amount?", "Total 10 [guide.pdf::page=6]",
                [{"page": 8, "text": "Total 10", "location": "guide.pdf::page=8"}])
            content, citations = ask.call_args.args[1].split("Citation check only")
            self.assertNotIn("page=6", content)
            self.assertIn("page=8", content)
            self.assertIn("page=6", citations)
        judge["reasons"]["correctness"] = []
        with self.assertRaises(ValueError):
            parse_score(json.dumps(judge))

    def test_no_reference_no_invented_recall(self):
        values = scores(["A", "B"], {}, ["claim"], [], relevant=["A"])
        self.assertEqual(values["retrieval_precision"]["value"], 0.5)
        self.assertIsNone(values["retrieval_recall"]["value"])
        self.assertEqual(values["answer_precision"]["value"], 0.0)
        self.assertIsNone(values["answer_recall"]["value"])
        self.assertIsNone(scores([], {"facts": ["A"]})["answer_recall"]["value"])

    def test_no_judge_for_writing_or_calculations(self):
        self.assertTrue(judge_applicable("document", "What is the document about?"))
        self.assertTrue(judge_applicable("document", "What does the specification require?"))
        for profile in ("writing", "specification", "structured"):
            self.assertFalse(judge_applicable(profile, "Question"))
        self.assertFalse(judge_applicable("document", "Please create a design specification."))
        self.assertFalse(judge_applicable("document", "Write the technical documentation."))
        self.assertFalse(judge_applicable("document", "What is the sum?", "calculated"))

    def test_optional_judge_gets_reference_but_cannot_invent_evidence(self):
        match = {"claim": 1, "evidence": ["E1"], "facts": [1]}
        with patch.object(LLMAsJudge, "_ask", return_value=json.dumps({"matches": [match]})) as ask:
            result = LLMAsJudge("disk:qwen3-8b").assess_claims(
                "Q", "A", ["First claim"], {"E1": "The support"}, ["Independent fact"])
            self.assertEqual(result, [match])
            self.assertIn("Independent fact", ask.call_args.args[1])
            # A local judge needs the JSON rubric without the ordinary Markdown answer instructions.
            local_prompt = prompt(*ask.call_args.args)
            self.assertIn("Return JSON", local_prompt)
            self.assertNotIn("concise Markdown", local_prompt)
        for bad in ([], [match, match], [dict(match, evidence=[])], [dict(match, facts=[2])],
                    [dict(match, evidence=["E2"])]):
            with self.assertRaises(ValueError):
                validate_matches(bad, ["claim"], {"E1": "text"}, ["fact"])

