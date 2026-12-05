from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
import icalendar
import recurring_ical_events

from ..config import CalendarFeed
from ..model import Event


def _to_local(value: date | datetime, tz: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        # Floating (naive) times are wall-clock times in the display zone.
        return value.replace(tzinfo=tz) if value.tzinfo is None else value.astimezone(tz)
    return datetime.combine(value, time.min, tzinfo=tz)


def parse_events(
    ics_text: str, start: datetime, end: datetime, tz: ZoneInfo, calendar_name: str = ""
) -> list[Event]:
    """Return events overlapping [start, end), with recurrences expanded."""
    calendar = icalendar.Calendar.from_ical(ics_text)
    events: list[Event] = []
    for item in recurring_ical_events.of(calendar).between(start, end):
        if str(item.get("STATUS", "")).upper() == "CANCELLED":
            continue
        raw_start = item["DTSTART"].dt
        all_day = not isinstance(raw_start, datetime)
        ev_start = _to_local(raw_start, tz)
        if "DTEND" in item:
            ev_end = _to_local(item["DTEND"].dt, tz)
        elif "DURATION" in item:
            ev_end = ev_start + item["DURATION"].dt
        else:
            ev_end = ev_start + (timedelta(days=1) if all_day else timedelta(0))
        events.append(
            Event(
                title=str(item.get("SUMMARY", "")).strip() or "(busy)",
                start=ev_start,
                end=ev_end,
                all_day=all_day,
                location=str(item.get("LOCATION", "")).strip(),
                calendar=calendar_name,
            )
        )
    return events


def fetch_feed(
    feed: CalendarFeed, start: datetime, end: datetime, tz: ZoneInfo, client: httpx.Client
) -> list[Event]:
    response = client.get(feed.url, follow_redirects=True)
    response.raise_for_status()
    return parse_events(response.text, start, end, tz, feed.name)


def merge(events_per_feed: list[list[Event]]) -> list[Event]:
    """Combine feeds in priority order. An invite that appears in several calendars
    (same title, start and end) is kept once, from the first calendar listed."""
    seen: set[tuple] = set()
    merged: list[Event] = []
    for events in events_per_feed:
        fresh = []
        for event in events:
            key = (event.title, event.start, event.end, event.all_day)
            if key not in seen:
                fresh.append((key, event))
        # Add keys after the pass so repeats inside one calendar are all kept.
        seen.update(key for key, _ in fresh)
        merged.extend(event for _, event in fresh)
    return sorted(merged, key=lambda e: (e.start, e.end, e.title))
