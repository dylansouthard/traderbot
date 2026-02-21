import atexit
import contextlib
import json
import os
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from trader.llm.request.http_types import HttpRequest


# ----------------------------
# Health / readiness utilities
# ----------------------------

def _http_get_json(url: str, timeout_s: int = 3) -> dict | None:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
    except Exception:
        return None


def _is_port_open(host: str, port: int) -> bool:
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as s:
        s.settimeout(0.25)
        return s.connect_ex((host, port)) == 0


def _wait_for_ollama(base_url: str, timeout_s: int) -> bool:
    # /api/tags returns installed models when server is alive
    url = base_url.rstrip("/") + "/api/tags"
    start = time.time()
    while time.time() - start < timeout_s:
        if _http_get_json(url, timeout_s=2) is not None:
            return True
        time.sleep(0.25)
    return False


def _parse_host_port(base_url: str) -> tuple[str, int]:
    # Expect base_url like http://127.0.0.1:11434
    # Keep it simple and safe—only support http(s)://host:port for auto-start.
    from urllib.parse import urlparse
    u = urlparse(base_url)
    host = u.hostname or "127.0.0.1"
    port = int(u.port or (443 if u.scheme == "https" else 80))
    return host, port


def _is_local_host(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


# ----------------------------
# Single instance / process mgmt
# ----------------------------

_lock_path = Path(".runtime") / "ollama_server.lock"
_lock_path.parent.mkdir(parents=True, exist_ok=True)

_started_process: subprocess.Popen | None = None


def _read_lock_pid() -> int | None:
    try:
        if _lock_path.exists():
            return int(_lock_path.read_text().strip())
    except Exception:
        return None
    return None


def _write_lock_pid(pid: int) -> None:
    _lock_path.write_text(str(pid))


def _clear_lock() -> None:
    try:
        if _lock_path.exists():
            _lock_path.unlink()
    except Exception:
        pass


def _is_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _cleanup_started_process() -> None:
    global _started_process
    if _started_process is None:
        return

    try:
        _started_process.terminate()
    except Exception:
        pass

    _started_process = None
    _clear_lock()


atexit.register(_cleanup_started_process)


# ----------------------------
# Optional hook used by runner
# ----------------------------

def ensure_running(provider_profile: dict, timeout_seconds: int) -> None:
    """
    Optional preflight hook.
    Starts `ollama serve` if:
      - auto_start is enabled
      - base_url is local
      - server is not already responding
    """

    auto_start = bool(provider_profile.get("auto_start", False))
    if not auto_start:
        return

    base_url = str(provider_profile.get("base_url", "http://127.0.0.1:11434"))
    startup_timeout = int(provider_profile.get("startup_timeout_seconds", 30))

    host, port = _parse_host_port(base_url)
    if not _is_local_host(host):
        # Don't try to start remote servers. That would be surprising.
        return

    # If server responds, we're done.
    if _wait_for_ollama(base_url, timeout_s=2):
        return

    # Lock preflight: if lock PID is alive, assume it launched Ollama already.
    existing_pid = _read_lock_pid()
    if existing_pid and _is_pid_alive(existing_pid):
        # Give it a moment to become healthy.
        if _wait_for_ollama(base_url, timeout_s=startup_timeout):
            return
        raise RuntimeError("Ollama lock PID is alive but server did not become healthy.")

    # Clear stale lock if any
    if existing_pid:
        _clear_lock()

    # Port in use but not responding like Ollama
    if _is_port_open(host, port) and not _wait_for_ollama(base_url, timeout_s=2):
        raise RuntimeError(f"Port {port} is in use but Ollama did not respond at /api/tags")

    # Start ollama serve
    global _started_process
    try:
        # Keep stdout/stderr quiet by default; you can redirect if you want
        _started_process = subprocess.Popen(
            ["ollama", "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
    except FileNotFoundError as e:
        raise RuntimeError(
            "auto_start is enabled but `ollama` command was not found in PATH."
        ) from e

    _write_lock_pid(_started_process.pid)

    if not _wait_for_ollama(base_url, timeout_s=startup_timeout):
        raise RuntimeError("Ollama did not become healthy in time (/api/tags).")


# ----------------------------
# Required provider functions
# ----------------------------

def build_request(*, provider_profile: dict, model: str, messages: list[dict], timeout_seconds: int) -> HttpRequest:
    base_url = str(provider_profile.get("base_url", "http://127.0.0.1:11434")).rstrip("/")

    return HttpRequest(
        method="POST",
        url=f"{base_url}/api/chat",
        headers={"Content-Type": "application/json"},
        json={
            "model": model,
            "stream": False,
            "messages": messages
        },
        timeout_seconds=timeout_seconds
    )


def extract_text(response_json: dict) -> str:
    return str(response_json.get("message", {}).get("content", "")).strip()