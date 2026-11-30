
import os
import requests

API_KEY = os.getenv("TWELVE_DATA_API_KEY")
TOKEN = os.getenv("TELEGRAM_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")


def check_symbol(symbol):
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": symbol,
            "interval": "5min",
            "outputsize": 5,
            "apikey": API_KEY
        },
        timeout=30
    )

    data = response.json()

    if "values" in data:
        return f"{symbol}: SUCCESS - price data received"

    return f"{symbol}: UNAVAILABLE - {data.get('message', 'Unknown error')}"


def main():
    if not all([API_KEY, TOKEN, CHAT_ID]):
        raise RuntimeError("A required GitHub secret is missing.")

    results = [
        "GOLD AI TRADER - SYMBOL ACCESS TEST",
        check_symbol("XAU/USD"),
        check_symbol("EUR/USD"),
        "",
        "Test only. No trading signals."
    ]

    requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={
            "chat_id": CHAT_ID,
            "text": "\n".join(results)
        },
        timeout=30
    ).raise_for_status()


if __name__ == "__main__":
    main()
