"""Turn fetched data into the values the template shows."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from .model import Commute, DayForecast, Event, Outfit, Weather
from .sources.commute import is_physical


def fmt_time(value: datetime, clock_24h: bool) -> str:
    if clock_24h:
        return f"{value.hour:02d}:{value.minute:02d}"
    hour = value.hour % 12 or 12
    return f"{hour}:{value.minute:02d}"


def fmt_ampm(value: datetime, clock_24h: bool) -> str:
    return "" if clock_24h else ("am" if value.hour < 12 else "pm")


def fmt_date(value: datetime) -> str:
    return f"{value.strftime('%A')}, {value.strftime('%B')} {value.day}"


MAX_ROWS = 7  # what fits on the panel under the brief, weather and commute
MAX_DAY_ROWS = 12  # the tomorrow view has the whole panel
WEEK_ITEMS = 3  # events listed per day in the week view


@dataclass(frozen=True)
class Row:
    time: str
    ampm: str
    title: str
    location: str
    tag: str
    state: str  # "past", "now", "next" or "later"


def day_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = datetime.combine(now.date(), time.min, tzinfo=now.tzinfo)
    return start, datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=now.tzinfo)


def build_context(
    now: datetime,
    events: list[Event] | None,
    weather: Weather | None,
    commute: Commute | None,
    *,
    clock_24h: bool = False,
    refresh_seconds: int = 60,
    location_name: str = "",
    stale: frozenset[str] = frozenset(),
    show_tags: bool = False,
    brief: str = "",
    view: str = "today",
    live: dict | None = None,
    outfit: dict | None = None,
) -> dict:
    today_start, today_end = day_bounds(now)
    tomorrow_end = today_end + timedelta(days=1)

    rows: list[Row] = []
    all_day: list[tuple[str, str]] = []  # (title, tag)

    def tag(event: Event) -> str:
        return event.calendar if show_tags else ""

    tomorrow: Event | None = None
    next_found = False
    for event in sorted(events or [], key=lambda e: (e.start, e.end, e.title)):
        if event.start < today_end and event.end > today_start:
            if event.all_day:
                all_day.append((event.title, tag(event)))
                continue
            if event.end <= now and event.start < now:
                state = "past"
            elif event.start <= now:
                state = "now"
            elif not next_found:
                state, next_found = "next", True
            else:
                state = "later"
            rows.append(
                Row(
                    time=fmt_time(event.start, clock_24h),
                    ampm=fmt_ampm(event.start, clock_24h),
                    title=event.title,
                    # Meeting links are noise on a screen you cannot click.
                    location=event.location if is_physical(event.location) else "",
                    tag=tag(event),
                    state=state,
                )
            )
        elif tomorrow is None and not event.all_day and today_end <= event.start < tomorrow_end:
            tomorrow = event

    # On a crowded day, finished events give up their space.
    if len(rows) > MAX_ROWS:
        rows = [row for row in rows if row.state != "past"][:MAX_ROWS]

    remaining = any(row.state != "past" for row in rows)
    show_tomorrow = tomorrow is not None and (now.hour >= 18 or not remaining)

    return {
        "clock": fmt_time(now, clock_24h),
        "clock_ampm": fmt_ampm(now, clock_24h),
        "clock_24h": clock_24h,
        "date": fmt_date(now),
        # Wall-clock time as if it were UTC, so the page can tick without knowing the zone.
        "wall_ms": int((now.replace(tzinfo=None) - datetime(1970, 1, 1)).total_seconds() * 1000),
        "refresh_seconds": refresh_seconds,
        "location_name": location_name,
        "weather": weather,
        "commute": commute,
        "leave_by": fmt_time(commute.leave_by, clock_24h) if commute and commute.leave_by else "",
        "leave_by_ampm": fmt_ampm(commute.leave_by, clock_24h) if commute and commute.leave_by else "",
        "leave_late": bool(commute and commute.leave_by and commute.leave_by <= now),
        "rows": rows,
        "all_day": all_day,
        "calendar_ok": events is not None,
        "tomorrow_time": fmt_time(tomorrow.start, clock_24h) if show_tomorrow else "",
        "tomorrow_ampm": fmt_ampm(tomorrow.start, clock_24h) if show_tomorrow else "",
        "tomorrow_title": tomorrow.title if show_tomorrow else "",
        "tomorrow_tag": tag(tomorrow) if show_tomorrow else "",
        "stale": stale,
        "brief": brief,
        "view": view,
        "tomorrow_view": _tomorrow_view(now, events or [], weather, clock_24h, tag) if view == "tomorrow" else None,
        "outfit": outfit if view == "outfit" else None,
        "week": _week_view(now, events or [], weather, clock_24h, tag) if view == "week" else None,
        "live": live
        or {"version": 0, "photo": "idle", "seconds_left": 0, "camera_active": False, "poll_ms": 0, "photo_url": ""},
    }


def outfit_view(outfit: Outfit | None, note: str = "", stale: bool = False, image_base: str = "") -> dict:
    """What the outfit view shows. Pictures are addressed by position, under image_base."""
    items = [
        {"label": item.label, "image": f"{image_base}/{index}?o={outfit.id}" if item.image_path else ""}
        for index, item in enumerate(outfit.items if outfit else ())
    ]
    return {
        "name": outfit.name if outfit else "",
        "occasion": outfit.occasion if outfit else "",
        "reasoning": outfit.reasoning if outfit else "",
        "highlights": outfit.highlights if outfit else (),
        "items": items,
        "many": len(items) > 4,  # three across instead of two
        "chosen": bool(outfit and outfit.status == "accepted"),
        "awaiting": bool(outfit and outfit.awaiting_answer),
        "note": "" if outfit else note,
        "stale": stale,
    }


def _forecast(weather: Weather | None, day) -> DayForecast | None:
    for forecast in weather.days if weather else ():
        if forecast.day == day:
            return forecast
    return None


def _on_day(events: list[Event], start: datetime) -> list[Event]:
    end = start + timedelta(days=1)
    return sorted(
        (e for e in events if e.start < end and e.end > start), key=lambda e: (not e.all_day, e.start, e.title)
    )


def _tomorrow_view(now: datetime, events: list[Event], weather: Weather | None, clock_24h: bool, tag) -> dict:
    start = day_bounds(now)[1]
    todays = _on_day(events, start)
    rows = [
        Row(
            time=fmt_time(e.start, clock_24h),
            ampm=fmt_ampm(e.start, clock_24h),
            title=e.title,
            location=e.location if is_physical(e.location) else "",
            tag=tag(e),
            state="later",
        )
        for e in todays
        if not e.all_day
    ]
    return {
        "date": fmt_date(start),
        "forecast": _forecast(weather, start.date()),
        "all_day": [(e.title, tag(e)) for e in todays if e.all_day],
        "rows": rows[:MAX_DAY_ROWS],
        "more": max(0, len(rows) - MAX_DAY_ROWS),
    }


def _week_view(now: datetime, events: list[Event], weather: Weather | None, clock_24h: bool, tag) -> list[dict]:
    first = day_bounds(now)[0]
    days = []
    for offset in range(7):
        start = first + timedelta(days=offset)
        todays = _on_day(events, start)
        items = [
            {
                "time": "" if e.all_day else fmt_time(e.start, clock_24h),
                "ampm": "" if e.all_day else fmt_ampm(e.start, clock_24h),
                "title": e.title,
                "tag": tag(e),
            }
            for e in todays
        ]
        days.append(
            {
                "name": "Today" if offset == 0 else start.strftime("%a"),
                "day": start.day,
                "is_today": offset == 0,
                "forecast": _forecast(weather, start.date()),
                "items": items[:WEEK_ITEMS],
                "more": max(0, len(items) - WEEK_ITEMS),
            }
        )
    return days
