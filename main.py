
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from news_filter import get_news_block
from strategy import build_signal, trend_analysis

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger("GOLD_AI_TRADER")

API_KEY = os.getenv("TWELVE_DATA_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

BASE_URL = "https://api.twelvedata.com/time_series"

TIMEFRAMES = ("4h", "1h", "15min", "5min")

FX_PAIRS = (
    "EUR/USD",
    "GBP/USD",
    "USD/JPY",
    "USD/CHF",
    "USD/CAD",
    "AUD/USD",
    "NZD/USD",
)

STATE_FILE = Path("alert_state.json")
MAX_ALERTS_PER_UTC_DAY = 2
REQUEST_PAUSE_SECONDS = 8
CANDLE_LIMIT = 100


def utc_now():
    return datetime.now(timezone.utc)


def parse_timestamp(value):
    parsed = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)


def interval_delta(interval):
    return {
        "5min": timedelta(minutes=5),
        "15min": timedelta(minutes=15),
        "1h": timedelta(hours=1),
        "4h": timedelta(hours=4),
    }[interval]


def fetch_candles(symbol, interval):
    response = requests.get(
        BASE_URL,
        params={
            "symbol": symbol,
            "interval": interval,
            "outputsize": CANDLE_LIMIT,
            "timezone": "UTC",
            "apikey": API_KEY,
        },
        timeout=30,
    )

    response.raise_for_status()
    payload = response.json()

    if "values" not in payload:
        raise RuntimeError(
            payload.get("message", "No candle values returned")
        )

    now = utc_now()
    candles = []

    for item in payload["values"]:
        candle = dict(item)
        candle["_time"] = parse_timestamp(item["datetime"])

        # Ignore candles that have not closed yet.
        if candle["_time"] + interval_delta(interval) <= now:
            candles.append(candle)

    candles.sort(key=lambda item: item["_time"])

    if len(candles) < 60:
        raise RuntimeError(
            f"Only {len(candles)} completed {interval} "
            f"candles for {symbol}"
        )

    return candles


def make_synthetic_xaueur(gold, euro):
    gold_by_time = {
        c["datetime"]: c for c in gold
    }

    euro_by_time = {
        c["datetime"]: c for c in euro
    }

    common = sorted(
        set(gold_by_time) & set(euro_by_time)
    )

    output = []

    for stamp in common:
        g = gold_by_time[stamp]
        e = euro_by_time[stamp]

        eo, eh, el, ec = (
            float(e[k])
            for k in ("open", "high", "low", "close")
        )

        if min(eo, eh, el, ec) <= 0:
            continue

        go, gh, gl, gc = (
            float(g[k])
            for k in ("open", "high", "low", "close")
        )

        output.append({
            "datetime": stamp,
            "_time": parse_timestamp(stamp),
            "open": go / eo,
            "high": gh / el,
            "low": gl / eh,
            "close": gc / ec,
        })

    if len(output) < 60:
        raise RuntimeError(
            f"Only {len(output)} matching synthetic XAUEUR candles"
        )

    return output


def send_telegram(message):
    url = (
        f"https://api.telegram.org/"
        f"bot{TELEGRAM_TOKEN}/sendMessage"
    )

    response = requests.post(
        url,
        json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "disable_web_page_preview": True,
        },
        timeout=30,
    )

    response.raise_for_status()


def load_state():
    try:
        state = json.loads(STATE_FILE.read_text())

        if state.get("date") == utc_now().date().isoformat():
            return state

    except (OSError, ValueError, TypeError):
        pass

    return {
        "date": utc_now().date().isoformat(),
        "sent": []
    }


def save_state(state):
    STATE_FILE.write_text(
        json.dumps(state, indent=2)
    )


def format_signal(signal):
    return (
        "GOLD AI TRADER - SETUP ALERT\n"
        "Alert-only scanner | Not financial advice\n\n"
        f"Symbol: {signal['symbol']}\n"
        f"Direction: {signal['direction']}\n"
        f"Entry area: {signal['entry']:.5f}\n"
        f"Stop loss: {signal['stop']:.5f}\n"
        f"TP1 (1R): {signal['tp1']:.5f}\n"
        f"TP2 (2R): {signal['tp2']:.5f}\n"
        f"TP3 (3R): {signal['tp3']:.5f}\n"
        "Risk: Not calculated. Check lot size, "
        "account balance and XM contract specifications.\n"
        f"Reason: {', '.join(signal['reasons'])}\n"
        "Timeframes: 4H + 1H trend; "
        "15M + 5M confirmation\n"
        f"UTC: {utc_now().strftime('%Y-%m-%d %H:%M')}\n\n"
        "Confirm price and spread on XM MT5. "
        "XAUEUR is synthetic XAU/USD divided by EUR/USD, "
        "not an XM quote. Paper-test before risking money."
    )


def main():
    if not all((
        API_KEY,
        TELEGRAM_TOKEN,
        TELEGRAM_CHAT_ID
    )):
        raise RuntimeError(
            "A required GitHub Actions secret is missing."
        )

    state = load_state()

    if len(state["sent"]) >= MAX_ALERTS_PER_UTC_DAY:
        log.info("Daily alert limit already reached.")
        return

    cache = {}
    errors = []

    def get(symbol, timeframe):
        key = (symbol, timeframe)

        if key not in cache:
            if cache:
                time.sleep(REQUEST_PAUSE_SECONDS)

            cache[key] = fetch_candles(
                symbol,
                timeframe
            )

        return cache[key]

    candidates = []
    instruments = list(FX_PAIRS) + ["XAU/EUR"]

    # First scan 4H and 1H trends.
    for symbol in instruments:
        try:
            if symbol == "XAU/EUR":
                h4 = make_synthetic_xaueur(
                    get("XAU/USD", "4h"),
                    get("EUR/USD", "4h")
                )

                h1 = make_synthetic_xaueur(
                    get("XAU/USD", "1h"),
                    get("EUR/USD", "1h")
                )

            else:
                h4 = get(symbol, "4h")
                h1 = get(symbol, "1h")

            a4 = trend_analysis(h4)
            a1 = trend_analysis(h1)

            if (
                a4["trend"] in ("BULLISH", "BEARISH")
                and a4["trend"] == a1["trend"]
            ):
                candidates.append((
                    symbol,
                    a4["trend"],
                    a4["score"] + a1["score"]
                ))

        except Exception as error:
            log.warning(
                "%s higher-timeframe scan skipped: %s",
                symbol,
                error
            )

            errors.append(
                f"{symbol}: {type(error).__name__}"
            )

    candidates.sort(
        key=lambda item: item[2],
        reverse=True
    )

    shortlist = candidates[:2]

    if not shortlist:
        log.info(
            "No aligned 4H/1H candidates. "
            "No Telegram message sent."
        )
        save_state(state)
        return

    signals = []

    # Confirm the two strongest candidates on 15M and 5M.
    for symbol, direction, _score in shortlist:
        try:
            if symbol == "XAU/EUR":
                m15 = make_synthetic_xaueur(
                    get("XAU/USD", "15min"),
                    get("EUR/USD", "15min")
                )

                m5 = make_synthetic_xaueur(
                    get("XAU/USD", "5min"),
                    get("EUR/USD", "5min")
                )

            else:
                m15 = get(symbol, "15min")
                m5 = get(symbol, "5min")

            signal = build_signal(
                symbol,
                direction,
                m15,
                m5
            )

            if signal:
                signals.append(signal)

        except Exception as error:
            log.warning(
                "%s lower-timeframe scan skipped: %s",
                symbol,
                error
            )

            errors.append(
                f"{symbol}: {type(error).__name__}"
            )

    if not signals:
        log.info(
            "No complete setup. No Telegram message sent."
        )
        save_state(state)
        return

    # If the calendar fails or is stale, alerts are blocked.
    news_block, news_reason = get_news_block()

    if news_block:
        log.warning(
            "Alerts blocked by news filter: %s",
            news_reason
        )
        return

    for signal in signals:
        if len(state["sent"]) >= MAX_ALERTS_PER_UTC_DAY:
            break

        unique_key = (
            f"{signal['symbol']}:"
            f"{signal['direction']}:"
            f"{utc_now().date().isoformat()}"
        )

        if unique_key in state["sent"]:
            continue

        send_telegram(format_signal(signal))

        state["sent"].append(unique_key)
        save_state(state)

    log.info(
        "Scan finished. API candle requests: %s. Errors: %s",
        len(cache),
        errors
    )


if __name__ == "__main__":
    main()
