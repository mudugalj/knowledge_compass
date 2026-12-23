"""Run Qwen directly from a local GGUF or a vision model directory."""

from io import BytesIO
import os

from ..local_models import ANSWERS, QWEN_TEXT, runtime, torch_settings
from .prompt import SYSTEM, prompt, without_echoed_sql


def load(key, path):
    if key == QWEN_TEXT:
        from llama_cpp import Llama
        return Llama(model_path=str(path), n_ctx=12288, n_batch=512,
                     n_gpu_layers=int(os.getenv("RAG_GPU_LAYERS", "-1")), verbose=False)
    device, options = torch_settings()
    from transformers import AutoProcessor, Qwen3_5ForConditionalGeneration
    processor = AutoProcessor.from_pretrained(path, local_files_only=True, trust_remote_code=False)
    model = Qwen3_5ForConditionalGeneration.from_pretrained(path, **options).eval().to(device)
    return processor, model


def final_text(text, thinking):
    """Only return the final answer. A truncated reasoning block must stay private."""
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    elif thinking or "<think>" in text:
        raise ValueError("Qwen reached its reasoning limit. Use /no_think or ask a shorter question.")
    if not text.strip():
        raise ValueError("No final answer. Try /no_think or a shorter question.")
    return text.strip()


def generate_text(model, content, thinking, system=SYSTEM):
    # Qwen3's ChatML generation prefix. Never put the mode in the retrieval query.
    prefix = "<think>\n" if thinking else "<think>\n\n</think>\n\n"
    chat = (f"<|im_start|>system\n{system}<|im_end|>\n"
            f"<|im_start|>user\n{content}<|im_end|>\n<|im_start|>assistant\n{prefix}")
    tokens = model.tokenize(chat.encode(), add_bos=False, special=True)
    budget = min(3072 if thinking else 1536, model.n_ctx() - len(tokens))
    if budget < 256:
        raise ValueError("This evidence exceeds the context window. Choose fewer passages or columns.")
    output = model.create_completion(prompt=tokens, max_tokens=budget, temperature=0.6 if thinking else 0.25,
                                     stop=["<|im_end|>", "<|endoftext|>"])
    return output["choices"][0]["text"]


def generate_vision(pair, content, images, thinking):
    import torch
    from PIL import Image
    processor, model = pair
    parts = []
    for _, raw in images:
        with Image.open(BytesIO(raw)) as image:
            image.thumbnail((1344, 1344))
            parts.append({"type": "image", "image": image.convert("RGB")})
    parts.append({"type": "text", "text": content})
    chat = [{"role": "system", "content": [{"type": "text", "text": SYSTEM}]},
            {"role": "user", "content": parts}]
    inputs = processor.apply_chat_template(chat, tokenize=True, enable_thinking=thinking,
        add_generation_prompt=True, return_tensors="pt", return_dict=True).to(model.device)
    length = inputs["input_ids"].shape[1]
    if length > 16384:
        raise ValueError("Reduce the number of retrieved passages or images.")
    with torch.inference_mode():
        output = model.generate(**inputs, max_new_tokens=3072 if thinking else 1536,
                                do_sample=True, temperature=0.6 if thinking else 0.25)
    return processor.decode(output[0, length:], skip_special_tokens=True)


class LocalChat:
    def __init__(self, model, think=None):
        if model not in ANSWERS:
            raise ValueError("Choose a supported on-disk answer model.")
        self.model = model
        self.think = think

    def answer(self, question, evidence_text, page_images=None):
        images = page_images or []
        if images and self.model == QWEN_TEXT:
            raise ValueError("Choose Qwen3.5 4B to use PDF page images.")
        content = prompt(question, evidence_text, images).replace("<|", "‹|")
        thinking = self.think is not False
        def generate(think):
            with runtime(self.model, load) as engine:
                if self.model == QWEN_TEXT:
                    return generate_text(engine, content, think)
                return generate_vision(engine, content, images, think)

        try:
            return without_echoed_sql(final_text(generate(thinking), thinking))
        except ValueError:
            if not thinking:
                raise
            # Reasoning ran past its limit: answer directly instead of failing.
            return without_echoed_sql(final_text(generate(False), False))

    def complete(self, instruction: str, system: str = "You are a precise assistant. Follow the format asked.") -> str:
        """Plain completion without the evidence rules, for tasks such as writing SQL."""
        if self.model != QWEN_TEXT:
            raise ValueError("Choose Qwen3 8B for SQL questions.")
        with runtime(self.model, load) as engine:
            return final_text(generate_text(engine, instruction.replace("<|", "‹|"), False, system), False)
