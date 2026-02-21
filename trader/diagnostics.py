from alpaca.data.requests import StockLatestTradeRequest, StockLatestQuoteRequest

def fetch_latest_trade(data_client, symbol: str):
    req = StockLatestTradeRequest(symbol_or_symbols=symbol)
    trades = data_client.get_stock_latest_trade(req)
    return trades.get(symbol)

def fetch_latest_quote(data_client, symbol: str):
    req = StockLatestQuoteRequest(symbol_or_symbols=symbol)
    quotes = data_client.get_stock_latest_quote(req)
    return quotes.get(symbol)
