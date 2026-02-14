import os
import sys
from datetime import datetime, timezone

from alpaca.trading.client import TradingClient
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockLatestQuoteRequest


def must_get_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        print(f"Missing env var: {name}")
        sys.exit(1)
    return value


def main() -> None:
    key_id = must_get_env("ALPACA_PAPER_KEY")
    secret_key = must_get_env("ALPACA_PAPER_SECRET")

    # Trading (paper)
    trading = TradingClient(key_id, secret_key, paper=True)

    # Market data (same keys usually work; data access depends on your plan)
    data = StockHistoricalDataClient(key_id, secret_key)

    print("=== Alpaca Paper Smoke Test ===")
    print(f"Timestamp: {datetime.now(timezone.utc).isoformat()}")

    # 1) Account check
    acct = trading.get_account()
    print("\n[Account]")
    print(f"ID: {acct.id}")
    print(f"Status: {acct.status}")
    print(f"Currency: {acct.currency}")
    print(f"Cash: {acct.cash}")
    print(f"Equity: {acct.equity}")
    print(f"Buying Power: {acct.buying_power}")
    print(f"Trading Blocked: {acct.trading_blocked}")
    print(f"Account Blocked: {acct.account_blocked}")

    # 2) Market clock check (are markets open?)
    clock = trading.get_clock()
    print("\n[Market Clock]")
    print(f"Is Open: {clock.is_open}")
    print(f"Next Open: {clock.next_open}")
    print(f"Next Close: {clock.next_close}")

    # 3) Latest quote check (may require market data entitlement)
    symbol = "SPY"
    print(f"\n[Latest Quote] {symbol}")
    try:
        req = StockLatestQuoteRequest(symbol_or_symbols=symbol)
        quotes = data.get_stock_latest_quote(req)
        q = quotes[symbol]
        print(f"Bid: {q.bid_price} x {q.bid_size}")
        print(f"Ask: {q.ask_price} x {q.ask_size}")
        print(f"Timestamp: {q.timestamp}")
    except Exception as e:
        print("Could not fetch latest quote (this can happen if market data access isn't enabled).")
        print(f"Error: {type(e).__name__}: {e}")

    print("\n✅ Done")


if __name__ == "__main__":
    main()
