"""Map model citations to readable, clickable evidence references for display only."""

import re


def display_location(location: str) -> str:
    """Use human labels for pages, rows, sheets and other connector locations."""
    label = location.rsplit("::", 1)[-1]
    if label == "document":
        return "Document"
    parts = [part.replace("=", " ") for part in label.split(";")]
    return " · ".join(part[:1].upper() + part[1:] for part in parts)


def citation_link(index, filename, location, *, full=False):
    """Build an internal link using the retrieval order and a plain-text tooltip."""
    detail = f"{filename} · {display_location(location)}"
    safe = " ".join(re.sub(r'[^\w .·/()%,+–-]', ' ', detail).split())
    page = re.search(r"::page=(\d+)\b", location)
    compact = f"p. {page[1]}" if page else str(index)
    title = f"{index} · {safe}" if full else compact
    return f'[{title}](#evidence-{index} "{safe}")'


def format_answer(answer: str, evidence: list[dict]) -> tuple[str, set, set]:
    """Only retrieved locations earn a blue link. Keep the original text in the run log."""
    locations = list(dict.fromkeys(row["location"] for row in evidence))
    files = {row["location"]: row["source_file"] for row in evidence}
    multi = len(set(files.values())) > 1
    cited, unknown = set(), set()
    labels = {loc: i for i, loc in enumerate(locations, 1)}

    def replace(match):
        raw = match[1].strip()
        location = raw
        if raw not in labels:
            label = re.sub(r"(?i)^(?:cite|source|citation)\s*:\s*", "", raw)
            if label in labels:
                location = label
        if location not in labels:
            # Models sometimes append the display-only passage number inside the brackets.
            suffix = re.fullmatch(r"(.+?)[,; ]+passage[ =]+(\d+)", raw, re.I)
            if suffix and any(row["location"] == suffix[1] and str(row.get("chunk")) == suffix[2]
                              for row in evidence):
                location = suffix[1]
        if location not in labels and "::" in location:
            # Models drop the folder or dataset part of a path. Accept it when only one retrieved file fits.
            def fits(full):
                return full == location or full.endswith("/" + location)
            found = [x for x in locations if fits(x)] or [x for x in locations if fits(x.split(";passage=")[0])]
            if len({files[x] for x in found}) == 1:
                location = found[0]
        if location not in labels and not multi:
            # Accept a short page label only when the document is unambiguous.
            page = re.fullmatch(r"(?:PDF )?(?:page|p\.?)\s*[= ]?\s*(\d+)", raw, re.I)
            if page:
                location = next((x for x in locations if x.endswith(f"::page={page[1]}")), raw)
        if location in labels:
            cited.add(location)
            index = labels[location]
            return citation_link(index, files[location], location)
        if "::" in raw or re.match(r"(?i)(?:pdf )?(?:page|row|sheet|table|line|element)[ =]|^\d+$", raw):
            unknown.add(raw)
            return ":orange-badge[Check source]"
        return match[0]

    # Match exact labels first, including filenames with brackets. Skip ordinary Markdown links.
    exact = [re.escape(loc) for loc in locations]
    pattern = r"\[(" + "|".join(exact + [r"[^\]\n]+"]) + r")\](?!\()"
    # A model may wrap its citation in inline code. Strip only these wrappers
    # so Markdown can activate the internal link and preserve other code examples.
    answer = re.sub(r"`(\[[^\n`]*::[^\n`]*?\])(?: \(passage \d+\))?`", r"\1", answer)
    rendered = re.sub(pattern, replace, answer.strip())
    return rendered, cited, unknown
