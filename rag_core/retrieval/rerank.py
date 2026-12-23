"""Optional cross-encoder reranker. Off unless RAG_RERANKER names a local model folder or ID.

Needs `pip install sentence-transformers`. It runs fully local and only sees retrieved passages.
"""

from functools import lru_cache


@lru_cache(maxsize=1)
def load(path: str):
    try:
        from sentence_transformers import CrossEncoder
    except ImportError as exc:
        raise RuntimeError("Install sentence-transformers to use RAG_RERANKER.") from exc
    model = CrossEncoder(path)
    return lambda question, passages: model.predict([(question, p) for p in passages]).tolist()
