# V20.9 · Single-user local inference

## Run the preview

Start in the workspace root with the RAG environment active. The existing Mac already has the weights and packages. For a new installation on Apple Silicon with Python 3.12, install the tested package list first.

```sh
python -m pip install -r work/requirements/macos-arm64-py312.txt
python work/run_local.py
```

The launcher binds to 127.0.0.1 and leaves the browser closed. Run one local session per trusted operator. The application has no multi-user access policy. Use `work/requirements/local.txt` for the generic local setup. For a text-only install, use `work/requirements/base.txt` and `work/requirements/local-models.txt`, then select PDF text only. The [dependency profiles](../README.md#dependency-profiles) list optional Chroma, Ollama, PDF image, and hosted dependencies. Use the company's approved package mirror or offline wheels for a disconnected machine.

## What to stage on disk

The default directory is `work/.models`. It is hidden on macOS. Use **Go to Folder** in Finder or press **Command–Shift–period** to show hidden files. For a different location set `RAG_MODELS_DIR` to its absolute path. The code archive intentionally excludes all weights.

| Choose | Local filename or folder | What it does |
| --- | --- | --- |
| Qwen3 Embedding 0.6B | `Qwen3-Embedding-0.6B.gguf` | General document search, 1,024 values per chunk and one matching vector per search query. |
| Qwen3 8B | `Qwen3-8B.gguf` | Default answer model for text and table evidence. |
| [Qwen3.5 4B](https://huggingface.co/Qwen/Qwen3.5-4B) | `Qwen3.5-4B/` | Answers using text and optional images from up to three retrieved PDF pages. |

The two GGUF files are independent local copies of working model files. The Qwen3.5 4B folder is a Hugging Face snapshot.

The [model catalog](../rag_core/local_models.py) checks the required files. One encoder and one generator are loaded lazily per process. The [embedding adapter](../rag_core/embeddings/local.py) runs Qwen3-Embedding through llama.cpp and returns one normalized vector. The [generation adapter](../rag_core/generation/local.py) uses llama.cpp for GGUF and Transformers for the vision model. The app loads local files only. A missing file should be restored locally. The offline profile has no fallback to hosted models or Ollama.

## Choose an experiment

1. Choose an encoder in **Datasets & models**. On **Index**, choose a folder, name the dataset and check **Include** only for the files needed. Start with **Fixed** and metadata. Questions reuse the encoder that built the selected index.
2. In **Datasets & models**, change the answer model or **/think** setting. On **Ask**, keep the dataset and question fixed and compare the same approved evidence. **/no_think** usually responds faster. The review shows observable retrieval steps.
3. Compare the retrieved passage first. A missed passage points to the search or index. Correct evidence paired with a wrong answer points to generation or the prompt.

| Answer style | How to use it |
| --- | --- |
| Document Q&A | Generated explanations with numbered links. A linked passage still needs a human support check. An uncited answer is collapsed as an unverified draft. |
| Documentation · draft | Draft a document in a single response. Review the result yourself. This mode skips the judge. |
| Specification | Extract whole lines or sentences from indexed text. The code checks structured IDs, exact quotation and a shared question term. Filter differing revision tags before retrying. This mode can decline paraphrases and cannot establish legal or semantic applicability. |
| Structured | Select live files, exact filters and calculations. Document search, image processing and answer generation are skipped. Each result links to its evidence. |

### CLI configuration

Use these names in the shell or `work/.env`. Choose one model per role. Paths are examples.

```dotenv
RAG_INFERENCE=disk
RAG_DISK_EMBED_MODEL=Qwen3-Embedding-0.6B
RAG_DISK_ANSWER_MODEL=qwen3-8b
RAG_THINK=/no_think
RAG_PROFILE=document
RAG_CONNECTOR=markdown
RAG_SOURCE_PATH=/absolute/path/to/notes.md
```

Run `python run_local.py` for the app or `python -m rag_core.suite_run <folder> <questions.json>` from the terminal. Alternative settings include `qwen3-embedding-0.6b`, `qwen3.5-4b`, `/think`, `default`, `specification` and `structured`. For a live table choose `csv_large` or `sql_table`. The legacy adapter requires explicit `RAG_INFERENCE=ollama` and the optional client. Changing an encoder or replacing a tokenizer makes a different index. Changing a generator reuses current vectors.

## Local data controls

Dataset selections, saved reference questions and explicitly saved human evaluations live in `.rag/data/` by default. `RAG_INDEX_DIR` changes this storage root. Saving a reference stores its question, expected locations and facts. Saving a review stores scores and matching decisions, which can include missing facts and unsupported claim text. Treat these files as sensitive even when routine run logs contain only counters.

- Set `RAG_SOURCE_ROOTS` to the allowed local directories, separated by the OS path separator. The default trusts the signed-in machine user and permits browsing their readable files. Set `RAG_MAX_DOCUMENT_MB` to cap text extraction by input file size. Compressed or complex files can still use significant memory.
- Logs default to metadata and counters. `RAG_KEEP_EVIDENCE=1` restores persistent questions, answers, retrieved evidence and the history download controls. Use **Evaluation → History → Refresh judge scores** to rebuild the score workbook. Past logs are left in place. The current run can be exported explicitly. Indexes contain source text, and imported tables contain copied data.
- Hosted evaluation requires `RAG_ALLOW_HOSTED_JUDGE=1`, the API key and explicit opt-in per session or `RAG_USE_JUDGE=1` in the CLI. This sends selected content outside the machine. Leave it disabled for local-only work. Restart after changing environment settings.
- Use [the database guide](DATABASE_SETUP.md) for reader and import credentials. Keep local databases and model files outside source folders. [The review follow-up](REVIEW_PROGRESS.md) covers limitations and checks.

## V20.9 · Select answerer and judge independently

The source of model choices is [models.json](../models.json). Restart the app after editing it. In **Datasets & models**, select **Answer model** and **Judge model**. **No judge** is the default. Judge ratings apply only to generated Q&A. The structured profile bypasses both models. An online model receives the assembled request for its role. File discovery and embedding remain local.

| Workflow | RAG_ANSWERER | RAG_JUDGE_MODEL |
| --- | --- | --- |
| Online with online evaluation | anthropic:haiku | anthropic:sonnet |
| Online with offline evaluation | anthropic:sonnet | disk:qwen3-8b |
| Offline with offline evaluation | disk:qwen3-8b | disk:qwen3.5-4b |
| Either answerer without evaluation | Any answer key above | none |

For CLI runs set these in the environment. For the app use the selectors. Install `requirements/hosted.txt` for either hosted role. Set `ANTHROPIC_API_KEY` privately. Enable `RAG_ALLOW_HOSTED_ANSWER=1` for an online answer. Enable `RAG_ALLOW_HOSTED_JUDGE=1` for an online judge. Leave both disabled for local-only sources. The app requests confirmation before sending selected evidence. Use an image-capable judge when images are enabled.

For score tracking, set `RAG_KEEP_EVIDENCE=1` only when local retention is allowed. **Refresh judge scores** reads the CLI and Streamlit logs and appends unseen scores in the Judge Scores tab of the single workbook. Close the workbook before refreshing it. This action uses local Node.js and @oai/artifact-tool. On other machines set `RAG_NODE_MODULES` to a directory containing that package. The tracker and weights are separate from the code-only package.


> Qodo-Embed-1-7B was removed on 2026-12-22 (with its loader code). It scored slightly below Qwen3-Embedding-0.6B on lecture text and was 5× slower to index (see [the learning log](RAG_LEARNING_LOG.md)).
