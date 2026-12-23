"""Local Ollama answer generator."""


from .prompt import SYSTEM, prompt


class OllamaChat:
    def __init__(self, model: str, think: bool | None = None):
        self.model = model
        self.think = think

    def answer(self, question: str, evidence_text: str,
               page_images: list[tuple[str | int, bytes]] | None = None) -> str:
        import ollama

        page_images = page_images or []
        if page_images and self.model.startswith("qwen3:"):
            raise ValueError("Use qwen3.5:4b for images or select text only.")
        message = {"role": "user", "content": prompt(question, evidence_text, page_images)}
        if page_images:
            message["images"] = [image for _, image in page_images]
        # Set Ollama's native switch on generation only. Keep the retrieval query untouched.
        options = {} if self.think is None else {"think": self.think}
        response = ollama.chat(model=self.model, **options, messages=[
            {"role": "system", "content": SYSTEM},
            message,
        ])
        if not response.message.content:
            raise ValueError("The model returned no final answer. Try /no_think or a shorter question.")
        return response.message.content

    def complete(self, instruction: str, system: str = "You are a precise assistant. Follow the format asked.") -> str:
        import ollama
        response = ollama.chat(model=self.model, think=False, messages=[
            {"role": "system", "content": system}, {"role": "user", "content": instruction}])
        return response.message.content or ""
