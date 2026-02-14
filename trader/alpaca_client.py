from alpaca.trading.client import TradingClient
from alpaca.data.historical import StockHistoricalDataClient
from .config import Settings

def create_clients():
    settings = Settings()

    trading = TradingClient(
        settings.alpaca_key,
        settings.alpaca_secret,
        paper=True
    )

    data = StockHistoricalDataClient(
        settings.alpaca_key,
        settings.alpaca_secret
    )

    return trading, data
