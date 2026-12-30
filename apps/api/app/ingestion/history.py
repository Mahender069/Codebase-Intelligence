from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.ingestion.pipeline import _contains_secret, _safe_relative_path
from app.ingestion.sources import PublicGitHubSource

API_ROOT = "https://api.github.com"
MAX_ISSUES = 50
MAX_PULL_REQUESTS = 5
MAX_COMMITS = 10
MAX_COMMENT_THREADS = 10
MAX_ITEMS_PER_PAGE = 100
MAX_DOCUMENT_CHARS = 50_000
MAX_FILE_PATH_CHARS = 512
GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "codebase-intelligence",
}


class GitHubHistoryUnavailableError(RuntimeError):
    """Raised when the public repository history endpoint is unavailable."""


class GitHubHistoryResourceMissingError(RuntimeError):
    """Raised when an individual history resource disappears during a sync."""


@dataclass(frozen=True)
class HistoryFile:
    path: str
    status: str
    additions: int
    deletions: int
    changes: int


@dataclass(frozen=True)
class HistoryDocument:
    source_type: str
    source_id: str
    parent_source_id: str | None
    source_url: str
    title: str
    content: str
    author: str | None
    created_at: datetime | None
    updated_at: datetime | None
    files: tuple[HistoryFile, ...] = ()
    metadata: dict[str, str | int | None] | None = None


@dataclass(frozen=True)
class HistorySyncResult:
    documents: tuple[HistoryDocument, ...]
    complete_source_types: tuple[str, ...]
    truncated: bool


def _object(value: object, description: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"GitHub returned an invalid {description}")
    return value


def _array(value: object, description: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError(f"GitHub returned an invalid {description}")
    return value


def _string(value: object, *, limit: int = MAX_DOCUMENT_CHARS) -> str:
    return value[:limit] if isinstance(value, str) else ""


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _author(value: object) -> str | None:
    if not isinstance(value, dict):
        return None
    login = value.get("login")
    return login[:128] if isinstance(login, str) else None


def _document(
    *,
    source_type: str,
    source_id: str,
    parent_source_id: str | None,
    source_url: object,
    title: object,
    content: object,
    author: object,
    created_at: object,
    updated_at: object,
    files: tuple[HistoryFile, ...] = (),
    metadata: dict[str, str | int | None] | None = None,
) -> HistoryDocument:
    if not isinstance(source_url, str) or not source_url.startswith("https://github.com/"):
        raise ValueError("GitHub returned a document with an invalid source URL")
    return HistoryDocument(
        source_type=source_type,
        source_id=source_id,
        parent_source_id=parent_source_id,
        source_url=source_url[:2048],
        title=_string(title, limit=1_000),
        content=_string(content),
        author=author if isinstance(author, str) else _author(author),
        created_at=_timestamp(created_at),
        updated_at=_timestamp(updated_at),
        files=files,
        metadata=metadata,
    )


def _repository_api_url(source: PublicGitHubSource) -> str:
    owner = quote(source.owner, safe="")
    repository = quote(source.repository, safe="")
    return f"{API_ROOT}/repos/{owner}/{repository}"


async def _get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, str | int] | None = None,
) -> object:
    response = await client.get(url, params=params, headers=GITHUB_HEADERS)
    if response.status_code == 404:
        raise GitHubHistoryResourceMissingError("A GitHub history resource is unavailable")
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as error:
        raise ValueError("GitHub returned invalid JSON") from error


async def _get_array(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, str | int] | None = None,
    description: str,
) -> list[dict[str, Any]]:
    return _array(await _get_json(client, url, params=params), description)


def _changed_files(value: object) -> tuple[HistoryFile, ...]:
    entries = _array(value, "changed-file list")
    files: list[HistoryFile] = []
    for entry in entries[:MAX_ITEMS_PER_PAGE]:
        raw_path = entry.get("filename")
        if not isinstance(raw_path, str) or len(raw_path) > MAX_FILE_PATH_CHARS:
            continue
        path = _safe_relative_path(raw_path)
        if path is None:
            continue
        status = entry.get("status")
        files.append(
            HistoryFile(
                path=path,
                status=status[:32] if isinstance(status, str) else "modified",
                additions=max(0, entry.get("additions", 0))
                if isinstance(entry.get("additions", 0), int)
                else 0,
                deletions=max(0, entry.get("deletions", 0))
                if isinstance(entry.get("deletions", 0), int)
                else 0,
                changes=max(0, entry.get("changes", 0))
                if isinstance(entry.get("changes", 0), int)
                else 0,
            )
        )
    return tuple(files)


async def _fetch_history(
    source: PublicGitHubSource,
    client: httpx.AsyncClient,
) -> HistorySyncResult:
    base = _repository_api_url(source)
    documents: list[HistoryDocument] = []
    complete_types = {"issue", "pull_request", "issue_comment", "pull_request_comment", "commit"}
    truncated = False

    try:
        issues = await _get_array(
            client,
            f"{base}/issues",
            params={"state": "all", "per_page": MAX_ISSUES, "page": 1},
            description="issue list",
        )
    except GitHubHistoryResourceMissingError as error:
        raise GitHubHistoryUnavailableError("Public GitHub history is unavailable") from error
    if len(issues) == MAX_ISSUES:
        complete_types.difference_update(
            {"issue", "pull_request", "issue_comment", "pull_request_comment"}
        )
        truncated = True
    comment_threads = 0
    pull_requests = 0
    for issue in issues[:MAX_ISSUES]:
        number = issue.get("number")
        if not isinstance(number, int) or number <= 0:
            continue
        is_pull_request = isinstance(issue.get("pull_request"), dict)
        source_type = "pull_request" if is_pull_request else "issue"
        source_id = str(number)
        body = _string(issue.get("body"))
        documents.append(
            _document(
                source_type=source_type,
                source_id=source_id,
                parent_source_id=None,
                source_url=issue.get("html_url"),
                title=issue.get("title"),
                content=body,
                author=_author(issue.get("user")),
                created_at=issue.get("created_at"),
                updated_at=issue.get("updated_at"),
                metadata={
                    "state": issue.get("state") if isinstance(issue.get("state"), str) else None,
                    "number": number,
                },
            )
        )

        comment_count = issue.get("comments", 0)
        if isinstance(comment_count, int) and comment_count > 0:
            if comment_threads >= MAX_COMMENT_THREADS:
                complete_types.discard("issue_comment")
                truncated = True
            else:
                comment_threads += 1
                try:
                    comments = await _get_array(
                        client,
                        f"{base}/issues/{number}/comments",
                        params={"per_page": MAX_ITEMS_PER_PAGE, "page": 1},
                        description="issue comment list",
                    )
                except GitHubHistoryResourceMissingError:
                    complete_types.discard("issue_comment")
                    truncated = True
                    comments = []
                if len(comments) == MAX_ITEMS_PER_PAGE:
                    complete_types.discard("issue_comment")
                    truncated = True
                for comment in comments[:MAX_ITEMS_PER_PAGE]:
                    comment_id = comment.get("id")
                    if not isinstance(comment_id, (int, str)):
                        continue
                    documents.append(
                        _document(
                            source_type="issue_comment",
                            source_id=f"{number}:{comment_id}",
                            parent_source_id=source_id,
                            source_url=comment.get("html_url"),
                            title=f"Comment on {issue.get('title', 'issue')}",
                            content=comment.get("body"),
                            author=_author(comment.get("user")),
                            created_at=comment.get("created_at"),
                            updated_at=comment.get("updated_at"),
                        )
                    )

        if is_pull_request:
            if pull_requests >= MAX_PULL_REQUESTS:
                complete_types.discard("pull_request")
                complete_types.discard("pull_request_comment")
                truncated = True
                continue
            pull_requests += 1
            try:
                changed_files = await _get_array(
                    client,
                    f"{base}/pulls/{number}/files",
                    params={"per_page": MAX_ITEMS_PER_PAGE, "page": 1},
                    description="pull request file list",
                )
            except GitHubHistoryResourceMissingError:
                complete_types.discard("pull_request")
                truncated = True
                changed_files = []
            if len(changed_files) == MAX_ITEMS_PER_PAGE:
                complete_types.discard("pull_request")
                truncated = True
            files = _changed_files(changed_files)
            documents[-1] = replace(documents[-1], files=files)

            try:
                review_comments = await _get_array(
                    client,
                    f"{base}/pulls/{number}/comments",
                    params={"per_page": MAX_ITEMS_PER_PAGE, "page": 1},
                    description="pull request review comments",
                )
            except GitHubHistoryResourceMissingError:
                complete_types.discard("pull_request_comment")
                truncated = True
                review_comments = []
            if len(review_comments) == MAX_ITEMS_PER_PAGE:
                complete_types.discard("pull_request_comment")
                truncated = True
            for comment in review_comments[:MAX_ITEMS_PER_PAGE]:
                comment_id = comment.get("id")
                if not isinstance(comment_id, (int, str)):
                    continue
                documents.append(
                    _document(
                        source_type="pull_request_comment",
                        source_id=f"{number}:{comment_id}",
                        parent_source_id=source_id,
                        source_url=comment.get("html_url"),
                        title=f"Review comment on {issue.get('title', 'pull request')}",
                        content=comment.get("body"),
                        author=_author(comment.get("user")),
                        created_at=comment.get("created_at"),
                        updated_at=comment.get("updated_at"),
                        files=_changed_files(
                            [
                                {
                                    "filename": comment.get("path"),
                                    "status": "commented",
                                }
                            ]
                        ),
                    )
                )

    try:
        commits = await _get_array(
            client,
            f"{base}/commits",
            params={"per_page": MAX_COMMITS, "page": 1},
            description="commit list",
        )
    except GitHubHistoryResourceMissingError:
        complete_types.discard("commit")
        truncated = True
        commits = []
    if len(commits) == MAX_COMMITS:
        complete_types.discard("commit")
        truncated = True
    for commit_item in commits[:MAX_COMMITS]:
        commit_sha = commit_item.get("sha")
        if not isinstance(commit_sha, str) or not commit_sha:
            continue
        try:
            detail = _object(
                await _get_json(client, f"{base}/commits/{quote(commit_sha, safe='')}"),
                "commit",
            )
        except GitHubHistoryResourceMissingError:
            complete_types.discard("commit")
            truncated = True
            continue
        commit_data = _object(detail.get("commit"), "commit metadata")
        message = _string(commit_data.get("message"))
        author_data = (
            _object(commit_data.get("author"), "commit author") if commit_data.get("author") else {}
        )
        api_author = detail.get("author")
        actor = _author(api_author)
        files_value = detail.get("files", [])
        files = _changed_files(files_value)
        if len(files) == MAX_ITEMS_PER_PAGE:
            complete_types.discard("commit")
            truncated = True
        documents.append(
            _document(
                source_type="commit",
                source_id=commit_sha,
                parent_source_id=None,
                source_url=commit_item.get("html_url"),
                title=message.splitlines()[0] if message else commit_sha[:12],
                content=message,
                author=actor or author_data.get("name"),
                created_at=author_data.get("date"),
                updated_at=author_data.get("date"),
                files=files,
                metadata={"sha": commit_sha},
            )
        )

    unique_documents = {
        (document.source_type, document.source_id): document for document in documents
    }
    safe_documents = []
    for document in unique_documents.values():
        if _contains_secret(f"{document.title}\n{document.content}"):
            complete_types.discard(document.source_type)
            truncated = True
            continue
        safe_documents.append(document)
    return HistorySyncResult(
        documents=tuple(safe_documents),
        complete_source_types=tuple(sorted(complete_types)),
        truncated=truncated,
    )


async def fetch_public_github_history(
    source: PublicGitHubSource,
    *,
    client: httpx.AsyncClient | None = None,
) -> HistorySyncResult:
    if client is not None:
        return await _fetch_history(source, client)
    timeout = httpx.Timeout(20)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as owned_client:
        return await _fetch_history(source, owned_client)
