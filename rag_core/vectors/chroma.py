"""Persistent local cosine search. Chroma never embeds text or receives prompts."""

import hashlib
import re
from collections import defaultdict
from rag_chunking import embedding_text
from pathlib import Path


def local_client(directory):
    import chromadb
    from chromadb.config import Settings

    return chromadb.PersistentClient(
        path=str(directory / ".rag_chroma"), settings=Settings(anonymized_telemetry=False)
    )


def collection_name(snapshot):
    return "rag-" + hashlib.sha256(snapshot.encode()).hexdigest()[:32]


def snapshot_id(path):
    return hashlib.sha256(path.name.encode()).hexdigest()


class ChromaIndex:
    def __init__(self, rows, directory: Path, snapshot: str, checkpoint=None, snapshot_path=None):
        try:
            self.client = local_client(directory)
        except ImportError as exc:
            raise RuntimeError(
                "Install requirements/chroma.txt or choose In memory."
            ) from exc
        # A new source snapshot gets its own collection. Never mix old and new rows.
        metadata = {"hnsw:space": "cosine"}
        if snapshot_path:
            metadata["rag_index"] = snapshot_id(snapshot_path)
        self.collection = self.client.get_or_create_collection(
            name=collection_name(snapshot), embedding_function=None, metadata=metadata
        )
        self.size = len(rows)
        self.positions = {row["chunk_id"]: i for i, row in enumerate(rows)}
        self.postings = defaultdict(list)
        for row in rows:
            for word in set(re.findall(r"[a-z0-9]+", embedding_text(row).casefold())):
                self.postings[word].append(row["chunk_id"])
        if self.collection.count() != self.size:
            for start in range(0, self.size, 512):
                if checkpoint:
                    checkpoint()
                batch = rows[start:start + 512]
                self.collection.upsert(ids=[r["chunk_id"] for r in batch],
                                       embeddings=[r["vector"] for r in batch])

    def candidates(self, rows, terms, scores, limit):
        """Merge nearest neighbors with a bounded, rare-term-first exact shortlist."""
        allowed = None if len(rows) == self.size else {r["chunk_id"]: r for r in rows}
        hits = dict.fromkeys(scores)
        budget = max(32, 4 * limit)
        for term in sorted(terms, key=lambda word: (len(self.postings.get(word, ())), word)):
            for key in self.postings.get(term, ()):
                if key in hits or allowed is not None and key not in allowed:
                    continue
                hits[key] = None
                budget -= 1
                if not budget:
                    break
            if not budget:
                break
        return [rows[self.positions[k]] if allowed is None else allowed[k] for k in hits]

    def search(self, vector, rows, limit):
        """Restrict nearest neighbors to eligible IDs, with room for hybrid ranking."""
        if not rows:
            return {}
        eligible = None if len(rows) == self.size else [r["chunk_id"] for r in rows]
        result = self.collection.query(
            query_embeddings=[list(vector)], ids=eligible,
            n_results=min(len(rows), max(32, limit * 4)), include=["distances"],
        )
        return {key: 1.0 - distance for key, distance in
                zip(result["ids"][0], result["distances"][0])}
