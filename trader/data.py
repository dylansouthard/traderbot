"""trader.data

What this file is for
---------------------
This module is the *market data fetcher* for the bot.

The bot’s decision-making needs a recent history of prices so it can compute simple indicators like moving averages.
In trading, those price histories are typically represented as **bars** (also called **candles**).

Bars (candlesticks)
  A **bar** is a summary of trading over a fixed time window (e.g., 1 hour, 1 day).
  A bar normally contains:
    - open: the first traded price in that window
    - high: the highest traded price in that window
    - low: the lowest traded price in that window
    - close: the last traded price in that window
    - volume: how many shares traded in that window

  Why we use bars:
    - Indicators like moving averages are easiest to compute from a sequence of closes.
    - Using a fixed window (hourly/daily) reduces noise vs looking at every single trade.

Timeframe
  The **timeframe** is the bar size.
  Examples:
    - "1Hour" means each bar summarizes one hour.
    - "1Day" means each bar summarizes one day.

Lookback / limit
  The **lookback** is “how many bars of history do we want?”
  Example:
    - If we want a 50-bar moving average, we must fetch at least 50 bars.
  In our config we usually fetch more than the minimum (e.g., 200) so the averages stabilize.

Feed (IEX vs SIP)
  Market data can come from different **feeds** (data sources).

  - IEX: a more limited feed that often works on free/low-cost plans.
  - SIP: the consolidated US feed (more complete, often requires a paid subscription).

"""
import pandas as pd
from datetime import datetime, timedelta, timezone

from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.data.enums import DataFeed


def _parse_timeframe(tf: str) -> TimeFrame:
    """Convert our config string (e.g., "1Hour") into Alpaca’s TimeFrame enum.

    We keep this mapping explicit so:
    - unsupported timeframes fail fast with a clear error
    - the config file stays readable for humans
    """
    if tf == "1Hour":
        return TimeFrame.Hour
    if tf == "1Day":
        return TimeFrame.Day
    raise ValueError(f"Unsupported timeframe: {tf}")

def fetch_bars(data_client, symbol: str, timeframe: str, limit: int, feed: DataFeed) -> pd.DataFrame:
    """Fetch OHLCV bars for a single symbol from Alpaca’s Market Data API.

    Parameters
    ----------
    data_client
      Alpaca StockHistoricalDataClient instance.

    symbol
      The ticker symbol (e.g., "SPY").

    timeframe
      Bar size. In v0 we support "1Hour" and "1Day".

    limit
      Max number of bars to return. (Alpaca will return up to `limit` bars.)

    feed
      Which market data feed to use (IEX or SIP).

    Returns
    -------
    pandas.DataFrame
      A DataFrame indexed by timestamp with columns like open/high/low/close/volume.
    """
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=60)

    req = StockBarsRequest(
        symbol_or_symbols=symbol,
        timeframe=_parse_timeframe(timeframe),
        start=start,
        end=now,
        limit=limit,
        feed=feed
    )

    bars = data_client.get_stock_bars(req)
    df = bars.df

    if df is None or len(df) == 0:
        return pd.DataFrame()

    if isinstance(df.index, pd.MultiIndex):
        df = df.xs(symbol, level=0)

    return df.sort_index()
