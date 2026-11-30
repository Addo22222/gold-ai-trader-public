
import os
import logging
import requests

from strategy import analyze_timeframe

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("GOLD AI TRADER")

API_KEY = os.getenv("TWELVE_DATA_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# Controlled test: one forex pair and XAUEUR
TEST_SYMBOLS = ["EUR/USD", "XAU/EUR"]


def get_candles(symbol, interval="5min", outputsize=60):
    url = "https://api.twelvedata.com/time_series"

    response = requests.get(
        url,
        params={
            "symbol": symbol,
            "interval": interval,
            "outputsize": outputsize,
            "apikey": API_KEY
        },
        timeout=30
    )
    response.raise_for_status()
    data = response.json()

    if "values" not in data:
        message = data.get("message", "No candle data returned")
        raise RuntimeError(f"{symbol}: {message}")

    # Oldest candle first
    return list(reversed(data["values"]))


def send_telegram(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"

    response = requests.post(
        url,
        json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message
        },
        timeout=30
    )
    response.raise_for_status()


def main():
    if not all([API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID]):
        raise RuntimeError("One or more GitHub secrets are missing.")

    lines = [
        "GOLD AI TRADER - PRICE DATA TEST",
        "",
        "5-minute candle check (not a trade signal):"
    ]

    for symbol in TEST_SYMBOLS:
        try:
            candles = get_candles(symbol)
            analysis = analyze_timeframe(candles)

            if not analysis.get("ready"):
                lines.append(f"\n{symbol}: Not enough candles to analyse.")
                continue

            latest = candles[-1]

            lines.append(
                f"\n{symbol}"
                f"\nLatest candle: {latest.get('datetime', 'unknown time')}"
                f"\nClose: {float(latest['close']):.5f}"
                f"\n5m trend: {analysis['trend']}"
                f"\nBullish BOS: {'Yes' if analysis['bullish_bos'] else 'No'}"
                f"\nBearish BOS: {'Yes' if analysis['bearish_bos'] else 'No'}"
                f"\nBullish liquidity sweep: {'Yes' if analysis['bullish_sweep'] else 'No'}"
                f"\nBearish liquidity sweep: {'Yes' if analysis['bearish_sweep'] else 'No'}"
            )

        except Exception as error:
            logger.warning("Could not analyse %s: %s", symbol, error)
            lines.append(f"\n{symbol}: DATA UNAVAILABLE - {error}")

    lines.extend([
        "",
        "Test only. No buy/sell signal or trade instruction generated.",
        "Prices are from Twelve Data, not a direct XM feed."
    ])

    send_telegram("\n".join(lines))
    logger.info("Controlled price-data test completed.")


if __name__ == "__main__":
    main()
