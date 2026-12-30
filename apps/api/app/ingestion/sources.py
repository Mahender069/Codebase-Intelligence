from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.ingestion.pipeline import MAX_ARCHIVE_BYTES

GITHUB_REDIRECT_HOSTS = {"api.github.com", "codeload.github.com"}
MAX_GITHUB_REDIRECTS = 3
GITHUB_COMPONENT = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")


class PublicGitHubRepositoryUnavailableError(RuntimeError):
    """Raised when a previously public repository is deleted or no longer public."""


@dataclass(frozen=True)
class PublicGitHubSource:
    owner: str
    repository: str

    @property
    def canonical_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repository}"

    @property
    def archive_url(self) -> str:
        return f"https://api.github.com/repos/{self.owner}/{self.repository}/zipball"


def parse_public_github_url(value: str) -> PublicGitHubSource:
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Only public HTTPS GitHub repository URLs are supported")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2:
        raise ValueError("GitHub URL must identify an owner and repository")
    owner, repository = parts
    if repository.endswith(".git"):
        repository = repository[:-4]
    if (
        not GITHUB_COMPONENT.fullmatch(owner)
        or not GITHUB_COMPONENT.fullmatch(repository)
        or owner in {".", ".."}
        or repository in {".", ".."}
    ):
        raise ValueError("GitHub URL contains an invalid owner or repository")
    return PublicGitHubSource(owner=owner, repository=repository)


async def _fetch_public_github_zip(
    source: PublicGitHubSource,
    client: httpx.AsyncClient,
) -> bytes:
    current_url = source.archive_url
    for redirect_count in range(MAX_GITHUB_REDIRECTS + 1):
        _validate_archive_url(current_url)
        async with client.stream(
            "GET",
            current_url,
            headers={"Accept": "application/vnd.github+json"},
        ) as response:
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("location")
                if location is None or redirect_count == MAX_GITHUB_REDIRECTS:
                    raise ValueError("GitHub archive returned an invalid redirect")
                current_url = urljoin(current_url, location)
                continue
            if response.status_code == 404:
                raise PublicGitHubRepositoryUnavailableError(
                    "Public GitHub repository is unavailable"
                )
            response.raise_for_status()
            length = response.headers.get("content-length")
            if length is not None and int(length) > MAX_ARCHIVE_BYTES:
                raise ValueError("GitHub archive exceeds the download size limit")
            archive = bytearray()
            async for part in response.aiter_bytes():
                archive.extend(part)
                if len(archive) > MAX_ARCHIVE_BYTES:
                    raise ValueError("GitHub archive exceeds the download size limit")
            return bytes(archive)
    raise ValueError("GitHub archive download exceeded the redirect limit")


async def fetch_public_github_zip(
    source: PublicGitHubSource,
    *,
    timeout_seconds: float = 30,
    client: httpx.AsyncClient | None = None,
) -> bytes:
    if client is not None:
        return await _fetch_public_github_zip(source, client)
    timeout = httpx.Timeout(timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as owned_client:
        return await _fetch_public_github_zip(source, owned_client)


def _validate_archive_url(value: str) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in GITHUB_REDIRECT_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise ValueError("GitHub archive redirected to an untrusted host")
