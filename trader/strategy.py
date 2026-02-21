"""trader.strategy

Purpose
-------
Strategy layer = converts price history into a directional intent.

This module answers a single question:
  "Given recent price behavior, should we be invested or in cash?"

v0 Strategy: Moving Average Crossover
--------------------------------------
We compute two simple moving averages (SMA):

- fast moving average (short lookback, e.g., 20 bars)
- slow moving average (longer lookback, e.g., 50 bars)

Definitions
-----------
Simple Moving Average (SMA)
  The arithmetic mean of the last N closing prices.

  Example:
    If the last 3 closes are [100, 102, 104],
    3-period SMA = (100 + 102 + 104) / 3 = 102.

Why two averages?
-----------------
- The slow MA approximates the broader trend.
- The fast MA reacts more quickly to recent price changes.

Decision rule (binary trend filter)
------------------------------------
If fast_ma > slow_ma  → want_invested = True
If fast_ma <= slow_ma → want_invested = False

Interpretation:
- fast > slow: recent prices are stronger than longer-term average → upward momentum.
- fast < slow: recent prices are weaker than longer-term average → downward momentum.

This is a very simplified trend-following system.
No volatility filtering, no stop-loss, no position sizing logic.
It produces only a directional preference (in vs out).
"""

import pandas as pd

def compute_signal(df: pd.DataFrame, fast_bars: int, slow_bars:int) -> dict:
    """Compute moving-average crossover signal from a DataFrame of OHLCV bars.

    Parameters
    ----------
    df
      DataFrame indexed by timestamp containing at least a "close" column.

    fast_bars
      Lookback length for the fast moving average.

    slow_bars
      Lookback length for the slow moving average.

    Returns
    -------
    dict
      Contains:
        - ready: whether enough history exists
        - fast_ma
        - slow_ma
        - last_close
        - want_invested (boolean directional intent)

    Logic
    -----
    - Require at least `slow_bars` rows to compute both averages.
    - Use pandas rolling mean to compute SMA.
    - Compare fast and slow values at the most recent bar only.

    No trade sizing or execution decisions occur here.
    """
    # Require enough history to compute the slow moving average.
    if len(df) < slow_bars:
        return {
            "ready": False,
            "reason":f"Not enough bars (have {len(df)}, need {slow_bars})"
        }
    close = df["close"]

    # Compute fast and slow simple moving averages (SMA).
    fast_ma = close.rolling(fast_bars).mean().iloc[-1]
    slow_ma = close.rolling(slow_bars).mean().iloc[-1]
    last_close = float(close.iloc[-1])

    # Binary trend decision: fast above slow implies upward momentum.
    want_invested = fast_ma > slow_ma
    
    return {
        "ready": True,
        "fast_ma": float(fast_ma),
        "slow_ma": float(slow_ma),
        "last_close": last_close,
        "want_invested": bool(want_invested)
    }

def compute_signal_from_prices(prices: list[float], fast_bars: int, slow_bars: int) -> dict:
    """Compute moving-average crossover signal from a raw list of prices.

    Used when we maintain our own locally stored price series instead of
    using broker-provided historical bars.

    Differences from compute_signal:
    - Operates on a plain list of floats.
    - Uses manual mean calculation instead of pandas rolling.

    The decision rule (fast > slow) is identical.
    """
    # Ensure enough stored data points exist for slow MA.
    if len(prices) < slow_bars:
        return {
            "ready": False,
            "reason": f"Not enough points (have {len(prices)}, need {slow_bars})"
        }

    # Slice the most recent N prices for each average.
    fast_slice = prices[-fast_bars:]
    slow_slice = prices[-slow_bars:]

    fast_ma = sum(fast_slice) / len(fast_slice)
    slow_ma = sum(slow_slice) / len(slow_slice)
    last_price = prices[-1]

    # Same directional rule as bar-based version.
    want_invested = fast_ma > slow_ma

    return {
        "ready": True,
        "fast_ma": float(fast_ma),
        "slow_ma": float(slow_ma),
        "last_close": float(last_price),
        "want_invested": bool(want_invested),
        "points": len(prices)
    }
