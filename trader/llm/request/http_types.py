from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True)
class HttpRequest:
    method:str
    url:str
    headers:dict[str, str]
    json:Any
    timeout_seconds: int