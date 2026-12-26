# Setup options

| | Choose it when | Answer model |
| --- | --- | --- |
| **A. One machine with a good GPU** | You have an Apple Silicon Mac (16 GB+) or an NVIDIA card (12 GB+) | Qwen3 8B, in the app |
| **B. Small machine, simple files** | An ordinary laptop, a few documents or small tables | Qwen3 4B or 1.7B, in the app |
| **C. Linux server** | You want to test a deployment, share a GPU, or work without internet | Qwen3 8B or larger, on the server |

All three work offline once the files are in place. After any setup, run `python -m rag.check`: it tests the packages,
the GPU, both models and one answer.

## A. One machine with a good GPU

This is the [quick start](../README.md#quick-start). On an NVIDIA machine, install with
`CMAKE_ARGS="-DGGML_CUDA=on" pip install -r requirements.txt`. The plain install also works there, but only uses the CPU.
If you already did that, repeat it with `--force-reinstall --no-cache-dir llama-cpp-python`.

## B. Small machine, simple files

Follow the quick start, but download **one** of these in place of Qwen3 8B. The app uses the largest one it finds.

| Model | Download | Free memory | Good for |
| --- | --- | --- | --- |
| Qwen3 4B | 2.5 GB | about 5 GB | Policies, notes, simple totals over a table |
| Qwen3 1.7B | 1.8 GB | about 4 GB | Short documents and one-step questions |

```bash
curl -L -o .models/Qwen3-4B.gguf https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf
# or
curl -L -o .models/Qwen3-1.7B.gguf https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf
```

You still need the embedding model from the quick start (0.6 GB). No GPU? Add `RAG_GPU_LAYERS=0` to `.env`.

What helps a small model most:

- One project per topic, with only the files you need.
- Clear column names, and a `glossary.md` that explains the codes ([how](../data/README.md)).
- One question at a time: "What is the hotel limit in Singapore?", then the next one.
- Check the sources. Small models write simple SQL well, but fail more often on joins and conditions with several parts.

Start with the [lab](LAB.md): its small project is made for this.

## C. Linux server with an NVIDIA GPU

Two ways. **C1** is the simplest test of a deployment. **C2** keeps the app and the files on your laptop.

### C1. Everything on the server

```bash
# on the server
sudo apt install -y git build-essential cmake python3.12-venv     # plus Node 22, and the NVIDIA driver with the CUDA toolkit
git clone <this repository> && cd knowledge_compass
export CMAKE_ARGS="-DGGML_CUDA=on"        # leave out on a server without a GPU
```

Continue with the quick start, up to `python -m rag.check` and `python -m backend`. Then, on your laptop:

```bash
ssh -N -L 8010:127.0.0.1:8010 you@your-server     # open http://127.0.0.1:8010
```

The app has no login, so it only listens on the server itself. The tunnel lets in only people who can sign in there.

### C2. Only the model on the server

The app works with any server that offers `/v1/chat/completions`. With llama.cpp in Docker (NVIDIA Container Toolkit needed):

```bash
# on the server; the GGUF files are in ~/models
docker run -d --name llm --restart unless-stopped --gpus all -p 127.0.0.1:8080:8080 -v ~/models:/models \
  ghcr.io/ggml-org/llama.cpp:server-cuda -m /models/Qwen3-8B.gguf \
  --host 0.0.0.0 --port 8080 -c 12288 -np 1 -ngl all --offline --api-key CHOOSE-A-KEY

curl http://127.0.0.1:8080/health          # {"status":"ok"}
```

No GPU on the server? Use the image `ghcr.io/ggml-org/llama.cpp:server`, and leave out `--gpus all` and `-ngl all`.

```bash
# on your laptop: a tunnel to the server
ssh -N -L 8080:127.0.0.1:8080 you@your-server
```

```bash
# .env on your laptop
RAG_MODEL_SERVER=http://127.0.0.1:8080/v1
RAG_MODEL_SERVER_KEY=CHOOSE-A-KEY
```

`python -m rag.check` should now show `Model server` on the answer line, and the app uses it as the default model.
Remove the two lines to go back to local models.

- The embedding model stays on the laptop. It is small and also runs without a GPU.
- The question and the evidence go to the server; the files and indexes do not. Without the tunnel, use `https://`.
- A larger model needs no change in the app: serve it, and restart. Give it at least 12,288 tokens of context.
- vLLM works the same way: `vllm serve Qwen/Qwen3-8B --api-key CHOOSE-A-KEY --port 8080`. It uses the full-size model,
  so plan for about 24 GB of GPU memory. If a server offers several models, set `RAG_MODEL_SERVER_NAME`.

### A server without internet

Prepare on a machine **with** internet and the same Linux version, Python version and CUDA version. Then copy the folder over.

```bash
pip wheel -r requirements.txt -w wheels                                     # C1: Python packages
(cd web && npm install && npm run build)                                    # C1: the web app; no Node needed on the server
docker save ghcr.io/ggml-org/llama.cpp:server-cuda | gzip > llama.tar.gz    # C2: the model server
```

```bash
# on the server without internet
pip install --no-index --find-links wheels -r requirements.txt              # C1
gunzip -c llama.tar.gz | docker load                                        # C2
python -m rag.check
```

Copy `.models/` and your project folder too, and build the project there: an index belongs to the machine that made it.
