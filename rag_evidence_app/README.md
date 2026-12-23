# V20.9 · Knowledge Compass

The base CLI and this Streamlit app use the same `work/rag_core` pipeline. The
frontends choose a connector and chunking strategy; connectors, chunkers,
embeddings, hybrid retrieval, answer generation, and the optional judge live in
small importable modules.

## Start Streamlit

See [local model setup](../docs/LOCAL_INFERENCE.md) for required disk files, independent answer and judge models, data controls and the optional hosted API. The model choices are defined in [models.json](../models.json). Set RAG_SOURCE_PATH to a file for CLI examples.

From the workspace root, activate the RAG environment and run:

```bash
source ../.venv-rag/bin/activate
python -m pip install -r work/requirements/local.txt
python work/run_local.py
```

Open the local URL printed in the terminal. All pages require a loopback-only server. If you start Streamlit directly, keep the app's `.streamlit/config.toml` file with the code. You can also set the address explicitly from the workspace root.

```bash
python -m streamlit run work/rag_evidence_app/app.py --server.address=127.0.0.1
```

For a connector-only environment, use the standalone dependency list.

```bash
python -m pip install -r work/requirements/connectors.txt
```

On **Manage indexes**, choose **Browse file** or **Browse folder** to open the system picker on the machine running Streamlit. Cancelling keeps your previous selection. You can also paste the path, including on a server without a desktop. The app detects supported formats
and shows checkboxes so you can select multiple types. It processes selected
documents sequentially. Data uses database queries and code uses syntax trees. Read the [connector guide](../docs/CONNECTOR_GUIDE.md) for destinations, size thresholds, descriptions and examples.

Enter a **Dataset name** and use the **Include** column to skip individual files. Choose **Load vectors into** on Index for document sources. You can cancel an active indexing queue and clear or restore filter metadata for selected saved indexes. Read the [guide](../README.md) for examples of CSV citations and filter settings.

**Data destination** sets one database for all included data. Click **Load data files** once to process the batch. Each populated worksheet in a data workbook has its own table. **Table mapping** lists table names and row counts. Retry after correcting failed files. Then save the dataset.

**Index status** checks each selected file and method. **Refresh status** rescans the folder. Use **Index new or changed sources** for pending entries. Current entries skip embedding. Under **Advanced** you can explicitly select indexes to rewrite, including MySQL snapshots after schema changes.

On **Ask**, choose the answerer and optional judge. On **Datasets & models**, choose an encoder for new indexes. Confirming a dataset deletion removes its unshared embeddings. Other datasets retain shared indexes. Originals, imported tables, historical logs and saved reviews remain on disk.

On **Ask**, select a dataset and choose **Find evidence**. Under **Refine the search**, check metadata filters and apply changes. Uncheck unwanted passages before clicking **Generate answer**. Blue links open source details including an original PDF page when available. Orange flags an unmatched citation. The judge appears alongside eligible Q&A only.

Under **Evaluation → Reference questions**, prepare an independent checklist from the original sources. Use **Latest answer** to review the exact same question and dataset. Compare retrieval against distinct expected locations and claims against supporting citations. Open each score’s info icon to read its definition and formula. Check missing items below the scores. Human confirmation is required to save the claim review. See **FAQ** for scoring examples.

## Command line

There is no separate launcher any more. Build and test from the terminal with:

```bash
python -m rag_core.suite_run <folder> <questions.json>     # build, ask, score, write a report
python -m rag_core.benchmark "<dataset>" --k 5             # recall@k and MRR from saved reference questions
python -m rag_core.pipelines <folder> --out <folder>       # Spark job JSON to tables
```

`RAG_EMBED_MODEL` and `RAG_ANSWER_MODEL` override the default models. The Streamlit builder requires
at least one core method. Selected methods run separately. The question page lets you switch between their indexes. Metadata is optional. Semantic chunking embeds sentence candidates to
find boundaries, so it adds indexing time.
The app and CLI load secrets from `work/.env` (or the file named by
`RAG_ENV_FILE`) before reading configuration. Create `work/.env` with:

```dotenv
ANTHROPIC_API_KEY=your-anthropic-api-key
```

Keep the real key private. The file is ignored by `.gitignore` and excluded
from the code ZIP. Explicitly enable the hosted role with RAG_ALLOW_HOSTED_JUDGE=1. For the CLI, add
`RAG_USE_JUDGE=1` to `work/.env` or export it in the shell.

Install the Anthropic SDK for either hosted role.

```bash
python -m pip install -r requirements/hosted.txt
```

## V20 chunk strategies

| Version | Strategy | What changes |
| --- | --- | --- |
| CH0 · `fixed` | Current baseline | Page-local fixed character windows with overlap. |
| CH1 · `structure` | Structure-aware PDF | Prefer extracted headings and paragraph boundaries; fall back to bounded windows when structure is unclear. |
| CH2 · `hierarchical` | Parent context | Retrieve structure-aware child passages and give the bounded parent section to the answer model. |
| CH3 · metadata add-on | Metadata enrichment | Add heading path, source location, and a conservative section-type label to the selected core strategy. |
| CH4 · `semantic` | Semantic boundaries | Embed sentence candidates and create chunk boundaries at likely meaning shifts, then embed final chunks for retrieval. |

AST-aware parsing is a code connector strategy and is not offered for this PDF.
Relationship extraction remains a separate, source-linked enrichment item in
the backlog because it does not define chunk boundaries.

## Module map

- `work/rag_chunking/registry.py` imports the selected chunker only when needed.
- `work/rag_chunking/strategies/` contains the fixed, structure-aware, hierarchical, metadata, and semantic implementations.
- `work/rag_core/connectors/` contains each independently selectable source reader.
- `work/rag_core/embeddings/` contains the on-demand disk and optional Ollama embedding adapters.
- `work/rag_core/retrieval/` contains cosine and hybrid ranking.
- `work/rag_core/generation/` contains the local and hosted answer adapters.
- `work/rag_core/judging/llm_as_judge.py` grades Q&A with a local or authorized hosted judge. It requests separate reasons for accuracy, grounding and citation support.
- `work/rag_core/pipeline.py` composes the selected components and manages indexes.

Each index fingerprint includes the source contents or DB identity, connector, strategy version,
embedding model, and chunk settings. Runs record RAG V20, connector, strategy,
and strategy version so experiments remain comparable.

The local judge uses the selected disk model. A hosted judge sends the question, approved evidence, answer and enabled page images to Anthropic. Asking for suggested claim matches with a hosted judge requires additional approval to send the checklist and cited text.
