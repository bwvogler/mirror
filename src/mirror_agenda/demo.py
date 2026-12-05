"""Sample data for /demo, so the page can be tried without any accounts."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .model import Commute, Event, Weather

SCENARIOS = ("busy", "empty", "down")
DEMO_BRIEF = "Dentist at 8:30, so leave before 8. Take a rain jacket; the afternoon is busy through school pickup at 5:15."


def demo_data(scenario: str, tz: ZoneInfo) -> tuple[datetime, list[Event] | None, Weather | None, Commute | None]:
    day = datetime(2026, 12, 7, tzinfo=tz).date()

    def at(hour: int, minute: int = 0, plus_days: int = 0) -> datetime:
        return datetime.combine(day + timedelta(days=plus_days), time(hour, minute), tzinfo=tz)

    now = at(7, 12)
    weather = Weather(temperature=48, feels_like=44, description="Light rain", high=56, low=43, rain_chance=70, unit="F")
    if scenario == "down":
        return now, None, None, None
    if scenario == "empty":
        return now, [], weather, None
    events = [
        Event("Trash pickup", at(0), at(0, plus_days=1), all_day=True, calendar="Family"),
        Event("Gym", at(6), at(6, 45), calendar="Me"),
        Event("Dentist", at(8, 30), at(9, 15), location="450 Sutter St, San Francisco", calendar="Me"),
        Event("Team standup", at(10), at(10, 30), location="https://meet.google.com/abc-defg-hij", calendar="Me"),
        Event("Lunch with Sam", at(12, 30), at(13, 30), location="Tartine Manufactory", calendar="Me"),
        Event("Design review", at(15), at(16), calendar="Me"),
        Event("School pickup", at(17, 15), at(17, 45), calendar="Family"),
        Event("Flight to Seattle", at(8, 5, plus_days=1), at(10, 20, plus_days=1), calendar="Family"),
    ]
    commute = Commute("450 Sutter St, San Francisco", minutes=24, leave_by=at(7, 56), event_title="Dentist")
    return now, events, weather, commute
