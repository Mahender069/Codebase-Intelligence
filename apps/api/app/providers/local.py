from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence

_WORD = re.compile(r"[A-Za-z0-9_]+")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


class LocalHashEmbeddingProvider:
    """Deterministic local embedding provider for offline development and tests."""

    provider_name = "local"

    def __init__(
        self,
        *,
        embedding_model: str = "local-hash-v1",
        embedding_dimensions: int = 1024,
    ) -> None:
        if embedding_dimensions <= 0:
            raise ValueError("LOCAL_EMBEDDING_DIMENSIONS must be positive")
        self.embedding_model = embedding_model
        self.embedding_dimensions = embedding_dimensions

    async def embed_texts(
        self,
        texts: Sequence[str],
    ) -> tuple[list[list[float]], int | None]:
        if not texts:
            return [], 0
        vectors: list[list[float]] = []
        total_tokens = 0
        for text in texts:
            words = [match.group(0) for match in _WORD.finditer(text)]
            total_tokens += len(words)
            vectors.append(self._embed(words, text))
        return vectors, total_tokens

    def _embed(self, words: Sequence[str], text: str) -> list[float]:
        counts: dict[str, float] = {}
        for raw_word in words:
            word = raw_word.lower()
            _add_feature(counts, f"w:{word}", 1.0)
            parts = [
                part.lower()
                for segment in _CAMEL_BOUNDARY.split(raw_word)
                for part in segment.split("_")
                if part
            ]
            for part in parts:
                if part != word:
                    _add_feature(counts, f"s:{part}", 0.5)
            for left, right in zip(parts, parts[1:], strict=False):
                _add_feature(counts, f"b:{left}_{right}", 0.5)
        if not counts:
            counts["empty"] = 1.0

        dimensions = self.embedding_dimensions
        vector = [0.0] * dimensions
        for feature, count in counts.items():
            weight = 1.0 + math.log(count)
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=16).digest()
            index = int.from_bytes(digest[:8], "big") % dimensions
            sign = 1.0 if digest[8] & 1 else -1.0
            vector[index] += sign * weight

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            digest = hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest()
            vector[int.from_bytes(digest, "big") % dimensions] = 1.0
            return vector
        return [value / norm for value in vector]


def _add_feature(counts: dict[str, float], feature: str, weight: float) -> None:
    counts[feature] = counts.get(feature, 0.0) + weight
