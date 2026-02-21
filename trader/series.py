import json
import os
from datetime import datetime, timezone


def load_series(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, "r") as f:
        return json.load(f)


def save_series(path: str, series: list[dict]) -> None:
    with open(path, "w") as f:
        json.dump(series, f, indent=2)


def load_symbol_series(path: str) -> dict[str, list[dict]]:
    if not os.path.exists(path):
        return {}
    with open(path, "r") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        return {}
    return {
        str(symbol): points if isinstance(points, list) else []
        for symbol, points in raw.items()
    }


def save_symbol_series(path: str, symbol_series: dict[str, list[dict]]) -> None:
    with open(path, "w") as f:
        json.dump(symbol_series, f, indent=2)


def append_point(series: list[dict], ts: datetime, price: float, max_points: int) -> list[dict]:
    series.append({
        "timestamp": ts.astimezone(timezone.utc).isoformat(),
        "price": float(price)
    })
    if len(series) > max_points:
        series = series[-max_points:]
    return series


def prices_only(series: list[dict]) -> list[float]:
    return [float(p["price"]) for p in series]
