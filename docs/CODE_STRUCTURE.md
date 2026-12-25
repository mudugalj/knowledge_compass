# Code structure

Every code file in the repository, down to the file. Docs, data, fine-tune training data and reports are left
out; the top-level tree with those folders is in the [README](../README.md#folder-structure). 290 files.

The note after each file is the first line of its docstring or header comment. Files without one have no note.

| Folder | What it is |
|---|---|
| `rag_core/` | The engine: connectors, chunking, embeddings, retrieval, generation, judging, agents, knowledge layer, lineage, tracing. Both apps use it. |
| `rag_chunking/` | Chunking strategies CH0–CH4, loaded on demand. |
| `rag_evidence_app/` | Streamlit workbench, for every workspace (`python run_local.py`, port 8501). |
| `server/` | FastAPI server for the MAS610 chat (`python -m server`, port 8010). |
| `web/` | React 19 MAS610 chat (Vite, port 5173). |
| `prep/` | One-off preparation: MAS610 reference data, FAQ/Guidelines to Markdown, lineage samples. |
| `finetune/` | Build training data, train (MLX LoRA) and evaluate the MAS610 fine-tune. |
| `tests/` | Unit tests (`python -m unittest`). |
| `requirements/` | Pip requirement sets. |

```text
knowledge_compass/
├── finetune/
│   ├── configs/
│   │   └── run3.yaml
│   ├── __init__.py
│   ├── build_data.py                                      # Build a MAS610 training set in MLX chat JSONL: {"messages": [system, user, assistant]}.
│   ├── evaluate.py                                        # Evaluate mas610 adapters without touching the app's configuration (models.json is not r…
│   ├── families.py                                        # Phase 1 example families, built only from the taxonomy, the reference tables and the MA…
│   ├── families_kl.py                                     # Phase 2 example families from stream C's knowledge layer (rag_core/knowledge, data/mas6…
│   ├── leakage.py                                         # Keep the app's evaluation questions out of the training data.
│   ├── loss_curve.py                                      # Turn an mlx_lm training log into <run>_loss.csv and <run>_loss.md next to it (table plu…
│   ├── my_examples_sample.jsonl
│   ├── settings.py                                        # Where fine-tuning reads and writes. Set these environment variables instead of editing…
│   ├── sources.py                                         # Read-only access to the deterministic MAS610 knowledge sources the training data is bui…
│   └── train.sh                                           # Train one MAS610 run and keep the log. Never overwrites a trained adapter.
├── prep/
│   ├── __init__.py
│   ├── lineage.py                                         # Load or remove a cell lineage asset. The data stays in data/lineage/<name>, which git i…
│   ├── mas610.py                                          # Prepare the MAS 610/1003 reference material once, so the app never parses it again.
│   ├── mas610_docs.py                                     # Turn the MAS 610 FAQ and Guidelines PDFs into Markdown with one section per question or…
│   └── mas610_lineage.py                                  # Build the MAS610 lineage samples: a return file with L4 → L0 queries per cell, the data…
├── rag_chunking/
│   ├── strategies/
│   │   ├── __init__.py                                    # Individual chunk preparation strategies, imported on demand.
│   │   ├── common.py                                      # Helpers shared by PDF strategies.
│   │   ├── fixed.py                                       # CH0: the existing page-local fixed-character + overlap baseline.
│   │   ├── hierarchical.py                                # CH2: retrieve small structure-aware children with bounded parent context.
│   │   ├── metadata.py                                    # CH3 enriches existing chunks without changing their boundaries.
│   │   ├── semantic.py                                    # CH4: split text at low-similarity sentence boundaries using embeddings.
│   │   └── structure.py                                   # CH1: prefer PDF headings and paragraph boundaries over arbitrary windows.
│   ├── __init__.py                                        # On-demand chunking strategies shared by the CLI and Streamlit app.
│   └── registry.py                                        # Lazy strategy registry. Only the selected chunker module is imported.
├── rag_core/
│   ├── agent/
│   │   ├── __init__.py                                    # Agents: a model plus a harness of fixed tools, locked to one workspace or dataset.
│   │   ├── graph.py                                       # How the assets of a workspace connect, derived from metadata already on disk. No model…
│   │   └── harness.py                                     # The model picks tools and writes the answer; the harness decides what it can touch.
│   ├── bigdata/
│   │   ├── __init__.py                                    # Big or transactional data: load into DuckDB and answer with text-to-SQL.
│   │   ├── cells.py                                       # Exact lookup for a form cell: what it is, how it is calculated and what depends on it.
│   │   ├── routing.py                                     # Decide how a file is searched. One small function, one threshold, easy to change.
│   │   ├── source.py                                      # A dataset member backed by DuckDB tables. Turns a question into one evidence row.
│   │   ├── store.py                                       # Make a file queryable in DuckDB. Originals are never changed; converted copies go to `o…
│   │   └── text2sql.py                                    # Question -> one read-only DuckDB query -> rows. The model is injected, so tests need no…
│   ├── connectors/
│   │   ├── __init__.py                                    # Source connectors, selected by name at runtime.
│   │   ├── capabilities.py                                # Connector support matrix used for discovery and preflight.
│   │   ├── csv_large.py                                   # Read selected CSV files in place with DuckDB. No row embeddings or generated SQL.
│   │   ├── database.py                                    # Shared helpers for read-only, bounded relational connector snapshots.
│   │   ├── db_config.py                                   # Database connector settings, loaded only when a DB connector is selected.
│   │   ├── duckdb_db.py                                   # Read-only DuckDB connector. Results are capped to avoid unbounded ingestion.
│   │   ├── excel.py                                       # Read each Excel worksheet as a bounded, citable table text block.
│   │   ├── lineage.py                                     # Static Java and Scala symbols and direct call sites. No repository code is executed.
│   │   ├── markdown.py                                    # Read Markdown sections and optional YAML front matter without mixing the two.
│   │   ├── mysql_db.py                                    # MySQL connector using environment configuration and read-only capped reads.
│   │   ├── pdf_images.py                                  # PDF connector that adds rendered images for the retrieved source pages.
│   │   ├── pdf_text.py                                    # PDF connector that extracts text and keeps one-based page provenance.
│   │   ├── powerpoint.py                                  # Read visible PowerPoint text, with one citable unit per slide. Never run macros.
│   │   ├── python_code.py                                 # Offline Python source reader. Parse text into symbols without importing or executing it.
│   │   ├── sql_big.py                                     # Placeholder so the registry knows `sql_big`. These files are never chunked: see rag_cor…
│   │   ├── sql_table.py                                   # Resolve a local file to its saved database import for the terminal pipeline.
│   │   ├── sqlite_db.py                                   # Read-only SQLite connector for small/local reference databases.
│   │   └── table_text.py                                  # Turn any data file into searchable text, one citable row range per page.
│   ├── embeddings/
│   │   ├── __init__.py                                    # Choose by model ID, keeping disk inference independent of the Ollama client.
│   │   ├── local.py                                       # One normalized vector per chunk or question, entirely on this machine.
│   │   └── ollama_embedder.py                             # Local Ollama embedding adapter; imports the client only when requested.
│   ├── generation/
│   │   ├── __init__.py                                    # Choose the local answer runtime lazily.
│   │   ├── hosted.py                                      # Optional Anthropic adapter. No retrieval, source enumeration or file access here.
│   │   ├── local.py                                       # Run Qwen directly from a local GGUF or a vision model directory.
│   │   ├── ollama_chat.py                                 # Local Ollama answer generator.
│   │   └── prompt.py                                      # Common instructions so changing runtimes does not change the evidence policy.
│   ├── judging/
│   │   ├── __init__.py                                    # Optional answer judging. Anthropic is loaded only when a judge is invoked.
│   │   └── llm_as_judge.py                                # The same evaluation rubric runs on an offline model or an authorized hosted model.
│   ├── knowledge/
│   │   ├── __init__.py                                    # MAS610 knowledge layer: taxonomy, ontology, semantic layer and facts graph for explaini…
│   │   ├── common.py                                      # Paths, file loading and the errors shared by the knowledge layer. No model is used anyw…
│   │   ├── graph.py                                       # Layer 4, facts graph: which contracts and customers make up the number?
│   │   ├── ontology.py                                    # Layer 2, ontology: what does the cell mean and which rules govern it?
│   │   ├── semantic.py                                    # Layer 3, semantic layer: how is the number calculated?
│   │   ├── taxonomy.py                                    # Layer 1, taxonomy: which box does it go in?
│   │   └── tools.py                                       # Agent tools over the knowledge layer: one function per tool, each returning evidence ro…
│   ├── lineage/
│   │   ├── __init__.py                                    # Trace a report cell through the SQL that builds it, level by level.
│   │   ├── explain.py                                     # Ask a model to put a traced cell's logic into words, from the parsed SQL only.
│   │   ├── load.py                                        # Flatten a cell lineage JSON into two tables: one row per cell, and one row per cell and…
│   │   ├── reconcile.py                                   # Run a return's lineage (L0 source → L4 report) in DuckDB and check that each level adds…
│   │   ├── sqltree.py                                     # Read the shape of a query from its syntax tree (DuckDB's parser): sources, joins, filte…
│   │   └── trace.py                                       # Find the cell a question is about and describe how each SQL level builds it. No model i…
│   ├── pipelines/
│   │   ├── __init__.py                                    # Spark pipeline job files (JSON) -> exact tables you can query, trace and narrate.
│   │   ├── __main__.py
│   │   ├── build.py                                       # Turn a folder of pipeline job files into ingest-ready members: SQL tables plus narrated…
│   │   ├── narrate.py                                     # Plain-words Markdown for each job, written from the tables, so names, filters and SQL s…
│   │   ├── parse.py                                       # Read one job file. Pure functions, no database and no model; credentials never leave th…
│   │   └── tables.py                                      # A folder tree of job files -> seven tables. Folder name = module, `<module>.properties`…
│   ├── retrieval/
│   │   ├── __init__.py                                    # Retrieval shared by both frontends: dense cosine + BM25 + exact acronyms, optional rerank.
│   │   ├── corpus.py                                      # Dataset-wide word statistics, the code-aware tokenizer, synonym groups and per-dataset…
│   │   ├── filters.py                                     # Pre-filter the candidate set before hybrid ranking, in both frontends.
│   │   ├── queries.py                                     # Turn one question into the search queries to run: the question itself, plus sub-questio…
│   │   ├── rerank.py                                      # Optional cross-encoder reranker. Off unless RAG_RERANKER names a local model folder or ID.
│   │   ├── selection.py                                   # Match explicit question constraints and apply human evidence choices.
│   │   └── settings.py                                    # Every retrieval technique as a switch, so a run or an experiment can turn one on or off.
│   ├── tables/
│   │   ├── __init__.py                                    # Local, opt-in tabular imports. Keep database loading separate from embeddings.
│   │   ├── bulk.py                                        # Load a selection into one database, retaining a source locator for every table.
│   │   ├── families.py                                    # Count business dimensions across mapped cells, independently of the passage limit.
│   │   ├── plans.py                                       # A single interpretation and precision policy for file and SQL queries.
│   │   ├── query.py                                       # Read imported rows with fixed query shapes, bound predicates and source provenance.
│   │   ├── routing.py                                     # Select a table from the user's question. Never interpret user descriptions as SQL.
│   │   ├── storage.py                                     # Bounded imports into new tables. Source records stay traceable by file and row.
│   │   ├── structured.py                                  # Read data records for SQL import. File values never become retrieval chunks.
│   │   ├── xml_export.py                                  # Flatten an XSD or a sample XML into plain rows so each can become an Excel sheet.
│   │   └── xsd.py                                         # Look up XSD member labels and trace their uses in the existing schema inventory.
│   ├── vectors/
│   │   ├── __init__.py                                    # Select a local vector search engine without changing how documents are embedded.
│   │   ├── chroma.py                                      # Persistent local cosine search. Chroma never embeds text or receives prompts.
│   │   └── memory.py                                      # Exact search. Normalize once so cosine becomes one matrix multiplication.
│   ├── __init__.py                                        # Shared RAG building blocks used by both the CLI and Streamlit UI.
│   ├── benchmark.py                                       # Measure retrieval on the reference questions you already saved under Evaluation.
│   ├── catalog.py                                         # Read non-secret deployment choices. Keep online authorization separate from selection.
│   ├── chunk_compare.py                                   # Compare chunking strategies on the files you choose, with questions whose answers you k…
│   ├── collection.py                                      # Sequential indexing and joint retrieval across selected local sources.
│   ├── config.py                                          # Configuration shared by RAG frontends and source connectors.
│   ├── csv_evidence.py                                    # Resolve references against the selected source list, never arbitrary filesystem paths.
│   ├── dataset_removal.py                                 # Plan and remove only app-owned index files that no remaining dataset uses.
│   ├── datasets.py                                        # Local dataset manifests point to existing files and indexes, never copies of vectors.
│   ├── evaluation.py                                      # Reference-based evaluation. Neither retrieval nor answer generation sees the checklist.
│   ├── evidence.py                                        # Pin retrieved units, verify extractive claims and keep arithmetic outside generation.
│   ├── experiments.py                                     # Measure every retrieval technique: recall@k and MRR for each combination of switches, o…
│   ├── index_cache.py                                     # Versioned JSON snapshots shared by the CLI, Streamlit and both vector engines.
│   ├── ingest.py                                          # From a folder of files to a dataset that is ready for questions, in steps the Sources p…
│   ├── local_models.py                                    # Offline model catalogue. No download or server call happens during inference.
│   ├── metadata.py                                        # Derive quality metadata for every file, by rules you can read. No model is involved.
│   ├── narrate.py                                         # Turn structured rows into short, self-contained sentences that retrieve well.
│   ├── native.py                                          # Search code symbols, direct callers and database schema names without chunking or vectors.
│   ├── observability.py                                   # Small local, append-only run logging shared by both frontends.
│   ├── pipeline.py                                        # Small orchestration layer that composes connectors, chunkers and models.
│   ├── plan.py                                            # What the build does with each file, in plain words, for the live table on the Sources p…
│   ├── policy.py                                          # Local preview capabilities. These switches provide no multi-user identity boundary.
│   ├── secrets.py                                         # Load local development secrets without putting them into source or logs.
│   ├── spec.py                                            # Write a specification for one business term as Markdown.
│   ├── suite.py                                           # Score a RAG system against questions that come with known answers and sources.
│   ├── suite_run.py                                       # Run a question file against a folder of documents: ingest, retrieve, answer, score, rep…
│   ├── tracing.py                                         # Spans for one question: what ran, in what order, how long, what it found, what failed.
│   └── workspaces.py                                      # A workspace is a named group of datasets searched together. It reuses their indexes; no…
├── rag_evidence_app/
│   ├── .streamlit/
│   │   └── config.toml
│   ├── pages/
│   │   ├── 0_Sources.py                                   # Sources: scan a folder, see where each file will go, then load data and embed documents.
│   │   ├── 1_Build_Index.py                               # Detect, select, and sequentially index supported local sources.
│   │   ├── 2_Datasets_and_models.py                       # Single local control page for model choices and explicit dataset removal.
│   │   ├── 3_FAQ.py                                       # Frequently asked questions, read from docs/FAQ.md so the Streamlit app and the web app…
│   │   ├── 4_Evaluation.py                                # Maintain independent checklists and review claim support for the latest answer.
│   │   └── 5_Agents.py                                    # Create agents and attach them to workspaces. An agent is a small JSON file: tools, keyw…
│   ├── agent_panel.py                                     # Run the agent for the selected scope and show what it did.
│   ├── app.py                                             # Question page. Select a dataset, review evidence, then generate an answer.
│   ├── browser.py                                         # Use the machine's own file and folder pickers for the local Streamlit app.
│   ├── citations.py                                       # Map model citations to readable, clickable evidence references for display only.
│   ├── collection.py                                      # Existing UI and notebook imports use the same collection service as the CLI.
│   ├── csv_controls.py                                    # Build a bounded CSV request from real headers. Users never need to write SQL.
│   ├── dataset_controls.py                                # Keep the dataset being edited separate from the dataset used for answers.
│   ├── graph_view.py                                      # An interactive network view of a workspace. Plain JavaScript and SVG, no server, no dow…
│   ├── history.py                                         # Refresh the Judge Scores tab in the one project workbook, only on demand.
│   ├── import_controls.py                                 # Use one database for every included data file, with a single batch action.
│   ├── index_admin.py                                     # Index upkeep for one saved dataset: status, refresh, rewrite, and filter metadata.
│   ├── index_controls.py                                  # Share destination choice and job progress between both Streamlit pages.
│   ├── jobs.py                                            # A single session's cancellable queue. Only the UI thread calls Streamlit.
│   ├── lineage_view.py                                    # Show a cell trace: how the cell was found, the flow from report to source, and each lev…
│   ├── metrics.py                                         # Display reviewed measurements separately from optional judge ratings.
│   ├── model_controls.py                                  # Keep the index model consistent across pages. Answer models are interchangeable.
│   ├── native_picker.py                                   # Select a path on the local desktop without uploading or copying the source.
│   ├── refresh_scores.mjs
│   ├── results.py                                         # Render a saved response without re-running retrieval, generation or judging.
│   ├── review.py                                          # Show observable retrieval steps and pause before generating or judging an answer.
│   ├── search_controls.py                                 # Streamlit controls for narrowing search independently of the chunking method.
│   ├── source_grid.py                                     # One checkbox per file, regardless of how many chunk methods are selected.
│   ├── workspace.css                                      # Navigation lives in the top tabs on all five pages.
│   └── workspace.py                                       # Shared Knowledge Compass navigation and appearance for every local page.
├── requirements/
│   ├── base.txt
│   ├── chroma.txt
│   ├── connectors.txt
│   ├── dev.txt
│   ├── hosted.txt
│   ├── images.txt
│   ├── local-models.txt
│   ├── local.txt
│   ├── macos-arm64-py312.txt
│   ├── ollama.txt
│   ├── rerank.txt
│   └── server.txt
├── server/
│   ├── __init__.py                                        # FastAPI backend for the React app (web/). See spec.md.
│   ├── __main__.py                                        # Start the API: python -m server [--port 8010]. Local only: it binds to 127.0.0.1.
│   ├── app.py                                             # FastAPI backend for the React app. It reuses rag_core as is; the Streamlit app keeps wo…
│   └── runs.py                                            # One question = one run: retrieve, stop at the approval checkpoint, generate, check, save.
├── tests/
│   ├── second_encoder.py                                  # A stand-in second embedding model, so tests can check that encoders never share an index.
│   ├── test_agent.py                                      # The harness controls what the model can do; the graph is built from metadata only.
│   ├── test_answer_images.py                              # Generated answers never carry Markdown images (a shown image fetches its URL).
│   ├── test_answer_reliability.py                         # Numbered citations, exact SQL over narrated samples, and subject-specific answer models.
│   ├── test_app.py                                        # Exercise browser navigation, method separation and search with local test data.
│   ├── test_bigdata.py
│   ├── test_cell_agent.py                                 # KL-6: the Cell Explainer agent is wired into the harness and its tools run on the quest…
│   ├── test_cell_lookup.py                                # A cell reference is answered from the data itself, including a second dataset that adds…
│   ├── test_chunk_compare.py
│   ├── test_datasets.py                                   # Temporary files only. Exercise persistent membership, human review and safe removal.
│   ├── test_evaluation.py                                 # Independent references, grounded coverage and judge eligibility.
│   ├── test_finetune_data.py                              # Checks on the mas610-run3 training data (finetune/data/run3, built by `python -m finetu…
│   ├── test_indexing.py                                   # Exercise cancellation, per-file scope, saved tags, file references and real local SQL.
│   ├── test_ingest.py                                     # Folder to ready dataset in one call, with a stub embedder.
│   ├── test_judge_context.py                              # The judge's context rating: which retrieved passages help, and whether they are enough.
│   ├── test_knowledge.py                                  # The MAS610 knowledge layer pilot: B2_2_I!J9, fixed deposits of resident natural persons…
│   ├── test_lineage.py                                    # Made-up lineage data only: the loader, the SQL reader and the trace.
│   ├── test_mas610_docs.py                                # The FAQ and Guidelines converter: tables, SSIC rows, empty headings and the word check…
│   ├── test_mas610_glossary.py                            # The glossary's example queries are what the SQL writer copies, so each must run and giv…
│   ├── test_mas610_lineage.py                             # The MAS610 lineage samples: five connected query levels per cell, joined on cell_id, ma…
│   ├── test_metadata.py
│   ├── test_modes.py                                      # Exercise hosted and offline role routing without external requests or real credentials.
│   ├── test_narrate.py
│   ├── test_native_picker.py                              # Test desktop selection and cancellation without opening GUI windows.
│   ├── test_pipelines.py
│   ├── test_plan.py
│   ├── test_preflight.py                                  # Local checks using disposable data. Run from work with python -m unittest discover -s t…
│   ├── test_prep_mas610.py
│   ├── test_project_link.py                               # Typed-text narration for big tables, and one query over files that share a key.
│   ├── test_prompt.py
│   ├── test_rarity.py                                     # The BM25 fixes: rarity-weighted acronyms, codes kept whole, dataset-wide rarity, synony…
│   ├── test_retrieval.py                                  # Retrieval scoring, optional reranking and the benchmark metrics.
│   ├── test_review.py                                     # Release-review examples for the single-user preview, with disposable fixtures.
│   ├── test_search.py                                     # Regression tests for metadata, the two vector engines and citation display.
│   ├── test_server.py                                     # The FastAPI backend (server/) with a fake collection: no model, no index, no real dataset.
│   ├── test_source_routes.py                              # V20.7 regression tests. All writes and input data stay in a temporary directory.
│   ├── test_sources_page.py
│   ├── test_spec.py                                       # The specification: facts come from code, and uncited narrative is reported.
│   ├── test_sql_completeness.py                           # A cut-off query must be visible and must not be judged complete. Plus the MAS610 Loans…
│   ├── test_suite.py                                      # Answer and source checks for questions with known answers.
│   ├── test_table_text.py                                 # Table rows rendered as citable text passages.
│   ├── test_tables.py                                     # Offline SQL, cross-file evidence, citations and model switches on synthetic data.
│   ├── test_tracing_settings.py                           # Tracing spans, retrieval switches and query expansion: no model, no index.
│   ├── test_workspace_citations.py                        # Citations still link when the model leaves off the dataset and folder part of a path.
│   ├── test_workspaces.py                                 # Workspaces group datasets; questions search all of them without new indexes.
│   └── test_xml_export.py                                 # XSD and sample XML flattening for Excel.
├── web/
│   ├── src/
│   │   ├── chat/
│   │   │   ├── Assessment.tsx
│   │   │   ├── ChatPage.tsx
│   │   │   ├── Message.tsx
│   │   │   ├── thinking.ts                                # Turns a run's trace into the "Thinking" list a reader can follow: what the system decid…
│   │   │   └── useChat.ts                                 # One chat: its turns, each a live run folded by the shared run reducer. Chats are kept i…
│   │   ├── components/
│   │   │   ├── Answer.tsx
│   │   │   ├── Details.tsx
│   │   │   ├── EvidenceCards.tsx
│   │   │   ├── FlowView.tsx
│   │   │   ├── Legend.tsx
│   │   │   ├── MarkdownDoc.tsx
│   │   │   ├── Mermaid.tsx
│   │   │   ├── RetrievalPanel.tsx
│   │   │   ├── RunView.tsx
│   │   │   ├── safeMarkdown.tsx                           # Model output and document text are untrusted: an image in Markdown would make the brows…
│   │   │   ├── ServerBanner.tsx
│   │   │   ├── SpanNode.tsx
│   │   │   ├── StatusPill.tsx
│   │   │   ├── Timeline.tsx
│   │   │   ├── TotalsStrip.tsx
│   │   │   └── TracePanes.tsx
│   │   ├── fixtures/
│   │   │   └── demo-run.json
│   │   ├── pages/
│   │   │   ├── AskPage.tsx
│   │   │   ├── DesignPage.tsx
│   │   │   ├── ExperimentsPage.tsx
│   │   │   └── RunsPage.tsx
│   │   ├── api.ts                                         # Thin wrappers over the FastAPI endpoints. Every call throws ApiError with a readable me…
│   │   ├── App.tsx
│   │   ├── flowLayout.ts                                  # How spans become a graph.
│   │   ├── format.ts
│   │   ├── main.tsx
│   │   ├── playback.ts                                    # Replays a timed event stream (demo fixture or saved run) with its original rhythm.
│   │   ├── runState.ts                                    # Folds the event stream of one run into what the panes show. Live runs, saved-run replay…
│   │   ├── styles.css                                     # Knowledge Compass: calm, readable, light and dark.
│   │   ├── theme.tsx
│   │   └── types.ts                                       # Shapes of the FastAPI contract (server/runs.py, server/app.py, rag_core/tracing.py).
│   ├── .gitignore
│   ├── index.html
│   ├── package-lock.json
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
├── .gitignore
├── 1003
├── 18
├── 1970.pdf
├── 2020.pdf
├── 2024.pdf
├── 3
├── 610
├── 610_2024.pdf
├── Act
├── and
├── Asked
├── Aug
├── dated
├── db_config.py                                           # Convenient import for optional database connector configuration.
├── Dec
├── for
├── MANIFEST.in
├── models.json
├── Notice
├── pyproject.toml
├── Questions
├── retrieval_profiles.json
└── run_local.py                                           # Launch only the single-user preview on this machine.
```
