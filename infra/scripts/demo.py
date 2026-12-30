"""Create a demo account and index a public repository through the live API.

The script uses only the Python standard library. It prints timing for the
repository onboarding path and never prints access tokens. Chat generation is
not attempted here; it remains unavailable until a model provider is configured.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

DEFAULT_API_URL = "http://localhost:8000"
DEFAULT_REPOSITORY = "https://github.com/Mahender069/BlogApplication"
POLL_INTERVAL_SECONDS = 2.0
POLL_TIMEOUT_SECONDS = 240.0
TERMINAL_STATUSES = {"completed", "failed"}


def request_json(
    method: str,
    url: str,
    *,
    payload: dict[str, object] | None = None,
    token: str | None = None,
) -> dict[str, object]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"{method} {url} returned HTTP {error.code}: {detail}"
        ) from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"{method} {url} failed: {error.reason}") from error


def authenticate(api_url: str, email: str, password: str) -> str:
    base = f"{api_url}/api/v1/auth"
    try:
        response = request_json(
            "POST",
            f"{base}/register",
            payload={"email": email, "password": password},
        )
    except RuntimeError as error:
        if "HTTP 409" not in str(error) and "HTTP 400" not in str(error):
            raise
        response = request_json(
            "POST",
            f"{base}/login",
            payload={"email": email, "password": password},
        )
    token = response.get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Authentication succeeded without an access token")
    return token


def wait_for_job(
    api_url: str,
    token: str,
    repository_id: str,
    job_id: str,
) -> dict[str, object]:
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    status: dict[str, object] = {}
    while time.monotonic() < deadline:
        status = request_json(
            "GET",
            f"{api_url}/api/v1/repositories/{repository_id}/ingestion/{job_id}",
            token=token,
        )
        state = str(status.get("status", "unknown"))
        print(
            f"  status={state} files={status.get('crawled', 0)} "
            f"chunks={status.get('chunks', 0)}",
            flush=True,
        )
        if state in TERMINAL_STATUSES:
            return status
        time.sleep(POLL_INTERVAL_SECONDS)
    raise RuntimeError(
        f"Ingestion did not finish within {POLL_TIMEOUT_SECONDS:.0f} seconds"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--repo", default=DEFAULT_REPOSITORY)
    parser.add_argument("--email", default=f"demo-{uuid.uuid4().hex[:10]}@example.com")
    parser.add_argument("--password", default="demo-password-123")
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()

    api_url = args.api_url.rstrip("/")
    print(f"API: {api_url}")
    print(f"Account: {args.email}")

    started = time.monotonic()
    token = authenticate(api_url, args.email, args.password)
    print("Authenticated.")

    repository = request_json(
        "POST",
        f"{api_url}/api/v1/repositories",
        token=token,
        payload={"repo_url": args.repo, "include_history": args.history},
    )
    repository_id = str(repository.get("id", ""))
    job_id = str(repository.get("job_id", ""))
    if not repository_id or not job_id:
        raise RuntimeError("The API did not return a repository and job identifier")
    print(f"Queued {args.repo} (job {job_id}).")

    status = wait_for_job(api_url, token, repository_id, job_id)
    elapsed = time.monotonic() - started
    final_state = str(status.get("status"))
    print(f"Final status: {final_state}")
    print(
        f"Onboarding elapsed: {elapsed:.2f}s "
        f"({'within' if elapsed < 180 else 'over'} the 180s demo target)"
    )
    print(f"Open http://localhost:3000/repositories/{repository_id} in the client.")
    print("Chat generation remains unavailable until a model provider is configured.")
    return 0 if final_state == "completed" else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as error:
        print(f"Demo failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
