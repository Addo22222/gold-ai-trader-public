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

# One 5-minute request per market symbol; higher timeframes are aggregated locally.
# Weekdays: 9 requests x 72 runs = 648 credits/day (below Basic's 800/day).
# Weekends: BTC/USD only, 72 requests/day. No automatic retries that consume credits.
MAX_DAILY_ALERTS = 2
REQUEST_PAUSE_SECONDS = 8.2
CANDLE_LIMIT = 5000
MAX_TRIGGER_AGE_MINUTES = 10
WEEKEND_BTC_COOLDOWN_MINUTES = 120

FOREX_PAIRS = [
    "EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF",
    "USD/CAD", "AUD/USD", "NZD/USD",
]
CRYPTO_PAIRS = ["BTC/USD"]
# XAU/USD is fetched once and reused to construct synthetic XAUEUR.
MARKET_DATA_SYMBOLS = ["XAU/USD"] + FOREX_PAIRS + CRYPTO_PAIRS


def utc_now():
    return datetime.now(timezone.utc)


def forex_market_day(now=None):
    now = now or utc_now()
    return now.weekday() < 5


def parse_timestamp(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def fetch_5m_candles(symbol):
    response = requests.get(
        BASE_URL,
        params={
            "symbol": symbol,
            "interval": "5min",
            "outputsize": CANDLE_LIMIT,
            "timezone": "UTC",
            "apikey": API_KEY,
        },
        timeout=40,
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
        if candle["_time"] + timedelta(minutes=5) <= now:
            candles.append(candle)

    candles.sort(key=lambda item: item["_time"])
    if len(candles) < 2400:
        raise RuntimeError(
            f"Only {len(candles)} completed 5M candles for {symbol}; "
            "not enough history to calculate a stable 4H EMA50"
        )
    return candles


def resample_candles(candles, interval_minutes, now=None):
    """Aggregate completed 5M OHLC candles into UTC-aligned higher timeframes."""
    now = now or utc_now()
    interval_seconds = interval_minutes * 60
    buckets = {}

    for candle in candles:
        stamp = candle["_time"]
        bucket_epoch = int(stamp.timestamp() // interval_seconds) * interval_seconds
        bucket_start = datetime.fromtimestamp(bucket_epoch, timezone.utc)
        if bucket_start + timedelta(minutes=interval_minutes) > now:
            continue
        key = bucket_start
        if key not in buckets:
            buckets[key] = {
                "datetime": bucket_start.strftime("%Y-%m-%d %H:%M:%S"),
                "_time": bucket_start,
                "open": float(candle["open"]),
                "high": float(candle["high"]),
                "low": float(candle["low"]),
                "close": float(candle["close"]),
            }
        else:
            bucket = buckets[key]
            bucket["high"] = max(bucket["high"], float(candle["high"]))
            bucket["low"] = min(bucket["low"], float(candle["low"]))
            bucket["close"] = float(candle["close"])

    return [buckets[key] for key in sorted(buckets)]


def make_synthetic_xaueur(gold, euro):
    gold_by_time = {c["_time"]: c for c in gold}
    euro_by_time = {c["_time"]: c for c in euro}
    common = sorted(set(gold_by_time) & set(euro_by_time))
    output = []

    for stamp in common:
        g, e = gold_by_time[stamp], euro_by_time[stamp]
        go, gh, gl, gc = (float(g[k]) for k in ("open", "high", "low", "close"))
        eo, eh, el, ec = (float(e[k]) for k in ("open", "high", "low", "close"))
        if min(go, gh, gl, gc, eo, eh, el, ec) <= 0:
            continue
        output.append({
            "datetime": stamp.strftime("%Y-%m-%d %H:%M:%S"),
            "_time": stamp,
            "open": go / eo,
            "high": gh / el,
            "low": gl / eh,
            "close": gc / ec,
        })

    if len(output) < 2400:
        raise RuntimeError(f"Only {len(output)} matching synthetic XAUEUR 5M candles")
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
            old_symbols = state.get("sent_symbols", {})
            if isinstance(old_symbols, dict):
                old_symbols = list(old_symbols.values())
            elif not isinstance(old_symbols, list):
                old_symbols = []
            sent = state.setdefault("sent_symbols_list", [])
            for symbol in old_symbols:
                if symbol and symbol not in sent:
                    sent.append(symbol)
            state.setdefault("alerts_sent", len(sent))
            state["alerts_sent"] = max(int(state["alerts_sent"]), len(sent))
            state.setdefault("last_alert_by_symbol", {})
            return state
    except (OSError, ValueError, TypeError):
        pass
    return {
        "date": today,
        "alerts_sent": 0,
        "sent_symbols_list": [],
        "last_alert_by_symbol": {},
    }


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def build_timeframe_cache(base_candles, now):
    return {
        "5min": base_candles,
        "15min": resample_candles(base_candles, 15, now),
        "1h": resample_candles(base_candles, 60, now),
        "4h": resample_candles(base_candles, 240, now),
    }


def get_signal_for_symbol(symbol, timeframe_cache, now):
    data = timeframe_cache
    h4, h1 = data["4h"], data["1h"]
    if len(h4) < 60 or len(h1) < 60:
        log.info("%s rejected: insufficient resampled 4H/1H history.", symbol)
        return None

    trend4 = trend_analysis(h4)["trend"]
    trend1 = trend_analysis(h1)["trend"]
    if trend4 not in ("BULLISH", "BEARISH"):
        log.info("%s rejected: 4H has no clear directional bias.", symbol)
        return None
    if trend1 not in (trend4, "NEUTRAL"):
        log.info("%s rejected: 1H trend actively opposes 4H.", symbol)
        return None

    signal = build_signal(
        symbol, trend4, data["15min"], data["5min"],
        trend4=trend4, trend1=trend1, now=now,
    )
    if signal:
        log.info(
            "%s fresh candidate: %s score %s/10; trigger candle %s UTC.",
            symbol, signal["direction"], signal["score"],
            signal["trigger_time"].strftime("%Y-%m-%d %H:%M"),
        )
    else:
        log.info("%s rejected: no fresh valid 15M/5M trigger.", symbol)
    return signal


def price_text(symbol, value):
    decimals = 2 if symbol == "BTC/USD" else 5
    return f"{value:,.{decimals}f}"


def format_signal(signal, alert_number):
    symbol = signal["symbol"]
    fmt = lambda value: price_text(symbol, value)
    reasons = "\n".join(f"• {reason}" for reason in signal["reasons"])
    trigger_close = signal["trigger_time"] + timedelta(minutes=5)
    sent_time = utc_now()
    return (
        "GOLD AI TRADER — FRESH TRADE SETUP\n"
        "Analysis scanner only | Not financial advice\n\n"
        f"Daily alert: {alert_number} of {MAX_DAILY_ALERTS}\n"
        f"Symbol: {symbol}\n"
        f"Direction: {signal['direction']}\n"
        f"Entry: {fmt(signal['entry'])}\n"
        f"Stop Loss: {fmt(signal['stop'])}\n"
        f"TP1 (1R): {fmt(signal['tp1'])}\n"
        f"TP2 (2R): {fmt(signal['tp2'])}\n"
        f"TP3 (3R): {fmt(signal['tp3'])}\n"
        f"Risk/reward to TP2: 1:{signal['rr_tp2']:.1f}\n"
        f"Setup quality score: {signal['score']}/10 (not win probability)\n\n"
        "TIMING\n"
        f"5M trigger candle closed (GMT): {trigger_close.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"Telegram alert generated (GMT): {sent_time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"Maximum entry deviation: {fmt(signal['max_entry_deviation'])} from entry\n\n"
        "ANALYSIS\n" + reasons + "\n\n"
        "Timeframes: 4H + 1H bias, 15M context, newest completed 5M trigger.\n"
        "Do not chase the price: skip if XM live price has moved beyond the stated "
        "maximum entry deviation or the setup has already reached TP1.\n"
        "Confirm live price, spread and contract size on XM MT5. "
        "XAUEUR is synthetically calculated from XAU/USD ÷ EUR/USD, not a direct XM quote. "
        "BTC/USD is scanned 24/7; confirm the exact BTCUSD instrument and trading hours "
        "with your broker. Demo-test before risking money."
    )


def main():
    now = utc_now()
    if not all((API_KEY, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID)):
        raise RuntimeError("A required GitHub Actions secret is missing.")

    state = load_state()
    sent_symbols = state.setdefault("sent_symbols_list", [])
    last_alert_by_symbol = state.setdefault("last_alert_by_symbol", {})
    if state["alerts_sent"] >= MAX_DAILY_ALERTS:
        log.info("Daily limit reached (%d/%d). No further alerts.", state["alerts_sent"], MAX_DAILY_ALERTS)
        return

    weekday = forex_market_day(now)
    if weekday:
        symbols_to_scan = ["XAUEUR"] + FOREX_PAIRS + CRYPTO_PAIRS
        fetch_symbols = MARKET_DATA_SYMBOLS
        log.info(
            "Weekday full-session scan: %s. One 5M request per source symbol; "
            "4H/1H/15M candles are aggregated locally.",
            ", ".join(symbols_to_scan),
        )
    else:
        symbols_to_scan = CRYPTO_PAIRS.copy()
        fetch_symbols = CRYPTO_PAIRS.copy()
        log.info("Weekend scan: BTC/USD only, available 24/7.")

    # Weekdays: reserve one of the two daily slots for synthetic XAUEUR.
    # The other slot is for the strongest valid Forex/BTC setup.
    if weekday:
        xaueur_sent = "XAUEUR" in sent_symbols
        other_sent = any(symbol != "XAUEUR" for symbol in sent_symbols)
        if xaueur_sent:
            symbols_to_scan = [s for s in symbols_to_scan if s != "XAUEUR" and s not in sent_symbols]
        elif other_sent:
            symbols_to_scan = ["XAUEUR"]
        else:
            symbols_to_scan = [s for s in symbols_to_scan if s not in sent_symbols]

    if not symbols_to_scan:
        log.info("No eligible instrument remains for the daily alert slots.")
        return

    # Fetch each required 5M series once. 8.2s spacing respects the Basic
    # plan's 8 API credits/minute; no extra 1H/4H/15M requests are made.
    raw_cache = {}
    for index, symbol in enumerate(fetch_symbols):
        try:
            if index:
                time.sleep(REQUEST_PAUSE_SECONDS)
            raw_cache[symbol] = fetch_5m_candles(symbol)
            log.info("Fetched %s: %d completed 5M candles.", symbol, len(raw_cache[symbol]))
        except Exception as error:
            log.warning("%s market-data fetch failed: %s", symbol, error)

    timeframe_cache = {}
    for symbol in symbols_to_scan:
        try:
            if symbol == "XAUEUR":
                if "XAU/USD" not in raw_cache or "EUR/USD" not in raw_cache:
                    log.warning("XAUEUR unavailable: XAU/USD or EUR/USD source candles missing.")
                    continue
                base = make_synthetic_xaueur(raw_cache["XAU/USD"], raw_cache["EUR/USD"])
            else:
                base = raw_cache.get(symbol)
                if base is None:
                    continue
            timeframe_cache[symbol] = build_timeframe_cache(base, utc_now())
        except Exception as error:
            log.exception("%s timeframe construction failed: %s", symbol, error)

    candidates = []
    for symbol in symbols_to_scan:
        if symbol not in timeframe_cache:
            continue
        try:
            signal = get_signal_for_symbol(symbol, timeframe_cache[symbol], utc_now())
            if signal:
                candidates.append(signal)
        except Exception as error:
            log.exception("%s strategy evaluation failed: %s", symbol, error)

    if not candidates:
        log.info("No fresh qualifying setup. Nothing is sent; next scan is in 20 minutes.")
        return

    if weekday:
        xaueur_sent = "XAUEUR" in sent_symbols
        if not xaueur_sent:
            gold_candidate = next((item for item in candidates if item["symbol"] == "XAUEUR"), None)
            if gold_candidate:
                selected = gold_candidate
            else:
                alternatives = [item for item in candidates if item["symbol"] != "XAUEUR"]
                if not alternatives:
                    log.info("Waiting for a valid XAUEUR setup to fill the reserved daily slot.")
                    return
                alternatives.sort(
                    key=lambda item: (item["score"], item.get("structure_strength", 0)),
                    reverse=True,
                )
                selected = alternatives[0]
        else:
            alternatives = [item for item in candidates if item["symbol"] != "XAUEUR"]
            if not alternatives:
                log.info("XAUEUR sent; waiting for the second independent quality setup.")
                return
            alternatives.sort(
                key=lambda item: (item["score"], item.get("structure_strength", 0)),
                reverse=True,
            )
            selected = alternatives[0]
    else:
        # BTC is the only weekend instrument, so allow a second distinct setup
        # after a two-hour cooldown instead of permanently excluding the symbol.
        eligible = []
        for item in candidates:
            last_sent = last_alert_by_symbol.get(item["symbol"])
            if last_sent:
                try:
                    last_time = parse_timestamp(last_sent)
                    if utc_now() - last_time < timedelta(minutes=WEEKEND_BTC_COOLDOWN_MINUTES):
                        continue
                except (ValueError, TypeError):
                    pass
            eligible.append(item)
        if not eligible:
            log.info("Weekend BTC setup is in its cooldown; waiting for a new opportunity.")
            return
        eligible.sort(
            key=lambda item: (item["score"], item.get("structure_strength", 0)),
            reverse=True,
        )
        selected = eligible[0]

    # Re-check freshness immediately before Telegram delivery.
    trigger_close = selected["trigger_time"] + timedelta(minutes=5)
    age = utc_now() - trigger_close
    if age < timedelta(0) or age > timedelta(minutes=MAX_TRIGGER_AGE_MINUTES):
        log.warning("Selected %s setup expired before delivery; discarding it.", selected["symbol"])
        return

    news_block, news_reason = get_news_block(selected["symbol"])
    if news_block:
        log.warning(
            "%s alert blocked by relevant high-impact news protection: %s. Will retry next run.",
            selected["symbol"], news_reason
        )
        return

    next_number = state["alerts_sent"] + 1
    send_telegram(format_signal(selected, next_number))
    sent_symbols.append(selected["symbol"])
    state["alerts_sent"] = next_number
    state["last_alert_by_symbol"][selected["symbol"]] = utc_now().isoformat()
    save_state(state)
    log.info(
        "Daily alert %d/%d sent for %s. Trigger closed %s UTC.",
        next_number, MAX_DAILY_ALERTS, selected["symbol"],
        trigger_close.strftime("%Y-%m-%d %H:%M:%S"),
    )


if __name__ == "__main__":
    main()
