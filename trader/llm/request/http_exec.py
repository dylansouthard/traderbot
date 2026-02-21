import json
import urllib.request
from trader.llm.request.http_types import HttpRequest

def send(req: HttpRequest) -> dict:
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