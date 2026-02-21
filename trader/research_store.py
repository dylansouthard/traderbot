import json
import os
from datetime import datetime, timezone


def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def symbol_path(data_dir: str, symbol: str) -> str:
    return os.path.join(data_dir, f"{symbol.upper()}.json")


def _normalize_point(point: dict) -> dict | None:
    ts = str(point.get("timestamp", "")).strip()
    if not ts:
        return None
    try:
        price = float(point.get("price"))
    except Exception:
        return None
    return {"timestamp": ts, "price": price}


def load_symbol_points(data_dir: str, symbol: str) -> list[dict]:
    path = symbol_path(data_dir, symbol)
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if isinstance(raw, dict):
        raw_points = raw.get("bars", [])
    elif isinstance(raw, list):
        raw_points = raw
    else:
        raw_points = []

    points: list[dict] = []
    for p in raw_points:
        if isinstance(p, dict):
            n = _normalize_point(p)
            if n is not None:
                points.append(n)

    points.sort(key=lambda p: p["timestamp"])
    return points


def save_symbol_points(data_dir: str, symbol: str, points: list[dict], timeframe: str) -> str:
    ensure_dir(data_dir)
    path = symbol_path(data_dir, symbol)
    payload = {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "bars": points
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return path


def merge_points(existing: list[dict], additions: list[dict], max_points: int) -> list[dict]:
    merged_by_ts: dict[str, dict] = {}
    for point in existing:
        n = _normalize_point(point) if isinstance(point, dict) else None
        if n is not None:
            merged_by_ts[n["timestamp"]] = n
    for point in additions:
        n = _normalize_point(point) if isinstance(point, dict) else None
        if n is not None:
            merged_by_ts[n["timestamp"]] = n

    merged = [merged_by_ts[k] for k in sorted(merged_by_ts.keys())]
    if len(merged) > max_points:
        merged = merged[-max_points:]
    return merged


def read_symbol_tail(data_dir: str, symbol: str, bars: int) -> list[dict]:
    points = load_symbol_points(data_dir, symbol)
    if bars <= 0:
        return []
    return points[-bars:]
