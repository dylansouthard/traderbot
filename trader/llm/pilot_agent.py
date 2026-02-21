import json
from typing import Protocol

PILOT_SYSTEM = """/think
You are the PILOT agent for an automated trading system.
Assume decisions have real financial consequences.
Output ONLY valid JSON. No markdown, no extra text.

Preferred schema (v1):
{
  "plan": {
    "action": "hold" | "buy" | "sell_all",
    "notional": number,        // required if action == "buy"
    "confidence": number,      // 0..1 (optional)
    "rationale": string        // short (optional)
  },
  "analysis": {
    "summary": string,         // short justification
    "pros": [string],
    "cons": [string],
    "risks": [string],
    "uncertainties": [string],
    "checks": [{"name": string, "result": string}],
    "thinking": string         // longer internal reasoning for logs
  }
}

Backward-compatible schema (v0) also accepted:
{
  "action": "hold" | "buy" | "sell_all",
  "notional": number,        // required if action == "buy"
  "confidence": number,      // 0..1 (optional)
  "rationale": string        // short (optional)
}

Rules:
- Only trade the provided symbol.
- If data is insufficient or uncertain, choose "hold".
- If action is "buy", set notional <= cash * target_invested_pct.
- Prefer avoiding unnecessary trades; act only when you have a clear edge.
- Keep `plan.rationale` brief and decision-focused.
- Put detailed reasoning ONLY in `analysis.thinking` (not outside JSON).
"""

class LLMClient(Protocol):
    def chat(self, *, system: str, user: str) -> str:
        ...

def decide_pilot_plan(*, llm: LLMClient, context: dict, max_retries: int = 2) -> tuple[dict, str, list[str]]:
    """Generate a trade plan JSON using the injected LLM client.

    This module is intentionally provider-agnostic.
    Transport details (Ollama/OpenAI/Gemini, base URLs, auth, timeouts) must live
    in the LLM client implementation and be wired in by the caller.

    Returns
    -------
    (plan, raw_text, errors)
      - plan: dict with at least `action` key (hold|buy|sell_all)
      - raw_text: raw model output for logging/debugging
      - errors: list of parse/validation errors encountered during retries
    """

    user = json.dumps(context, indent=2)

    last_raw = ""
    errors: list[str] = []

    for _attempt in range(max_retries + 1):
        raw = llm.chat(system=PILOT_SYSTEM, user=user)
        last_raw = str(raw).strip()

        try:
            obj = json.loads(last_raw)
            if not isinstance(obj, dict):
                raise ValueError("JSON is not an object")
            # Accept v1 schema: {"plan": {...}, "analysis": {...}}
            plan_src = obj.get("plan") if isinstance(obj.get("plan"), dict) else obj
            analysis = obj.get("analysis") if isinstance(obj.get("analysis"), dict) else None

            action = str(plan_src.get("action", "hold")).lower()
            if action not in ("hold", "buy", "sell_all"):
                action = "hold"

            plan: dict = {"action": action}

            if action == "buy":
                plan["notional"] = plan_src.get("notional", 0)

            if "confidence" in plan_src:
                plan["confidence"] = plan_src["confidence"]
            if "rationale" in plan_src:
                plan["rationale"] = plan_src["rationale"]

            # Attach analysis for logging/debugging (downstream code should ignore unknown keys)
            if analysis is not None:
                plan["analysis"] = analysis

            return plan, last_raw, errors

        except Exception as e:
            errors.append(f"parse_failed: {type(e).__name__}: {e}")
            user = user + "\n\nIMPORTANT: Output ONLY valid JSON. Prefer the v1 schema with top-level keys plan and analysis. No extra text."

    return {
        "action": "hold",
        "confidence": 0.0,
        "rationale": "invalid JSON from agent"
    }, last_raw, errors