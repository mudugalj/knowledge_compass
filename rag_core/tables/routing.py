"""Select a table from the user's question. Never interpret user descriptions as SQL."""

from pathlib import Path
import re

from ..connectors.csv_large import headers

GENERIC = {"a", "an", "all", "the", "for", "what", "is", "are", "of", "as", "to", "by", "and", "in",
           "how", "many", "data", "records", "rows", "show", "give", "me", "file", "table", "number",
           "from", "with", "please", "count", "sum", "total", "average", "row", "on", "this", "list"}


def words(text):
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return [t for t in re.findall(r"[^\W_]+", text.casefold()) if t not in GENERIC]


def names_for(source):
    if source.get("binding"):
        return source["binding"]["headers"]
    return headers(Path(source["path"]))


def description_for(source):
    return source.get("description", source.get("binding", {}).get("description", ""))


def rank_tables(question, tables):
    """Separate routing terms from predicates, and reject files lacking a requested key."""
    scope = re.sub(r'[:=]\s*(?:"[^"]*"|[\w.-]+)', " ", question)
    tokens = set(words(scope))
    requested = set(re.findall(r'(?<!\w)([\w.-]+)\s*=', question.casefold()))
    ranked = []
    for source in tables:
        names = names_for(source)
        if requested - {name.casefold() for name in names}:
            continue
        binding = source.get("binding", {})
        identity = " ".join([Path(source["label"]).stem, binding.get("table", ""), binding.get("sheet", "")])
        # A shared filter such as report=A1 cannot also count as a file-name signal.
        routing_words = tokens - {word for key in requested for word in words(key)}
        name_hits = routing_words.intersection(words(identity))
        tags = routing_words.intersection(words(description_for(source))) - name_hits
        fields = [n for n in names if words(n) and set(words(n)) <= tokens]
        reasons = []
        if name_hits:
            reasons.append("source name matches " + ", ".join(sorted(name_hits)))
        if tags:
            reasons.append("description matches " + ", ".join(sorted(tags)))
        if fields:
            reasons.append("columns match " + ", ".join(fields[:6]))
        weight = 5 * len(name_hits) + 3 * len(tags) + 2 * len(fields)
        if weight:
            ranked.append((weight, source["label"], reasons))
    if not ranked:
        return {}
    best = max(item[0] for item in ranked)
    return {label: reasons for score, label, reasons in ranked if score == best}


def source_terms(question, source):
    """Remove a known source name from the calculation text without consuming filters."""
    binding = source.get("binding", {})
    path = Path(source.get("workbook", source["label"]))
    aliases = {source["label"], str(path), path.name, binding.get("table", ""), binding.get("sheet", "")}
    if path.stem.casefold() not in {n.casefold() for n in names_for(source)}:
        aliases.update([path.stem, re.sub(r"[_-]", " ", path.stem)])
    for alias in sorted(filter(None, aliases), key=len, reverse=True):
        match = r'(?<![\w.=:"])' + re.escape(alias) + r"(?![\w=])"
        question = re.sub(match, " ", question, flags=re.I)
    return question
