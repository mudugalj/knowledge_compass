"""Exercise hosted and offline role routing without external requests or real credentials."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock
import json
import os
import sys

from rag_core.catalog import authorize, selected_judge
from rag_core.collection import RAGCollection, discover_sources
from rag_core.generation import get_generator
from rag_core.judging import LLMAsJudge
from rag_core.local_models import QWEN_TEXT
from rag_core.retrieval.filters import Filters
from rag_core.tables.storage import load_table


class Modes(TestCase):
    def test_all_answer_and_judge_combinations(self):
        score = json.dumps(dict(overall="supported", correctness=5, groundedness=5,
            citation_support=5, correction_required=False, likely_issue="none", unsupported_claims=[],
            recommendations=["Keep the source."], rationale="Exact value."))
        fake = Mock()
        def reply(**kw):
            text = score if "Evaluate" in kw["system"] else "10 [facts.md::document]"
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])
        fake.Anthropic.return_value.messages.create.side_effect = reply
        row = {"page": 1, "location": "facts.md::document", "text": "Total is 10"}
        for answer in ["anthropic:haiku", QWEN_TEXT]:
            for judge in ["none", "anthropic:sonnet", QWEN_TEXT]:
                with self.subTest(answer=answer, judge=judge), patch.dict(sys.modules, anthropic=fake), \
                     patch.dict(os.environ, {"ANTHROPIC_API_KEY": "dummy", "RAG_USE_JUDGE": "0",
                        "RAG_ALLOW_HOSTED_ANSWER":"1", "RAG_ALLOW_HOSTED_JUDGE":"1", "RAG_JUDGE_MODEL":judge}), \
                     patch("rag_core.generation.local.LocalChat.answer",
                           side_effect=lambda q,*args: score if "Evaluate" in q else "10 [facts.md::document]"):
                    fake.reset_mock()
                    text = get_generator(model=answer).answer("Total?", "Total is 10")
                    self.assertIn("10", text)
                    if selected_judge() != "none":
                        result = LLMAsJudge(selected_judge()).evaluate("Total?", text, [row])
                        self.assertEqual(result["groundedness"], 5)
                    self.assertEqual(fake.Anthropic.call_count, int(answer.startswith("anthropic:")) +
                                     int(judge.startswith("anthropic:")))

    def test_permissions_are_independent(self):
        with patch.dict(os.environ, {"RAG_ALLOW_HOSTED_ANSWER":"0", "RAG_ALLOW_HOSTED_JUDGE":"1"}):
            with self.assertRaises(ValueError):
                authorize("anthropic:haiku", "answer")
            authorize("anthropic:haiku", "judge")
            with self.assertRaises(ValueError):
                authorize("disk:qwen3-embedding-0.6b", "judge")

    def test_mixed_tags_and_reuse(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            doc = root / "guide.md"
            doc.write_text("---\ntags: [bank]\n---\nSee values.csv for report and amount.")
            other = root / "misc.md"
            other.write_text("Other notes.")
            data = root / "values.csv"
            data.write_text("report,amount\nA1,50\n")
            sources, _ = discover_sources(temp)
            table = next(x for x in sources if x["format"] == "CSV")
            table["binding"] = load_table(data,"sqlite","facts",target=root/"test.db")
            with patch("rag_core.embeddings.ollama_embedder.OllamaEmbedder.embed",return_value=[1,0]) as embed:
                group=RAGCollection(sources,"fixed+metadata","fake","fake",cache_dir=root)
                group.index()
                group.pipelines[1][1].set_metadata(False)
                rows = group.retrieve("report=A1", filters=Filters({"frontmatter.tags":["bank"]}))
                self.assertEqual({r["source_file"] for r in rows},{"guide.md","values.csv"})
                only = group.retrieve("report=A1", filters=Filters({"source":["misc.md"]}))
                self.assertEqual({r["source_file"] for r in only},{"misc.md"})
                doc.write_text(doc.read_text().replace("bank", "finance"))
                embed.reset_mock()
                group.index()
                embed.assert_not_called()
