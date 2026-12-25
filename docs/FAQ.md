# Frequently asked questions

Written for: people who use Knowledge Compass to ask questions of their documents and data, MAS610 first. The
Streamlit app's FAQ page and the web app's Design page both show this file, so it is the one place to update.

## Workspaces and datasets

### What is a dataset and what is a workspace?

A **dataset** is a named set of files built together, usually one folder for one topic or project. A **workspace**
groups several datasets so one question searches all of them. Use a dataset to keep things apart and a workspace
when answers may sit in more than one place.

### How do I create a dataset?

Open **Sources**, paste a folder path and press **Scan and choose** to decide file by file, or **Build all** for the
defaults. Then load the data files and embed the documents.

### How do I create a workspace?

Open **More → Datasets & models → Workspaces**. Give it a name, choose its datasets and press **Save workspace**.
Then pick **Workspace · name** on **Ask**. Nothing is embedded again. All its datasets must use the same embedding
model.

### How does a question search across datasets?

Documents from every dataset are ranked together and citations show **dataset/file**. Table questions run one query
per dataset, for up to three datasets whose columns and glossary match best. Tables are joined inside a dataset, not
across datasets: put files that must be joined in the same dataset.

### Why did my workspace disappear from Ask?

A workspace whose datasets are all missing is hidden. Open **Datasets & models**: a missing dataset shows as
*name (missing)*. Rebuild it from **Sources**, then choose it again under **Edit workspace** and save.

## Prepare your files

### Which files can I bring?

PDF, PowerPoint and Markdown are read for meaning. Excel and CSV are loaded into a database and can also be searched
as text. Parquet is queried as data. Convert anything else first.

### Why convert PDFs such as the MAS610 FAQ to Markdown?

A PDF is cut into fixed windows of text, which separate a question from its answer and lose which appendix it
belongs to. The MAS610 FAQ and Guidelines are converted with `python -m prep.mas610_docs`: one section per question
and per guideline, each naming its appendix and page. A word-by-word check stops the conversion if more than 0.2% of
the PDF's words are missing.

### Why should I flatten XSD, XML or JSON files?

Nested files are hard to search: the meaning of one value is spread over many levels. Flatten them into tables with
one row per element, type, allowed value or step, with readable column names and the full path. Answers become
easier to read and to cite, counting and filtering work in SQL, and impact questions such as "what uses this
field?" can be answered. The scripts in **prep/** show how.

### How do I teach the app my business words?

Add **glossary.md** next to your files. Say what each table holds, how your data spells business terms, how files
join, and give one example query for each common kind of question. The SQL writer reads it from the next question.
For words that mean the same thing in search (for example *MAS* and *the Authority*), add a synonym group to
`retrieval_profiles.json` instead: see *How the app finds evidence*.

### Database, chunks or both?

Choose **Database only** for numbers, ids and codes, **Chunks only** for text converted into a table, and
**Database + chunks** when you need both exact counts and meaning. When a query reads a whole table, the app drops
that table's text passages from the evidence, so the model cannot take a number from a sample instead of the exact
result.

### Which chunking strategy should I choose?

Start with **fixed**. Try **structure** for documents with clear headings, **hierarchical** when a rule needs its
surrounding section and **semantic** for prose that changes topic. Compare them on your own questions before
embedding; keep the default unless another is clearly better.

### Do I need to embed everything each time?

No. Unchanged files reuse their saved vectors. After files change, use **Index maintenance** to refresh them. The
app refuses to answer from a file that changed after it was indexed.

## How the app finds evidence

### How is a passage chosen?

Every passage gets one score, and the highest become the evidence:

| Part | What it measures | Weight |
| --- | --- | --- |
| Dense similarity | Meaning, from the embedding model | 1 |
| BM25 word match | Shared words; rare words count more | 0.35 (MAS610: off) |
| Acronym match | Upper-case codes from the question, such as SSIC | 0.75 |
| Metadata match | Document type and period agree with the question | 0.8 |

A cell address (*B1 C29*) is looked up exactly, and counts and lists are answered by a database query. Both beat
any passage.

### What is rarity weighting?

An acronym now counts by how rare it is. "MAS" is in 442 of the 974 MAS610 passages, so finding it says almost
nothing: it counts about an eighth as much as a rare code such as "NBFI". Before this, every acronym counted fully,
and a Banking Act question lost to FAQ passages just because they said "MAS". It is the rarity part of BM25 applied
to acronyms. Worked examples: [RARITY_WEIGHTING.md](RARITY_WEIGHTING.md).

### Is rarity weighting the same as a synonym list?

No. Rarity weighting changes **how much** a match counts and is calculated from the data. A synonym list changes
**what** counts as a match and is written by people: "MAS", "the Authority" and "Monetary Authority of Singapore"
are one group, because the Banking Act never writes "MAS". The two fixed the same question in different ways.

### Why is BM25 off for MAS610 but on elsewhere?

MAS610 documents repeat the same words ("report" is in 99% of FAQ passages), so BM25 lifted passages that shared
common words. With BM25 off, plus rarity weighting and synonyms, every scored MAS610 question has its source in the
top 5 (33 of 33, from 30). On Biochem, BM25 still helps, so it stays on there.

### Where are these settings kept?

In `retrieval_profiles.json`, one entry per workspace or dataset (names compared without case). Anything not listed
uses the defaults. The live trace shows a **retrieval.settings** step with what applied and where it came from.

### How do I know a change helps?

Measure it. `python -m rag_core.experiments mas610 data/questions/mas610.json --preset ablation` reports recall@k
and MRR for each combination of techniques; `--explain <question id>` shows every top passage's score parts. Reports
are saved in `docs/experiments/` and shown on the web app's **Experiments** page. With 33 questions, one question
moves recall by 0.03: smaller differences are noise.

### What are query rewrite and decomposition, and why are they off?

Rewrite asks a model to reword the question (keywords or a hypothetical answer, "HyDE") and searches both.
Decomposition splits a many-part question into sub-questions. On MAS610 the keyword rewrite lowered rank-1 accuracy
and HyDE added about 1.3 s for one question gained, so both stay off. They can be switched on per question in the
web app's **Retrieval techniques** panel.

### Is there re-ranking?

Yes, a cross-encoder (`bge-reranker-base`), but it is off: on MAS610 it lowered recall@3 from 0.88 to 0.76 and added
1.5 s per question. It can be switched on per question to compare.

## Ask questions

### What kinds of questions can I ask?

| You are | For example |
| --- | --- |
| Looking up rules | What is the deadline for this submission? |
| A business analyst | How is this total calculated? Which fields describe this product? |
| Assessing impact | If this field or code changes, what is affected? |
| A project manager | Which reports or deliverables exist, grouped by section? |
| Planning workload | How many items fall due each quarter, by frequency? |
| Explaining a figure (MAS610) | What makes up fixed deposits of resident natural persons, all currencies, in B2 Annex 2 Part I? |

Name the period, category or kind of organisation you mean, and use the words your files use.

### Which model does what?

The embedding model finds similar passages. The answer model writes the answer. Database queries are always written
by Qwen3 8B, at temperature 0 so the same question gives the same query. An optional judge scores the answer
against the selected evidence. Choose the answer and judge models on **Ask**.

### What is the MAS610 fine-tuned model?

A Qwen3 4B with a LoRA adapter trained on MAS610 answers. It appears only in the MAS610 workspace. It answers about
ten times faster than Qwen3 8B and nearly as accurately on the fundamentals question set. It runs greedy, with
thinking off and a repetition penalty, so it cannot loop. A new adapter trained on the knowledge layer is being
evaluated; it replaces the current one only if it scores better on the same evidence.

### How do I use an online model?

Add these to the app's **.env** file: **ANTHROPIC_API_KEY**, **RAG_ALLOW_HOSTED_ANSWER=1** to answer online and
**RAG_ALLOW_HOSTED_JUDGE=1** to judge online. Then pick a model marked **Online**. Your question and the evidence you
keep are sent to Anthropic and billed to your key. Embeddings and files stay on this machine.

### Why is Find evidence disabled after I pick a model?

The chosen model cannot be used, and the app will not quietly switch to another one. Read the warning under the model
boxes.

### How do I narrow a question or correct a result?

Check which filters were applied, untick passages you distrust under the evidence and press **Generate answer**
again. A file name, page number, period or code in the question helps.

### Can I ask for the logic behind a cell?

Yes. Name the report and the cell, for example **cell C29 in report B1** or **B1!C29**. You get its label and
definition, the formula, each input cell, and what uses it. This is read straight from any table with **report**
and **cell** columns, so no model writes the lookup. If the cell exists in several reports and you name none, the
app asks which.

### How do I add our own logic for cells?

Make a table with columns **report** and **cell**, plus anything you track: internal field, source system, rule,
owner. Name a calculation column **formula** to have its inputs traced. Put the file in its own dataset, load it as
**Database**, and add that dataset to the same workspace. A cell question then shows the published definition and
your logic together. Use the same report codes and cell addresses as the published templates.

## The MAS610 knowledge layer

### What are the four layers?

| Layer | Question it answers | Where it is |
| --- | --- | --- |
| Taxonomy | Which box does it go in? | `taxonomy.parquet`: 11,292 cells with row, column, XML element and dimensions |
| Ontology | What does it mean, which rules apply? | `data/mas610_kl/ontology.yaml`: rules with source, page and effective date |
| Semantic layer | How is the figure calculated? | `data/mas610_kl/metrics.yaml`: registered metrics; the database computes |
| Facts graph | Which contracts and customers make it up? | `data/mas610_kl/facts.duckdb`: nodes and links, each with its provenance |

The design and diagrams are in [MAS610_CELL_AGENT.md](MAS610_CELL_AGENT.md); the files and tools are described in
[MAS610_KNOWLEDGE_LAYER.md](MAS610_KNOWLEDGE_LAYER.md).

### What does the Cell Explainer agent do?

It joins in when a MAS610 question asks what makes up a figure or how a cell is calculated. It finds the cell, gives
its meaning and the rules with their sources, gets the value from a registered metric, and lists the deposits and
customers that make it up. Their amounts add up to the value. Customer names are masked.

### Why does it ask me which table I mean?

Because more than one cell fits, and it never guesses. "Fixed deposits of resident natural persons" is cell J9 for
all currencies and J20 for Singapore dollars. Name the table and it answers.

### Why are its figures marked synthetic and draft?

Development uses invented bank records (the brief's examples, such as the pilot value of 76 S$'000), and the metric
has not been certified by the reporting team. Until a metric is certified and connected to real data, every figure
says so and is not for reporting.

### Is residency the same as nationality?

No. A foreign citizen living in Singapore is resident. Nationality matters only where a form asks for it, such as
the "of which Singapore Citizens" column. The FAQ of 3 Dec 2024 also says residency follows where a person lives,
not where they work or earn. The agent cites that clarification together with the original rule.

### What lineage files will the organisation supply, and how do they join?

One JSON file per return. For every cell it holds five connected queries: L4 report, L3 aggregation, L2 mapping,
L1 staging and L0 source. Each level reads the tables of the level below. The levels join on **cell_id**, and
each cell_id maps to one XML cell: the XML element plus its dimension members. The element alone is not enough,
because J9, J20 and H30 share one element. Until the real files arrive we use a sample for B2_2_I, built from the
same synthetic records as the Cell Explainer, so both must give J9 = 76. The structure, the cell_id format and
every other assumption are listed in [MAS610_LINEAGE_SAMPLES.md](MAS610_LINEAGE_SAMPLES.md).

### How do we know the levels agree?

`python -m prep.mas610_lineage` builds every layer in memory and runs each sample cell's five queries. L0, L1 and
L2 must return the same accounts. L2, L3 and L4 must give the same amount, and L4 must equal the agreed value. A
difference is reported as a finding with the accounts at each level, never rounded away.

### Do we use a knowledge graph?

Yes, but a graph of facts, not one guessed by a model. Every link (customer holds deposit, deposit contributes to
cell, cell governed by rule) comes from a record or a reviewed rule and stores its source, effective date and
whether it was extracted, inferred or confirmed by a person. A model-built "semantic graph" would be approximate
exactly where MAS610 needs exact answers.

## Connections and agents

### What does the Connections view show?

Turn on **Show connections** on **Ask** for a layered map: agents and their tools, the workspace, then each dataset's
documents and tables, with shared topics below. Links come from what belongs to what, shared table columns, document
type and the appendix numbers that documents and tables mention. Click an item to draw lines to what it connects to
and see its details. Click empty space to clear. A link shows that two assets share metadata, not that their
contents agree.

### What is an agent here?

A model plus a fixed set of read-only tools, locked to one workspace or dataset. There is nothing to select: on
**Ask**, the question decides which agents take part. The agent plans which tools to use (exact cell lookup, table
query, impact search, document search, and in MAS610 the knowledge-layer tools), runs them, and writes the answer.
**Agent steps** shows what ran.

### Do I choose when an agent is used?

No. The question decides: MAS610's reporting agent leads, and the Cell Explainer joins when a question asks what
makes up a figure or how a cell is calculated. The Thinking list says who took part and why.

### Do agents think step by step (ReAct)?

Not yet. They plan once, run up to four tools, then answer ("plan and execute"). That is predictable and shows
every step, but an agent cannot change course after a tool returns nothing. A loop that looks at each result before
the next step is a planned experiment.

### Do agents use MCP?

No. Tools are called directly inside the app. MCP would let other programs, such as Claude Desktop, use the same
tools; it would not make answers better by itself. It is listed as a later experiment.

### How do primary and assistant agents work together?

A workspace has one **primary** agent and any number of **assistants**. When a question has one of an assistant's
keywords, the primary invokes it and its tools run first. A question with two parts, such as a trace and a deadline,
is split between them.

### How do I create an agent?

Open **More → Agents**. Give it a name, a role, the workspace to attach to, its tools, the keywords that call it and
routing instructions. It applies to the next question.

### How do I get a specification document?

Ask for one, for example *write the spec for loans and advances logic*, in a workspace with a spec writer agent. It
lists reports and cell counts, country scope, dimensions, cited rules and any SQL lineage, and offers **Download
Markdown**. Other questions are ordinary Q&A. Check the gaps it lists before relying on it. To change what it
covers, edit the spec writer under **More → Agents**: parts, your own sections, list limits and writing guidance.

### Can I trace a cell through its SQL?

Yes, when a cell lineage asset is in the workspace. Name the cell, or give product, currency and column, and ask
for its SQL or lineage. The lineage assistant shows a written explanation, the flow from report to source tables
and each level's SQL. The explanation is written by a model on this machine unless the agent allows an online one.
The queries are read, not run, and the written text can be wrong, so check it against the SQL.

## The MAS610 chat (web app)

### What is the web app?

A chat for MAS610 only (React, with a FastAPI backend). Every other workspace stays in the Streamlit app; both
use the same engine. Start the API with `python -m server` (http://127.0.0.1:8010) and the app with
`npm run dev` in `web/` (http://127.0.0.1:5173). It starts with the fine-tuned offline MAS610 model.

### Can I ask follow-up questions?

Yes. Each chat remembers its last turns. A follow-up such as "and in Singapore dollars only?" is first rewritten
into a complete question ("…fixed deposits in Singapore dollars… in B2 Annex 2 Part I?"), shown above the answer
as *Understood as*, and that is what is searched, answered and judged. Assistants that answered earlier in the
chat stay in for its follow-ups. Chats are listed on the left and reopen from the saved runs.

### What does each answer show?

**Thinking**: the steps in plain words (how the follow-up was read, which agents took part and why, which
retrieval settings applied, each tool, the SQL, what was skipped). **Sources**: the passages, cited ones first;
click a citation to open its passage. **Trace**: the full flow and timeline in a side panel. Model time and
tokens are under each answer.

### What does the judge measure?

Tick **Judge** to score each answer with an offline model (Qwen3 8B by default):

| Metric | Question it answers |
| --- | --- |
| Accuracy | Does the answer address the question and read the facts correctly? (1–5) |
| Groundedness | Is every claim supported by the evidence? (1–5) |
| Citation support | Does each citation point to a passage that supports its claim? (1–5) |
| Context precision | What share of the retrieved passages help answer the question? |
| Context sufficiency | Do they, together, contain everything needed? |
| Evidence used | How many approved passages the answer cites (counted, not judged) |

Click a tile for the judge's reason. The judge sees only the evidence, so it cannot notice a passage the search
missed. It adds 30–60 seconds; the answer is shown first and the next question can be sent meanwhile.

### Why does an answer say its figures are synthetic?

The knowledge layer runs on invented pilot data and a draft metric. Whenever such evidence is used, the app adds
that warning under the answer itself, whatever the model wrote.

### What does the Flow view show?

Each step of the question as a node, appearing as it starts: searching each document, writing and running the SQL,
the cell lookup, the approval checkpoint, generating, mapping citations and checking numbers. The colour shows the
kind of step, the border its status (running, done, skipped, failed), and model steps show their tokens. **Timeline**
shows the same steps as bars over time, like a distributed trace. Click a step for its details, such as the SQL or
the error.

### What is the approval checkpoint?

Tick **Review evidence** and each question stops after the evidence is found: untick passages that should not be
used, then press **Answer from N passages**. Nothing reaches the answer model before that. Untick it to answer
straight away.

### Can I see it without a model or server?

Yes: **Demo** replays a recorded MAS610 question ("Which report has the most cells?") step by step.

### Where are runs kept, and can I review one later?

Each run is saved as JSON in `.rag/runs/`, with its steps, evidence, approvals, answer and token counts. **Runs**
lists them and replays any one in the same views.

### How many tokens does a question use?

Each model step records tokens in and out, and the run totals them, so the exact numbers for any question are in
its trace. As a guide, an answer with 6–8 passages sends roughly 2,500–4,000 tokens to Qwen3 8B, whose window is
12,288 tokens. Online models also show their cost when a price is set in `models.json`.

## Check the answer

### Where do the sources and the judge result appear?

Below the answer. Citations are numbered for the model ([S1], [S2]) and turned back into exact locations you can
click. **Judge evaluation** shows a verdict and one card each for accuracy, grounding and citation support.
**Sources** is a scrolling box; click a citation to open the passage.

### What does "Not found in the evidence" mean?

The answer contains a code or number that is in none of the evidence passages. The model may have changed or
invented it. Check it against the query result and sources before using it.

### Can I trust a table answer?

Read the SQL shown with it: a model can pick the wrong column or filter. The table under **Query result** is exactly
what the data returned; the written summary can leave rows out. For long lists, rely on the table.

### Why does it say a query result was cut off?

A query shows at most 50 rows. When more exist, the answer carries a warning and the judge cannot rate it complete.
Ask for one row per category or item, or narrow the question.

### Why can a high judge score still be wrong?

The judge only sees the evidence that was found. It cannot know what the search or query missed. Keep reference
questions with known answers under **Evaluation** to catch that.

### What do precision, recall and MRR tell me?

Precision is the share of what was returned that was relevant. Recall is the share of what was expected that was
found; **recall@5** is the share of questions whose source is in the top 5 passages. **MRR** rewards finding it
first: 1 for rank 1, 0.5 for rank 2, and so on, averaged. In **Evaluation**, list expected sources and facts
independently of the answer.

## Maintain

### What happens when I delete a dataset or workspace?

Deleting a **workspace** removes only the grouping. Deleting a **dataset** removes its unshared indexes and it drops
out of any workspace. Original files and run history remain.

### Where did removed files go?

The cleanup on 25 Dec 2026 moved unused code to `or/_removed_2026-12-25/`, one folder per kind, with a README that
says why each file went and how to put it back. Nothing was deleted except caches.

### Where can I read more?

| Document | About |
| --- | --- |
| [GETTING_STARTED.md](GETTING_STARTED.md) | Set up from scratch: source files, embeddings, workspaces, fine-tuning |
| [MAS610_README.md](MAS610_README.md) | Run, deploy in the organisation and test the MAS610 assistant |
| [MAS610_LEARNING_GUIDE.md](MAS610_LEARNING_GUIDE.md) | How it works, in twelve lessons with exercises |
| [MAS610_WORK_LOG.md](MAS610_WORK_LOG.md) | What was built, the decisions and the results |
| [MAS610_FINETUNE_GUIDE.md](MAS610_FINETUNE_GUIDE.md) | Train, evaluate and register an adapter, or use a base model |
| [MAS610_LINEAGE_SAMPLES.md](MAS610_LINEAGE_SAMPLES.md) | Lineage files per return, cell_id and XML cells, assumptions |
| [plan.md](../plan.md) | Every technique, what is on or off, and the plan |
| [MAS610_CELL_AGENT.md](MAS610_CELL_AGENT.md) | The knowledge-layer design, with diagrams |
| [RARITY_WEIGHTING.md](RARITY_WEIGHTING.md) | How rarity weighting and synonyms fixed retrieval |
| [MAS610_RELIABILITY_GUIDE.md](MAS610_RELIABILITY_GUIDE.md) | Step-by-step guide to reproduce the MAS610 setup |
| [MODULARITY_REVIEW.md](MODULARITY_REVIEW.md) | How the code is organised and what to refactor |
