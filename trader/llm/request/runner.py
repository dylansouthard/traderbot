import importlib
from trader.llm.request.http_exec import send

def call_llm (
        *,
        provider_name:str,
        provider_profile:dict,
        model: str,
        messages: list[dict],
        timeout_seconds: int
) -> str:
    """
    Provider-agnostic LLM call.
    Loads provider handler dynamically: trader.llm.handlers.<provider_name>

    Provider handler must expose:
      - build_request(provider_profile, model, messages, timeout_seconds) -> HttpRequest
      - extract_text(response_json) -> str
    """
    module_path = f"trader.llm.handlers.{provider_name}"
    handler = importlib.import_module(module_path)
    ensure_running = getattr(handler, "ensure_running", None)
    if ensure_running is not None:
        ensure_running(provider_profile, timeout_seconds)

    build_request = getattr(handler, "build_request", None)
    extract_text = getattr(handler, "extract_text", None)

    if build_request is None or extract_text is None:
        raise ValueError(
            f"Provider handler '{module_path}' must define build_request() and extract_text()"
        )
    req = build_request(
        provider_profile=provider_profile,
        model=model,
        messages=messages,
        timeout_seconds=timeout_seconds
    )

    res_json = send(req)
    return extract_text(res_json)