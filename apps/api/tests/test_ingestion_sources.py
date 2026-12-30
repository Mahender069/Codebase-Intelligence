from __future__ import annotations

import httpx
import pytest

from app.ingestion.sources import (
    PublicGitHubRepositoryUnavailableError,
    fetch_public_github_zip,
    parse_public_github_url,
)


def test_public_github_url_is_normalized() -> None:
    source = parse_public_github_url("https://github.com/example/project.git")
    assert source.canonical_url == "https://github.com/example/project"
    assert source.archive_url == "https://api.github.com/repos/example/project/zipball"


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/example/project",
        "https://github.com.evil.example/example/project",
        "https://user:token@github.com/example/project",
        "https://github.com/example/project/tree/main",
        "https://127.0.0.1/example/project",
        "https://github.com/../project",
        "https://github.com/example/project?token=secret",
    ],
)
def test_public_github_url_rejects_noncanonical_or_unsafe_targets(url: str) -> None:
    with pytest.raises(ValueError):
        parse_public_github_url(url)


@pytest.mark.asyncio
async def test_public_github_archive_404_reports_unavailable_repository() -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(404, request=request))
    )
    try:
        with pytest.raises(PublicGitHubRepositoryUnavailableError):
            await fetch_public_github_zip(
                parse_public_github_url("https://github.com/example/project"),
                client=client,
            )
    finally:
        await client.aclose()
