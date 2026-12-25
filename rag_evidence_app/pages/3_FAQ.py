"""Frequently asked questions, read from docs/FAQ.md so the Streamlit app and the web app show the same text.

In the file, `## Section` becomes a subheader and `### Question` an expander holding the answer below it.
"""

import re
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_evidence_app.browser import require_local_session
from rag_evidence_app.workspace import workspace

FAQ = ROOT / "docs" / "FAQ.md"


@st.cache_data(ttl=60)
def sections(modified: float) -> list[tuple[str, list[tuple[str, str]]]]:
    """[(section, [(question, answer markdown)])]. `modified` makes an edit to the file show at once."""
    found: list[tuple[str, list[tuple[str, str]]]] = []
    question, lines = None, []

    def close():
        if question and found:
            found[-1][1].append((question, "\n".join(lines).strip()))

    for line in FAQ.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            close()
            question, lines = None, []
            found.append((line[3:].strip(), []))
        elif line.startswith("### "):
            close()
            question, lines = line[4:].strip(), []
        elif question:
            lines.append(line)
    close()
    return found


def local_links(markdown: str) -> str:
    """Links between docs work on disk, not in the app: keep the words, drop the link."""
    return re.sub(r"\[([^\]]+)\]\((?!https?://)[^)]+\)", r"**\1**", markdown)


st.set_page_config(page_title="Knowledge Compass · FAQ", page_icon=":material/help:", layout="wide")
require_local_session()
workspace("FAQ")
st.title("Frequently asked questions")

if not FAQ.is_file():
    st.error("docs/FAQ.md is missing. Restore it to show the questions.", title="FAQ not found")
    st.stop()

st.caption("The same questions appear on the web app's Design page. To change an answer, edit docs/FAQ.md.")
for number, (section, items) in enumerate(sections(FAQ.stat().st_mtime)):
    st.subheader(section)
    for index, (question, answer) in enumerate(items):
        with st.expander(question, expanded=number == 0 and index == 0):
            st.markdown(local_links(answer))
