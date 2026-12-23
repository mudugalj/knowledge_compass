"""Exact search. Normalize once so cosine becomes one matrix multiplication."""

import numpy as np


class MemoryIndex:
    def __init__(self, rows):
        self.ids = [row["chunk_id"] for row in rows]
        self.positions = {key: i for i, key in enumerate(self.ids)}
        self.matrix = np.array([row["vector"] for row in rows], dtype=np.float32)
        lengths = np.linalg.norm(self.matrix, axis=1, keepdims=True)
        self.matrix /= np.where(lengths == 0, 1, lengths)

    def search(self, vector, rows, limit):
        """Score every eligible row. Hybrid ranking applies the final limit."""
        query = np.asarray(vector, dtype=np.float32)
        if query.size != self.matrix.shape[1]:
            raise ValueError("Embedding dimensions differ. Check your embedding model.")
        ids = self.ids
        matrix = self.matrix
        if len(rows) != len(ids):
            ids = [row["chunk_id"] for row in rows]
            matrix = matrix[[self.positions[key] for key in ids]]
        scores = matrix @ (query / (np.linalg.norm(query) or 1))
        return dict(zip(ids, scores.tolist()))
