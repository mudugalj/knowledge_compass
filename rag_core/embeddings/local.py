"""One normalized vector per chunk or question, entirely on this machine."""

import os
from ..local_models import EMBEDDERS, QWEN_EMBED, runtime


def load(key, path):
    if key == QWEN_EMBED:
        from llama_cpp import Llama, LLAMA_POOLING_TYPE_LAST
        return Llama(model_path=str(path), embedding=True, pooling_type=LLAMA_POOLING_TYPE_LAST,
                     n_gpu_layers=int(os.getenv("RAG_GPU_LAYERS", "-1")),
                     n_ctx=4096, n_batch=4096, n_ubatch=4096, verbose=False)
    raise ValueError("Unknown local embedding model.")


class LocalEmbedder:
    def __init__(self, model):
        if model not in EMBEDDERS:
            raise ValueError("Unknown local embedding model.")
        self.model = model

    def embed(self, text):
        with runtime(self.model, load) as engine:
            if len(engine.tokenize(text.encode())) > engine.n_ctx():
                raise ValueError("Qwen embedding input exceeds 4,096 tokens. Use shorter chunks.")
            vector = engine.embed(text, normalize=True, truncate=False)
        import numpy as np
        if len(vector) != 1024 or not np.isclose(np.linalg.norm(vector), 1, atol=1e-4):
            raise ValueError("Invalid embedding. Check the selected model and precision.")
        return vector
