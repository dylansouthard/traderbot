import json
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: dict[str, str]
    json: Any
    timeout_seconds: int


def send(req: HttpRequest) -> dict:
    """Send an HTTP request with a JSON body and return the parsed JSON response.

    Provider-specific request construction and response parsing should live in the
    dynamic provider handler modules.
    """

    data = json.dumps(req.json).encode("utf-8")

    request = urllib.request.Request(
        req.url,
        data=data,
        headers=req.headers,
        method=req.method.upper()
    )

    with urllib.request.urlopen(request, timeout=req.timeout_seconds) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw)


def get_json(url: str, timeout_seconds: int = 3, headers: dict[str, str] | None = None) -> dict:
    """GET a URL and parse the response as JSON."""

    req = urllib.request.Request(
        url,
        headers=headers or {},
        method="GET"
    )

    with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw)