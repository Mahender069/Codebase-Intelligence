from __future__ import annotations

from collections.abc import Sequence

from app.config import EMBEDDING_DIMENSIONS


class EmbeddingProvider:
    model_name: str

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        raise NotImplementedError


def validate_batch(vectors: Sequence[Sequence[float]]) -> bool:
    return all(len(vector) == EMBEDDING_DIMENSIONS for vector in vectors)


def provider_identity(provider: EmbeddingProvider) -> str:
    return f"{provider.model_name}:{EMBEDDING_DIMENSIONS}"
