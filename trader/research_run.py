import json
import os
from datetime import datetime, timezone

from alpaca.data.enums import DataFeed

from trader.alpaca_client import create_clients
from trader.config import load_settings
from trader.data import fetch_bars
from trader.series import load_symbol_series, save_symbol_series


def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _normalize_research_symbols(primary_symbol: str, extra_symbols: tuple[str, ...]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw_symbol in (primary_symbol, *extra_symbols):
        symbol = str(raw_symbol).strip().upper()
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        ordered.append(symbol)
    return ordered


def _merge_price_points(existing: list[dict], additions: list[dict], max_points: int) -> list[dict]:
    merged_by_ts: dict[str, dict] = {}

    for point in existing:
        ts = str(point.get("timestamp", "")).strip()
        if ts:
            merged_by_ts[ts] = point

    for point in additions:
        ts = str(point.get("timestamp", "")).strip()
        if ts:
            merged_by_ts[ts] = point

    merged = [merged_by_ts[k] for k in sorted(merged_by_ts.keys())]
    if len(merged) > max_points:
        merged = merged[-max_points:]
    return merged


def run() -> None:
    settings = load_settings()

    if not settings.research_enabled:
        print("Research run skipped: research.enabled=false")
        return

    symbols = _normalize_research_symbols(settings.symbol, settings.research_symbols)
    if not symbols:
        print("Research run skipped: no symbols configured")
        return

    ensure_dir(settings.research_log_dir)

    _, data_client = create_clients(settings.alpaca_key, settings.alpaca_secret)
    symbol_series = load_symbol_series(settings.research_series_file)

    run_stats: dict[str, dict] = {}
    for symbol in symbols:
        stat = {
            "symbol": symbol,
            "feed_used": "IEX",
            "bars_count": 0,
            "added_points": 0,
            "series_points": 0,
            "last_bar_ts": None,
            "error": None
        }
        try:
            df = fetch_bars(
                data_client=data_client,
                symbol=symbol,
                timeframe=settings.timeframe,
                limit=settings.research_lookback_bars,
                feed=DataFeed.IEX
            )
            stat["bars_count"] = int(len(df))
            if len(df) > 0:
                incoming_points = [
                    {
                        "timestamp": ts.astimezone(timezone.utc).isoformat(),
                        "price": float(row["close"])
                    }
                    for ts, row in df.iterrows()
                ]
                prior_len = len(symbol_series.get(symbol, []))
                merged = _merge_price_points(
                    existing=symbol_series.get(symbol, []),
                    additions=incoming_points,
                    max_points=settings.max_series_points
                )
                symbol_series[symbol] = merged
                stat["added_points"] = max(0, len(merged) - prior_len)
                stat["series_points"] = len(merged)
                stat["last_bar_ts"] = str(df.index[-1])
            else:
                stat["series_points"] = len(symbol_series.get(symbol, []))
        except Exception as e:
            stat["error"] = f"{type(e).__name__}: {e}"

        run_stats[symbol] = stat

    save_symbol_series(settings.research_series_file, symbol_series)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(settings.research_log_dir, f"research_{ts}.json")
    run_log = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "timeframe": settings.timeframe,
        "lookback_bars": settings.research_lookback_bars,
        "symbol_count": len(symbols),
        "symbols": symbols,
        "series_file": settings.research_series_file,
        "results": run_stats
    }
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(run_log, f, indent=2)

    print("=== Research Run ===")
    print(f"Symbols: {len(symbols)} | Timeframe: {settings.timeframe} | Lookback: {settings.research_lookback_bars}")
    print(f"Series file: {settings.research_series_file}")
    print(f"Log written: {log_path}")

    error_count = sum(1 for s in run_stats.values() if s.get("error"))
    print(f"Completed with {error_count} symbol errors")


if __name__ == "__main__":
    run()
