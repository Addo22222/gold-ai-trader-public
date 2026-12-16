from datetime import datetime, timedelta, timezone

import requests

CALENDAR_URL = "https://showmytrades.com/api/public/calendar/v1"
DEFAULT_CURRENCIES = "USD,EUR,GBP,JPY,CHF,CAD,AUD,NZD"
KNOWN_CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}
PAUSE_BEFORE_MINUTES = 30
PAUSE_AFTER_MINUTES = 30
MAX_CALENDAR_AGE_SECONDS = 3600


def currencies_for_symbol(symbol):
    """Only apply calendar events relevant to the instrument being scanned."""
    if symbol == "XAUEUR":
        return "USD,EUR"
    parts = str(symbol or "").upper().split("/")
    relevant = [part for part in parts if part in KNOWN_CURRENCIES]
    return ",".join(relevant) if relevant else DEFAULT_CURRENCIES


def get_news_block(symbol=None):
    """Fail closed if relevant high-impact calendar data is unavailable or stale."""
    try:
        response = requests.get(
            CALENDAR_URL,
            params={
                "currency": currencies_for_symbol(symbol),
                "impact": "high",
                "days": 1,
            },
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()

        server_time = payload.get("server_time")
        events = payload.get("events")
        if not server_time or not isinstance(events, list):
            return True, "Economic calendar response is incomplete"

        now = datetime.now(timezone.utc)
        if isinstance(server_time, (int, float)):
            calendar_time = datetime.fromtimestamp(server_time, timezone.utc)
        else:
            calendar_time = datetime.fromisoformat(str(server_time).replace("Z", "+00:00"))
            if calendar_time.tzinfo is None:
                calendar_time = calendar_time.replace(tzinfo=timezone.utc)

        if abs((now - calendar_time).total_seconds()) > MAX_CALENDAR_AGE_SECONDS:
            return True, "Economic calendar data is stale"

        relevant = set(currencies_for_symbol(symbol).split(","))
        for event in events:
            currency = str(event.get("currency", "")).upper()
            if str(event.get("impact", "")).lower() != "high" or currency not in relevant:
                continue
            timestamp = event.get("ts")
            if timestamp is None:
                continue
            event_time = datetime.fromtimestamp(float(timestamp), timezone.utc)
            start = event_time - timedelta(minutes=PAUSE_BEFORE_MINUTES)
            end = event_time + timedelta(minutes=PAUSE_AFTER_MINUTES)
            if start <= now <= end:
                title = event.get("title", "High-impact event")
                return True, f"{title} ({currency})"

        return False, "No relevant high-impact event in the 30-minute protection window"
    except Exception as error:
        return True, (
            f"Calendar unavailable ({type(error).__name__}); "
            "alerts blocked for safety"
        )
