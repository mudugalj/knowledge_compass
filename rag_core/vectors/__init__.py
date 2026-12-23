"""Select a local vector search engine without changing how documents are embedded."""

BACKENDS = {"memory": "In memory · NumPy", "chroma": "Chroma · local disk"}


def open_index(backend, rows, directory, snapshot, checkpoint=None, snapshot_path=None):
    """Both engines return a mapping of chunk IDs to cosine similarity."""
    if backend == "memory":
        from .memory import MemoryIndex
        return MemoryIndex(rows)
    if backend == "chroma":
        from .chroma import ChromaIndex
        return ChromaIndex(rows, directory, snapshot, checkpoint, snapshot_path)
    raise ValueError(f"Choose a vector backend from {', '.join(BACKENDS)}.")
