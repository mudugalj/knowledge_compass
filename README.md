# Knowledge Compass

Ask questions about your own files and get answers that cite where they came from. Everything runs on your machine:
PDFs, Word, slides, Markdown and code are searched by meaning; Excel, CSV and Parquet are also asked in SQL.
It works for any project. A sample (MAS Notice 610) is included.

## Quick start

You need Python 3.12, Node 22 or newer, about 6 GB of disk for the models, and a machine with a good GPU: an Apple
Silicon Mac with 16 GB or more, or an NVIDIA card with 12 GB or more.
Smaller machine, or a Linux server? See [setup options](docs/SETUP_OPTIONS.md).

```bash
# 1. Install. On an NVIDIA machine, first run: export CMAKE_ARGS="-DGGML_CUDA=on"
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Download the two models, once
mkdir -p .models
curl -L -o .models/Qwen3-8B.gguf https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf
curl -L -o .models/Qwen3-Embedding-0.6B.gguf https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/resolve/main/Qwen3-Embedding-0.6B-Q8_0.gguf

# 3. Build the web app, once
cd web && npm install && npm run build && cd ..

# 4. Check the installation, then start
python -m rag.check
python -m backend          # open http://127.0.0.1:8010
```

After the downloads, no internet is needed.

**Then:** open **Data**, choose `mas610` or your own folder, press **Scan**, then **Build**, then **Ask**.
The [lab](docs/LAB.md) walks through this in about 30 minutes.

## What is where

| Folder | What it is |
| --- | --- |
| `web/` | The React app: Chat, Data, Runs, Guide |
| `backend/` | The Flask API |
| `rag/` | The engine: reading, chunking, search, SQL, answers, evaluation. No web code |
| `data/` | One folder per project. [Put your files here](data/README.md); git ignores them |
| `docs/` | [Lab](docs/LAB.md) · [setup options](docs/SETUP_OPTIONS.md) · [how it works](docs/ARCHITECTURE.md) |
| `fine_tuning/` | [Optional, for later](fine_tuning/README.md). The app uses base models |
| `tests/` | `python -m unittest discover tests` (no model needed) |
| `requirements.txt` | Every package, with a comment on when you need it |

Generated and never committed: `.rag/` (indexes and saved runs), `.models/`, `.env`.

## Settings

All optional. Put them in a file named `.env` in this folder and restart.

| Setting | What it does |
| --- | --- |
| `RAG_MODELS_DIR`, `RAG_INDEX_DIR` | Other places for `.models/` and `.rag/` |
| `RAG_GPU_LAYERS` | `-1` puts the whole model on the GPU (default); `0` uses only the CPU |
| `RAG_SOURCE_ROOTS` | Only these folders may be read, separated by `:` (`;` on Windows) |
| `RAG_MODEL_SERVER`, `RAG_MODEL_SERVER_KEY`, `RAG_MODEL_SERVER_NAME` | Use your own [model server](docs/SETUP_OPTIONS.md#c-linux-server-with-an-nvidia-gpu) |
| `ANTHROPIC_API_KEY` with `RAG_ALLOW_HOSTED_ANSWER=1` or `RAG_ALLOW_HOSTED_JUDGE=1` | Allow Claude. Questions and passages then leave your machine |

To add a model, add an entry to `rag/models.json`.

## If something is wrong

Run `python -m rag.check` first; it names what is missing.

| Problem | Fix |
| --- | --- |
| "Build this project again" | A file, or the embedding model, changed. Press **Build again** on the Data page; unchanged files are reused |
| Answers are slow | `rag.check` says whether the GPU is used. If it is, try a [smaller model](docs/SETUP_OPTIONS.md#b-small-machine-simple-files) |
| Wrong answer | Open **Sources** under it. Right passage missing: tune the search ([lab, exercise 5](docs/LAB.md)). Passage there: try a larger model or a glossary |
| Port in use | `python -m backend --port 8020` |
| A PDF "has no readable text" | It is a scan. Run OCR on it first, for example with `ocrmypdf` |

The app has no login and listens only on this machine. Do not expose the port to a network; use an SSH tunnel, as the
setup options show.

The earlier version, with the Streamlit app, the MAS610 agents and the fine-tuning runs, is kept on the `mas610` branch.
