"""Embedding providers. The rest of the app depends only on Embedder, so the model (or a paid API)
can be replaced by adding a provider and re-embedding; stored vectors record the model that made them.
"""
from typing import Protocol, Sequence


class Embedder(Protocol):
    name: str  # stored with every vector, e.g. "bge-small-en-v1.5"
    dimensions: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Unit-length vectors for passages."""

    def embed_query(self, text: str) -> list[float]:
        """A unit-length vector for a search query (may use a different prompt from passages)."""


class EmbeddingUnavailable(RuntimeError):
    """The model files are missing or the model could not be loaded."""
