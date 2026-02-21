"""trader.risk

Purpose
-------
Risk layer = final gatekeeper before execution.

This module does NOT decide whether we *want* to buy or sell.
It decides whether we are *allowed* to execute the trade right now.

Design philosophy (v0)
----------------------
Keep risk simple and mechanical:
- limit trade frequency
- enforce cooldown between trades
- block trivially small orders

These are structural safeguards, not market-based risk controls.
No volatility, drawdown, or portfolio optimization logic exists here (v0).

Key concepts
------------
max_trades_per_day
  Prevents runaway loops or pathological strategy behavior.

min_minutes_between_trades
  Enforces a cooldown period to reduce overtrading and noise reactions.

notional threshold
  Blocks micro-orders that are economically meaningless and may cause fee/rounding issues.
"""

from datetime import datetime, timezone


def minutes_since(iso_ts: str | None):
    """Return minutes elapsed since an ISO8601 timestamp.

    Parameters
    ----------
    iso_ts
      Timestamp string (UTC). None means "no prior trade".

    Returns
    -------
    float | None
      Minutes since timestamp, or None if no timestamp provided.

    Used for enforcing cooldown between trades.
    """
    if not iso_ts:
        return None
    dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    now = datetime.now(timezone.utc)
    return (now - dt).total_seconds() / 60.0

def risk_check(
    plan: dict,
    trades_today: int,
    max_trades_per_day: int,
    last_trade_iso: str | None,
    min_minutes_between_trades: int
) -> tuple[bool, str]:
    """Evaluate whether a proposed trade is allowed under simple structural rules.

    Parameters
    ----------
    plan
      Trade plan dict (must contain `action`, optionally `notional`).

    trades_today
      Number of executed trades already recorded today.

    max_trades_per_day
      Hard cap on daily trade count.

    last_trade_iso
      ISO timestamp of the last executed trade (UTC).

    min_minutes_between_trades
      Cooldown period required between trades.

    Returns
    -------
    (tuple[bool, str])
      (allowed, reason)

    Logic order (short-circuit style)
    ----------------------------------
    1. If action == "hold" → always allowed.
    2. Enforce daily trade cap.
    3. Enforce cooldown window.
    4. If buy → block extremely small notional amounts.
    5. Otherwise → allowed.

    Note
    ----
    This layer does not inspect market data or price trends.
    It purely enforces structural execution constraints.
    """
    # HOLD actions are always permitted (no capital movement).
    if plan["action"] == "hold":
        return True, "No trade needed"

    # Daily trade cap prevents runaway execution loops.
    if trades_today >= max_trades_per_day:
        return False, f"Trade blocked: max_trades_per_day reached ({trades_today}/{max_trades_per_day})"

    # Cooldown check prevents rapid flip-flopping between positions.
    mins = minutes_since(last_trade_iso)
    if mins is not None and mins < min_minutes_between_trades:
        return False, f"Trade blocked: cooldown ({mins:.1f}m < {min_minutes_between_trades}m)"

    # Minimum notional check avoids meaningless micro-orders.
    if plan["action"] == "buy":
        notional = float(plan.get("notional", 0.0))
        if notional <= 1.0:
            return False, f"Trade blocked: notional too small (${notional:.2f})"

    return True, "Allowed"