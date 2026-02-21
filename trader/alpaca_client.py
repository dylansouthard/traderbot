from alpaca.trading.client import TradingClient
from alpaca.data.historical import StockHistoricalDataClient
from .config import Settings


def create_clients(key_id: str, secret_key: str):
    trading = TradingClient(key_id, secret_key, paper=True)
    data = StockHistoricalDataClient(key_id, secret_key)
    return trading, data

