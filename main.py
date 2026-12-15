import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from news_filter import get_news_block
from strategy import build_signal, trend_analysis

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("GOLD_AI_TRADER")

API_KEY = os.getenv("TWELVE_DATA_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

BASE_URL = "https://api.twelvedata.com/time_series"
STATE_FILE = Path("alert_state.json")

# Ghana time is UTC. Scan continuously during the full 06:00-19:59 window.
SCAN_START_HOUR = 6
SCAN_END_HOUR = 20
MAX_DAILY_ALERTS = 2
REQUEST_PAUSE_SECONDS = 8
CANDLE_LIMIT = 100

FOREX_PAIRS = [
    "EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF",
    "USD/CAD", "AUD/USD", "NZD/USD",
]

INTERVALS = ("4h", "1h", "15min", "5min")


def utc_now():
    return datetime.now(timezone.utc)


def trading_window_open(now=None):
    now = now or utc_now()
    return now.weekday() < 5 and SCAN_START_HOUR <= now.hour < SCAN_END_HOUR


def parse_timestamp(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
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
        raise RuntimeError(payload.get("message", "No candle values returned"))

    now = utc_now()
    candles = []
    for item in payload["values"]:
        candle = dict(item)
        candle["_time"] = parse_timestamp(item["datetime"])
        # Never use a candle that has not fully closed.
        if candle["_time"] + interval_delta(interval) <= now:
            candles.append(candle)

    candles.sort(key=lambda item: item["_time"])
    if len(candles) < 60:
        raise RuntimeError(f"Only {len(candles)} completed {interval} candles for {symbol}")
    return candles


def make_synthetic_xaueur(gold, euro):
    gold_by_time = {c["datetime"]: c for c in gold}
    euro_by_time = {c["datetime"]: c for c in euro}
    common = sorted(set(gold_by_time) & set(euro_by_time))
    output = []

    for stamp in common:
        g, e = gold_by_time[stamp], euro_by_time[stamp]
        go, gh, gl, gc = (float(g[k]) for k in ("open", "high", "low", "close"))
        eo, eh, el, ec = (float(e[k]) for k in ("open", "high", "low", "close"))
        if min(go, gh, gl, gc, eo, eh, el, ec) <= 0:
            continue
        output.append({
            "datetime": stamp,
            "_time": parse_timestamp(stamp),
            "open": go / eo,
            "high": gh / el,
            "low": gl / eh,
            "close": gc / ec,
        })

    if len(output) < 60:
        raise RuntimeError(f"Only {len(output)} matching synthetic XAUEUR candles")
    return output


def send_telegram(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={"chat_id": TELEGRAM_CHAT_ID, "text": message, "disable_web_page_preview": True},
        timeout=30,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError("Telegram did not confirm message delivery")


def load_state():
    today = utc_now().date().isoformat()
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if state.get("date") == today:
            # Migrate the previous sent_slots format without losing today's alerts.
            sent_symbols = state.get("sent_symbols", {})
            if isinstance(sent_symbols, dict):
                sent = list(sent_symbols.values())
            elif isinstance(sent_symbols, list):
                sent = sent_symbols
            else:
                sent = []
            for symbol in sent:
                if symbol and symbol not in state.get("sent_symbols_list", []):
                    state.setdefault("sent_symbols_list", []).append(symbol)
            state.setdefault("sent_symbols_list", [])
            state.setdefault("alerts_sent", len(state["sent_symbols_list"]))
            state["alerts_sent"] = max(state["alerts_sent"], len(state["sent_symbols_list"]))
            return state
    except (OSError, ValueError, TypeError):
        pass
    return {"date": today, "alerts_sent": 0, "sent_symbols_list": []}


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def get_signal_for_symbol(symbol, get_candles):
    h4 = get_candles(symbol, "4h")
    h1 = get_candles(symbol, "1h")
    trend4 = trend_analysis(h4)["trend"]
    trend1 = trend_analysis(h1)["trend"]

    if trend4 not in ("BULLISH", "BEARISH") or trend4 != trend1:
        log.info("%s rejected: 4H/1H trend not aligned.", symbol)
        return None

    m15 = get_candles(symbol, "15min")
    m5 = get_candles(symbol, "5min")
    signal = build_signal(symbol, trend4, m15, m5, trend4=trend4, trend1=trend1)
    if signal:
        log.info("%s candidate: %s score %s/10.", symbol, signal["direction"], signal["score"])
    else:
        log.info("%s rejected: no complete 15M/5M entry confirmation.", symbol)
    return signal


def format_signal(signal, alert_number):
    reasons = "\n".join(f"• {reason}" for reason in signal["reasons"])
    return (
        "GOLD AI TRADER — TRADE SETUP\n"
        "Analysis scanner only | Not financial advice\n\n"
        f"Daily alert: {alert_number} of {MAX_DAILY_ALERTS}\n"
        f"Symbol: {signal['symbol']}\n"
        f"Direction: {signal['direction']}\n"
        f"Entry: {signal['entry']:.5f}\n"
        f"Stop Loss: {signal['stop']:.5f}\n"
        f"TP1 (1R): {signal['tp1']:.5f}\n"
        f"TP2 (2R): {signal['tp2']:.5f}\n"
        f"TP3 (3R): {signal['tp3']:.5f}\n"
        f"Risk/reward to TP2: 1:{signal['rr_tp2']:.1f}\n"
        f"Setup quality score: {signal['score']}/10 (not win probability)\n\n"
        "ANALYSIS\n" + reasons + "\n\n"
        "Timeframes: 4H + 1H bias, 15M context, 5M trigger.\n"
        f"Ghana time (GMT): {utc_now().strftime('%Y-%m-%d %H:%M')}\n\n"
        "Confirm the live price, spread and contract size on XM MT5. "
        "XAUEUR is synthetically calculated from XAU/USD ÷ EUR/USD; "
        "it is not a direct XM quote. Demo-test before risking money."
    )


def main():
    now = utc_now()
    if not trading_window_open(now):
        log.info("Outside Ghana trading window (06:00-19:59) or weekend. No scan or Telegram alert.")
        return

    if not all((API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID)):
        raise RuntimeError("A required GitHub Actions secret is missing.")

    state = load_state()
    sent_symbols = state.setdefault("sent_symbols_list", [])
    state.setdefault("alerts_sent", len(sent_symbols))

    if state["alerts_sent"] >= MAX_DAILY_ALERTS:
        log.info("Daily limit reached (%d/%d). No further scan or alert.", state["alerts_sent"], MAX_DAILY_ALERTS)
        return

    # Scan XAUEUR and every eligible Forex pair on every run throughout the day.
    # XAUEUR remains compulsory and has first-alert priority; Forex candidates
    # are evaluated continuously but held until the XAUEUR alert has been sent.
    symbols_to_scan = ["XAUEUR"] + [s for s in FOREX_PAIRS if s not in sent_symbols]

    if not symbols_to_scan:
        log.info("No unsent symbols remain for today's alert allowance.")
        return

    cache = {}

    def get_candles(symbol, interval):
        key = (symbol, interval)
        if key not in cache:
            if cache:
                time.sleep(REQUEST_PAUSE_SECONDS)
            if symbol == "XAUEUR":
                gold = get_candles("XAU/USD", interval)
                euro = get_candles("EUR/USD", interval)
                cache[key] = make_synthetic_xaueur(gold, euro)
            else:
                cache[key] = fetch_candles(symbol, interval)
        return cache[key]

    candidates = []
    for symbol in symbols_to_scan:
        try:
            signal = get_signal_for_symbol(symbol, get_candles)
            if signal:
                candidates.append(signal)
        except Exception as error:
            log.exception("%s scan failed: %s", symbol, error)

    if not candidates:
        log.info("No qualifying setup found. Scanner will check again on the next 15-minute run.")
        return

    # XAUEUR is sent as alert one. Once it has been sent, the best qualifying
    # Forex setup is sent as alert two. Only one alert is sent per run.
    if "XAUEUR" not in sent_symbols:
        selected = next((item for item in candidates if item["symbol"] == "XAUEUR"), None)
        if selected is None:
            log.info("No XAUEUR setup yet. Forex alerts remain on hold because XAUEUR is compulsory.")
            return
    else:
        candidates.sort(
            key=lambda item: (item["score"], item.get("structure_strength", 0)),
            reverse=True,
        )
        selected = candidates[0]

    news_block, news_reason = get_news_block()
    if news_block:
        log.warning("Alert blocked by news protection: %s. Scanner will retry next run.", news_reason)
        return

    next_number = state["alerts_sent"] + 1
    send_telegram(format_signal(selected, next_number))
    sent_symbols.append(selected["symbol"])
    state["alerts_sent"] = next_number
    save_state(state)
    log.info(
        "Daily alert %d/%d sent for %s. Scanner will continue looking for the remaining setup.",
        next_number, MAX_DAILY_ALERTS, selected["symbol"]
    )


if __name__ == "__main__":
    main()
