"""Exercise the live API end to end with Gemini and a real public GitHub repo.

Flow: authenticate, onboard/index a repository, stream a grounded chat answer,
verify citations against the source endpoint, reload the conversation, submit
feedback, and optionally clean up. The script never prints access tokens.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

DEFAULT_API_URL = "http://localhost:8000"
DEFAULT_REPOSITORY = "https://github.com/Mahender069/BlogApplication"
DEFAULT_QUESTION = "How does the auth service connect to MongoDB?"
POLL_INTERVAL_SECONDS = 2.0
POLL_TIMEOUT_SECONDS = 240.0
CHAT_TIMEOUT_SECONDS = 300.0
TERMINAL_STATUSES = {"completed", "failed"}


def request_json(
    method: str,
    url: str,
    *,
    payload: dict[str, object] | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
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
) -> dict[str, Any]:
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    status: dict[str, Any] = {}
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


def stream_chat(
    api_url: str,
    token: str,
    repository_id: str,
    question: str,
    *,
    conversation_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    request_payload: dict[str, object] = {
        "repository_id": repository_id,
        "query": question,
    }
    if conversation_id is not None:
        request_payload["conversation_id"] = conversation_id
    payload = json.dumps(request_payload).encode("utf-8")
    request = urllib.request.Request(
        f"{api_url}/api/v1/chat/stream",
        data=payload,
        headers={
            "Accept": "text/event-stream",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    answer: dict[str, Any] | None = None
    complete: dict[str, Any] | None = None
    event_name = ""
    data_lines: list[str] = []

    def handle_event() -> None:
        nonlocal answer, complete, event_name, data_lines
        if not event_name:
            data_lines = []
            return
        raw = "\n".join(data_lines)
        data = json.loads(raw) if raw else {}
        if event_name == "progress":
            print(
                f"  progress node={data.get('node')} step={data.get('step')} "
                f"tool={data.get('tool')}",
                flush=True,
            )
        elif event_name == "answer":
            answer = data
        elif event_name == "complete":
            complete = data
        elif event_name == "error":
            raise RuntimeError(f"Chat stream returned an error: {data}")
        event_name = ""
        data_lines = []

    try:
        with urllib.request.urlopen(request, timeout=CHAT_TIMEOUT_SECONDS) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    handle_event()
                elif line.startswith("event:"):
                    event_name = line.partition(":")[2].strip()
                elif line.startswith("data:"):
                    data_lines.append(line.partition(":")[2].lstrip())
        handle_event()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Chat stream returned HTTP {error.code}: {detail}"
        ) from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"Chat stream failed: {error.reason}") from error

    if answer is None or complete is None:
        raise RuntimeError("Chat stream did not emit answer and complete events")
    if complete.get("status") != "completed":
        raise RuntimeError(
            f"Chat stream finished with status {complete.get('status')!r}"
        )
    if answer.get("insufficient"):
        raise RuntimeError("Agent reported insufficient evidence")
    if not answer.get("citations"):
        raise RuntimeError("Agent returned an answer without citations")
    return answer, complete


def verify_source(
    api_url: str,
    token: str,
    repository_id: str,
    citation: dict[str, Any],
) -> dict[str, Any]:
    path = citation.get("path")
    if not isinstance(path, str) or not path:
        raise RuntimeError("Citation is missing a source path")
    start_line = int(citation.get("start_line") or 1)
    end_line = int(citation.get("end_line") or start_line)
    query = urllib.parse.urlencode(
        {
            "path": path,
            "start_line": start_line,
            "end_line": min(end_line, start_line + 400),
        }
    )
    source = request_json(
        "GET",
        f"{api_url}/api/v1/repositories/{repository_id}/source?{query}",
        token=token,
    )
    fragments = source.get("fragments")
    if not isinstance(fragments, list) or not fragments:
        raise RuntimeError("Source endpoint did not return citation fragments")
    return source


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--repo", default=DEFAULT_REPOSITORY)
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--follow-up", default=None)
    parser.add_argument("--email", default=f"e2e-{uuid.uuid4().hex[:10]}@example.com")
    parser.add_argument("--password", default="e2e-password-123")
    parser.add_argument("--history", action="store_true")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()

    api_url = args.api_url.rstrip("/")
    print(f"API: {api_url}")
    print(f"Repository: {args.repo}")
    print(f"Question: {args.question}")

    token = authenticate(api_url, args.email, args.password)
    print("Authenticated.")

    started = time.monotonic()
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

    try:
        status = wait_for_job(api_url, token, repository_id, job_id)
        if status.get("status") != "completed":
            raise RuntimeError(f"Ingestion failed: {status}")
        onboarding_seconds = time.monotonic() - started
        print(f"Ingestion completed in {onboarding_seconds:.2f}s.")

        chat_started = time.monotonic()
        answer, complete = stream_chat(api_url, token, repository_id, args.question)
        chat_seconds = time.monotonic() - chat_started
        citations = answer["citations"]
        first = citations[0]
        print(f"Chat completed in {chat_seconds:.2f}s.")
        print(f"Answer: {answer['answer']}")
        print(f"Citations: {len(citations)}")
        print(
            f"First citation: {first.get('path')}:"
            f"{first.get('start_line')}-{first.get('end_line')}"
        )
        usage = answer.get("usage") or {}
        print(
            "Usage: "
            f"provider={usage.get('provider')} model={usage.get('model')} "
            f"input_tokens={usage.get('input_tokens')} "
            f"output_tokens={usage.get('output_tokens')} "
            f"cost_usd={usage.get('cost_usd')}"
        )

        source = verify_source(api_url, token, repository_id, first)
        print(f"Source endpoint fragments: {len(source['fragments'])}")

        conversation_id = complete.get("conversation_id")
        if not isinstance(conversation_id, str):
            raise RuntimeError("Complete event did not include a conversation id")

        expected_roles = ["user", "assistant"]
        if args.follow_up:
            print(f"Follow-up question: {args.follow_up}")
            follow_started = time.monotonic()
            follow_answer, follow_complete = stream_chat(
                api_url,
                token,
                repository_id,
                args.follow_up,
                conversation_id=conversation_id,
            )
            follow_seconds = time.monotonic() - follow_started
            follow_citations = follow_answer["citations"]
            follow_first = follow_citations[0]
            print(f"Follow-up completed in {follow_seconds:.2f}s.")
            print(f"Follow-up answer: {follow_answer['answer']}")
            print(f"Follow-up citations: {len(follow_citations)}")
            print(
                f"First follow-up citation: {follow_first.get('path')}:"
                f"{follow_first.get('start_line')}-{follow_first.get('end_line')}"
            )
            follow_usage = follow_answer.get("usage") or {}
            print(
                "Follow-up usage: "
                f"provider={follow_usage.get('provider')} "
                f"model={follow_usage.get('model')} "
                f"input_tokens={follow_usage.get('input_tokens')} "
                f"output_tokens={follow_usage.get('output_tokens')} "
                f"cost_usd={follow_usage.get('cost_usd')}"
            )
            follow_source = verify_source(api_url, token, repository_id, follow_first)
            print(
                f"Follow-up source endpoint fragments: {len(follow_source['fragments'])}"
            )
            if follow_complete.get("conversation_id") != conversation_id:
                raise RuntimeError("Follow-up used a different conversation id")
            expected_roles = ["user", "assistant", "user", "assistant"]

        conversation = request_json(
            "GET",
            f"{api_url}/api/v1/conversations/{conversation_id}",
            token=token,
        )
        roles = [message.get("role") for message in conversation.get("messages", [])]
        if roles != expected_roles:
            raise RuntimeError(f"Unexpected persisted conversation roles: {roles}")
        print(f"Conversation messages persisted: {roles}")

        message_id = answer.get("message_id")
        if isinstance(message_id, str) and message_id:
            request_json(
                "POST",
                f"{api_url}/api/v1/feedback",
                token=token,
                payload={
                    "message_id": message_id,
                    "rating": 1,
                    "comment": "e2e verified",
                },
            )
            print("Feedback persisted.")

        print("E2E result: PASS")
        return 0
    finally:
        if not args.keep:
            try:
                request_json(
                    "DELETE",
                    f"{api_url}/api/v1/repositories/{repository_id}",
                    token=token,
                )
                print("Cleaned up the E2E repository.")
            except RuntimeError as error:
                print(f"Cleanup warning: {error}", file=sys.stderr)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as error:
        print(f"E2E failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
