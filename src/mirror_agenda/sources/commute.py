from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

import httpx

from ..config import CommuteConfig
from ..model import Commute, Event

API_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"

_VIRTUAL = re.compile(r"https?://|zoom|meet\.google|teams\.microsoft|webex|^online$|^virtual$", re.I)


def is_physical(location: str) -> bool:
    return bool(location.strip()) and not _VIRTUAL.search(location)


def pick_target(events: list[Event], now: datetime, config: CommuteConfig) -> tuple[str, Event | None] | None:
    """Choose where the morning trip goes: the first upcoming in-person event,
    otherwise the default destination."""
    for event in events:
        if event.all_day or event.start <= now or event.start.date() != now.date():
            continue
        if is_physical(event.location):
            return event.location, event
        break  # only the first upcoming timed event decides
    if config.default_destination:
        return config.default_destination, None
    return None


def in_window(now: datetime, config: CommuteConfig) -> bool:
    return config.window_start <= now.time() < config.window_end


def parse_minutes(data: dict) -> int:
    seconds = int(data["routes"][0]["duration"].rstrip("s"))
    return math.ceil(seconds / 60)


def fetch_minutes(destination: str, config: CommuteConfig, client: httpx.Client) -> int:
    body: dict = {
        "origin": {"address": config.origin},
        "destination": {"address": destination},
        "travelMode": config.mode,
    }
    if config.mode == "DRIVE":
        body["routingPreference"] = "TRAFFIC_AWARE"
    response = client.post(
        API_URL,
        json=body,
        headers={"X-Goog-Api-Key": config.api_key, "X-Goog-FieldMask": "routes.duration"},
    )
    response.raise_for_status()
    return parse_minutes(response.json())


def build_commute(destination: str, event: Event | None, minutes: int, config: CommuteConfig) -> Commute:
    leave_by = None
    if event is not None:
        leave_by = event.start - timedelta(minutes=minutes + config.buffer_minutes)
    return Commute(
        destination=destination,
        minutes=minutes,
        leave_by=leave_by,
        event_title=event.title if event else "",
    )
