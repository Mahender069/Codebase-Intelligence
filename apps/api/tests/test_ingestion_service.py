from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.services import ingestion


async def _chunks(*values: bytes) -> AsyncIterator[bytes]:
    for value in values:
        yield value


@pytest.mark.asyncio
async def test_invalid_zip_upload_is_removed_before_job_creation(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ingestion.settings, "ingestion_staging_dir", str(tmp_path))

    with pytest.raises(ValueError, match="valid ZIP"):
        await ingestion.enqueue_zip_archive(_chunks(b"not a zip"))

    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_zip_upload_limit_is_enforced_while_streaming(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ingestion.settings, "ingestion_staging_dir", str(tmp_path))
    monkeypatch.setattr(ingestion, "MAX_ARCHIVE_BYTES", 10)

    with pytest.raises(ValueError, match="size limit"):
        await ingestion.enqueue_zip_archive(_chunks(b"12345678", b"901"))

    assert list(tmp_path.iterdir()) == []
