from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class Event:
    title: str
    start: datetime  # timezone-aware, in the display timezone
    end: datetime
    all_day: bool = False
    location: str = ""
    calendar: str = ""  # name of the calendar it came from, if named


@dataclass(frozen=True)
class DayForecast:
    day: date
    description: str
    high: float
    low: float
    rain_chance: int | None


@dataclass(frozen=True)
class Weather:
    temperature: float
    feels_like: float
    description: str
    high: float
    low: float
    rain_chance: int | None  # percent
    unit: str  # "F" or "C"
    days: tuple[DayForecast, ...] = ()  # today first


@dataclass(frozen=True)
class Commute:
    destination: str
    minutes: int
    leave_by: datetime | None  # None when not tied to an event
    event_title: str = ""


@dataclass(frozen=True)
class OutfitItem:
    label: str  # e.g. "Navy blazer"
    kind: str  # e.g. "blazer"
    image_path: str = ""  # Wardrowbe's storage path; fetched through this service, never by the page


@dataclass(frozen=True)
class Outfit:
    id: str
    items: tuple[OutfitItem, ...]
    status: str = "pending"  # Wardrowbe's own: pending, sent, viewed, accepted, ...
    name: str = ""
    occasion: str = ""
    reasoning: str = ""
    highlights: tuple[str, ...] = ()
    answerable: bool = True  # False for outfits Wardrowbe will not take a yes or no on

    @property
    def awaiting_answer(self) -> bool:
        return self.answerable and self.status in ("pending", "sent", "viewed")
