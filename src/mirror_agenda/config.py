from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo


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
class Config:
    timezone: str = "UTC"
    units: str = "imperial"
    location_name: str = ""
    latitude: float = 0.0
    longitude: float = 0.0
    calendar_urls: tuple[str, ...] = ()
    commute: CommuteConfig = field(default_factory=CommuteConfig)
    refresh_seconds: int = 60
    clock_24h: bool = False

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
    urls = [u.strip() for u in env.get("MIRROR_ICS_URLS", "").split(",") if u.strip()]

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
        calendar_urls=tuple(urls),
        commute=CommuteConfig(
            origin=commute.get("origin", ""),
            default_destination=commute.get("default_destination", ""),
            buffer_minutes=int(commute.get("buffer_minutes", 10)),
            mode=commute.get("mode", "DRIVE"),
            window_start=_parse_time(commute.get("window_start", "05:00")),
            window_end=_parse_time(commute.get("window_end", "11:00")),
            api_key=env.get("GOOGLE_ROUTES_API_KEY", ""),
        ),
        refresh_seconds=max(15, int(display.get("refresh_seconds", 60))),
        clock_24h=bool(display.get("clock_24h", False)),
    )
