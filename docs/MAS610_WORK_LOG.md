# MAS610 assistant: what we did, 22–25 December 2026

Written for: the people who will take this pilot into the organisation, and anyone reviewing it. It records what
was built, in what order, the decisions taken and why, and the measured results. Setup and tests are in
[MAS610_README.md](MAS610_README.md); concepts are in [MAS610_LEARNING_GUIDE.md](MAS610_LEARNING_GUIDE.md).

---

## In one page

**Starting point.** Knowledge Compass, a local RAG workbench in Streamlit. It already answered questions over
documents and tables with citations, but MAS610 answers were unreliable:

- wrong counts ("368 cells")
- garbled citations
- a fine-tuned model that looped

**End point.** A MAS610 chat assistant that runs fully offline:

| What it does | How |
| --- | --- |
| Finds the right source for every scored question | Top 5 for 33 of 33 |
| Answers fundamentals exactly from tables | 23/23 with Qwen3 8B |
| Explains a cell down to its contracts | A four-layer knowledge layer: J9 = 76 S$'000, reconciled |
| Traces a cell through five SQL levels to its XML cell | Lineage samples |
| Shows its steps, sources and an optional judge assessment | React chat with tracing |
| Is covered by tests | 365 automated tests |

**What it is not yet:** connected to real bank data, signed off by the reporting team, or hardened for many users.
Section 9 lists what is open.

| Measure | Before | After |
| --- | --- | --- |
| Right source in top 5 (33 scored MAS610 questions) | 30 | **33** |
| Fundamentals, Qwen3 8B (23 questions) | 21 | **23** |
| Fundamentals, fine-tuned 4B | run2 looped; 16 after decoding fix | **22** (run3) |
| Pilot question to answer, before judging | about 37 s | **21.5 s** |
| Automated tests | 65 at the first review | **365** |

---

## 1. Review and reliability (22–24 Dec)

**Retrieval basics** ([RAG_LEARNING_LOG.md](RAG_LEARNING_LOG.md)):

- Word match became proper BM25 on whole words; "art" no longer matched "article".
- Weights became settings.
- A benchmark measures recall@k and MRR.
- An optional reranker was added and tested; it lowered accuracy, so it stays off.

**Exact MAS610 answers** ([MAS610_RELIABILITY_GUIDE.md](MAS610_RELIABILITY_GUIDE.md)):

- **Numbered sources.** The model cites `[S1]`, `[S2]`; the app maps each number to the exact location.
- **Exact data wins.** A SQL result that read a whole table replaces narrated samples of that table.
- **Grounding check.** Numbers and codes not found in the evidence are named under the answer.
- **A dedicated SQL writer.** Qwen3 8B writes the SQL, even when the fine-tuned 4B answers.
- **Repeatable SQL.** The same question gives the same query.
- **Glossary rules.** "Cells" are taxonomy rows, and "B2 reports" means report codes starting with B2.
- **Question sets.** 23 fundamentals questions, with answers read from the tables.

**Documents:**

- The FAQ and Guidelines PDFs were converted to Markdown, one section per question or guideline.
- The MAS610 workspace now points to the curated dataset (about 974 chunks) instead of the raw files (25,080).

**Fine-tuned model run2:**

- Registered as an answer model visible only in MAS610 workspaces.
- Decoding fixed (greedy, thinking off, repetition penalty).

**Decision:** fundamentals (taxonomy, cell specifications, data points, logic) are always answered from tables.
The model only words the result.

## 2. Design plan and phase 1 (24–25 Dec)

**Plan** ([../plan.md](../plan.md)):

- It lists every technique in the app, and whether each is on or off.
- It answers the design questions: knowledge graph, tokens and cost, output formats, MCP, ReAct, checkpoints and
  approval, circuit breaker, prompt injection, memory, model routing, KV cache.
- It sorts the work into build now, improve, and park.

**Phase 1 built** ([../spec.md](../spec.md)):

| Item | What |
| --- | --- |
| Tracing | Every step (retrieval, SQL, model call, agent tool) is a timed span with tokens |
| Retrieval switches | Each technique can be switched on or off per run, or per workspace profile |
| Experiment harness | Runs combinations and reports recall@k, MRR and time |
| Token accounting | Tokens on every model call; cost when a price is configured |
| FastAPI backend | Runs, a live event stream, evidence approval, saved runs |
| React app | Live flow diagram, timeline, evidence approval, runs, experiments, design docs |

**Decision:** keep `rag_core` free of UI code, so the Streamlit app and the React app share one engine.

## 3. MAS610 base study: the knowledge layer (25 Dec)

**Started from:** the semantic-context brief.

**Built:**

- **Four layers**, each answering one question: taxonomy, ontology, semantic layer (registered metrics) and a
  facts graph with provenance. See [MAS610_CELL_AGENT.md](MAS610_CELL_AGENT.md) and
  [MAS610_KNOWLEDGE_LAYER.md](MAS610_KNOWLEDGE_LAYER.md).
- **The Cell Explainer agent.** It finds the cell, gives its meaning and the rules with their sources, gets the
  value from a registered metric, and lists the deposits and customers that make it up.

**Pilot results:**

- J9 = 76 S$'000 (SGD 50,000 + USD 20,000 at 1.30).
- J20 = 50, H30 = 100.
- A wrong residency classification is caught.

**Decisions:**

- **Never guess a cell.** When J9 and J20 both fit, the agent asks which table.
- **Residency follows where a person lives**, per the FAQ of 3 Dec 2024. Nationality is used only for the "of which
  Singapore citizens" column.
- **Facts come from data.** Every link in the facts graph comes from a record or a reviewed rule, never from a
  model.

## 4. Parallel streams (25 Dec)

The work was split across agents, with a manager reporting every 5 minutes on a shared board.

| Stream | What | Result |
| --- | --- | --- |
| A | FastAPI backend | Done; API tests |
| B | React web app | Done; type-checked, built, checked in the browser |
| C | Knowledge layer | Done; 32 tests, facts database built |
| D | Retrieval experiments | Done; first ablation report |
| E | Cleanup and modularity | Done. Unused code was moved to `or/_removed_2026-12-25/` with manifests, not deleted; [MODULARITY_REVIEW.md](MODULARITY_REVIEW.md) |
| F | Fine-tune run3 on the knowledge layer | Done. Best checkpoint at step 3,600. In-app: fundamentals 22/23 (run2 20/23), scored answers 11/14 (run2 8/14); [MAS610_FINETUNE_RUN3.md](MAS610_FINETUNE_RUN3.md) |

**Rules:**

- Only one stream loads Qwen3 8B at a time.
- Cleanup moves files instead of deleting them.
- Nothing outside the project folder is touched without the owner's decision.

## 5. Retrieval fix: rarity weighting instead of BM25 (25 Dec)

**Ablation results:**

- Metadata match is the strongest signal at rank 1. Without it, recall@1 falls from 0.76 to 0.52.
- Dense similarity is essential.
- The reranker lowered recall@3 from 0.88 to 0.76.

**Three fixes**, each measured on its own ([RARITY_WEIGHTING.md](RARITY_WEIGHTING.md)):

1. Rarity-weighted acronyms.
2. Synonyms ("MAS", "the Authority", "Monetary Authority of Singapore").
3. BM25 off for MAS610 only.

**Result:** top 5 went from 30 to 33 of 33.

**Trade-off:** the source ranked first fell from 25 to 23 of 33. This was accepted, because the right source is
now always in the top 5.

## 6. The MAS610 chat (25 Dec)

Asked for in turn, and built:

1. **Judge on demand.**
   - A checkbox; off by default.
   - It scores correctness, groundedness and citation support, plus context precision and sufficiency.
   - A failing judge never fails the answer.
2. **No "Use agent" switch.**
   - Routing decides: the lead always runs, and assistants join by keyword.
   - Assistants from the last four turns stay in for follow-ups.
3. **A chat with follow-ups**, styled after the Databricks knowledge-assistant pattern:
   - "Understood as", Thinking, Sources (cited first), the Assessment and a Trace drawer
   - recent chats kept in the browser
4. **React 19 features:** form actions, `useFormStatus`, `useEffectEvent`, `Activity` (keeps the trace drawer's
   state) and `useDeferredValue`.
5. **React for MAS610 only.** Other workspaces stay on Streamlit. The chat defaults to the fine-tuned offline
   model.
6. **Branch policy for git** (not yet set up): `mas610` and `general` kept as separate branches.

**Found by live testing in the browser, and fixed:**

| Problem | Fix |
| --- | --- |
| The web app sent default retrieval settings, overriding the MAS610 profile | Send only changed settings; the server applies them on top of the profile |
| The follow-up rewrite echoed the question | Examples in the prompt, plus a fallback that joins it to the last question |
| A rewritten follow-up lost the Cell Explainer, giving "0 rows" | Assistants from recent turns stay in |
| The model wrote a remote image link and the browser fetched it | Three layers: the engine strips images, the UI shows them as text, the CSP blocks them |
| The model dropped the synthetic-data warning | The server adds it whenever the evidence is synthetic |
| "Linked 0 citations" looked like a failure | Hidden when there is nothing to link |

**Speed:**

- After the Cell Explainer finds a value, the lead skips its redundant SQL, which had taken 22–35 s. The pilot
  question went from about 37 s to 21.5 s before judging.
- The judge takes 40–60 s.
- These timings were measured while training ran on the same GPU.

## 7. Lineage samples (25 Dec)

**Built** ([MAS610_LINEAGE_SAMPLES.md](MAS610_LINEAGE_SAMPLES.md)):

- **A sample return file for B2_2_I.** 8 cells, each with five connected queries: L4 report, L3 aggregation, L2
  mapping, L1 staging, L0 source.
- **A source-to-report pipeline** that DuckDB runs on the same synthetic records as the Cell Explainer.
- **A cell_id to XML cell map** for all 11,292 taxonomy cells. An XML cell is the element plus its dimension
  members. The only clashes are 9 known pairs in D4_I.
- **A reconciliation check:** L0–L2 must return the same accounts, L2–L4 the same amount, and L4 the agreed value.
  It caught a NULL-handling bug on its first run.
- **12 assumptions** to confirm with the organisation; the cell_id format and the XML layout come first.

**In the app:** the sample was added to the MAS610 workspace, and the Cell lineage agent traces it, for example
"Show the lineage of B2_2_I!J9".

## 8. Documentation

| Document | For |
| --- | --- |
| [FAQ.md](FAQ.md) | Users. One source, shown in Streamlit and on the web Design page |
| [MAS610_README.md](MAS610_README.md) | Running, deploying and testing |
| [MAS610_LEARNING_GUIDE.md](MAS610_LEARNING_GUIDE.md) | How it works, in twelve lessons |
| This log | What was done and why |
| Design and results | [../plan.md](../plan.md), [../spec.md](../spec.md), [MAS610_CELL_AGENT.md](MAS610_CELL_AGENT.md), [MAS610_KNOWLEDGE_LAYER.md](MAS610_KNOWLEDGE_LAYER.md), [RARITY_WEIGHTING.md](RARITY_WEIGHTING.md), [MAS610_RELIABILITY_GUIDE.md](MAS610_RELIABILITY_GUIDE.md), [MAS610_FINETUNE_RUN3.md](MAS610_FINETUNE_RUN3.md), [MAS610_LINEAGE_SAMPLES.md](MAS610_LINEAGE_SAMPLES.md), [MODULARITY_REVIEW.md](MODULARITY_REVIEW.md) |

## 9. Open items and decisions

**Waiting on the organisation**

1. The real lineage files, and confirmation of assumptions A1–A12, starting with the cell_id format and the XML
   layout.
2. Read-only access to a test data extract, to replace the synthetic records.
3. Sign-off of rules R1–R6, including the R2 wording, and the missing validation rules for B2_2_I.
4. Certification of the J9 metric and the others that follow.
5. The deployment decisions D1–D11 in [MAS610_README.md](MAS610_README.md) section 6. The first four are access,
   who sees what, offline models and hardware.

**Next technical steps**

1. Run3 is registered and is the chat's default. Test it with the acceptance script, and fix fund-06 and the two
   ungrounded values in the next run.
2. Treat "submit" and "furnish" as the same for deadline questions, then re-run the question suites.
3. Speed. Options, not yet chosen:
   - merge the two judge calls, or use a smaller judge
   - stream the answer as it is written
   - trim the evidence
   - skip the lead's plan when the Cell Explainer is complete
   - re-measure once the GPU is free
4. Set up git with the `mas610` and `general` branches, and commit after review.
5. Convert the fine-tuned adapter for the organisation's servers, if they are not Apple Silicon. Then re-run its
   evaluation.

**Decisions still with the owner**

- A second `.env` file and an empty folder outside the project. They were left untouched.
