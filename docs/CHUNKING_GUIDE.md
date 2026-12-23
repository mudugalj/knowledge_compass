# Chunking guide

Chunking prepares source material **before embedding**. Each connector first
extracts its native structure; a suitable chunk strategy then produces records
with text, source locator, optional parent ID, and descriptive metadata. The
embedding adapter embeds only the resulting `embedding_text` for each record.

## Core strategies in V20

| Strategy | Select when | How it works | Current status |
| --- | --- | --- | --- |
| CH0 `fixed` | You need the existing behavior as a baseline or the PDF has weak structure. | Page-local character windows with overlap. | Implemented; comparison control. |
| CH1 `structure` | Extracted PDF text contains useful headings and paragraph breaks. | Prefer those boundaries; fall back to bounded windows for oversized or structure-poor text. | Implemented; needs question-set evaluation. |
| CH2 `hierarchical` | A short child passage answers the search query but needs nearby section context to explain it. | Embed/retrieve children and attach a bounded parent section during answer generation. | Implemented; needs quality/latency evaluation. |
| CH4 `semantic` | You want chunk boundaries to follow meaning shifts in the text. | Embed sentence candidates, split at low adjacent-sentence similarity, and keep a maximum chunk size. Final chunks are embedded again for retrieval. | Implemented; adds indexing work and needs quality/latency evaluation. |

The Streamlit builder requires at least one core choice. Selecting several
creates independent indexes. Choose one at a time for search.
CH3 `metadata` is enabled by default. In the CLI, choose one core and add
`+metadata`, for example `semantic+metadata`. Using `semantic` alone explicitly
disables filters. See the [learning guide](../README.md) for YAML and topic examples.

The PDF extractor does not expose a perfect document tree. CH1 therefore uses
conservative text heuristics and retains CH0 as a fallback. Inspect extracted
headings before treating structure-aware boundaries as reliable.

## Other requested chunking methods

| Method | Best source | Where it belongs | Apply to the current PDF? |
| --- | --- | --- | --- |
| Structure-aware | PDF, Markdown, HTML, structured docs | Connector preparation; headings, paragraphs, lists and tables become boundaries. | Yes, if extraction exposes useful structure. |
| Hierarchical | Long reports, manuals, books, Markdown | Parent/child context assembly after segmentation. | Yes; test whether parent context helps without distracting the answer model. |
| Metadata extraction | Most sources | Enrichment step after source parsing; preserve IDs, headings, page/sheet/row/line and type labels. | Yes; keep tags traceable to source text. |
| AST/code-aware | Python, Java, Scala and other source code | Code connector parses syntax trees and creates symbol/function/class chunks with line ranges and dependency links. | No. Do not run AST parsing on a PDF. |
| Relationship extraction | Text, spreadsheets, code and databases | Separate enrichment/graph pass. Extract only supported relationships and point each edge back to source records. | Optional later. It enriches retrieval; it is not a chunk-boundary strategy. |

## How to compare versions

Use the same source set, question set, embedding model, answer model, retrieval
settings, prompt and hardware. Change one chunk strategy at a time. Track:

- retrieval Hit@k and rank of the best supporting passage;
- answer correctness, grounding and justified abstention;
- citation support at claim level;
- chunk count/size, duplicate overlap and parent context size;
- index build time and query latency.

Do not call a chunk method better because it creates fewer chunks. Close V20 in
the workbook only after the comparison and regression review are recorded.
