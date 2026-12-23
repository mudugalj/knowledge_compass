"""Local Ollama embedding adapter; imports the client only when requested."""


class OllamaEmbedder:
    def __init__(self, model: str):
        self.model = model

    def embed(self, text: str) -> list[float]:
        import ollama

        return ollama.embed(model=self.model, input=text).embeddings[0]
