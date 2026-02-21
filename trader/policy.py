from dataclasses import dataclass

@dataclass(frozen=True)
class Policy:
    allowed_symbols: set[str]
    max_notional_pct: float
    min_notional: float

def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))

def validate_pilot_plan(*, symbol: str, cash: float, current_qty: float, target_invested_pct: float, plan: dict, policy: Policy) -> tuple[dict, list[str]]:
    warnings: list[str] = []

    if symbol not in policy.allowed_symbols:
        return {"action": "hold", "reason": f"Blocked: symbol {symbol} not allowed"}, warnings

    action = str(plan.get("action", "hold")).lower()

    if action == "hold":
        return {"action": "hold", "reason": plan.get("rationale", "pilot hold")}, warnings

    if action == "sell_all":
        if current_qty <= 0:
            warnings.append("sell_all requested but no position exists; converting to hold")
            return {"action": "hold", "reason": "Already in cash"}, warnings
        return {"action": "sell_all", "reason": plan.get("rationale", "pilot sell_all")}, warnings

    if action == "buy":
        raw_notional = plan.get("notional", 0)
        try:
            notional = float(raw_notional)
        except Exception:
            return {"action": "hold", "reason": f"Blocked: invalid notional {raw_notional}"}, warnings

        max_notional = cash * min(policy.max_notional_pct, target_invested_pct)
        notional = clamp(notional, 0.0, max_notional)

        if notional < policy.min_notional:
            return {"action": "hold", "reason": f"Blocked: notional too small (${notional:.2f})"}, warnings

        if current_qty > 0:
            warnings.append("buy requested but already invested; converting to hold")
            return {"action": "hold", "reason": "Already invested"}, warnings

        return {"action": "buy", "notional": notional, "reason": plan.get("rationale", "pilot buy")}, warnings

    return {"action": "hold", "reason": f"Blocked: unknown action {action}"}, warnings