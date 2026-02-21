import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone

@dataclass
class BotState:
    last_trade_iso: str | None = None
    trades_today: int = 0
    trades_today_date: str | None = None

def load_state(path:str) -> BotState:
    if not os.path.exists(path):
        return BotState()
    
    with open(path, "r") as f:
        raw = json.load(f)
    
    return BotState(
        last_trade_iso=raw.get("last_trade_iso"),
        trades_today=raw.get("trades_today"),
        trades_today_date=raw.get("trades_today_date")
    )

def save_state(path:str, state:BotState) -> None:
    with open(path, "w") as f:
        json.dump({
            "last_trade_iso":state.last_trade_iso,
            "trades_today":state.trades_today,
            "trades_today_date":state.trades_today_date
        }, f, indent=2)

def utc_now() -> datetime:
    return datetime.now(timezone.utc)

def utc_date_str(dt: datetime) -> str:
    return dt.date().isoformat()
