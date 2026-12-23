"""Build biochem.json: questions about the lecture slides, each with the slide(s) that answer it.

Expected slides were read from the slide titles of data/biochem/biochem everything.pdf. Edit QUESTIONS to
add more, then run:  python data/questions/build_biochem.py
"""

import json
from pathlib import Path

PDF = "biochem everything.pdf"
QUESTIONS = [  # (question, pages that answer it, topic)
    ("What does phosphofructokinase-1 catalyze and how is it regulated?", [21], "glycolysis"),
    ("How is lactate converted back to pyruvate?", [27, 29], "glycolysis"),
    ("Which coenzyme does pyruvate decarboxylase need to make ethanol?", [31, 32], "fermentation"),
    ("How does Swiss cheese get its holes?", [33], "fermentation"),
    ("What goes wrong in the pyruvate dehydrogenase complex when thiamine is deficient?", [62], "pdh"),
    ("What is the fate of the carbon atoms in the TCA cycle?", [76], "tca"),
    ("How are TCA cycle intermediates replenished?", [81], "tca"),
    ("Why do brown fat mitochondria produce heat instead of ATP?", [130, 131], "oxphos"),
    ("What does the malate-aspartate shuttle do?", [96], "oxphos"),
    ("Explain the Q cycle", [114, 115], "oxphos"),
    ("What did Peter Mitchell propose in 1961?", [123], "oxphos"),
    ("How many ATP are produced per molecule of glucose?", [92, 128], "oxphos"),
    ("How does pyridoxal phosphate help transaminases?", [207, 208], "amino acids"),
    ("How is ammonia converted into urea?", [204, 217], "amino acids"),
    ("Which enzyme creates branches in glycogen?", [251], "glycogen"),
    ("How does the phosphorylase kinase cascade control glycogen breakdown?", [274, 276], "glycogen"),
    ("What is glycogenin?", [250], "glycogen"),
    ("Why does G6PD deficiency cause haemolytic anaemia?", [316], "pentose phosphate"),
    ("How do bile salts help digest fats?", [357], "lipids"),
    ("What are the classes of lipoproteins?", [359], "lipids"),
    ("What is the energy yield of beta-oxidation of palmitic acid?", [367, 371], "lipids"),
    ("How does aspirin work?", [452], "lipids"),
    ("What regulates cholesterol synthesis?", [465], "lipids"),
    ("How many NADPH are needed in the Calvin cycle to make one hexose?", [478], "photosynthesis"),
    ("What does ribonucleotide reductase do?", [424], "nucleotides"),
    ("How does cAMP act as a second messenger?", [303], "signalling"),
]
NEGATIVE = ["What is the capital of France?", "Who won the 2022 football world cup?"]


def build() -> dict:
    queries = [{"id": f"biochem-{i:02d}", "query": q, "tags": [topic],
                "expected_output": {"sources": [{"document": PDF, "pages": pages}]}}
               for i, (q, pages, topic) in enumerate(QUESTIONS, 1)]
    queries += [{"id": f"biochem-n{i}", "query": q, "tags": ["negative"], "expected_output": {"negative": True}}
                for i, q in enumerate(NEGATIVE, 1)]
    return {"dataset_id": "biochem-lectures-v1", "synthetic": False, "queries": queries}


if __name__ == "__main__":
    document = build()
    (Path(__file__).parent / "biochem.json").write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    print(len(document["queries"]), "questions written")
