"""Sample data for /demo, so the page can be tried without any accounts."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .model import Commute, DayForecast, Event, Weather

SCENARIOS = ("busy", "empty", "down")
DEMO_BRIEF = "Dentist at 8:30, so leave before 8. Take a rain jacket; the afternoon is busy through school pickup at 5:15."


def demo_data(scenario: str, tz: ZoneInfo) -> tuple[datetime, list[Event] | None, Weather | None, Commute | None]:
    day = datetime(2026, 12, 7, tzinfo=tz).date()

    def at(hour: int, minute: int = 0, plus_days: int = 0) -> datetime:
        return datetime.combine(day + timedelta(days=plus_days), time(hour, minute), tzinfo=tz)

    now = at(7, 12)
    outlook = [("Light rain", 56, 43, 70), ("Overcast", 54, 44, 30), ("Partly cloudy", 58, 45, 10), ("Clear", 60, 44, 0),
               ("Clear", 61, 46, 0), ("Rain", 55, 47, 85), ("Showers", 53, 45, 60)]
    days = tuple(DayForecast(day + timedelta(days=i), *values) for i, values in enumerate(outlook))
    weather = Weather(48, 44, "Light rain", 56, 43, 70, "F", days)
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
        Event("Hotel checkout", at(11, 0, plus_days=2), at(11, 30, plus_days=2), calendar="Family"),
        Event("Book club", at(19, 0, plus_days=3), at(21, 0, plus_days=3), calendar="Me"),
        Event("Holiday party", at(18, 0, plus_days=5), at(22, 0, plus_days=5), calendar="Family"),
        Event("Farmers market", at(9, 0, plus_days=6), at(10, 30, plus_days=6), calendar="Family"),
        Event("Flight to Seattle", at(8, 5, plus_days=1), at(10, 20, plus_days=1), calendar="Family"),
    ]
    commute = Commute("450 Sutter St, San Francisco", minutes=24, leave_by=at(7, 56), event_title="Dentist")
    return now, events, weather, commute
