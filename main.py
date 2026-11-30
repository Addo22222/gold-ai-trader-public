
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
            "interval": "outputsize": 60,
            "timezone": "UTC",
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

        eo = float(e["open"])
        eh = float(e["high"])
        el = float(e["low"])
        ec = float(e["close"])

        if min(eo, eh, el, ec) <= 0:
            continue

        go = float(g["open"])
        gh = float(g["high"])
        gl = float(g["low"])
        gc = float(g["close"])

        candles.append({
            "datetime": timestamp,
            "open": go / eo,
            "high": gh / el,
            "low": gl / eh,
            "close": gc / ec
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
        "GOLD AI TRADER - DATA DIAGNOSTIC",
        "Synthetic XAUEUR: XAU/USD divided by EUR/USD",
        "Diagnostic only - NOT a trade signal."
    ]

    for timeframe in TIMEFRAMES:
        try:
            gold = get_candles("XAU/USD", timeframe)
            euro = get_candles("EUR/USD", timeframe)

            gold_times = sorted(gold)
            euro_times = sorted(euro)

            candles = calculate_xaueur(gold, euro)

            lines.extend([
                f"\n===== {timeframe} =====",
                f"Gold candles received: {len(gold)}",
                f"Euro candles received: {len(euro)}",
                f"Gold oldest: {gold_times[0]}",
                f"Gold newest: {gold_times[-1]}",
                f"Euro oldest: {euro_times[0]}",
                f"Euro newest: {euro_times[-1]}",
                f"Matching candles: {len(candles)}"
            ])

            if candles:
                gold_closes = {
                    gold[c["datetime"]]["close"]
                    for c in candles
                }

                euro_closes = {
                    euro[c["datetime"]]["close"]
                    for c in candles
                }

                latest = candles[-1]
                timestamp = latest["datetime"]

                lines.extend([
                    f"Unique gold closes: {len(gold_closes)}",
                    f"Unique euro closes: {len(euro_closes)}",
                    f"Latest matched time: {timestamp}",
                    f"Latest XAU/USD: {gold[timestamp]['close']}",
                    f"Latest EUR/USD: {euro[timestamp]['close']}",
                    f"Estimated XAUEUR: {latest['close']:.5f}"
                ])

            if len(candles) >= 55:
                analysis = analyze_timeframe(candles)
                lines.append(
                    f"Trend check: {analysis.get('trend', 'Unavailable')}"
                )
            else:
                lines.append("Trend check: Not enough matching candles")

        except Exception as error:
            logger.warning(
                "%s diagnostic failed: %s",
                timeframe,
                error
            )
            lines.append(
                f"\n{timeframe}: DATA ERROR - {type(error).__name__}"
            )

    lines.extend([
        "",
        "This report checks data quality only.",
        "Do not use estimated prices for live trades."
    ])

    send_telegram("\n".join(lines))


if __name__ == "__main__":
    main()
