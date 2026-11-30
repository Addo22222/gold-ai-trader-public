
import os
import logging
import requests

from strategy import analyze_timeframe

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("GOLD AI TRADER")

API_KEY = os.getenv("TWELVE_DATA_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

TEST_SYMBOLS = ["EUR/USD", "XAU/EUR"]
TIMEFRAMES = ["4h", "1h", "15min", "5min"]


def get_candles(symbol, interval, outputsize=60):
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
        raise RuntimeError(
            data.get("message", "No candle data returned")
        )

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
        "GOLD AI TRADER - MULTI-TIMEFRAME TEST",
        "",
        "Trend analysis only. NOT a trade signal."
    ]

    for symbol in TEST_SYMBOLS:
        lines.append(f"\n===== {symbol} =====")
        results = {}

        for timeframe in TIMEFRAMES:
            try:
                candles = get_candles(symbol, timeframe)
                analysis = analyze_timeframe(candles)

                if not analysis.get("ready"):
                    lines.append(
                        f"{timeframe}: Not enough candles"
                    )
                    continue

                results[timeframe] = analysis

                lines.append(
                    f"{timeframe}: {analysis['trend']}"
                    f" | BOS up: {analysis['bullish_bos']}"
                    f" | BOS down: {analysis['bearish_bos']}"
                    f" | Sweep up: {analysis['bullish_sweep']}"
                    f" | Sweep down: {analysis['bearish_sweep']}"
                )

            except Exception as error:
                logger.warning(
                    "%s %s failed: %s",
                    symbol,
                    timeframe,
                    error
                )
                lines.append(
                    f"{timeframe}: DATA UNAVAILABLE ({error})"
                )

        if all(tf in results for tf in TIMEFRAMES):
            trends = [
                results[tf]["trend"]
                for tf in TIMEFRAMES
            ]

            if all(t == "BULLISH" for t in trends):
                alignment = "ALL FOUR TIMEFRAMES BULLISH"
            elif all(t == "BEARISH" for t in trends):
                alignment = "ALL FOUR TIMEFRAMES BEARISH"
            else:
                alignment = "MIXED / NO FULL ALIGNMENT"

            lines.append(
                f"\nMulti-timeframe alignment: {alignment}"
            )

    lines.extend([
        "",
        "No entry, stop-loss or take-profit issued.",
        "Data source: Twelve Data, not a direct XM price feed.",
        "Verify prices on XM MT5 before trading."
    ])

    send_telegram("\n".join(lines))
    logger.info("Multi-timeframe test completed.")


if __name__ == "__main__":
    main()
