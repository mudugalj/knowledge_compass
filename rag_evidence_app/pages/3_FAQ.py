"""Short guidance for using the local evidence workspace."""

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rag_evidence_app.browser import require_local_session
from rag_evidence_app.workspace import workspace

st.set_page_config(page_title="RAG FAQ", page_icon="❓", layout="wide")
require_local_session()
workspace("FAQ")
st.title("Frequently asked questions")

st.subheader("Build a dataset")
with st.expander("What is a dataset and how do I create one?", expanded=True):
    st.write("A dataset is a named list of files you want to search together. For example, MAS 610 reporting "
             "could contain a PDF guide, an Excel mapping, XML definitions and a CSV of balances. "
             "In **Manage indexes**, choose a file or folder, name the dataset and check the formats and files "
             "to include. Use **Load data files** for pending tables. **Index new or changed sources** also saves your selection. Use **Save dataset** "
             "if the files already have indexes or you only need live tables.")
with st.expander("Why can I see an existing index without a dataset name?"):
    st.write("Earlier versions saved indexes per file. Choose one in **Ask your sources** to use its original "
             "embedding model. In **Manage indexes**, enter a name and save it. You can also select its folder "
             "to group multiple indexed files. Only compatible indexes are reused.")
with st.expander("Which chunking strategy should I choose?"):
    st.markdown("On **Index → Chunking**, choose based on how much surrounding text a typical answer needs.")
    st.markdown(
        "| Strategy | Choose it when | Example |\n"
        "| --- | --- | --- |\n"
        "| **Fixed character + overlap** | The text is mostly plain sentences and answers usually stay within "
        "one lesson, page, or passage. Overlap repeats nearby text at chunk boundaries. | A lesson PDF with "
        "independent chapters, or lecture notes with few useful headings. |\n"
        "| **Structure** | Extracted headings and paragraphs provide useful boundaries, and one section "
        "typically gives enough context. | A handbook with separate Setup, Usage, and Troubleshooting "
        "sections. |\n"
        "| **Hierarchical** | A narrow passage needs the surrounding section to explain a rule, definition, "
        "or exception. Search uses the smaller passage, and the answer can include bounded parent context. "
        "| A manual with chapters, sections, and subsections where an exception depends on the rule above. |\n"
        "| **Semantic** | Prose changes topic within a page or section and useful headings are sparse. "
        "It embeds sentences to find likely boundaries, so indexing takes longer. | A long interview transcript "
        "or narrative report that moves between topics. |"
    )
    st.markdown(
        "PDF chunks stay within a page. **Structure** and **Hierarchical** rely on headings visible in "
        "extracted text. If a rule and its exception span several pages, check that the evidence includes both. "
        "Use **PDF text** for searchable prose and **PDF text + retrieved page images** when charts or layout "
        "matter. Run OCR first on scans without searchable text."
    )
    st.markdown(
        "If unsure, start with **Fixed character + overlap**. Keep **Include metadata and enable filters** "
        "enabled to narrow by page, heading, or a Markdown front-matter tag. Compare another method if "
        "your reference questions miss evidence or need more context. Each selected method builds a separate index."
    )
with st.expander("Which vector backend should I use?"):
    st.markdown("On **Index → Search index**, use **Load vectors into** to choose how document vectors are searched.")
    st.markdown(
        "| Backend | When to use it |\n"
        "| --- | --- |\n"
        "| **In memory · NumPy** | Start here for a single PDF or any collection that fits comfortably in RAM "
        "and searches quickly. NumPy scores every eligible vector. Use it as the baseline for comparison. |\n"
        "| **Chroma · local disk** | Try it when NumPy search slows as the chunk count grows or when you want "
        "a persistent search index. Chroma retrieves a shortlist of similar vectors for ranking. The first load "
        "creates a local copy and uses extra disk space. The app still loads the saved snapshots into memory. |"
    )
    st.markdown(
        "Install the optional Chroma package from `requirements/chroma.txt`. Switching backends reuses "
        "the saved document embeddings. Compare the same files, chunking, embedding model, and passage limit. "
        "Use **Evaluation → Reference questions** to check which expected passages each backend finds, and "
        "compare warm search time and memory use before switching."
    )
    st.markdown(
        "For exact rows, counts, or totals, use **Structured** with a CSV or an imported table. "
        "That path runs a data query without vector search."
    )
with st.expander("Do I need to embed everything each time?"):
    st.write("No. Each document index belongs to its source, embedding model and chunking settings. "
             "Opening it reuses the stored vectors. An ordinary document search embeds your question. "
             "After changing files, reopen the dataset and check the status grid. Include new files explicitly.")
with st.expander("Which files need chunking or database loading?"):
    st.write("Use chunking for PDFs, Markdown, PowerPoint text and small Excel workbooks. Excel routes to "
             "a table at 1 MB or 10,000 rows across sheets by default. Code uses static syntax trees. "
             "Only documents use the vector store chosen on Index.")
    st.write("On **Index**, choose one destination for the batch. **Load data files** loads all pending "
             "CSV, JSON, XML, XSD and large Excel files. **Keep CSV files in place** applies to every CSV. "
             "Use **Load small Excel workbooks as data** for exact queries on those files.")
    st.write("If a file cannot be parsed, check its headers, format and encoding, clean it up and re-upload "
             "it. Uncheck the file to work with the others.")
with st.expander("How do I load a folder with 100 files?"):
    st.write("Choose **Browse folder**, check the formats and choose one database. DuckDB works well for local "
             "analytics, SQLite for a portable local database and MySQL for a configured server. "
             "The **Include** column controls the batch. Optional descriptions stay with each file.")
    st.write("Click **Load data files** once. The app names each table from its file and worksheet, adding "
             "a number when a name already exists. Each populated worksheet has its own table. Open **Table mapping** "
             "to see row counts. Fix any failed files and click the same button again. Save or update the dataset.")
with st.expander("How can I compare reporting dimensions across product families?"):
    st.write("Open **MAS610 · Product families** and choose **Structured**. Ask **Show the count of reporting "
             "dimensions for each product family**. The table uses all mapped cells with a verified XSD path. "
             "Select a family under **Sources** to inspect an example for each key.")
    st.write("Loans and Advances has 20 distinct dimension keys across 599 cells, including PRODUCT, or 19 other "
             "keys. This uses the sample family map and includes explicit subcategories. The six named XSD types "
             "that accept the label answer a different question. The XML example only checks field-path presence.")
    st.write("Use **Document Q&A** to search the family summaries by meaning. A preview can omit families, "
             "so the app calculates exact counts using the full linked table.")
with st.expander("Which XSD types allow this reporting label?"):
    st.write('Choose **Structured** and leave table selection on **Automatic**. Try '
             '**Which reporting dimensions use "Loans and Advances"?** The XSD lookup checks enumeration labels '
             'and keys, then follows local type references. Each citation shows the field, group and record. '
             'Fields in one group may have different reporting requirements. Verify those in the instructions.')
    st.write('Ask **How many reporting dimensions are used for Loans and Advances?** The count covers the full '
             'selected schema and counts each directly referenced named type once. The December 2021 example '
             'has six types, 20 field references and 13 sections. Semantic document search can help locate '
             'explanations and synonyms in a reporting guide.')
with st.expander("How does a question find its data?"):
    st.write("Edit **Description** beside a file on Index. Use business terms such as retail deposits. "
             "Automatic lookup checks descriptions, filenames, headers and linked documents. For example, "
             "try **retail deposits sum amount for report=A1**. Review the match reason and filters. "
             "If several tables fit, use **Table lookups and calculations → Choose a file**.")
    st.write("CSV, JSON, XML, XSD and imported worksheet rows skip embeddings. Structured returns the "
             "calculation directly. Document Q&A can combine results with matching passages.")
with st.expander("Can I search for code dependencies?"):
    st.write("Select Python, Java or Scala in Index and save the dataset. Ask who calls a named method. "
             "Check the qualified symbol and line numbers. Similar names can refer to different implementations.")

st.subheader("Ask and verify")
with st.expander("Which model does what?"):
    st.write("The embedding model finds similar passages. "
             "The answer model writes the response. An optional judge scores it against the selected evidence. "
             "Changing answer or judge models reuses embeddings. Changing the encoder requires a matching index.")
    st.write("Choose answer and judge models on **Ask**. **/no_think** favors speed. **/think** can spend more "
             "time generating an answer. The review shows retrieval steps and source matches. It does not "
             "display a model’s private reasoning. A hosted role requires authorization and approval to send data.")
with st.expander("How do I use an online model?"):
    st.write("Add these to the app’s **.env** file: **ANTHROPIC_API_KEY**, **RAG_ALLOW_HOSTED_ANSWER=1** to "
             "answer online and **RAG_ALLOW_HOSTED_JUDGE=1** to judge online. Then pick a model marked "
             "**Online** under **Answer model** or **Judge model** on **Ask**. Restart the app if you changed "
             "a value that was already set.")
    st.write("Your question and the evidence you keep are sent to Anthropic and billed to your key. Tick the "
             "approval box before **Generate answer**. Embeddings and files stay on this machine.")
with st.expander("Why is Find evidence disabled after I pick a model?"):
    st.write("The chosen model cannot be used, and the app will not quietly switch to another one. Read the "
             "warning under the model boxes: online calls may not be enabled, the API key may be missing or "
             "a local model file may not be on disk.")
with st.expander("Where do the sources and the judge result appear?"):
    st.write("Both sit below the answer. **Judge evaluation** shows the verdict, then one card each for "
             "accuracy, grounding and citation support. **Sources** is a short scrolling box. Click a citation "
             "number to open that passage in a side panel.")
with st.expander("Why does it say a query result was cut off?"):
    st.write("A query shows at most 50 rows. When more exist, the answer carries a warning and the judge cannot "
             "rate it complete. Ask for one row per report or item, narrow the question, or add the wording your "
             "data uses for a business term to **glossary.md** next to the file.")
with st.expander("How do I narrow a question or correct a result?"):
    st.write("Pick one dataset. **Document Q&A** explains the evidence. **Specification** looks for exact "
             "excerpts. **Structured** uses table facts. Try a precise question with a file name, page 12 "
             "or a tag such as jurisdiction=SG. Click **Find evidence** and check which filters were applied.")
    st.write("Under **Refine the search**, values in one field mean any of them. Separate fields must all match. "
             "Apply the changes, uncheck irrelevant passages and click **Generate answer**. "
             "You can revise the question or change the checked passages and generate again.")
with st.expander("What do the numbers and citations mean?"):
    st.write("Search ranks use similarity, matching words and acronyms. A score ranks passages and is not a "
             "probability. Follow a blue citation to inspect its source and page or row. A matching citation "
             "locates evidence. Check that the passage actually supports the claim. A judge can also be wrong.")
with st.expander("What happens when I delete a dataset?"):
    st.write("Open **Datasets & models**, review the removal counts and confirm. This removes the named "
             "selection and its exclusive indexes. Shared embeddings remain available to other datasets. "
             "Original documents, imported tables, model files and past run logs remain. Rebuilding a deleted "
             "index requires the original source and encoder.")
with st.expander("What do precision and recall tell me?"):
    st.write("In **Evaluation → Reference questions**, list the locations a search should find and the facts "
             "a complete answer must contain. Build this checklist from the source independently of the answer. "
             "Retrieval precision measures the share of unique locations returned that were relevant. "
             "Retrieval recall measures how many expected locations were found before any manual exclusions.")
    st.write("In **Latest answer**, check the claim boundaries, supporting citations and distinct facts. "
             "Eight supported claims out of nine give 89% answer precision. If they cover eight of ten "
             "required facts, recall is 80%. Repeating a fact earns no extra credit. N/A means a denominator "
             "or review is missing. A judge can suggest matches for Q&A. A human confirms the final scores.")
    st.write("Open a score’s info icon for its formula. If an extra page was useful, use **Review relevance "
             "manually** to give it credit for precision. Recall still checks the original expected locations.")
with st.expander("Why might the judge give different scores for the same answer?"):
    st.write("**Accuracy** checks how well the response answers the question and interprets the evidence. "
             "**Grounding** checks whether the approved sources support the claims. **Citation support** "
             "checks the link between each claim and its specific citation.")
    st.write("Suppose the correct figure is on page 8 and the answer quotes it but links to page 6. "
             "The answer can score well on accuracy and grounding if page 8 was supplied. Citation support "
             "should drop because the reader followed the link to the wrong page.")
    st.write("The judge scores each aspect from 1 to 5. A 5 means fully met, 4 a minor gap, 3 a material gap, "
             "2 major gaps and 1 a failure. Verify the explanations yourself. Only an independent checklist "
             "can measure what the search or answer missed. Drafts, specifications and calculations skip the judge.")

