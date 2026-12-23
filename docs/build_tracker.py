"""Write docs/RAG_PROJECT_TRACKER.xlsx: what we set out to build, in what order, what is done and what is next.

    python docs/build_tracker.py

Edit the rows below when a status changes, then run it again. Statuses: Done, Re-verify, Open, Planned, Parked, Dropped.
"""

from pathlib import Path

import xlsxwriter

OUT = Path(__file__).with_name("RAG_PROJECT_TRACKER.xlsx")
STATUSES = ["Done", "Re-verify", "Open", "Planned", "Parked", "Dropped"]
COLOURS = {"Done": "#C6EFCE", "Re-verify": "#FFEB9C", "Open": "#F8CBAD", "Planned": "#DDEBF7", "Parked": "#E7E6E6", "Dropped": "#E7E6E6"}
PHASES = [
    ("1", "Foundations", "Local RAG on PDFs: hybrid search, reranker and encoder tests, chunking on Biochem, move everything under .rag."),
    ("2", "Meaning versus data", "Metadata layer, narration of XML and XSD, text-to-SQL for big files, Spark pipeline JSON."),
    ("3", "A real project: MAS610", "Raw regulatory files, clean build from the app, curated prep workbook (27,000 passages down to 776)."),
    ("4", "Build experience", "Sources page: scan, per-file choices, live build table, Load and Embed buttons."),
    ("5", "Decide with evidence", "Chunking compare, metadata review, per-table database or chunks, linked project, Evaluation question file, tracker."),
    ("6", "Finish and harden", "Input contract enforcement, answer styles, admin homes for retired features, re-verify older datasets."),
]

# phase, theme, sub-theme, requirement (what we asked for), decision and what was built, status, evidence, next step
ROWS = [
    # Inputs and preparation
    ("3", "Inputs and preparation", "Allowed formats", "Users bring PDF (with images), PowerPoint, Markdown, Excel (many tabs), CSV or Parquet.",
     "Input contract agreed. The Sources page scans and builds exactly these.", "Done", "chunking_demo and mas610 build from these only", ""),
    ("3", "Inputs and preparation", "Curate first", "XML, XSD, pipeline JSON and database tables are converted to CSV, Excel or Parquet before they come in.",
     "prep/mas610.py builds one reference workbook, three Parquet tables and a glossary; originals moved to data/mas610_raw.", "Done",
     "Build 27,000 passages and about 20 min became 776 passages in under 10 s", "Add the same for the Spark JSON example"),
    ("6", "Inputs and preparation", "Reject unsupported formats", "The app refuses .json and .xml with a clear 'convert first' message.",
     "Readers stay in the code; the ingest path still accepts them.", "Planned", "", "Move readers to prep/, add message, update README"),
    ("2", "Inputs and preparation", "Spark pipeline JSON", "Job files give exact lists and plain-words meaning; credentials never reach an index or answer.",
     "Parsed into 7 tables plus one narrated Markdown per job; secrets dropped at parse time.", "Done", "13/13 sources found, 14/14 answers", "Move under prep/ with the contract"),
    ("6", "Inputs and preparation", "MySQL mapping data", "Mapping data in MySQL joins with the other project files.",
     "Export to CSV or Parquet, then it links through shared keys like any other table.", "Planned", "", "Add an export example to prep/"),
    ("6", "Inputs and preparation", "Spark and Scala code", "Connect reports and data to the real code.",
     "Tree-sitter plus a Graphify graph.json, converted to tables and narration.", "Planned", "", "Needs a sample graph.json from the project"),
    ("5", "Inputs and preparation", "Sample projects", "Realistic examples people can copy.",
     "acme, biochem, fixtures, jsons, mas610 and chunking_demo (80,000 incidents, 30,000 changes, policy PDF, slides, Parquet).", "Done",
     "data/chunking_demo/generate.py is seeded and repeatable", ""),

    # Ingestion and routing
    ("2", "Ingestion and routing", "Thumb rule", "Meaning is narrated, chunked and embedded; filtering and totals go to a database and SQL. Keep it simple.",
     "One rule, shown in the README table.", "Done", "", ""),
    ("2", "Ingestion and routing", "Size routing", "Big files cannot be embedded sensibly; Parquet is always data.",
     "RAG_SQL_ROWS (100,000) sets the default; Parquet always SQL.", "Done", "", ""),
    ("5", "Ingestion and routing", "Every table in the database", "Counts, filters and joins must work on any CSV or Excel, not only big ones.",
     "All data files load into DuckDB; small ones also get a narrated copy.", "Re-verify", "Tests pass; acme, fixtures and jsons were built before this change",
     "Rebuild older datasets and re-run their suites"),
    ("5", "Ingestion and routing", "Database or chunks per table", "A JSON-converted CSV of 10,000 lines may be better as text. Let the user decide per table.",
     "Use dropdown per data file: Database + chunks, Database only, Chunks only. Size rule only sets the default.", "Done",
     "Seen in Chrome; unit tests for all three choices", ""),
    ("5", "Ingestion and routing", "Embedding cost warning", "Warn when chunking a large table.",
     "Estimate in minutes beside the choice (30,000 rows about 3 min, 80,000 about 7 min).", "Done", "", ""),
    ("5", "Ingestion and routing", "Narrate typed text only", "Manually typed tickets need narration, but not every column.",
     "Tables over 2,000 rows narrate typed-text columns plus the first column; <file>.narrate.txt overrides.", "Done", "Unit tests; 4,000-row trial", ""),
    ("4", "Ingestion and routing", "Staged build", "Scan, then load, then embed, each on the files the user chooses.",
     "scan, load, embed in rag_core/ingest.py; ingest() is the one-call wrapper.", "Done", "", ""),
    ("4", "Ingestion and routing", "Live build table", "Show what goes where, with which chunking, per file, with a progress bar.",
     "Per-file progress, passages and status while building.", "Done", "776 passages across 6 files shown live", ""),
    ("4", "Ingestion and routing", "Build all or scan and choose", "One click for the simple case; a choose-first path for control.",
     "Two buttons on Sources.", "Done", "", ""),
    ("5", "Ingestion and routing", "Select all", "Tick or clear every file at once.", "Button toggles Select all and Clear selection.", "Re-verify",
     "Fixed in code; not clicked in the browser", "Click it once"),
    ("5", "Ingestion and routing", "Embedding speed", "Builds were slow; batching was proposed.",
     "Measured: batching is the same or slower (37 ms single against 52 to 72 ms batched at 340 tokens). The model is the limit.", "Dropped",
     "Learning log 5i", "Embed fewer tokens instead (see typed-text narration)"),

    # Chunking
    ("1", "Chunking", "Strategies", "Fixed, structure, hierarchical and semantic, each with optional metadata.",
     "rag_chunking package; one index per strategy.", "Done", "Biochem results in learning log 5d", ""),
    ("5", "Chunking", "Per-file choice", "The app must not silently use fixed everywhere. Users choose per file, one, some or all.",
     "Chunking dropdown per document row; saved on the dataset member.", "Done", "", ""),
    ("5", "Chunking", "Compare before embedding", "Run a comparison first, with recommendation, meaning of each strategy, evaluation set, precision and recall.",
     "Compare panel: recall@1/3/5, precision@3/5, rank score, seconds; recommends and explains; one-click apply.", "Done",
     "MAS610: fixed 0.73, structure 0.82, hierarchical 0.82, semantic 0.64 recall@3", ""),
    ("5", "Chunking", "Default", "If there is not much difference, fixed stays the default.",
     "A rival must beat fixed by more than 0.1 recall@3 and not lose on rank score.", "Done", "MAS610 recommendation stayed fixed", ""),
    ("6", "Chunking", "Questions from Evaluation", "The compare panel should use the Evaluation page's reference questions.",
     "Reads a JSON file for now.", "Planned", "", "Read the saved reference questions instead"),
    ("6", "Chunking", "Longer policy test", "A realistic policy PDF to show structure chunking helping.",
     "The demo PDF is 2 chunks long, so strategies cannot differ.", "Open", "chunking_demo cd-04 and cd-05 fail", "Make a longer, numbered policy PDF"),

    # Metadata
    ("2", "Metadata", "Document tags", "Title, type and period from rules, hidden from answers, used in search and citations.",
     "rag_core/metadata.py; hidden prefix on embedded text; readable citations.", "Done", "", ""),
    ("2", "Metadata", "Metadata weight", "Tune how much tags count.", "Weight 0.8.", "Done", "MAS610 retrieval 32/40 at 0.15, 35/40 at 0.4, 37/40 at 0.8", ""),
    ("5", "Metadata", "Review and correct", "Show the tags for each file; the user accepts or changes them.",
     "Review panel with editable title, type and period; headings found shown; corrections change the embedded text and the index.", "Done",
     "Seen in Chrome; unit test through to passage metadata", ""),
    ("5", "Metadata", "Per-passage tags", "Source type, page or slide, nearest heading, section type.", "Added automatically and described on the page.", "Done", "", ""),
    ("5", "Metadata", "Clear or restore", "Undo filter fields without losing text or vectors.", "Now under Datasets & models, Index maintenance.", "Done", "Seen status table; buttons not clicked", ""),
    ("6", "Metadata", "Suggested by a model", "Smarter tags for hard documents.", "Not started.", "Parked", "", "Only if rules prove too weak"),

    # Embedding
    ("1", "Embedding", "Local model", "Everything runs on this machine.", "Qwen3 Embedding 0.6B, on disk. The Qodo loader was removed.", "Done", "docs/LOCAL_INFERENCE.md", ""),
    ("6", "Embedding", "Faster or smaller model", "Cut the build time on big text tables.", "Not needed yet.", "Parked", "About 9,000 tokens a second", "Revisit if builds stay too slow"),

    # Retrieval
    ("1", "Retrieval", "Hybrid score", "Combine meaning, keywords, acronyms and metadata.", "semantic + 0.35 BM25 + 0.75 acronym + 0.8 metadata.", "Done", "Learning log 5a, 5e", ""),
    ("1", "Retrieval", "Reranker", "Test whether a reranker helps.", "BAAI/bge-reranker-base lost, so it is not used.", "Done", "Learning log 5b", ""),
    ("5", "Retrieval", "No file crowds out the rest", "Thousands of similar rows should not push a policy or a slide out.",
     "Top results: no file more than half, narrated table rows no more than two thirds.", "Done", "Slides questions fixed in the trial", ""),
    ("5", "Retrieval", "Policy against ticket rows", "A question that says 'ticket' still pulls ticket rows over the policy.",
     "Not solved.", "Open", "chunking_demo cd-04 and cd-05 fail", "Try a document-type boost for policy questions; test on the longer PDF"),
    ("6", "Retrieval", "Vector backend", "Choose memory or Chroma.", "Setting lived on the retired Advanced index page.", "Planned", "", "Give it a home in Datasets & models"),

    # Structured data and SQL
    ("2", "Structured data (SQL)", "Text-to-SQL", "A model writes one safe query over DuckDB views.", "Single SELECT or WITH, forbidden words, 50-row limit, one retry.", "Done",
     "acme 151,200-row Parquet answered correctly", ""),
    ("5", "Structured data (SQL)", "Joins across files", "All the project's datasets link even though they are embedded and loaded separately.",
     "The question's tables plus any that share a column are joined in one query; a glossary.md describes the keys.", "Done",
     "Incident to change join answered correctly (cd-10)", ""),
    ("2", "Structured data (SQL)", "Business glossary", "Put meaning next to the data.", "<name>.glossary.md or glossary.md in the folder.", "Done", "", ""),
    ("4", "Structured data (SQL)", "Result display", "Show the SQL once, the rows as a table, and one sentence.",
     "show_query_result; echoed SQL and repeated rows are removed from the answer.", "Done", "Verified in Chrome", ""),
    ("6", "Structured data (SQL)", "Old structured lookup", "The 'Structured · data only' style is an older, no-model lookup.", "Still offered.", "Planned", "", "Remove as a choice; route data questions automatically"),

    # Answering
    ("1", "Answering", "Grounded answers with citations", "Every answer cites its evidence.", "Evidence ids and readable citations.", "Done", "", ""),
    ("4", "Answering", "Crash on SQL evidence", "Generate answer failed on database rows.", "SQL rows now get an evidence id.", "Done", "Test added", ""),
    ("6", "Answering", "Answer styles", "Clear distinction between Q&A, documentation and specification; elaborated, multi-step, thinking.",
     "Proposal: Quick answer, Elaborated answer (thinking plus multi-step), Exact excerpts. Not built.", "Planned", "Needs your approval of the three styles",
     "Build multi-step; rename; route data automatically"),
    ("6", "Answering", "Long documentation", "How long can documentation or a specification run?",
     "Today about 1,100 words (1,536 token budget; 3,072 with thinking). Longer needs several steps.", "Planned", "", "Multi-step: split, answer each part, stitch"),
    ("6", "Answering", "Token limits shown", "Users should see the limits.", "Explained in chat only.", "Planned", "", "Put them in the FAQ and the style help"),
    ("6", "Answering", "Model choice on the Ask page", "Picking an online model must use it; never fall back silently to the offline one.",
     "Answer and judge pickers moved to Ask; an unusable choice explains why and disables Find evidence.", "Done",
     "Online answer and online judge run in Chrome on acme; unit test", ""),
    ("6", "Answering", "Sources no longer crowd the answer", "Citations took more than half the page.",
     "Full-width answer, judge below, sources in a short scrolling box; a citation opens a side panel.", "Done", "Checked in Chrome", ""),
    ("6", "Answering", "Readable judge result", "The judge panel should look better on screen.",
     "Verdict badge, model name, three side-by-side score cards with reasons.", "Done", "Checked in Chrome", ""),

    ("6", "Structured data (SQL)", "No silent cut-off", "A wrong, partial list scored 5/5.",
     "Cut-off results are flagged and cannot be judged complete; grouped queries asked for; business term in the glossary.",
     "Done", "mas610-67; tests/test_sql_completeness.py", ""),

    ("6", "Structured data (SQL)", "Questions by role", "Regulator, analyst, impact analysis, PM and workload questions should work.",
     "report_overview became a SQL table; glossary defines forms and has example queries; SQL writer may decline; short source label.",
     "Done", "data/questions/mas610_personas.json (18); tests/test_mas610_glossary.py", "Local Qwen3 8B: 16/18 role questions on the last full run; misses are the written summary of long tables (dropped codes, wrong total). Cell questions: 3/4 by wording match, answers correct."),
    ("6", "Structured data (SQL)", "Large results in several passes", "Fetch beyond 50 rows in iterations, keep notes, then combine.",
     "Today a cut-off result is flagged and cannot be judged complete.", "Parked", "", "Page through results, summarise each page, merge"),

    ("6", "App and experience", "Workspaces", "One workspace holds several datasets; questions and retrieval work across them.",
     "rag_core/workspaces.py; chosen on Ask, managed under Datasets & models; documents ranked together, SQL per dataset.",
     "Done", "tests/test_workspaces.py", "Cross-dataset joins; workspace in Evaluation and the command line"),
    ("6", "App and experience", "Generic FAQ", "The FAQ should not name one project; explain flattening nested files.",
     "FAQ rewritten around workspaces, file preparation, asking and checking.", "Done", "FAQ page", ""),

    ("6", "App and experience", "Cell logic questions", "Users quote a cell reference and want the underlying logic.",
     "rag_core/bigdata/cells.py: exact lookup of definition, formula, inputs and dependents across datasets.",
     "Done", "tests/test_cell_lookup.py", "References to other sheets are not traced"),
    ("6", "App and experience", "Organisation taxonomy dataset", "Link cells to the organisation's own fields and rules.",
     "Lookup already joins any table with report and cell columns from another dataset in the workspace.",
     "Planned", "tests/test_cell_lookup.py (sample logic table)", "Needs the organisation's real logic file"),

    ("6", "App and experience", "Connections view", "Show how the assets of a workspace connect.",
     "rag_core/agent/graph.py builds it from metadata; graph_view.py lays it out in layers beside the question, with links drawn on click.",
     "Done", "tests/test_agent.py; checked in Chrome", "Business-term and lineage links from an organisation taxonomy"),
    ("6", "Agents", "MAS610 agent", "A question should run an agent with its own tools and return results.",
     "rag_core/agent/harness.py plans and runs up to four read-only tools; data/agents/mas610.json.",
     "Done", "tests/test_agent.py; five questions on local Qwen3 8B",
     "Chrome test: workload query drops monthly forms; two-part annex question misses the Notice deadline. One planning pass; no agent evaluation set or multi-agent routing"),

    ("6", "Agents", "Cell lineage agent", "Trace a cell from report to staging mart and show the SQL at each level.",
     "prep/lineage.py flattens the JSON; rag_core/lineage parses each query; a separate agent, no model.",
     "Done", "tests/test_lineage.py and a made-up sample in Chrome",
     "Not yet run on the real file; SQL dialect and level order to be confirmed; result equality not checked"),

    ("6", "Agents", "Primary and assistant agents", "One workspace; the reporting agent invokes the lineage assistant when the question needs it.",
     "Keyword routing, split of two-part questions, model-written logic for traces, Agents page to create and attach.",
     "Done", "tests/test_agent.py, tests/test_lineage.py; checked in Chrome on made-up lineage",
     "Written explanation can misstate a column; routing is by keyword only; real lineage file not yet run"),

    ("6", "Agents", "Specification writer", "Asking for a spec produces a detailed Markdown document from documents, tables and lineage.",
     "rag_core/spec.py: facts and business logic by code, cited narrative by the model; contents editable on the Agents page.",
     "Done", "tests/test_spec.py; checked in Chrome on MAS610 with made-up lineage",
     "Narrative needs review; rule wording is not included; real lineage file not yet run"),

    # Evaluation
    ("1", "Evaluation", "Evaluation page", "Review an answer claim by claim; keep reference questions; history.", "Existing page.", "Done", "", ""),
    ("5", "Evaluation", "Run a question file", "Run a whole set of questions with known answers from the app.", "New mode on the Evaluation page.", "Re-verify",
     "Page renders; a run was not clicked through", "Run once from the page"),
    ("5", "Evaluation", "Question sets", "Questions with known answers for each project.", "acme, fixtures, biochem, mas610 (61), jsons, chunking_mas610 (11), chunking_demo (18).", "Done", "", ""),
    ("5", "Evaluation", "Results so far", "Numbers we can re-run.",
     "acme 17/17, fixtures 12/12, biochem 26/26, jsons 14/14, mas610 retrieval 37/40, chunking_demo trial 15/18.", "Done", "Learning log 5a to 5k", ""),
    ("6", "Evaluation", "MAS610 full suite", "Run the 61 questions on the curated layout, with answers.", "Not run.", "Planned", "", "python -m rag_core.suite_run data/mas610 data/questions/mas610.json"),
    ("6", "Evaluation", "Full demo build", "Build the 80,000-row demo and run its 18 questions.", "Only the 4,000-row trial was run.", "Planned", "", "About 15 to 20 minutes to embed"),

    # App and experience
    ("4", "App and experience", "Navigation", "Three everyday pages, the rest behind More.", "Ask, Sources, Evaluation; More has Datasets & models and FAQ.", "Done", "", ""),
    ("5", "App and experience", "Retire Advanced index", "Fold index admin into Datasets & models.", "Removed from the menu; the file is kept.", "Done", "", "Delete the file when you decide"),
    ("6", "App and experience", "Homes for retired options", "PDF page-image mode, code files and MySQL had no place after the retirement.", "Not rehomed.", "Planned", "", "Decide where each goes"),
    ("4", "App and experience", "Accessibility and style", "Follow the Streamlit rules: labels, alt text, stretch width, sentence case.", "Applied to the new pages.", "Done", "", ""),
    ("6", "App and experience", "Dark theme readability", "Plain text, scores, tabs and open FAQ headers were unreadable on the dark switch.",
     "Colour rules added in workspace.css.", "Done", "Checked in Chrome on Ask and FAQ", ""),
    ("6", "App and experience", "Cosmetic", "'None' shows in the chunking column for data rows.", "Accepted for now.", "Parked", "", ""),

    # Admin
    ("5", "Admin", "Index maintenance", "Status, refresh, rewrite and clear metadata per dataset.", "Datasets & models page.", "Done", "Status table seen for mas610", ""),
    ("2", "Admin", "Dataset library and delete", "Remove a dataset and its embeddings safely.", "Plan shown, confirmation, shared indexes kept.", "Done", "", ""),
    ("5", "Admin", "Leftover indexes", "Test indexes from the command-line compare are listed as 'Existing index'.", "Still there.", "Open", "", "Delete from Datasets & models"),

    # Privacy
    ("1", "Privacy and local use", "No external calls", "Models, vectors and data stay on this machine.", "Local models only; no training on your data.", "Done", "docs/LOCAL_INFERENCE.md", ""),
    ("2", "Privacy and local use", "Credentials", "Never reach an index, prompt or answer.", "Dropped at parse time for pipeline JSON.", "Done", "Password question abstained correctly", ""),

    # Quality and docs
    ("5", "Quality and documentation", "Tests and lint", "Keep a safety net.", "168 tests pass.", "Done", "", ""),
    ("5", "Quality and documentation", "README, guide, specification, learning log", "People will copy this as an example and need clear steps.", "README quick start; docs/USER_GUIDE.md (steps); docs/SPECIFICATION.md; learning log 5a to 5k.", "Done", "", ""),
    ("6", "Quality and documentation", "Developer notes", "Explain the code layout.", "Not updated for the staged build.", "Planned", "", "Update docs/DEVELOPER_NOTES.md"),
    ("5", "Quality and documentation", "This tracker", "One clean sheet from start to now.", "docs/build_tracker.py writes it.", "Done", "", "Update it when a status changes"),
    ("6", "Agents", "User-defined tools", "Let a user create their own tool.",
     "Tools are Python code today. A no-code form (saved read-only query, focused document search) was suggested.",
     "Parked", "", "Owner to think through how tools should be defined"),
]

# order, item, why it matters, size
NEXT = [
    ("1", "Rebuild acme, fixtures and jsons and re-run their suites", "Routing changed; confirms nothing regressed", "M"),
    ("2", "Run the MAS610 61-question suite on the curated layout", "The main project, never scored since the rebuild", "M"),
    ("3", "Build the full 80,000-row demo and run the 18 questions", "Shows the linked-project design at the size you asked for", "M"),
    ("4", "Enforce the input contract: move XML, XSD and JSON readers to prep/ and refuse them", "Completes the curated-inputs decision", "M"),
    ("5", "Answer styles: Quick, Elaborated (multi-step), Exact excerpts; remove Structured", "Clear distinction; long documentation", "L"),
    ("6", "Homes for page-image PDFs, code, MySQL and vector backend", "Nothing is lost by retiring Advanced index", "S"),
    ("7", "Fix policy against ticket-row ranking; longer policy PDF", "Two demo questions still fail", "M"),
    ("8", "Compare panel reads the Evaluation reference questions", "One source of questions", "S"),
    ("9", "Code understanding from graph.json (Spark, Scala)", "Links reports and data to real code", "L"),
    ("10", "Developer notes and FAQ token limits", "Hand-over quality", "S"),
]

DECISIONS = [
    ("Meaning is narrated and embedded; filtering and totals use SQL.", "One rule people can remember.", "Done in routing"),
    ("Inputs are curated before they come in.", "Keeps the app simple and builds fast; MAS610 went from about 20 min to under 10 s.", "prep/ holds the converters"),
    ("The user chooses chunking per file; fixed stays default unless another strategy clearly wins.", "No silent defaults; measured, not assumed.", "Compare panel"),
    ("The user chooses database, chunks or both per table; size only suggests.", "Skewed documents have no good rule.", "Use dropdown"),
    ("Tags are proposed by rules; the user can accept or correct.", "Trust and control.", "Review panel"),
    ("One folder is one project; files link through shared keys and a glossary.", "Reports, specs, data and code must connect.", "Joined text-to-SQL"),
    ("Do not batch embeddings.", "Measured: no gain.", "Learning log 5i"),
    ("Retire Advanced index from the menu, keep the file.", "Reversible; tests still use it.", "Delete when you decide"),
]


def main():
    book = xlsxwriter.Workbook(str(OUT))
    head = book.add_format({"bold": True, "font_color": "white", "bg_color": "#1F3864", "border": 1, "text_wrap": True, "valign": "vcenter"})
    wrap = book.add_format({"text_wrap": True, "valign": "top", "border": 1})
    center = book.add_format({"text_wrap": True, "valign": "top", "border": 1, "align": "center"})
    title = book.add_format({"bold": True, "font_size": 16})
    note = book.add_format({"italic": True, "font_color": "#595959", "text_wrap": True, "valign": "top"})
    bold = book.add_format({"bold": True, "border": 1, "bg_color": "#F2F2F2"})
    num = book.add_format({"border": 1, "align": "center"})
    fills = {s: book.add_format({"bg_color": c, "text_wrap": True, "valign": "top", "border": 1, "align": "center", "bold": True}) for s, c in COLOURS.items()}

    # Summary
    summary = book.add_worksheet("Summary")
    summary.write("A1", "RAG project tracker: Knowledge Compass", title)
    summary.merge_range("A2:I2", "How we built it step by step, where we are now and what is next. Edit docs/build_tracker.py and run it to refresh.", note)
    themes = list(dict.fromkeys(r[1] for r in ROWS))
    summary.write_row("A4", ["Theme", *STATUSES, "Total"], head)
    for i, theme in enumerate(themes, start=4):
        summary.write(i, 0, theme, bold)
        for j, status in enumerate(STATUSES, start=1):
            count = sum(1 for r in ROWS if r[1] == theme and r[5] == status)
            col = xlsxwriter.utility.xl_col_to_name(j)
            summary.write_formula(i, j, f'=COUNTIFS(Tracker!$B:$B,$A{i + 1},Tracker!$F:$F,{col}$4)', num, count)
        summary.write_formula(i, 7, f"=SUM(B{i + 1}:G{i + 1})", num, sum(1 for r in ROWS if r[1] == theme))
    total_row = 4 + len(themes)
    summary.write(total_row, 0, "All themes", bold)
    for j in range(1, 8):
        col = xlsxwriter.utility.xl_col_to_name(j)
        value = len(ROWS) if j == 7 else sum(1 for r in ROWS if r[5] == STATUSES[j - 1])
        summary.write_formula(total_row, j, f"=SUM({col}5:{col}{total_row})", bold, value)
    summary.set_column("A:A", 32)
    summary.set_column("B:H", 11)
    summary.write(total_row + 2, 0, "Status meanings", bold)
    meanings = [("Done", "Built and checked"), ("Re-verify", "Built, but a check is missing or something changed after it"),
                ("Open", "A known problem"), ("Planned", "Agreed, not started"), ("Parked", "Idea, waiting for a reason"),
                ("Dropped", "Tried and not needed")]
    for k, (status, text) in enumerate(meanings, start=total_row + 3):
        summary.write(k, 0, status, fills[status])
        summary.merge_range(k, 1, k, 7, text, wrap)

    # Tracker
    tracker = book.add_worksheet("Tracker")
    # Summary formulas read B = theme and F = status, so keep those letters: columns are B Theme, F Status
    columns = ["#", "Theme", "Sub-theme", "Requirement (what we asked for)", "What we decided and built", "Status", "Evidence", "Next step", "Phase"]
    tracker.write_row(0, 0, columns, head)
    for i, (phase, theme, sub, ask, built, status, evidence, nxt) in enumerate(ROWS, start=1):
        tracker.write(i, 0, i, center)
        tracker.write_row(i, 1, [theme, sub, ask, built], wrap)
        tracker.write(i, 5, status, fills[status])
        tracker.write_row(i, 6, [evidence, nxt], wrap)
        tracker.write(i, 8, int(phase), center)
    tracker.set_column("A:A", 5)
    tracker.set_column("B:B", 26)
    tracker.set_column("C:C", 26)
    tracker.set_column("D:E", 52)
    tracker.set_column("F:F", 12)
    tracker.set_column("G:H", 38)
    tracker.set_column("I:I", 7)
    tracker.set_row(0, 30)
    tracker.freeze_panes(1, 3)
    tracker.autofilter(0, 0, len(ROWS), len(columns) - 1)
    tracker.data_validation(1, 5, len(ROWS) + 50, 5, {"validate": "list", "source": STATUSES})
    for status, colour in COLOURS.items():
        tracker.conditional_format(1, 5, len(ROWS) + 50, 5, {"type": "cell", "criteria": "==", "value": f'"{status}"',
                                                             "format": book.add_format({"bg_color": colour})})

    # Timeline
    timeline = book.add_worksheet("Timeline")
    timeline.write_row(0, 0, ["Phase", "Name", "What happened", "Items", "Done", "Not done yet"], head)
    for i, (phase, name, text) in enumerate(PHASES, start=1):
        mine = [r for r in ROWS if r[0] == phase]
        timeline.write_row(i, 0, [int(phase), name, text], wrap)
        timeline.write_formula(i, 3, f"=COUNTIF(Tracker!$I:$I,A{i + 1})", num, len(mine))
        timeline.write_formula(i, 4, f'=COUNTIFS(Tracker!$I:$I,A{i + 1},Tracker!$F:$F,"Done")', num, sum(r[5] == "Done" for r in mine))
        timeline.write_formula(i, 5, f"=D{i + 1}-E{i + 1}", num, sum(r[5] != "Done" for r in mine))
    timeline.set_column("A:A", 7)
    timeline.set_column("B:B", 26)
    timeline.set_column("C:C", 90)
    timeline.set_column("D:F", 12)
    timeline.write(len(PHASES) + 2, 0, "Phase 6 holds the work still ahead; phases 1 to 5 are what has been built.", note)

    # Next up
    upcoming = book.add_worksheet("Next up")
    upcoming.write_row(0, 0, ["Order", "What", "Why", "Size", "Status"], head)
    for i, (order, what, why, size) in enumerate(NEXT, start=1):
        upcoming.write_row(i, 0, [int(order), what, why, size], wrap)
        upcoming.write(i, 4, "Planned", fills["Planned"])
    upcoming.set_column("A:A", 7)
    upcoming.set_column("B:B", 70)
    upcoming.set_column("C:C", 55)
    upcoming.set_column("D:E", 10)
    upcoming.write(len(NEXT) + 2, 0, "Size: S under an hour, M a few hours, L a day or more.", note)
    upcoming.data_validation(1, 4, len(NEXT) + 20, 4, {"validate": "list", "source": STATUSES})

    # Decisions
    decisions = book.add_worksheet("Decisions")
    decisions.write_row(0, 0, ["Decision", "Why", "Where it lives"], head)
    for i, row in enumerate(DECISIONS, start=1):
        decisions.write_row(i, 0, row, wrap)
    decisions.set_column("A:A", 70)
    decisions.set_column("B:B", 60)
    decisions.set_column("C:C", 30)

    book.close()
    print(f"{OUT}: {len(ROWS)} items, {len(NEXT)} next steps")


if __name__ == "__main__":
    main()
