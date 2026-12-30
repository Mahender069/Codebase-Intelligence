"""Start the local API and worker, run the live RAG/chat E2E, then stop them."""

from __future__ import annotations

import argparse
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON = Path(sys.executable)
LOG_DIR = Path(tempfile.gettempdir()) / "opencode"
DEFAULT_QUESTION = "How does the auth service connect to MongoDB?"


def ensure_port_available(port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        if sock.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"Port {port} is already in use")


def wait_for_ready(
    url: str,
    process: subprocess.Popen[bytes],
    log_path: Path,
    timeout_seconds: float = 60,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output = log_path.read_text(encoding="utf-8", errors="replace")
            raise RuntimeError(f"Service exited before readiness:\n{output[-4000:]}")
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.5)
    output = log_path.read_text(encoding="utf-8", errors="replace")
    raise RuntimeError(f"Service did not become ready:\n{output[-4000:]}")


def start_service(
    name: str,
    module: str,
    port: int,
    environment: dict[str, str],
) -> tuple[subprocess.Popen[bytes], Path]:
    log_path = LOG_DIR / f"{name}-{os.getpid()}.log"
    output = log_path.open("wb")
    process = subprocess.Popen(
        [
            str(PYTHON),
            "-m",
            "uvicorn",
            module,
            "--app-dir",
            "apps/api",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=environment,
        stdout=output,
        stderr=subprocess.STDOUT,
    )
    return process, log_path


def stop_service(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", default="https://github.com/Mahender069/BlogApplication"
    )
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--follow-up", default=None)
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    ensure_port_available(8000)
    ensure_port_available(8001)

    environment = os.environ.copy()
    environment.setdefault("JWT_SECRET_KEY", secrets.token_urlsafe(48))
    environment["PYTHONUNBUFFERED"] = "1"

    api, api_log = start_service("live-api", "app.main:app", 8000, environment)
    worker, worker_log = start_service(
        "live-worker", "app.workers.worker:app", 8001, environment
    )
    try:
        wait_for_ready("http://127.0.0.1:8000/ready", api, api_log)
        wait_for_ready("http://127.0.0.1:8001/ready", worker, worker_log)
        print("API and worker are ready.", flush=True)

        command = [
            str(PYTHON),
            "infra/scripts/e2e_gemini.py",
            "--repo",
            args.repo,
            "--question",
            args.question,
        ]
        if args.follow_up:
            command.extend(["--follow-up", args.follow_up])
        if args.keep:
            command.append("--keep")
        if args.history:
            command.append("--history")
        return subprocess.run(
            command, cwd=ROOT, env=environment, check=False
        ).returncode
    finally:
        stop_service(worker)
        stop_service(api)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as error:
        print(f"Live E2E runner failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
