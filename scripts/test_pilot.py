import json
from pathlib import Path

import requests

from trader.llm.pilot_agent import decide_pilot_plan


# === Test harness helpers for config + LLM ===

def load_config_json() -> dict:
    """Load the project's config.json (kept intentionally simple for a test harness)."""
    project_root = Path(__file__).resolve().parents[1]
    cfg_path = project_root / "config.json"
    return json.loads(cfg_path.read_text(encoding="utf-8"))


class OllamaChatLLM:
    """Minimal Ollama /api/chat wrapper that matches the interface expected by decide_pilot_plan."""

    def __init__(self, base_url: str, model: str, timeout_seconds: int = 600):
        self.base_url = str(base_url).strip().rstrip("/")
        self.model = model
        self.timeout_seconds = int(timeout_seconds)

    def chat(self, system: str, user: str) -> str:
        # Optional: quick health check (kept lightweight)
        try:
            requests.get(f"{self.base_url}/api/version", timeout=3)
        except Exception:
            pass

        payload = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }

        r = requests.post(
            f"{self.base_url}/api/chat",
            headers={"Content-Type": "application/json"},
            json=payload,
            timeout=self.timeout_seconds,
        )
        r.raise_for_status()
        data = r.json()

        # Ollama chat responses typically return: {"message": {"content": "..."}, ...}
        msg = data.get("message") or {}
        return str(msg.get("content", "")).strip()


def build_fake_context():
    return {
        "symbol": "SPY",
        "market_open": False,
        "cash": 100_000,
        "target_invested_pct": 0.95,
        "position_qty": 0,
        "fast_ma": 505.12,
        "slow_ma": 497.88,
        "latest_price": 506.30,
        "bars_age_hours": 1.2,
        "signal": {
            "trend": "bullish",
            "ma_cross": True,
            "volatility": "moderate"
        },
        "risk": {
            "max_trades_today": 5,
            "trades_today": 1,
            "min_minutes_between_trades": 60,
            "minutes_since_last_trade": 120
        }
    }


def main():
    print("\n=== PILOT TEST HARNESS ===\n")

    cfg = load_config_json()

    # Resolve pilot provider/model from config.json
    agents = (cfg.get("agents") or {})
    pilot = (agents.get("pilot") or {})
    providers = (agents.get("providers") or {})

    provider_name = str(pilot.get("provider", "ollama"))
    provider_profile = (providers.get(provider_name) or {})

    base_url = provider_profile.get("base_url", "http://127.0.0.1:11434")
    models = (provider_profile.get("models") or {})
    model = models.get(pilot.get("model_key", "pilot"), models.get("pilot"))

    if not model:
        raise RuntimeError(
            "No pilot model configured. Set agents.providers.ollama.models.pilot in config.json"
        )

    llm = OllamaChatLLM(
        base_url=base_url,
        model=model,
        timeout_seconds=int(pilot.get("timeout_seconds", 600)),
    )

    fake_context = build_fake_context()

    plan, raw_text, errors = decide_pilot_plan(
        llm=llm,
        context=fake_context,
        max_retries=int(pilot.get("max_retries", 2)),
    )

    print("\n--- RAW MODEL OUTPUT ---\n")
    print(raw_text)

    print("\n--- PARSED PLAN ---\n")
    print(json.dumps(plan, indent=2))

    if "analysis" in plan:
        print("\n--- ANALYSIS ---\n")
        print(json.dumps(plan["analysis"], indent=2))

    if errors:
        print("\n--- ERRORS ---\n")
        for e in errors:
            print(e)

    print("\n=== END TEST ===\n")


if __name__ == "__main__":
    main()