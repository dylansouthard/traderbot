import json
import os
from datetime import datetime, timezone
from typing import Optional, TypedDict, List, cast
import requests

from alpaca.data.enums import DataFeed

from trader.config import load_settings
from trader.alpaca_client import create_clients
from trader.data import fetch_bars
from trader.diagnostics import fetch_latest_trade, fetch_latest_quote
from trader.strategy import compute_signal, compute_signal_from_prices
from trader.planner import build_plan
from trader.risk import risk_check
from trader.state import load_state, save_state, utc_now, utc_date_str
from trader.execution import execute_plan
from trader.series import load_series, save_series, append_point, prices_only
from trader.research_store import load_symbol_points, merge_points, symbol_path

from trader.llm.pilot_agent import decide_pilot_plan
from trader.policy import Policy, validate_pilot_plan
from trader.llm.request.runner import call_llm


# --- TypedDicts for type checking ---
class LatestTrade(TypedDict):
    price: float
    size: int
    timestamp: str


class LatestQuote(TypedDict):
    bid_price: float
    ask_price: float
    timestamp: str


class Latest(TypedDict):
    latest_trade: Optional[LatestTrade]
    latest_quote: Optional[LatestQuote]
    errors: List[str]



def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def compute_age_hours(ts) -> float:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds() / 3600.0


def _to_float(v) -> Optional[float]:
    try:
        return float(v)
    except Exception:
        return None


def _normalize_price_points(points: list[dict]) -> list[dict]:
    out: list[dict] = []
    for p in points:
        if not isinstance(p, dict):
            continue
        ts = str(p.get("timestamp", "")).strip()
        price = _to_float(p.get("price"))
        if ts and price is not None:
            out.append({"timestamp": ts, "price": float(price)})
    out.sort(key=lambda x: x["timestamp"])
    return out


def _remote_points_url(endpoint: str) -> str:
    base = str(endpoint).strip().rstrip("/")
    if base.endswith("/api/points"):
        return base
    return f"{base}/api/points"


def _fetch_remote_symbol_points(endpoint: str, symbol: str, limit: int, timeout_seconds: int) -> tuple[list[dict], Optional[str]]:
    url = _remote_points_url(endpoint)
    try:
        resp = requests.get(
            url,
            params={"symbols": symbol, "limit": int(limit)},
            timeout=max(1, int(timeout_seconds))
        )
        resp.raise_for_status()
        payload = resp.json()
        points_by_symbol = payload.get("points_by_symbol", {}) if isinstance(payload, dict) else {}
        if not isinstance(points_by_symbol, dict):
            return [], "invalid response shape: points_by_symbol missing"
        raw = points_by_symbol.get(symbol) or points_by_symbol.get(symbol.upper()) or []
        if not isinstance(raw, list):
            return [], "invalid response shape: symbol points not a list"
        return _normalize_price_points(raw), None
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"


def _pct_change(points: list[dict], bars_back: int) -> Optional[float]:
    if len(points) <= bars_back:
        return None
    latest = _to_float(points[-1].get("price"))
    base = _to_float(points[-(bars_back + 1)].get("price"))
    if latest is None or base is None or base == 0:
        return None
    return ((latest - base) / base) * 100.0


def _build_price_context(points: list[dict], include_points: int) -> dict:
    include_points = max(1, int(include_points))
    tail = points[-include_points:]
    latest_price = _to_float(tail[-1].get("price")) if tail else None

    return {
        "points_total": len(points),
        "points_included": len(tail),
        "latest_price": latest_price,
        "latest_timestamp": tail[-1].get("timestamp") if tail else None,
        "changes_pct": {
            "bars_5": _pct_change(points, 5),
            "bars_20": _pct_change(points, 20),
            "bars_50": _pct_change(points, 50),
        },
        "recent_points": [
            {
                "timestamp": p.get("timestamp"),
                "price": _to_float(p.get("price"))
            }
            for p in tail
        ]
    }


def _clamp_int(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, v))


def _determine_context_points(settings) -> tuple[int, dict]:
    mode = str(getattr(settings, "research_context_mode", "dynamic")).strip().lower()
    min_points = int(getattr(settings, "research_context_min_points", 60))
    max_points = int(getattr(settings, "research_context_max_points", 150))
    if max_points < min_points:
        max_points = min_points

    if mode == "fixed":
        selected = _clamp_int(int(getattr(settings, "research_context_points", 80)), min_points, max_points)
        return selected, {
            "mode": "fixed",
            "min_points": min_points,
            "max_points": max_points,
            "raw_points": int(getattr(settings, "research_context_points", 80))
        }

    base = max(int(settings.slow_ma_bars), int(settings.fast_ma_bars))
    tf = str(getattr(settings, "timeframe", "1Hour")).strip()
    buffer_mult = 0.8 if tf == "1Day" else 1.2
    buffer = max(20, int(round(base * buffer_mult)))
    raw = base + buffer
    selected = _clamp_int(raw, min_points, max_points)
    return selected, {
        "mode": "dynamic",
        "timeframe": tf,
        "base_points": base,
        "buffer_points": buffer,
        "raw_points": raw,
        "min_points": min_points,
        "max_points": max_points
    }


class RequestLLMClient:
    """Provider-agnostic LLM client adapter backed by the dynamic request runner."""

    def __init__(self, *, provider_name: str, provider_profile: dict, model: str, timeout_seconds: int):
        self.provider_name = provider_name
        self.provider_profile = provider_profile
        self.model = model
        self.timeout_seconds = timeout_seconds

    def chat(self, *, system: str, user: str) -> str:
        return call_llm(
            provider_name=self.provider_name,
            provider_profile=self.provider_profile,
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user}
            ],
            timeout_seconds=self.timeout_seconds
        )


def run() -> None:
    settings = load_settings()
    ensure_dir(settings.log_dir)

    trading, data = create_clients(settings.alpaca_key, settings.alpaca_secret)

    clock = trading.get_clock()
    market_open = bool(clock.is_open)
    server_time = getattr(clock, "timestamp", None)

    # Load state
    state = load_state(settings.state_file)
    now = utc_now()
    today = utc_date_str(now)

    if state.trades_today_date != today:
        state.trades_today_date = today
        state.trades_today = 0

    # Account & position
    acct = trading.get_account()
    cash = float(acct.cash)

    current_qty = 0.0
    try:
        pos = trading.get_open_position(settings.symbol)
        current_qty = float(pos.qty)
    except Exception:
        current_qty = 0.0

    # --- Data fetch (IEX primary) ---
    df = fetch_bars(data, settings.symbol, settings.timeframe, settings.lookback_bars, feed=DataFeed.IEX)

    bars_info = {
        "feed_used": "IEX",
        "bars_count": int(len(df)),
        "last_bar_ts": None,
        "last_bar_age_hours": None,
        "stale": None
    }

    if len(df) > 0:
        last_bar_ts = df.index[-1]
        bars_info["last_bar_ts"] = str(last_bar_ts)
        age_hours = compute_age_hours(last_bar_ts)
        bars_info["last_bar_age_hours"] = float(age_hours)
        bars_info["stale"] = bool(age_hours > settings.max_data_age_hours)
    else:
        bars_info["stale"] = True

    # --- Diagnostics: latest trade/quote timestamps ---
    latest: Latest = {
        "latest_trade": None,
        "latest_quote": None,
        "errors": []
    }

    try:
        t = fetch_latest_trade(data, settings.symbol)
        if t is not None:
            latest["latest_trade"] = {
                "price": float(t.price),
                "size": int(t.size),
                "timestamp": str(t.timestamp)
            }
    except Exception as e:
        latest["errors"].append(f"latest_trade error: {type(e).__name__}: {e}")

    try:
        q = fetch_latest_quote(data, settings.symbol)
        if q is not None:
            latest["latest_quote"] = {
                "bid_price": float(q.bid_price),
                "ask_price": float(q.ask_price),
                "timestamp": str(q.timestamp)
            }
    except Exception as e:
        latest["errors"].append(f"latest_quote error: {type(e).__name__}: {e}")

    current_point: Optional[dict] = None
    latest_trade = latest.get("latest_trade")
    if latest_trade is not None and latest_trade.get("price") is not None:
        current_point = {
            "timestamp": str(latest_trade["timestamp"]),
            "price": float(latest_trade["price"])
        }
    elif latest.get("latest_quote") is not None:
        latest_quote = cast(LatestQuote, latest["latest_quote"])
        bid = _to_float(latest_quote.get("bid_price"))
        ask = _to_float(latest_quote.get("ask_price"))
        if bid is not None and ask is not None:
            current_point = {
                "timestamp": str(latest_quote["timestamp"]),
                "price": (bid + ask) / 2.0
            }

    series_source = "legacy_price_series_file"
    series_path = settings.price_series_file
    series = load_series(settings.price_series_file)
    remote_research = {
        "configured": bool(settings.research_remote_endpoint),
        "attempted": False,
        "endpoint": settings.research_remote_endpoint or None,
        "used": False,
        "error": None,
        "points": 0
    }

    if settings.research_enabled:
        local_research_series = load_symbol_points(settings.research_data_dir, settings.symbol)
        series_source = "research_data_dir"
        series_path = symbol_path(settings.research_data_dir, settings.symbol)
        series = local_research_series

        if settings.research_remote_endpoint:
            remote_research["attempted"] = True
            remote_series, remote_error = _fetch_remote_symbol_points(
                endpoint=settings.research_remote_endpoint,
                symbol=settings.symbol,
                limit=settings.max_series_points,
                timeout_seconds=settings.research_remote_timeout_seconds
            )
            remote_research["error"] = remote_error
            remote_research["points"] = len(remote_series)
            if len(remote_series) > 0:
                series_source = "research_remote_endpoint"
                series_path = _remote_points_url(settings.research_remote_endpoint)
                series = remote_series
                remote_research["used"] = True

    if current_point is not None:
        if series_source == "research_data_dir":
            series = merge_points(series, [current_point], settings.max_series_points)
        elif series_source == "research_remote_endpoint":
            # Keep latest point in-memory for this decision cycle, without writing remote storage.
            series = merge_points(series, [current_point], settings.max_series_points)
        else:
            trade_ts = datetime.fromisoformat(str(current_point["timestamp"]).replace("Z", "+00:00"))
            series = append_point(series, trade_ts, float(current_point["price"]), settings.max_series_points)
            save_series(settings.price_series_file, series)

    prices = prices_only(series)
    signal_series = compute_signal_from_prices(prices, settings.fast_ma_bars, settings.slow_ma_bars)
    context_points, context_meta = _determine_context_points(settings)
    llm_price_context = _build_price_context(series, context_points)


    # --- If bars are stale/empty, probe SIP to see if you have access / get fresher data ---
    sip_probe = {
        "attempted": False,
        "bars_count": None,
        "last_bar_ts": None,
        "error": None
    }

    if bars_info["stale"]:
        sip_probe["attempted"] = True
        try:
            df_sip = fetch_bars(data, settings.symbol, settings.timeframe, min(50, settings.lookback_bars), feed=DataFeed.SIP)
            sip_probe["bars_count"] = int(len(df_sip))
            if len(df_sip) > 0:
                sip_probe["last_bar_ts"] = str(df_sip.index[-1])
        except Exception as e:
            sip_probe["error"] = f"{type(e).__name__}: {e}"

    # --- Strategy ---
    signal_bars = compute_signal(df, settings.fast_ma_bars, settings.slow_ma_bars)

    # Prefer locally maintained price-series signal when available.
    # Only fall back to broker bars if they are NOT stale.
    if signal_series.get("ready"):
        signal = signal_series
    elif not bars_info["stale"] and signal_bars.get("ready"):
        signal = signal_bars
    else:
        signal = {
            "ready": False,
            "reason": "Local price series not ready yet and broker bars are stale"
        }

    # --- Agent pipeline (pilot) ---
    agents_cfg = getattr(settings, "agents", {}) or {}
    pipeline = agents_cfg.get("pipeline", []) or []
    agent_configs = agents_cfg.get("configs", {}) or {}

    agent_results = {}

    # Default plan until something overwrites it
    plan = {"action": "hold", "reason": "No signal"}

    # Only invoke the pilot agent if in pipeline, regardless of signal readiness.
    if "pilot" in pipeline:
        pilot_cfg = agent_configs.get("pilot", {}) or {}
        if bool(pilot_cfg.get("enabled", True)):
            provider_name = str(pilot_cfg.get("provider", "")).strip()
            provider_profile = pilot_cfg.get("provider_profile", {}) or {}
            model = str(pilot_cfg.get("model", "")).strip()
            timeout_seconds = int(pilot_cfg.get("timeout_seconds", 600))
            max_retries = int(pilot_cfg.get("max_retries", 2))

            llm = RequestLLMClient(
                provider_name=provider_name,
                provider_profile=provider_profile,
                model=model,
                timeout_seconds=timeout_seconds
            )

            # --- Smoke test: verify LLM connectivity & JSON-only response ---
            smoke = {
                "ok": False,
                "raw_text": None,
                "parsed": None,
                "error": None
            }

            try:
                smoke_text = llm.chat(
                    system="You are a strict JSON generator. Output ONLY valid JSON and nothing else.",
                    user="Return exactly this JSON object: {\"ok\": true, \"agent\": \"pilot\"}"
                )
                smoke["raw_text"] = smoke_text

                try:
                    parsed = json.loads(str(smoke_text).strip())
                    smoke["parsed"] = parsed
                    smoke["ok"] = isinstance(parsed, dict) and bool(parsed.get("ok")) is True
                except Exception as e:
                    smoke["error"] = f"parse_failed: {type(e).__name__}: {e}"

            except Exception as e:
                smoke["error"] = f"llm_call_failed: {type(e).__name__}: {e}"

            agent_results["pilot_smoke"] = smoke
            agent_results["pilot_llm"] = {
                "provider_name": provider_name,
                "model": model,
                "timeout_seconds": timeout_seconds,
                "max_retries": max_retries
            }

            # Run the pilot for logging/auditing even if the signal is not ready.
            # Only allow the pilot to override the executable `plan` when signal.ready is True.
            pilot_context = {
                "symbol": settings.symbol,
                "market_open": market_open,
                "cash": cash,
                "current_qty": current_qty,
                "target_invested_pct": settings.target_invested_pct,
                "signal": signal,
                "signals": {
                    "series": signal_series,
                    "bars": signal_bars
                },
                "bars_info": bars_info,
                "sip_probe": sip_probe,
                "latest": latest,
                "series": {
                    "source": series_source,
                    "file": series_path,
                    "points": len(prices),
                    "last_point_ts": series[-1]["timestamp"] if series else None
                },
                "remote_research": remote_research,
                "price_context": llm_price_context
            }
            pilot_context["price_context_meta"] = context_meta
            agent_results["pilot_context"] = pilot_context

            raw_plan = None
            raw_text = None
            agent_errors = []
            policy_warnings = []
            policy_plan = None

            try:
                raw_plan, raw_text, agent_errors = decide_pilot_plan(
                    llm=llm,
                    context=pilot_context,
                    max_retries=max_retries
                )

                policy = Policy(
                    allowed_symbols={settings.symbol},
                    max_notional_pct=settings.target_invested_pct,
                    min_notional=5.0
                )

                policy_plan, policy_warnings = validate_pilot_plan(
                    symbol=settings.symbol,
                    cash=cash,
                    current_qty=current_qty,
                    target_invested_pct=settings.target_invested_pct,
                    plan=raw_plan,
                    policy=policy
                )

                # Only let the pilot influence the executable plan when signal is ready.
                if signal.get("ready") and isinstance(policy_plan, dict):
                    plan = policy_plan

            except Exception as e:
                agent_errors = [f"pilot_exception: {type(e).__name__}: {e}"]

            analysis = raw_plan.get("analysis") if isinstance(raw_plan, dict) else None
            thinking = analysis.get("thinking") if isinstance(analysis, dict) else None

            agent_results["pilot"] = {
                "raw_text": raw_text,
                "raw_plan": raw_plan,
                "raw_analysis": analysis,
                "raw_thinking": thinking,
                "policy_plan": policy_plan,
                "errors": agent_errors,
                "warnings": policy_warnings
            }

    allowed = False
    risk_reason = "Not evaluated"

    execution = {
        "executed": False,
        "details": "Not executed"
    }

    would_execute = False

    if not signal.get("ready"):
        plan = {"action": "hold", "reason": signal.get("reason")}
        allowed = True
        risk_reason = "No trade (insufficient data)"
    else:
        # Fallback to the deterministic planner if the agent pipeline did not produce a plan
        if plan.get("reason") == "No signal" and "want_invested" in signal:
            plan = build_plan(
                symbol=settings.symbol,
                want_invested=signal["want_invested"],
                target_invested_pct=settings.target_invested_pct,
                account_cash=cash,
                current_qty=current_qty
            )

        allowed, risk_reason = risk_check(
            plan=plan,
            trades_today=state.trades_today,
            max_trades_per_day=settings.max_trades_per_day,
            last_trade_iso=state.last_trade_iso,
            min_minutes_between_trades=settings.min_minutes_between_trades
        )

        # Don’t trade if market closed
        if allowed and plan["action"] != "hold" and not market_open:
            allowed = False
            risk_reason = "Trade blocked: market is closed (clock.is_open = false)"

        # DRY RUN enforcement
        if allowed and plan["action"] != "hold":
            would_execute = True
            if settings.dry_run:
                execution = {"executed": False, "details": "DRY RUN: would have executed trade", "plan": plan}
                allowed = False
                risk_reason = "Blocked by dry_run=true"
            else:
                execution = execute_plan(trading, settings.symbol, plan)
                if execution.get("executed"):
                    state.trades_today += 1
                    state.last_trade_iso = datetime.now(timezone.utc).isoformat()

    save_state(settings.state_file, state)

    run_log = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "symbol": settings.symbol,
        "dry_run": settings.dry_run,
        "market_open": market_open,
        "alpaca_clock_timestamp": str(server_time) if server_time else None,
        "account": {
            "cash": cash,
            "equity": float(acct.equity),
            "buying_power": float(acct.buying_power)
        },
        "position": {"qty": current_qty},
        "bars_info": bars_info,
        "latest": latest,
        "sip_probe": sip_probe,
        "signal": signal,
        "signals": {
            "series": signal_series,
            "bars": signal_bars
        },
        "agents": {
            "pipeline": pipeline,
            "results": agent_results
        },
        "plan": plan,
        "risk": {
            "allowed": allowed,
            "reason": risk_reason,
            "would_execute": would_execute,
            "trades_today": state.trades_today,
            "max_trades_per_day": settings.max_trades_per_day
        },
        "series": {
            "source": series_source,
            "file": series_path,
            "points": len(prices),
            "last_point_ts": series[-1]["timestamp"] if series else None,
            "context_points": llm_price_context["points_included"],
            "context_meta": context_meta
        },
        "remote_research": remote_research,
        "execution": execution
    }

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(settings.log_dir, f"run_{ts}.json")
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(run_log, f, indent=2)

    # Console output (high signal)
    print("=== TraderBot v0 (SPY Trend Bot) ===")
    print(f"dry_run: {settings.dry_run}")
    print(f"Market open: {market_open}")
    if server_time:
        print(f"Alpaca clock timestamp: {server_time}")

    print(f"Bars: {bars_info['bars_count']} | feed=IEX | last={bars_info['last_bar_ts']} | age_hours={bars_info['last_bar_age_hours']}")
    if sip_probe["attempted"]:
        print(f"SIP probe: bars={sip_probe['bars_count']} last={sip_probe['last_bar_ts']} err={sip_probe['error']}")

    latest_trade = latest.get("latest_trade")
    latest_quote = latest.get("latest_quote")
    if latest_trade is not None:
        print(f"Latest trade ts: {latest_trade['timestamp']} price={latest_trade['price']}")
    if latest_quote is not None:
        print(
            f"Latest quote ts: {latest_quote['timestamp']} bid={latest_quote['bid_price']} ask={latest_quote['ask_price']}"
        )
    if latest["errors"]:
        print("Latest data errors:", latest["errors"])

    print(f"Cash: ${cash:,.2f} | Position qty: {current_qty}")

    if signal.get("ready"):
        print(f"Fast MA: {signal['fast_ma']:.4f} | Slow MA: {signal['slow_ma']:.4f} | Close: {signal['last_close']:.4f}")
        print(f"Signal want_invested: {signal['want_invested']}")
    else:
        print(f"Signal not ready: {signal.get('reason')}")

    print(f"Plan: {plan}")
    print(f"Risk: would_execute={would_execute} allowed={allowed} ({risk_reason})")
    print(f"Execution: {execution.get('details', 'see log')} (executed={execution.get('executed')})")
    print(f"Log written: {log_path}")


if __name__ == "__main__":
    run()
