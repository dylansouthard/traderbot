"""trader.execution

Purpose
-------
Execution = the "hands" of the bot.
This module takes a *plan* produced elsewhere (planner/strategy) and converts it into concrete broker API calls.

Design constraints
------------------
- Keep this layer **dumb and deterministic**: it should not reinterpret signals or do additional market analysis.
- Any decision logic (trend, risk gating, stale data checks, cooldowns) belongs upstream.

Plan actions supported
----------------------
- hold
  Do nothing. Used when the strategy wants no position change.

- buy (notional)
  Submit a market buy for a dollar amount ("notional") rather than a share quantity.

  Why notional-based buys:
  - Works well with fractional shares.
  - Lets the planner express intent as "invest $X" instead of "buy Y shares".

  Why market orders (for v0):
  - Simplest way to validate the end-to-end pipeline.
  - Downside: execution price can vary due to spread/slippage.

- sell_all
  Close the entire position for the symbol.

  Why close-all:
  - Simplest exit logic.
  - Avoids rounding issues with fractional shares.

Execution notes
---------------
- Time-in-force is set to DAY for v0 market orders.
  That means the order is valid for the current trading day.

- This module returns a small JSON-like dict describing what happened.
  The caller is responsible for logging and post-trade analysis.
"""

from alpaca.trading.requests import MarketOrderRequest
from alpaca.trading.enums import OrderSide, TimeInForce


def execute_plan(trading_client, symbol:str, plan:dict) -> dict:
    """Execute a previously generated trade plan against Alpaca.

    Parameters
    ----------
    trading_client
      Alpaca TradingClient (paper=True in our setup for safety).

    symbol
      The ticker symbol to trade (v0 uses a single symbol like "SPY").

    plan
      A dict created by the planner with at minimum an `action` key.
      Supported actions:
        - "hold"
        - "buy" (requires `notional` in dollars)
        - "sell_all"

    Returns
    -------
    dict
      A small result object suitable for logging.
      Includes `executed` boolean and broker response details when applicable.

    Important
    ---------
    This function assumes risk checks already happened.
    It should only be called when the caller has decided a trade is allowed.
    """
    action = plan["action"]

    # HOLD: no position change requested by the planner.
    if action == "hold":
        return {"executed": False, "details": "No Trade"}

    # BUY: invest a notional dollar amount using a simple market order (v0).
    if action == "buy":
        notional = float(plan["notional"])
        order = MarketOrderRequest(
            symbol=symbol,
            side=OrderSide.BUY,
            notional=notional,
            time_in_force=TimeInForce.DAY
        )
        submitted = trading_client.submit_order(order_data=order)
        return {"executed": True, "order": submitted.dict()}

    # SELL_ALL: exit fully using broker-side close_position to avoid qty/rounding issues.
    if action == "sell_all":
        closed = trading_client.close_position(symbol)
        return {"executed": True, "close_position": closed.dict()}

    raise ValueError(f"Unknown plan action {action}")