"""Optional Anthropic adapter. No retrieval, source enumeration or file access here."""

import base64
import os

from ..catalog import authorize, audit_model
from .prompt import prompt, SYSTEM


def complete(key, role, system, text, images=(), api_key=None):
    authorize(key, role)
    secret = api_key or os.getenv("ANTHROPIC_API_KEY")
    if not secret:
        raise ValueError("Set ANTHROPIC_API_KEY in the local environment to use Claude.")
    try:
        from anthropic import Anthropic
    except ImportError as exc:
        raise RuntimeError("Install requirements/hosted.txt to use Claude.") from exc
    content = [{"type": "text", "text": text}]
    for label, png in images:
        content.extend([{"type": "text", "text": f"Source image: {label}"},
                        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                         "data": base64.b64encode(png).decode("ascii")}}])
    try:
        response = Anthropic(api_key=secret, timeout=60, max_retries=0).messages.create(
            model=audit_model(key), max_tokens=1200, system=system,
            messages=[{"role": "user", "content": content}])
    except Exception as exc:
        raise RuntimeError(f"Online {role} request failed ({type(exc).__name__}). Check connectivity and model access.") from exc
    answer = "\n".join(block.text for block in response.content if block.type == "text").strip()
    if not answer or getattr(response, "stop_reason", None) == "max_tokens":
        raise ValueError(f"Incomplete online {role} response.")
    return answer


class HostedChat:
    def __init__(self, model):
        self.model = model

    def complete(self, instruction: str, system: str = "You are a precise assistant. Follow the format asked.") -> str:
        """Plain completion for writing SQL and planning tools."""
        return complete(self.model, "answer", system, instruction)

    def answer(self, question, evidence_text, page_images=None):
        images = page_images or []
        return complete(self.model, "answer", SYSTEM, prompt(question, evidence_text, images), images)
