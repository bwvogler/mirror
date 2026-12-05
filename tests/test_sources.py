from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from mirror_agenda.cache import TTLCache
from mirror_agenda.config import CalendarFeed, CommuteConfig, load_config, parse_feeds
from mirror_agenda.model import Event
from mirror_agenda.sources import commute
from mirror_agenda.sources.weather import parse_weather

TZ = ZoneInfo("America/Los_Angeles")


def at(hour, minute=0):
    return datetime(2026, 12, 7, hour, minute, tzinfo=TZ)


def test_parse_weather():
    data = {
        "current": {"temperature_2m": 48.2, "apparent_temperature": 44.0, "weather_code": 61},
        "daily": {
            "temperature_2m_max": [56.1],
            "temperature_2m_min": [43.0],
            "precipitation_probability_max": [70],
        },
    }
    weather = parse_weather(data, "imperial")
    assert weather.description == "Light rain"
    assert (weather.high, weather.low, weather.rain_chance, weather.unit) == (56.1, 43.0, 70, "F")


def test_parse_weather_without_rain_probability():
    data = {
        "current": {"temperature_2m": 9, "apparent_temperature": 7, "weather_code": 999},
        "daily": {"temperature_2m_max": [12], "temperature_2m_min": [4], "precipitation_probability_max": [None]},
    }
    weather = parse_weather(data, "metric")
    assert weather.rain_chance is None and weather.unit == "C" and weather.description == ""


def test_commute_minutes_round_up():
    assert commute.parse_minutes({"routes": [{"duration": "1441s"}]}) == 25


@pytest.mark.parametrize(
    "location,expected",
    [("450 Sutter St", True), ("https://meet.google.com/x", False), ("Zoom", False), ("", False)],
)
def test_is_physical(location, expected):
    assert commute.is_physical(location) is expected


def test_pick_target_prefers_first_upcoming_in_person_event():
    cfg = CommuteConfig(origin="home", default_destination="office", api_key="k")
    events = [
        Event("Gym", at(6), at(6, 45), location="Gym St"),
        Event("Dentist", at(8, 30), at(9, 15), location="450 Sutter St"),
    ]
    destination, event = commute.pick_target(events, at(7), cfg)
    assert destination == "450 Sutter St" and event.title == "Dentist"


def test_pick_target_falls_back_to_default_when_next_event_is_virtual():
    cfg = CommuteConfig(origin="home", default_destination="office", api_key="k")
    events = [
        Event("Standup", at(9), at(9, 30), location="https://zoom.us/j/1"),
        Event("Lunch", at(12), at(13), location="Cafe"),
    ]
    assert commute.pick_target(events, at(7), cfg) == ("office", None)


def test_pick_target_none_without_default():
    assert commute.pick_target([], at(7), CommuteConfig(origin="home", api_key="k")) is None


def test_leave_by_subtracts_travel_and_buffer():
    cfg = CommuteConfig(origin="home", buffer_minutes=10, api_key="k")
    trip = commute.build_commute("450 Sutter St", Event("Dentist", at(8, 30), at(9, 15)), 24, cfg)
    assert trip.leave_by == at(7, 56)


def test_commute_window():
    cfg = CommuteConfig(window_start=time(5), window_end=time(11))
    assert commute.in_window(at(7), cfg)
    assert not commute.in_window(at(11), cfg)


def test_cache_serves_stale_value_on_failure_then_recovers():
    now = [0.0]
    cache = TTLCache(clock=lambda: now[0])
    calls = []

    def fetch():
        calls.append(now[0])
        if fail[0]:
            raise RuntimeError("boom")
        return f"v{len(calls)}"

    fail = [False]
    assert cache.get("k", fetch, ttl=60).value == "v1"
    assert cache.get("k", fetch, ttl=60).value == "v1"
    assert len(calls) == 1  # second get was a cache hit

    now[0] = 100
    fail[0] = True
    got = cache.get("k", fetch, ttl=60)
    assert (got.value, got.stale) == ("v1", True)

    now[0] = 110  # inside retry_after: no new fetch
    cache.get("k", fetch, ttl=60)
    assert len(calls) == 2

    now[0] = 140
    fail[0] = False
    got = cache.get("k", fetch, ttl=60)
    assert (got.value, got.stale) == ("v3", False)


def test_cache_never_succeeded_returns_none():
    def boom():
        raise RuntimeError("down")

    got = TTLCache().get("k", boom, ttl=60)
    assert got.value is None and got.stale


def test_load_config(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        'timezone = "Europe/Zurich"\nunits = "metric"\n'
        "[location]\nlatitude = 47.37\nlongitude = 8.54\n"
        '[commute]\norigin = "Home"\nwindow_end = "10:30"\n'
    )
    cfg = load_config(path, env={"MIRROR_ICS_URLS": "https://a/x.ics, https://b/y.ics", "GOOGLE_ROUTES_API_KEY": "k"})
    assert cfg.calendars == (CalendarFeed("", "https://a/x.ics"), CalendarFeed("", "https://b/y.ics"))
    assert not cfg.show_calendar_tags
    assert cfg.commute.enabled and cfg.commute.window_end == time(10, 30)
    assert cfg.units == "metric" and cfg.tz.key == "Europe/Zurich"


def test_load_config_rejects_bad_units(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('units = "kelvin"\n')
    with pytest.raises(ValueError):
        load_config(path, env={})


def test_parse_feeds_named_bare_and_newline_separated():
    feeds = parse_feeds("Family = https://a/x.ics,\nhttps://b/y.ics?key=abc\n Me=https://c/z.ics?k=v ,")
    assert feeds == (
        CalendarFeed("Family", "https://a/x.ics"),
        CalendarFeed("", "https://b/y.ics?key=abc"),
        CalendarFeed("Me", "https://c/z.ics?k=v"),
    )


def test_parse_feeds_rejects_non_url():
    with pytest.raises(ValueError):
        parse_feeds("Family=not-a-url")


def test_tags_shown_only_with_several_calendars_and_a_name(tmp_path):
    def cfg(urls):
        return load_config(tmp_path / "missing.toml", env={"MIRROR_ICS_URLS": urls})

    assert cfg("Family=https://a/x.ics,Me=https://b/y.ics").show_calendar_tags
    assert not cfg("Family=https://a/x.ics").show_calendar_tags
