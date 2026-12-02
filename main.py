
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

STATE_FILE = Path("alert_state.json")

MAX_ALERTS_PER_DAY = 2
REQUEST_PAUSE_SECONDS = 8
CANDLE_LIMIT = 100

# Ghana uses UTC.
START_HOUR = 6
END_HOUR = 20

# XAUEUR must be the first alert.
INSTRUMENTS = ["XAUEUR", "XAUUSD"]


def utc_now():
    return datetime.now(timezone.utc)


def within_trading_hours():
    now = utc_now()

    return (
        now.weekday() < 5
        and START_HOUR <= now.hour < END_HOUR
    )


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
    today = utc_now().date().isoformat()

    try:
        state = json.loads(STATE_FILE.read_text())

        if (
            state.get("date") == today
            and isinstance(state.get("sent"), list)
        ):
            return state

    except (OSError, ValueError, TypeError):
        pass

    return {
        "date": today,
        "sent": []
    }


def save_state(state):
    STATE_FILE.write_text(
        json.dumps(state, indent=2)
    )


def already_sent(state, symbol):
    for item in state["sent"]:
        # Supports both the new and previous state formats.
        if item == symbol or str(item).startswith(symbol + ":"):
            return True

    return False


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
        "Risk: Check lot size and XM contract specifications.\n"
        f"Reason: {', '.join(signal['reasons'])}\n"
        "Timeframes: 4H + 1H trend; "
        "15M + 5M confirmation\n"
        f"Ghana time: {utc_now().strftime('%Y-%m-%d %H:%M')} GMT\n\n"
        "Confirm price and spread on XM MT5. "
        "XAUEUR is synthetic XAU/USD divided by EUR/USD, "
        "not a direct XM quote. Paper-test before risking money."
    )


def main():
    now = utc_now()

    if not within_trading_hours():
        log.info(
            "Outside Ghana trading window or weekend. "
            "No scan or Telegram alert."
        )
        return

    if not all((
        API_KEY,
        TELEGRAM_TOKEN,
        TELEGRAM_CHAT_ID
    )):
        raise RuntimeError(
            "A required GitHub Actions secret is missing."
        )

    state = load_state()

    if len(state["sent"]) >= MAX_ALERTS_PER_DAY:
        log.info("Daily alert limit already reached.")
        return

    cache = {}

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

    def get_instrument_candles(symbol, timeframe):
        if symbol == "XAUEUR":
            gold = get("XAU/USD", timeframe)
            euro = get("EUR/USD", timeframe)

            return make_synthetic_xaueur(gold, euro)

        return get("XAU/USD", timeframe)

    signals = []

    # XAUEUR is always evaluated first.
    for symbol in INSTRUMENTS:
        if already_sent(state, symbol):
            log.info("%s alert already sent today.", symbol)
            continue

        if len(state["sent"]) >= MAX_ALERTS_PER_DAY:
            break

        try:
            h4 = get_instrument_candles(symbol, "4h")
            h1 = get_instrument_candles(symbol, "1h")

            trend4 = trend_analysis(h4)["trend"]
            trend1 = trend_analysis(h1)["trend"]

            if (
                trend4 not in ("BULLISH", "BEARISH")
                or trend4 != trend1
            ):
                log.info(
                    "%s: no aligned 4H/1H trend.",
                    symbol
                )
                continue

            m15 = get_instrument_candles(symbol, "15min")
            m5 = get_instrument_candles(symbol, "5min")

            signal = build_signal(
                symbol,
                trend4,
                m15,
                m5
            )

            if signal:
                signals.append(signal)

                log.info(
                    "%s: complete %s setup found.",
                    symbol,
                    signal["direction"]
                )
            else:
                log.info(
                    "%s: no complete entry setup.",
                    symbol
                )

        except Exception as error:
            log.exception(
                "%s scan failed: %s",
                symbol,
                error
            )

    if not signals:
        log.info("No complete setup. No Telegram message sent.")
        return

    # Do not allow XAUUSD to be sent before XAUEUR.
    xaueur_sent = already_sent(state, "XAUEUR")

    xaueur_signal = next(
        (s for s in signals if s["symbol"] == "XAUEUR"),
        None
    )

    xauusd_signal = next(
        (s for s in signals if s["symbol"] == "XAUUSD"),
        None
    )

    # XAUEUR must be available or already sent today.
    if not xaueur_sent and not xaueur_signal:
        log.info(
            "XAUEUR compulsory setup not found. "
            "XAUUSD alert held back."
        )
        return

    news_block, news_reason = get_news_block()

    if news_block:
        log.warning(
            "Alerts blocked by news filter: %s",
            news_reason
        )
        return

    ordered_signals = []

    if xaueur_signal:
        ordered_signals.append(xaueur_signal)

    if xauusd_signal and (
        xaueur_sent or xaueur_signal is not None
    ):
        ordered_signals.append(xauusd_signal)

    sent_count = 0

    for signal in ordered_signals:
        if len(state["sent"]) >= MAX_ALERTS_PER_DAY:
            break

        symbol = signal["symbol"]

        if already_sent(state, symbol):
            continue

        send_telegram(format_signal(signal))

        state["sent"].append(symbol)
        save_state(state)
        sent_count += 1

        log.info("%s Telegram alert sent.", symbol)

    log.info(
        "Scan finished. Signals found: %s. "
        "Alerts sent: %s. API requests: %s.",
        len(signals),
        sent_count,
        len(cache)
    )


if __name__ == "__main__":
    main()
