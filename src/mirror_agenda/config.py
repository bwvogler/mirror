from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class CalendarFeed:
    name: str  # shown as a tag on the page; empty for an unnamed feed
    url: str


def parse_feeds(value: str) -> tuple[CalendarFeed, ...]:
    """Parse "Name=https://..., https://..." (commas or newlines between entries)."""
    feeds = []
    for entry in re.split(r"[,\n]", value):
        entry = entry.strip()
        if not entry:
            continue
        name, sep, url = entry.partition("=")
        # A "=" inside a bare URL's query string is not a name separator.
        if sep and not name.strip().lower().startswith(("http:", "https:", "webcal:")):
            feeds.append(CalendarFeed(name.strip(), url.strip()))
        else:
            feeds.append(CalendarFeed("", entry))
    for feed in feeds:
        if not feed.url.lower().startswith(("http://", "https://")):
            raise ValueError(f"calendar {feed.name or '(unnamed)'}: expected an http(s) URL")
    return tuple(feeds)


@dataclass(frozen=True)
class CommuteConfig:
    origin: str = ""
    default_destination: str = ""
    buffer_minutes: int = 10
    mode: str = "DRIVE"
    window_start: time = time(5, 0)
    window_end: time = time(11, 0)
    api_key: str = ""

    @property
    def enabled(self) -> bool:
        return bool(self.origin and self.api_key)


@dataclass(frozen=True)
class BriefConfig:
    enabled: bool = False
    base_url: str = "http://localhost:11434"  # Ollama
    model: str = "gemma3:1b"
    timeout_seconds: int = 180


@dataclass(frozen=True)
class CameraConfig:
    enabled: bool = False
    mirror_host: str = ""
    mirror_port: int = 8787
    token: str = ""  # from MIRROR_TOKEN
    rotate: int = 0  # degrees clockwise to make the picture upright: 0, 90, 180 or 270
    mirror_image: bool = True  # flip left-right so the picture reads like a mirror
    photos_dir: str = "photos"
    model_path: str = "models/gesture_recognizer.task"
    active_start: time = time(5, 30)
    active_end: time = time(23, 0)
    frames_per_second: float = 4
    hold_seconds: float = 1.0
    photo_gesture: str = "Pointing_Up"  # or "Victory"
    countdown_seconds: int = 3
    confirm_seconds: int = 15

    @property
    def ready(self) -> bool:
        return bool(self.enabled and self.mirror_host and self.token)


@dataclass(frozen=True)
class WardrobeConfig:
    """Today's outfit from a Wardrowbe server (https://github.com/Anyesh/wardrowbe)."""

    enabled: bool = False
    base_url: str = "http://localhost:8000"  # the Wardrowbe backend, not its web page
    email: str = ""  # the account whose wardrobe is shown
    user: str = ""  # forward-auth only: the proxy username (Remote-User) of that account
    forward_auth_secret: str = ""  # from WARDROWBE_FORWARD_AUTH_SECRET
    token: str = ""  # from WARDROWBE_TOKEN; a pasted session token, good for 7 days
    suggest: bool = True  # ask Wardrowbe for an outfit when the day has none
    occasion: str = ""  # empty: the account's default occasion
    view_seconds: int = 300  # how long the outfit stays up before returning to today
    timeout_seconds: int = 180  # a suggestion is written by Wardrowbe's model, which can be slow

    @property
    def ready(self) -> bool:
        return bool(self.enabled and self.base_url and (self.token or self.email))


@dataclass(frozen=True)
class Config:
    timezone: str = "UTC"
    units: str = "imperial"
    location_name: str = ""
    latitude: float = 0.0
    longitude: float = 0.0
    calendars: tuple[CalendarFeed, ...] = ()
    commute: CommuteConfig = field(default_factory=CommuteConfig)
    brief: BriefConfig = field(default_factory=BriefConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    wardrobe: WardrobeConfig = field(default_factory=WardrobeConfig)
    refresh_seconds: int = 60
    clock_24h: bool = False

    @property
    def show_calendar_tags(self) -> bool:
        return len(self.calendars) > 1 and any(feed.name for feed in self.calendars)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def _parse_time(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def load_config(path: str | Path | None = None, env: dict[str, str] | None = None) -> Config:
    """Load settings from a TOML file; secrets come from the environment."""
    env = os.environ if env is None else env
    path = Path(path or env.get("MIRROR_CONFIG", "config.toml"))
    data = tomllib.loads(path.read_text()) if path.exists() else {}

    location = data.get("location", {})
    commute = data.get("commute", {})
    display = data.get("display", {})
    brief = data.get("brief", {})
    camera = data.get("camera", {})
    wardrobe = data.get("wardrobe", {})
    if not str(wardrobe.get("base_url", "http://localhost:8000")).lower().startswith(("http://", "https://")):
        raise ValueError("wardrobe.base_url must be an http(s) URL")
    if int(camera.get("rotate", 0)) not in (0, 90, 180, 270):
        raise ValueError("camera.rotate must be 0, 90, 180 or 270")
    if camera.get("photo_gesture", "Pointing_Up") not in ("Pointing_Up", "Victory"):
        raise ValueError("camera.photo_gesture must be Pointing_Up or Victory")

    units = data.get("units", "imperial")
    if units not in ("imperial", "metric"):
        raise ValueError(f"units must be 'imperial' or 'metric', got {units!r}")
    ZoneInfo(data.get("timezone", "UTC"))  # fail early on a bad zone name

    return Config(
        timezone=data.get("timezone", "UTC"),
        units=units,
        location_name=location.get("name", ""),
        latitude=float(location.get("latitude", 0.0)),
        longitude=float(location.get("longitude", 0.0)),
        calendars=parse_feeds(env.get("MIRROR_ICS_URLS", "")),
        commute=CommuteConfig(
            origin=commute.get("origin", ""),
            default_destination=commute.get("default_destination", ""),
            buffer_minutes=int(commute.get("buffer_minutes", 10)),
            mode=commute.get("mode", "DRIVE"),
            window_start=_parse_time(commute.get("window_start", "05:00")),
            window_end=_parse_time(commute.get("window_end", "11:00")),
            api_key=env.get("GOOGLE_ROUTES_API_KEY", ""),
        ),
        brief=BriefConfig(
            enabled=bool(brief.get("enabled", False)),
            base_url=brief.get("base_url", "http://localhost:11434"),
            model=brief.get("model", "gemma3:1b"),
            timeout_seconds=int(brief.get("timeout_seconds", 180)),
        ),
        camera=CameraConfig(
            enabled=bool(camera.get("enabled", False)),
            mirror_host=camera.get("mirror_host", ""),
            mirror_port=int(camera.get("mirror_port", 8787)),
            token=env.get("MIRROR_TOKEN", ""),
            rotate=int(camera.get("rotate", 0)),
            mirror_image=bool(camera.get("mirror_image", True)),
            photos_dir=camera.get("photos_dir", "photos"),
            model_path=camera.get("model_path", "models/gesture_recognizer.task"),
            active_start=_parse_time(camera.get("active_start", "05:30")),
            active_end=_parse_time(camera.get("active_end", "23:00")),
            frames_per_second=min(10.0, max(1.0, float(camera.get("frames_per_second", 4)))),
            hold_seconds=float(camera.get("hold_seconds", 1.0)),
            photo_gesture=camera.get("photo_gesture", "Pointing_Up"),
            countdown_seconds=int(camera.get("countdown_seconds", 3)),
            confirm_seconds=int(camera.get("confirm_seconds", 15)),
        ),
        wardrobe=WardrobeConfig(
            enabled=bool(wardrobe.get("enabled", False)),
            base_url=wardrobe.get("base_url", "http://localhost:8000"),
            email=wardrobe.get("email", ""),
            user=wardrobe.get("user", ""),
            forward_auth_secret=env.get("WARDROWBE_FORWARD_AUTH_SECRET", ""),
            token=env.get("WARDROWBE_TOKEN", ""),
            suggest=bool(wardrobe.get("suggest", True)),
            occasion=wardrobe.get("occasion", ""),
            view_seconds=max(30, int(wardrobe.get("view_seconds", 300))),
            timeout_seconds=int(wardrobe.get("timeout_seconds", 180)),
        ),
        refresh_seconds=max(15, int(display.get("refresh_seconds", 60))),
        clock_24h=bool(display.get("clock_24h", False)),
    )
