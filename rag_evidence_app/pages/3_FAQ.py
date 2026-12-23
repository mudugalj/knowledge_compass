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

st.subheader('Workspaces and datasets')
with st.expander('What is a dataset and what is a workspace?', expanded=True):
    st.markdown('A **dataset** is a named set of files built together, usually one folder for one topic or project. A **workspace** groups several datasets so one question searches all of them. Use a dataset to keep things apart and a workspace when answers may sit in more than one place.')
with st.expander('How do I create a dataset?'):
    st.markdown('Open **Sources**, paste a folder path and press **Scan and choose** to decide file by file, or **Build all** for the defaults. Then load the data files and embed the documents.')
with st.expander('How do I create a workspace?'):
    st.markdown('Open **More → Datasets & models → Workspaces**. Give it a name, choose its datasets and press **Save workspace**. Then pick **Workspace · name** on **Ask**. Nothing is embedded again. All its datasets must use the same embedding model.')
with st.expander('How does a question search across datasets?'):
    st.markdown('Documents from every dataset are ranked together and citations show **dataset/file**. Table questions run one query per dataset, for up to three datasets whose columns and glossary match best. Tables are joined inside a dataset, not across datasets: put files that must be joined in the same dataset.')

st.subheader('Prepare your files')
with st.expander('Which files can I bring?'):
    st.write('PDF, PowerPoint and Markdown are read for meaning. Excel and CSV are loaded into a database and can also be searched as text. Parquet is queried as data. Convert anything else first.')
with st.expander('Why should I flatten XSD, XML or JSON files?'):
    st.markdown('Nested files are hard to search: the meaning of one value is spread over many levels. Flatten them into tables with one row per element, type, allowed value or step, with readable column names and the full path. Answers become easier to read and to cite, counting and filtering work in SQL, and impact questions such as “what uses this field?” can be answered. The scripts in **prep/** show how.')
with st.expander('How do I teach the app my business words?'):
    st.markdown('Add **glossary.md** next to your files. Say what each table holds, how your data spells business terms, how files join, and give one example query for each common kind of question. The SQL writer reads it from the next question. If the glossary is also indexed as a document, refresh it under **Index maintenance**.')
with st.expander('Database, chunks or both?'):
    st.markdown('Choose **Database only** for numbers, ids and codes, **Chunks only** for text converted into a table, and **Database + chunks** when you need both exact counts and meaning.')
with st.expander('Which chunking strategy should I choose?'):
    st.markdown('Start with **fixed**. Try **structure** for documents with clear headings, **hierarchical** when a rule needs its surrounding section and **semantic** for prose that changes topic. Compare them on your own questions before embedding; keep the default unless another is clearly better.')
with st.expander('Do I need to embed everything each time?'):
    st.markdown('No. Unchanged files reuse their saved vectors. After files change, use **Index maintenance** to refresh them.')

st.subheader('Ask questions')
with st.expander('What kinds of questions can I ask?'):
    st.markdown('| You are | For example |\n| --- | --- |\n| Looking up rules | What is the deadline for this submission? |\n| A business analyst | How is this total calculated? Which fields describe this product? |\n| Assessing impact | If this field or code changes, what is affected? |\n| A project manager | Which reports or deliverables exist, grouped by section? |\n| Planning workload | How many items fall due each quarter, by frequency? |\n\nName the period, category or kind of organisation you mean, and use the words your files use.')
with st.expander('Which model does what?'):
    st.markdown('The embedding model finds similar passages. The answer model writes queries and answers. An optional judge scores the answer against the selected evidence. Choose the answer and judge models on **Ask**.')
with st.expander('How do I use an online model?'):
    st.markdown('Add these to the app’s **.env** file: **ANTHROPIC_API_KEY**, **RAG_ALLOW_HOSTED_ANSWER=1** to answer online and **RAG_ALLOW_HOSTED_JUDGE=1** to judge online. Then pick a model marked **Online**. Your question and the evidence you keep are sent to Anthropic and billed to your key. Embeddings and files stay on this machine.')
with st.expander('Why is Find evidence disabled after I pick a model?'):
    st.write('The chosen model cannot be used, and the app will not quietly switch to another one. Read the warning under the model boxes.')
with st.expander('How do I narrow a question or correct a result?'):
    st.markdown('Check which filters were applied, untick passages you distrust under the evidence and press **Generate answer** again. A file name, page number, period or code in the question helps.')

with st.expander('Can I ask for the logic behind a cell?'):
    st.markdown('Yes. Name the report and the cell, for example **cell C29 in report B1** or **B1!C29**. You get its label and definition, the formula, each input cell, and what uses it. This is read straight from any table with **report** and **cell** columns, so no model writes the lookup. If the cell exists in several reports and you name none, the app asks which.')
with st.expander('How do I add our own logic for cells?'):
    st.markdown('Make a table with columns **report** and **cell**, plus anything you track: internal field, source system, rule, owner. Name a calculation column **formula** to have its inputs traced. Put the file in its own dataset, load it as **Database**, and add that dataset to the same workspace. A cell question then shows the published definition and your logic together. Use the same report codes and cell addresses as the published templates.')

st.subheader('Connections and agents')
with st.expander('What does the Connections view show?'):
    st.markdown('Turn on **Show connections** on **Ask** for a layered map: agents and their tools, the workspace, then each dataset’s documents and tables, with shared topics below. Links come from what belongs to what, shared table columns, document type and the appendix numbers that documents and tables mention. Click an item to draw lines to what it connects to and see its details. Click empty space to clear. A link shows that two assets share metadata, not that their contents agree.')
with st.expander('What is an agent here?'):
    st.markdown('A model plus a fixed set of read-only tools, locked to one workspace or dataset. There is nothing to select: on **Ask**, the question decides which agents take part. The agent plans which tools to use (exact cell lookup, table query, impact search, document search), runs them, and writes the answer. **Agent steps** shows what ran.')
with st.expander('How do primary and assistant agents work together?'):
    st.markdown('A workspace has one **primary** agent and any number of **assistants**. When a question has one of an assistant’s keywords, the primary invokes it and its tools run first. A question with two parts, such as a trace and a deadline, is split between them.')
with st.expander('How do I create an agent?'):
    st.markdown('Open **More → Agents**. Give it a name, a role, the workspace to attach to, its tools, the keywords that call it and routing instructions. It applies to the next question.')
with st.expander('How do I get a specification document?'):
    st.markdown('Ask for one, for example *write the spec for loans and advances logic*, in a workspace with a spec writer agent. It lists reports and cell counts, country scope, dimensions, cited rules and any SQL lineage, and offers **Download Markdown**. Other questions are ordinary Q&A. Check the gaps it lists before relying on it. To change what it covers, edit the spec writer under **More → Agents**: parts, your own sections, list limits and writing guidance.')
with st.expander('Can I trace a cell through its SQL?'):
    st.markdown('Yes, when a cell lineage asset is in the workspace. Name the cell, or give product, currency and column, and ask for its SQL or lineage. The lineage assistant shows a written explanation, the flow from report to staging tables and each level’s SQL. The explanation is written by a model on this machine unless the agent allows an online one. The queries are read, not run, and the written text can be wrong, so check it against the SQL.')

st.subheader('Check the answer')
with st.expander('Where do the sources and the judge result appear?'):
    st.markdown('Below the answer. **Judge evaluation** shows a verdict and one card each for accuracy, grounding and citation support. **Sources** is a scrolling box; click a citation to open the passage in a side panel.')
with st.expander('Can I trust a table answer?'):
    st.markdown('Read the SQL shown with it: a model can pick the wrong column or filter. The table under **Query result** is exactly what the data returned; the written summary can leave rows out. For long lists, rely on the table.')
with st.expander('Why does it say a query result was cut off?'):
    st.write('A query shows at most 50 rows. When more exist, the answer carries a warning and the judge cannot rate it complete. Ask for one row per category or item, or narrow the question.')
with st.expander('Why can a high judge score still be wrong?'):
    st.markdown('The judge only sees the evidence that was found. It cannot know what the search or query missed. Keep reference questions with known answers under **Evaluation** to catch that.')
with st.expander('What do precision and recall tell me?'):
    st.markdown('Precision is the share of what was returned that was relevant. Recall is the share of what was expected that was found. In **Evaluation**, list expected sources and facts independently of the answer.')

st.subheader('Maintain')
with st.expander('What happens when I delete a dataset or workspace?'):
    st.markdown('Deleting a **workspace** removes only the grouping. Deleting a **dataset** removes its unshared indexes and it drops out of any workspace. Original files and run history remain.')
