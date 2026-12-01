
from datetime import datetime, timedelta, timezone

import requests

CALENDAR_URL = "https://showmytrades.com/api/public/calendar/v1"
CURRENCIES = "USD,EUR,GBP,JPY,CHF,CAD,AUD,NZD"
PAUSE_BEFORE_MINUTES = 30
PAUSE_AFTER_MINUTES = 30


def get_news_block():
    """Block alerts if the calendar is unavailable or stale."""
    try:
        response = requests.get(
            CALENDAR_URL,
            params={
                "currency": CURRENCIES,
                "impact": "high",
                "days": 1
            },
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()

        server_time = payload.get("server_time")
        events = payload.get("events")

        if not server_time or not isinstance(events, list):
            return True, "Calendar response is incomplete"

        now = datetime.now(timezone.utc)

        if isinstance(server_time, (int, float)):
            calendar_time = datetime.fromtimestamp(
                server_time, timezone.utc
            )
        else:
            calendar_time = datetime.fromisoformat(
                str(server_time).replace("Z", "+00:00")
            )
            if calendar_time.tzinfo is None:
                calendar_time = calendar_time.replace(
                    tzinfo=timezone.utc
                )

        if abs((now - calendar_time).total_seconds()) > 3600:
            return True, "Economic calendar data is stale"

        for event in events:
            if str(event.get("impact", "")).lower() != "high":
                continue

            timestamp = event.get("ts")
            if not timestamp:
                continue

            event_time = datetime.fromtimestamp(
                float(timestamp), timezone.utc
            )

            start = event_time - timedelta(
                minutes=PAUSE_BEFORE_MINUTES
            )
            end = event_time + timedelta(
                minutes=PAUSE_AFTER_MINUTES
            )

            if start <= now <= end:
                title = event.get("title", "High-impact event")
                currency = event.get("currency", "unknown")
                return True, f"{title} ({currency})"

        return False, "No high-impact event in pause window"

    except Exception as error:
        return True, (
            f"Calendar unavailable ({type(error).__name__}); "
            "alerts blocked for safety"
        )
