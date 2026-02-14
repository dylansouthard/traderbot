import os
import json
from dotenv import load_dotenv

load_dotenv()

class Settings:
    def __init__(self, config_path="config.json"):
        with open(config_path, "r") as f:
            cfg = json.load(f)

        # Secrets (from .env)
        self.alpaca_key = os.getenv("ALPACA_PAPER_KEY")
        self.alpaca_secret = os.getenv("ALPACA_PAPER_SECRET")
        self.base_url = os.getenv("ALPACA_BASE_URL")

        if not self.alpaca_key or not self.alpaca_secret:
            raise ValueError("Missing Alpaca API keys in .env")

        # Config values
        self.symbols = cfg["trading"]["symbols"]
        self.cadence = cfg["trading"]["cadence"]

        self.max_position_pct = cfg["risk"]["max_position_pct"]
        self.max_total_exposure_pct = cfg["risk"]["max_total_exposure_pct"]
        self.max_daily_loss_pct = cfg["risk"]["max_daily_loss_pct"]
        self.max_trades_per_day = cfg["risk"]["max_trades_per_day"]

        self.timeframe = cfg["data"]["timeframe"]
        self.lookback_bars = cfg["data"]["lookback_bars"]
