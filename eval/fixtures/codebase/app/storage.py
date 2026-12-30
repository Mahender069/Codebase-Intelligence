from __future__ import annotations


class ChunkRepository:
    def has_hash(self, path: str, digest: str) -> bool:
        raise NotImplementedError

    def save(
        self,
        *,
        path: str,
        content: str,
        vector: list[float],
        digest: str,
    ) -> None:
        raise NotImplementedError
