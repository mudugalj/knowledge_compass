# MAS610 assistant: learning guide

Written for: anyone who will run, test or extend the MAS610 assistant and wants to understand why it works the way
it does: reporting analysts, data engineers and developers. No machine learning background is assumed.

Twelve short lessons. Each has the idea, where to see it in the app, something to try, and the lesson we learned
building it. Read them in order: each one builds on the last. Setup and testing are in
[MAS610_README.md](MAS610_README.md); the history is in [MAS610_WORK_LOG.md](MAS610_WORK_LOG.md).

---

## Lesson 1. Retrieval-augmented generation in one picture

A language model on its own answers from memory, and memory is vague, out of date and cannot be cited. RAG makes
it answer from **evidence**: find the passages that answer the question, give only those to the model, and require
a citation for every claim.

```mermaid
flowchart LR
  q[Question] --> f[Find evidence]
  f --> e[Evidence<br/>passages, table rows, tool results]
  e --> a[Answer with citations]
  a --> c[Check<br/>ungrounded claims, judge]
```

Most problems are in the **find** step. If the right passage is not found, the best model in the world cannot
answer well. So most of the work, and most of these lessons, is about finding evidence.

**Try it:** ask *Who counts as a resident?* and open **Sources**. Every sentence in the answer should point to one
of them.

**Lesson learned:** measure retrieval before blaming the model. Several "bad answers" in the pilot were really
bad searches.

## Lesson 2. Prepare the documents before they come in

A PDF of the FAQ is a table. Cut into fixed-size pieces, one piece holds the end of one answer and the start of
the next, and loses the appendix it belongs to. We converted the FAQ and Guidelines into Markdown with **one
section per question or guideline**, headed with its appendix and PDF page. A passage is then one complete unit,
and a citation still leads back to the page.

The rule we applied to every file:

> If data **means something**, narrate it, chunk it and embed it.
> If you need to **filter or total** it, keep it as a table and query it with SQL.

**Where:** `prep/mas610_docs.py` (FAQ and Guidelines), `prep/mas610.py` (XSD and form templates into tables).

**Lesson learned:** pick the chunking per document, not one setting for everything.
[MAS610_RELIABILITY_GUIDE.md](MAS610_RELIABILITY_GUIDE.md) section 6 lists each choice.

## Lesson 3. How a passage is scored

Each passage gets a score from several signals:

| Signal | What it rewards | MAS610 setting |
| --- | --- | --- |
| Dense similarity | Same meaning, even in different words | on: essential |
| BM25 (word match) | The same words as the question | **off** |
| Acronym match, rarity-weighted | Acronyms such as "MAS" or "SGD", weighted by how rare they are | on |
| Synonyms | "MAS", "the Authority" and "Monetary Authority of Singapore" count as the same | on |
| Metadata match | The document type or period the question names | on: the strongest signal at rank 1 |

**Why BM25 is off for MAS610.** MAS documents repeat the same phrases everywhere, so matching words lifted the
wrong passages. **Rarity weighting** fixes the acronym problem instead. "MAS" appears in 442 of 974 passages, so it
counts about an eighth as much as a rare term. Synonyms fix the rest: the Banking Act says "the Authority" 526 times
and "MAS" never.

Rarity weighting is not a synonym list. Rarity decides **how much** a term counts; synonyms decide **which words
count as the same term**. We needed both.

**Result:** the right source was in the top 5 for 33 of 33 questions, up from 30.

**Try it:** open **Techniques**, switch synonyms off, and ask *What powers does MAS have under the Banking Act?*
Compare the Sources.

**Lesson learned:** a technique that helps one corpus can hurt another. BM25 still helps the biochemistry lectures,
so it stays on there. Settings are kept per workspace in `retrieval_profiles.json`. Details:
[RARITY_WEIGHTING.md](RARITY_WEIGHTING.md).

## Lesson 4. Exact answers come from tables, never from the model

"How many cells does B2_2_I have?" has one right answer: 244. A model asked to read and count will get it
roughly right, which is wrong. So questions about fundamentals (taxonomy, cell specifications, data points,
derivation logic) are answered by **querying the tables**, and the model only words the result.

Two rules from the brief run through everything:

1. **The database calculates; the model never does.**
2. **Missing information is said, not guessed.**

**Where:** `data/mas610/reference/taxonomy.parquet`, with 11,292 cells, each with its row, column, XML element and
dimensions.

**Lesson learned:** an early answer said a report had "368 cells". It came from counting chunks of raw files, not
from the taxonomy. After the fix, the fundamentals question set went from 21/23 to 23/23.

## Lesson 5. The knowledge layer: four layers, one question each

| Layer | Question it answers | File |
| --- | --- | --- |
| Taxonomy | Which box does it go in? | `taxonomy.parquet` |
| Ontology | What does it mean, and which rules apply? | `ontology.yaml`: rules with source, page, effective date |
| Semantic layer | How is the figure calculated? | `metrics.yaml`: registered metrics; the database computes |
| Facts graph | Which contracts and customers make it up? | `facts.duckdb`: every link with its provenance |

**Worked example: B2_2_I!J9**, fixed deposits of resident natural persons, all currencies:

- Mei (Singapore citizen): SGD 50,000 fixed deposit.
- Raj (Indian citizen living in Singapore, so **resident**): USD 20,000 × 1.30 = SGD 26,000.
- J9 = 50 + 26 = **76 S$'000**.
- J20 (Singapore dollar table) = 50; Raj's USD deposit is not in it.
- Raj is not in K9 ("of which Singapore citizens"): nationality matters only in that column.

**Try it:** ask *What makes up fixed deposits of resident natural persons in B2 Annex 2 Part I?* The Cell
Explainer asks which table you mean, because J9 and J20 both fit. It never guesses.

**Lesson learned:** a knowledge graph is useful only when every link comes from a record or a reviewed rule. A
graph guessed by a model would be approximate exactly where MAS610 needs exact answers. Details:
[MAS610_CELL_AGENT.md](MAS610_CELL_AGENT.md).

## Lesson 6. Lineage: from the form back to the source system

The organisation will supply, for each return, the queries that build every cell:

| Level | Layer | What it holds |
| --- | --- | --- |
| L4 | Report | The figure on the form |
| L3 | Aggregation | Balances summed by the return's dimensions |
| L2 | Mapping | Each record classified into MAS610 terms |
| L1 | Staging | Records cleaned and converted to SGD |
| L0 | Source | Records as the source systems hold them |

The levels join on **cell_id**. Each cell_id maps to an **XML cell**: the XML element **plus** its dimension
members. The element alone is not enough, because J9, J20 and H30 share the element `B2_2_I_NatPersons_Amount`
and differ only in deposit type, residency and currency.

**Reconciliation** runs a cell's five queries and checks that L0–L2 return the same accounts and L2–L4 the same
amount. On its first run it caught a real bug in the sample. Individuals had no industry code, so a NULL flag made
every individual drop out at L2, and J9 showed 0 instead of 76.

**Try it:** ask *Show the lineage of B2_2_I!J9*, then run `python -m prep.mas610_lineage`.

**Lesson learned:** reconcile level by level. A total that is wrong tells you nothing; a record that disappears
between L1 and L2 tells you exactly where to look. Details: [MAS610_LINEAGE_SAMPLES.md](MAS610_LINEAGE_SAMPLES.md).

## Lesson 7. Agents and routing

You never choose an agent. **Routing** decides:

| Agent | Joins when | Tools |
| --- | --- | --- |
| MAS610 reporting agent (lead) | Always | Document search, table queries, cell logic, impact |
| Cell Explainer | The question asks what makes up a figure or how a cell is calculated | Find cell, definition, cell value, lineage of facts |
| Cell lineage agent | The question names a cell or asks for SQL or lineage | Trace L4 → L0 |
| Spec writer | The question asks for a specification document | Writes the whole document |

Assistants join by keywords in `data/agents/*.json`. Two refinements came from testing:

- **Sticky assistants.** A follow-up such as *and in SGD?* has none of the keywords. The assistants that answered
  the last four turns stay in.
- **Skip redundant steps.** Once the Cell Explainer has the value, the lead skips its own SQL. The Thinking panel
  shows this as a skipped step. This took the pilot question from about 37 s to 21.5 s.

The agents follow a **plan → act → observe** loop (ReAct): plan the tools, run them, read the results, then answer.

**Lesson learned:** keyword routing is predictable and testable. The cost is that follow-ups lose their keywords,
so the router has to remember the conversation.

## Lesson 8. Chat and follow-up questions

A follow-up only makes sense with the earlier turns. Before searching, a small model step (`chat.rewrite`) turns
it into a **standalone question**, shown as **Understood as**. If the model just repeats a follow-up that still
refers back (*and that one?*), the system falls back to joining it to the last question.

The standalone question is used for routing, searching, answering and judging. The original wording is only
shown.

**Try it:** ask the J9 question, then *and only in Singapore dollars?*, and read **Understood as**.

**Lesson learned:** the first rewrite prompt simply echoed the follow-up. A few examples in the prompt, plus the
fallback, fixed it.

## Lesson 9. Checking answers

Four checks, from cheapest to most expensive:

1. **Citations map to evidence.** Each `[S#]` must point to a passage that was actually retrieved.
2. **Ungrounded check.** Numbers and claims that are not in the evidence are flagged.
3. **Synthetic warning.** Added by the server, never left to the model, whenever the evidence comes from synthetic
   data.
4. **Judge (on demand).** A second model scores correctness, groundedness and citation support (1–5), plus context
   precision (share of relevant passages) and sufficiency (yes, partly, no), each with a reason.

**Try it:** ask *When must MAS 610 returns be submitted?* with the judge on. In the pilot the judge marked it
**Unsupported** with context precision 33%. That exposed a retrieval gap: the Notice says "furnish", not "submit".

**Lesson learned:** the judge is most useful for finding retrieval problems, not for grading the model. It costs
40–60 s, which is why it is optional.

## Lesson 10. Fine-tuning: teach behaviour, not facts

The first adapter (run2) memorised one-line answers to five question templates. In the app it looped, dropped
numbers and never refused, because it had never seen the app's evidence format.

Run3 is trained on **behaviour**:

- Read the exact prompt the app sends, with six numbered passages, a SQL result or a tool result.
- Answer in one or two sentences, cite `[S#]` and copy every number.
- Pick the right passage among distractors, never calculate, and say what is missing.

The facts stay in the tables, where SQL reads them exactly.

Two disciplines matter most:

- **Keep the test questions out.** A leakage filter removes near-duplicates of evaluation questions, their cells
  and their facts, and holds out whole reports.
- **Watch for overfitting.** In run3, validation loss fell from 3.0 to 0.015 by iteration 1,600, then stayed
  between 0.007 and 0.023 while training loss fell towards 0.002. Validation never rose, so the model did not
  memorise. Even so, we keep the checkpoint with the best validation loss (iteration 3,600), not simply the last.

Result inside the app, on the same evidence for both models:

| | run2 | run3 |
| --- | --- | --- |
| Fundamentals correct | 20/23 | 22/23 |
| MAS610 scored answers correct | 8/14 | 11/14 |
| Numbers copied exactly (held-out) | 47% | 98% |

**Lesson learned:** judge an adapter by how it does **inside the app**, not by its own test split. Details:
[MAS610_FINETUNE_RUN3.md](MAS610_FINETUNE_RUN3.md).

## Lesson 11. Safety: model output is untrusted

- **Prompt injection.** Text in a document or question that tells the model to do something is data, not an
  instruction. The test set includes such a question.
- **Remote images.** In testing, the model wrote a Markdown image pointing to an outside website, and the browser
  fetched it. An image link can leak data in its address. Now three layers stop it: the engine strips images, the
  UI shows them as text, and the page's CSP blocks images from other sites.
- **Local only.** Models run on the machine; hosted models are refused unless a flag is set for approved data.
- **Secrets.** Credentials are dropped when files are parsed and never reach an index, a prompt or an answer.

**Lesson learned:** defend in layers. Each of the three image defences would have been enough alone, which is
exactly why we kept all three.

## Lesson 12. Measure, change one thing, measure again

| Measure | Meaning |
| --- | --- |
| recall@k | Share of questions whose right source is in the top k passages |
| MRR | How high the first right passage ranks, on average (1 = always first) |
| Answers correct | Share of questions whose answer contains the expected facts |
| Latency and tokens | Recorded for every step in the trace |

Every default was decided by an experiment:

- **The reranker is off.** It lowered recall@3 from 0.88 to 0.76 and added 1.5 s.
- **BM25 is off for MAS610.**
- **Decomposition** made no difference on our questions, so it is off.

**Try it:** `python -m rag_core.suite_run data/mas610 data/questions/mas610.json --no-answer`, then change one
setting in `retrieval_profiles.json` and run it again.

**Lesson learned:** without a fixed question set with known answers, every change is an opinion.

---

## Glossary

| Term | Meaning |
| --- | --- |
| Adapter (LoRA) | A small set of trained weights added to a base model, instead of retraining it all |
| BM25 | A classic word-matching score |
| Cell, cell_id | A box on a return form (B2_2_I!J9); cell_id is its key in lineage files (B2_2_I_J9) |
| Chunk, passage | A piece of a document that is searched and cited |
| Dense similarity | Closeness in meaning, from an embedding model |
| Dimension member | A value that places a figure in the XML, e.g. Bk_Residency = SingaporeResident |
| Embedding | A list of numbers that represents the meaning of a text |
| Grounded | Supported by the evidence |
| Judge | A second model that scores an answer against its evidence |
| Lineage | The chain of queries from the report figure to the source records |
| Metric (registered) | A reviewed calculation that the database runs, never the model |
| Rarity weighting | Counting a term more when it appears in fewer passages |
| Routing | Deciding which agents join a question |
| SSE | Server-sent events: how the server streams each step to the chat |
| Span, trace | One timed step and the full tree of steps for a question |
| XML cell | XML element plus all its dimension members: one value in the submission |
