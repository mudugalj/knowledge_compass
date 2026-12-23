"""Choose by model ID, keeping disk inference independent of the Ollama client."""

from ..local_models import QWEN_EMBED


def get_embedder(provider="auto", model=None):
    if provider == "auto":
        provider = "disk" if model is None or model.startswith("disk:") else "ollama"
    if provider == "disk":
        from .local import LocalEmbedder
        return LocalEmbedder(model or QWEN_EMBED)
    if provider == "ollama":
        from .ollama_embedder import OllamaEmbedder
        return OllamaEmbedder(model or "qwen3-embedding:0.6b")
    raise ValueError("Choose disk or ollama for embeddings.")
