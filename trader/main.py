from trader.alpaca_client import create_clients

def main():
    trading, data = create_clients()

    account = trading.get_account()
    print("Account status:", account.status)
    print("Cash:", account.cash)

if __name__ == "__main__":
    main()
