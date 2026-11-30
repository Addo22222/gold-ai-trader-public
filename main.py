
import os
import logging
import requests

from strategy import analyze_timeframe

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("GOLD AI TRADER")

API_KEY = os.getenv("TWELVE_DATA_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

TIMEFRAMES = ["4h", "1h", "15min", "5min"]

BASE_URL = "https://api.twelvedata.com/time_series"


def get_candles(symbol, interval):
    response = requests.get(
        BASE_URL,
        params={
            "symbol": symbol,
            "interval": interval,
            "outputsize": 60,
            "apikey": API_KEY
        },
        timeout=30
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"{symbol} request failed: HTTP {response.status_code}"
        )

    data = response.json()

    if "values" not in data:
        raise RuntimeError(
            data.get("message", "No candle data returned")
        )

    return {
        candle["datetime"]: candle
        for candle in data["values"]
    }


def calculate_xaueur(gold, euro):
    common_times = sorted(set(gold) & set(euro))

    candles = []

    for timestamp in common_times:
        g = gold[timestamp]
        e = euro[timestamp]

        euro_open = float(e["open"])
        euro_high = float(e["high"])
        euro_low = float(e["low"])
        euro_close = float(e["close"])

        if min(
            euro_open,
            euro_high,
            euro_low,
            euro_close
        ) <= 0:
            continue

        gold_open = float(g["open"])
        gold_high = float(g["high"])
        gold_low = float(g["low"])
        gold_close = float(g["close"])

        candles.append({
            "datetime": timestamp,
            "open": gold_open / euro_open,
            "high": gold_high / euro_low,
            "low": gold_low / euro_high,
            "close": gold_close / euro_close
        })

    return candles


def send_telegram(message):
    url = (
        f"https://api.telegram.org/"
        f"bot{TELEGRAM_TOKEN}/sendMessage"
    )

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
    if not all([
        API_KEY,
        TELEGRAM_TOKEN,
        TELEGRAM_CHAT_ID
    ]):
        raise RuntimeError(
            "A required GitHub secret is missing."
        )

    lines = [
        "GOLD AI TRADER - MULTI-TIMEFRAME ANALYSIS",
        "",
        "Synthetic XAUEUR calculation",
        "Source: XAU/USD divided by EUR/USD.",
        "Not a direct XM price feed or trade signal."
    ]

    for timeframe in TIMEFRAMES:
        try:
            gold = get_candles("XAU/USD", timeframe)
            euro = get_candles("EUR/USD", timeframe)

            candles = calculate_xaueur(gold, euro)

            if len(candles) < 55:
                lines.append(
                    f"\nXAUEUR {timeframe}: "
                    "Not enough matching candles"
                )
                continue

            analysis = analyze_timeframe(candles)

            if not analysis.get("ready"):
                lines.append(
                    f"\nXAUEUR {timeframe}: "
                    "Analysis not ready"
                )
                continue

            latest = candles[-1]

            source_gold = gold[latest["datetime"]]
            source_euro = euro[latest["datetime"]]

            lines.extend([
                f"\n===== XAUEUR {timeframe} =====",
                (
                    "XAU/USD close: "
                    f"{float(source_gold['close']):.5f}"
                ),
                (
                    "EUR/USD close: "
                    f"{float(source_euro['close']):.5f}"
                ),
                (
                    "Estimated XAUEUR close: "
                    f"{latest['close']:.5f}"
                ),
                f"Candle time: {latest['datetime']}",
                f"Trend: {analysis['trend']}",
                f"BOS up: {analysis['bullish_bos']}",
                f"BOS down: {analysis['bearish_bos']}",
                f"Sweep up: {analysis['bullish_sweep']}",
                f"Sweep down: {analysis['bearish_sweep']}"
            ])

        except Exception as error:
            logger.warning(
                "XAUEUR %s analysis failed: %s",
                timeframe,
                error
            )

            lines.append(
                f"\nXAUEUR {timeframe}: DATA UNAVAILABLE"
            )

    lines.extend([
        "",
        "No entry, stop-loss or take-profit issued.",
        "Synthetic prices are estimates, not XM quotes.",
        "Verify all prices on XM MT5 before trading."
    ])

    send_telegram("\n".join(lines))

    logger.info(
        "Synthetic XAUEUR multi-timeframe analysis completed."
    )


if __name__ == "__main__":
    main()
