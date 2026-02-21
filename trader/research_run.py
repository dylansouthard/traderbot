import json
import os
from datetime import datetime, timezone

from trader.alpaca_client import create_clients
from trader.config import load_settings
from trader.diagnostics import fetch_latest_quote, fetch_latest_trade
from trader.research_store import (
    ensure_dir,
    load_symbol_points,
    merge_points,
    save_symbol_points,
)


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


def _migrate_legacy_series_if_present(settings) -> dict:
    legacy_path = settings.research_legacy_series_file
    if not legacy_path or not os.path.exists(legacy_path):
        return {"migrated": False, "symbols": 0, "source": legacy_path}

    try:
        with open(legacy_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return {"migrated": False, "symbols": 0, "source": legacy_path, "error": "read_failed"}

    if not isinstance(raw, dict):
        return {"migrated": False, "symbols": 0, "source": legacy_path, "error": "invalid_shape"}

    migrated_symbols = 0
    for symbol, points in raw.items():
        if not isinstance(points, list):
            continue
        cleaned = merge_points([], points, settings.max_series_points)
        if not cleaned:
            continue
        save_symbol_points(settings.research_data_dir, str(symbol), cleaned, settings.timeframe)
        migrated_symbols += 1

    return {"migrated": migrated_symbols > 0, "symbols": migrated_symbols, "source": legacy_path}


def _load_research_state(path: str) -> dict:
    if not path or not os.path.exists(path):
        return {"last_run_market_open": None, "symbols": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return {"last_run_market_open": None, "symbols": {}}

    if not isinstance(raw, dict):
        return {"last_run_market_open": None, "symbols": {}}

    symbols = raw.get("symbols", {})
    if not isinstance(symbols, dict):
        symbols = {}
    return {
        "last_run_market_open": raw.get("last_run_market_open"),
        "symbols": symbols
    }


def _save_research_state(path: str, state: dict) -> None:
    parent = os.path.dirname(path)
    if parent:
        ensure_dir(parent)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def _to_iso_timestamp(ts) -> str:
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc).isoformat()
    return str(ts)


def _same_price(a: float, b: float, epsilon: float = 1e-6) -> bool:
    return abs(float(a) - float(b)) <= epsilon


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
    ensure_dir(settings.research_data_dir)

    migration = _migrate_legacy_series_if_present(settings)
    research_state = _load_research_state(settings.research_state_file)
    previous_market_open = research_state.get("last_run_market_open")
    state_symbols = research_state.get("symbols", {})
    if not isinstance(state_symbols, dict):
        state_symbols = {}

    trading_client, data_client = create_clients(settings.alpaca_key, settings.alpaca_secret)
    clock = trading_client.get_clock()
    market_open = bool(clock.is_open)
    clock_ts = getattr(clock, "timestamp", None)

    run_stats: dict[str, dict] = {}
    for symbol in symbols:
        stat = {
            "symbol": symbol,
            "price_source": None,
            "price": None,
            "price_timestamp": None,
            "saved": False,
            "save_reason": None,
            "series_points": 0,
            "last_point_ts": None,
            "data_file": None,
            "error": None
        }
        try:
            existing = load_symbol_points(settings.research_data_dir, symbol)

            latest_trade = fetch_latest_trade(data_client, symbol)
            point = None
            if latest_trade is not None and getattr(latest_trade, "price", None) is not None:
                point = {
                    "timestamp": _to_iso_timestamp(getattr(latest_trade, "timestamp", datetime.now(timezone.utc))),
                    "price": float(latest_trade.price)
                }
                stat["price_source"] = "latest_trade"
            else:
                latest_quote = fetch_latest_quote(data_client, symbol)
                if (
                    latest_quote is not None and
                    getattr(latest_quote, "bid_price", None) is not None and
                    getattr(latest_quote, "ask_price", None) is not None
                ):
                    midpoint = (float(latest_quote.bid_price) + float(latest_quote.ask_price)) / 2.0
                    point = {
                        "timestamp": _to_iso_timestamp(getattr(latest_quote, "timestamp", datetime.now(timezone.utc))),
                        "price": midpoint
                    }
                    stat["price_source"] = "latest_quote_mid"

            if point is None:
                stat["save_reason"] = "No latest trade/quote available"
                stat["series_points"] = len(existing)
                stat["last_point_ts"] = existing[-1]["timestamp"] if existing else None
                run_stats[symbol] = stat
                continue

            current_price = float(point["price"])
            current_ts = str(point["timestamp"])
            stat["price"] = current_price
            stat["price_timestamp"] = current_ts

            previous_symbol_state = state_symbols.get(symbol, {})
            if not isinstance(previous_symbol_state, dict):
                previous_symbol_state = {}
            previous_seen_price = previous_symbol_state.get("last_seen_price")

            skip_save = (
                (market_open is False) and
                (previous_market_open is False) and
                (previous_seen_price is not None) and
                _same_price(float(previous_seen_price), current_price)
            )

            if skip_save:
                stat["saved"] = False
                stat["save_reason"] = "Skipped: market closed on consecutive runs and price unchanged"
                stat["series_points"] = len(existing)
                stat["last_point_ts"] = existing[-1]["timestamp"] if existing else None
            else:
                merged = merge_points(
                    existing=existing,
                    additions=[point],
                    max_points=settings.max_series_points
                )
                stat["saved"] = True
                stat["save_reason"] = "Saved current price point"
                stat["series_points"] = len(merged)
                stat["last_point_ts"] = merged[-1]["timestamp"] if merged else None
                stat["data_file"] = save_symbol_points(
                    settings.research_data_dir, symbol, merged, settings.timeframe
                )

            state_symbols[symbol] = {
                "last_seen_price": current_price,
                "last_seen_timestamp": current_ts
            }
        except Exception as e:
            stat["error"] = f"{type(e).__name__}: {e}"

        run_stats[symbol] = stat

    research_state["last_run_market_open"] = market_open
    research_state["last_run_timestamp_utc"] = datetime.now(timezone.utc).isoformat()
    research_state["symbols"] = state_symbols
    _save_research_state(settings.research_state_file, research_state)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(settings.research_log_dir, f"research_{ts}.json")
    run_log = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "market_open": market_open,
        "alpaca_clock_timestamp": str(clock_ts) if clock_ts else None,
        "previous_run_market_open": previous_market_open,
        "timeframe": settings.timeframe,
        "symbol_count": len(symbols),
        "symbols": symbols,
        "data_dir": settings.research_data_dir,
        "state_file": settings.research_state_file,
        "migration": migration,
        "results": run_stats
    }
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(run_log, f, indent=2)

    print("=== Research Run ===")
    print(f"Symbols: {len(symbols)} | Timeframe: {settings.timeframe}")
    print(f"Market open: {market_open} | Prev run market open: {previous_market_open}")
    print(f"Data dir: {settings.research_data_dir}")
    if migration.get("migrated"):
        print(f"Migrated legacy series for {migration.get('symbols')} symbols from {migration.get('source')}")
    print(f"Log written: {log_path}")

    error_count = sum(1 for s in run_stats.values() if s.get("error"))
    saved_count = sum(1 for s in run_stats.values() if s.get("saved"))
    skipped_count = sum(1 for s in run_stats.values() if not s.get("saved") and not s.get("error"))
    print(f"Saved points: {saved_count} | Skipped points: {skipped_count} | Symbol errors: {error_count}")


if __name__ == "__main__":
    run()
