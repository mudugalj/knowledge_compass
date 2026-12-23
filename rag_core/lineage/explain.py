"""Ask a model to put a traced cell's logic into words, from the parsed SQL only."""

import re

MAX_FACTS = 14_000  # characters, within the local model's context
MAX_RAW = 1_500     # of a query the parser could not read
SYSTEM = ("You explain to a reporting analyst how a regulatory report figure is calculated. Use only the facts "
          "given. Never invent a table, column or rule. Be concise.")


def facts(result: dict) -> str:
    lines = ["Cell attributes:"] + [f"- {k}: {v}" for k, v in result["cell"].items() if v]
    for item in reversed(result["levels"]):  # staging first, the order the figure is built in
        a = item["analysis"]
        lines.append(f"\nLevel {item['level']}:")
        if not a["ok"]:
            lines.append(f"SQL: {item['sql'][:MAX_RAW]}")
            continue
        for label, key in (("reads", "reads"), ("joins", "joins"), ("filters", "filters"),
                           ("grouped by", "group_by"), ("returns", "outputs")):
            if a[key]:
                lines.append(f"{label}: " + "; ".join(a[key]))
    return "\n".join(lines + result["checks"])[:MAX_FACTS]


def missing(text: str, result: dict) -> list[str]:
    """Levels the written explanation never mentions, lowest first."""
    return [x["level"] for x in reversed(result["levels"]) if not re.search(rf"\b{x['level']}\b", text)]


def explain(question: str, result: dict, complete) -> str:
    levels = ", ".join(x["level"] for x in reversed(result["levels"]))
    prompt = (
        f"{facts(result)}\n\nQuestion: {question}\n\nAnswer under these headings:\n"
        "**What this figure is**: one or two sentences in business words.\n"
        f"**How it is built**: exactly one short bullet for each of these levels, in this order: {levels}. "
        "Name the tables, joins, filters and the calculation.\n"
        "**Worth checking**: differences you can see between levels, including the column summed. "
        "Do not claim that the levels give the same figure; the queries were not run.")
    text = complete(prompt, SYSTEM).strip()
    if left := missing(text, result):  # small models sometimes drop a level
        text = complete(f"{prompt}\nDo not leave out {', '.join(left)}.", SYSTEM).strip()
    if left := missing(text, result):
        text += f"\n\n**Incomplete:** this text leaves out {', '.join(left)}. Read those levels below."
    return text
