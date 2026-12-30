from __future__ import annotations

import hashlib

from app.config import embedding_is_valid
from app.storage import ChunkRepository

CHUNK_SIZE_LINES = 80
CHUNK_OVERLAP_LINES = 12


class Indexer:
    def __init__(self, repository: ChunkRepository) -> None:
        self.repository = repository

    def index_file(self, path: str, content: str, vector: list[float]) -> str | None:
        if not embedding_is_valid(vector):
            raise ValueError("invalid embedding dimensions")
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if self.repository.has_hash(path, digest):
            return None
        self.repository.save(path=path, content=content, vector=vector, digest=digest)
        return digest
