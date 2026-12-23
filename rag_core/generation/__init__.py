"""Choose the local answer runtime lazily."""

from ..local_models import QWEN_TEXT
from ..catalog import ONLINE


def get_generator(provider="auto", model=None, think=None):
    if model in ONLINE:
        from .hosted import HostedChat
        return HostedChat(model)
    if provider == "auto":
        provider = "disk" if model is None or model.startswith("disk:") else "ollama"
    if provider == "disk":
        from .local import LocalChat
        return LocalChat(model or QWEN_TEXT, think)
    if provider == "ollama":
        from .ollama_chat import OllamaChat
        return OllamaChat(model or "qwen3.5:4b", think)
    raise ValueError("Choose disk or ollama for answers.")
