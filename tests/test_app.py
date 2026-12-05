import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

from mirror_agenda.app import create_app
from mirror_agenda.config import CalendarFeed, CommuteConfig, Config
from mirror_agenda.model import Event
from mirror_agenda.page import build_context

TZ = ZoneInfo("America/Los_Angeles")
PKG = Path(__file__).parent.parent / "src" / "mirror_agenda"

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:1
SUMMARY:Dentist <b>&
LOCATION:450 Sutter St
DTSTART:20261207T163000Z
DTEND:20261207T171500Z
END:VEVENT
END:VCALENDAR
"""
WEATHER = {
    "current": {"temperature_2m": 48.2, "apparent_temperature": 44.0, "weather_code": 61},
    "daily": {"temperature_2m_max": [56.1], "temperature_2m_min": [43.0], "precipitation_probability_max": [70]},
}


def make_client(handler, **overrides):
    config = Config(
        timezone="America/Los_Angeles",
        latitude=37.77,
        longitude=-122.42,
        **{
            "calendars": (CalendarFeed("", "https://calendar.test/secret.ics"),),
            "commute": CommuteConfig(origin="Home", api_key="key"),
            **overrides,
        },
    )
    app = create_app(
        config,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=lambda: datetime(2026, 12, 7, 7, 12, tzinfo=TZ),
    )
    return TestClient(app)


def healthy(request: httpx.Request) -> httpx.Response:
    if request.url.host == "calendar.test":
        return httpx.Response(200, text=ICS)
    if request.url.host == "api.open-meteo.com":
        return httpx.Response(200, json=WEATHER)
    if request.url.host == "routes.googleapis.com":
        assert request.headers["X-Goog-Api-Key"] == "key"
        return httpx.Response(200, json={"routes": [{"duration": "1440s"}]})
    return httpx.Response(404)


def test_live_page_shows_all_sections():
    html = make_client(healthy).get("/").text
    assert "7:12" in html
    assert "Monday, December 7" in html
    assert "Light rain" in html and "70% rain" in html
    assert "Leave by <strong>7:56</strong>" in html
    assert "8:30" in html and "450 Sutter St" in html


def test_calendar_text_is_escaped():
    html = make_client(healthy).get("/").text
    assert "Dentist &lt;b&gt;&amp;" in html and "<b>&" not in html


def test_page_still_renders_when_every_source_is_down():
    def down(request):
        raise httpx.ConnectError("no network")

    response = make_client(down).get("/")
    assert response.status_code == 200
    assert "Calendar unavailable" in response.text
    assert "Weather unavailable" in response.text
    assert "7:12" in response.text


def test_preview_and_demo_and_health():
    client = make_client(healthy)
    assert "6:00" in client.get("/preview", params={"at": "2026-12-07T18:00"}).text
    assert client.get("/preview", params={"at": "nonsense"}).status_code == 400
    for scenario in ("busy", "empty", "down"):
        assert client.get("/demo", params={"scenario": scenario}).status_code == 200
    assert client.get("/demo", params={"scenario": "x"}).status_code == 400
    assert client.get("/healthz").json() == {"ok": True}


def test_event_states_and_tomorrow_preview():
    def at(day, hour, minute=0):
        return datetime(2026, 12, day, hour, minute, tzinfo=TZ)

    events = [
        Event("Gym", at(7, 6), at(7, 6, 45)),
        Event("Call", at(7, 7), at(7, 8)),
        Event("Dentist", at(7, 8, 30), at(7, 9)),
        Event("Lunch", at(7, 12), at(7, 13)),
        Event("Flight", at(8, 8), at(8, 10)),
    ]
    context = build_context(at(7, 7, 12), events, None, None)
    assert [row.state for row in context["rows"]] == ["past", "now", "next", "later"]
    assert context["tomorrow_title"] == ""  # morning: tomorrow stays hidden

    evening = build_context(at(7, 19), events, None, None)
    assert evening["tomorrow_title"] == "Flight" and evening["tomorrow_time"] == "8:00"


def test_assets_avoid_features_missing_in_old_webviews():
    css = (PKG / "static" / "mirror.css").read_text()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for banned in ("grid", "gap:", "var(", "clamp(", "aspect-ratio", "inset:"):
        assert banned not in css, banned

    html = (PKG / "templates" / "morning.html").read_text()
    script = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    for banned in ("=>", "let ", "const ", "`", "fetch(", "async ", "class "):
        assert banned not in script, banned


SWIM_ICS = ICS.replace("UID:1", "UID:2").replace("Dentist <b>&", "Swim lesson").replace("T163000Z", "T230000Z").replace(
    "T171500Z", "T233000Z"
)
TWO_FEEDS = (CalendarFeed("Me", "https://calendar.test/secret.ics"), CalendarFeed("Family", "https://family.test/f.ics"))


def test_two_calendars_are_merged_and_tagged():
    def handler(request):
        if request.url.host == "family.test":
            return httpx.Response(200, text=SWIM_ICS)
        return healthy(request)

    html = make_client(handler, calendars=TWO_FEEDS).get("/").text
    assert 'Swim lesson<span class="tag">Family</span>' in html
    assert '<span class="tag">Me</span>' in html
    assert "showing older data" not in html


def test_one_failing_calendar_does_not_hide_the_other():
    def handler(request):
        if request.url.host == "family.test":
            return httpx.Response(500)
        return healthy(request)

    html = make_client(handler, calendars=TWO_FEEDS).get("/").text
    assert "450 Sutter St" in html
    assert "Calendar unavailable" not in html
    assert "showing older data" in html


def test_single_calendar_shows_no_tags():
    html = make_client(healthy, calendars=(CalendarFeed("Me", "https://calendar.test/secret.ics"),)).get("/").text
    assert 'class="tag"' not in html


def test_crowded_day_drops_finished_events():
    def at(hour):
        return datetime(2026, 12, 7, hour, tzinfo=TZ)

    events = [Event(f"E{hour}", at(hour), at(hour + 1)) for hour in range(6, 16)]
    rows = build_context(at(9), events, None, None)["rows"]
    assert [row.title for row in rows] == ["E9", "E10", "E11", "E12", "E13", "E14", "E15"]
