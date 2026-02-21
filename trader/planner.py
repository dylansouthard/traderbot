def build_plan(
        symbol:str,
        want_invested: bool,
        target_invested_pct: float,
        account_cash: float,
        current_qty: float
) -> dict:
    """"
    Returns a plan dict:
      - action: "buy" | "sell" | "hold"
      - notional: float (dollars)
    """
    if want_invested:
        if current_qty > 0:
            return {"action": "hold", "reason": "Already invested"}
        notional = max(0.0, account_cash * target_invested_pct)
        return {"action": "buy", "notional": float(notional), "reason": "Signal wants invested"}
    else:
        if current_qty <= 0:
            return {"action": "hold", "reason": "Already in cash"}
        return {"action": "sell_all", "reason": "Signal wants cash"}
