import json
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

from mirror_agenda.app import create_app
from mirror_agenda.config import BriefConfig, CalendarFeed, Config
from mirror_agenda.model import Commute, Event, Weather
from mirror_agenda.sources.brief import BriefService, build_facts, clean, facts_key, generate
from test_app import ICS, WEATHER

TZ = ZoneInfo("America/Los_Angeles")
CFG = BriefConfig(enabled=True, base_url="http://ollama.test:11434/", model="tiny")
WX = Weather(48, 44, "Light rain", 56, 43, 70, "F")


def at(hour, minute=0, day=7):
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


EVENTS = [
    Event("Gym", at(6), at(6, 45)),
    Event("Dentist", at(8, 30), at(9, 15), location="450 Sutter St"),
    Event("Standup", at(10), at(10, 30), location="https://meet.google.com/x"),
    Event("Trash pickup", at(0), at(0, day=8), all_day=True),
    Event("Flight", at(8, day=8), at(10, day=8)),
]


def ollama(reply="Dentist at 8:30. Bring a jacket.", calls=None, reject_think=False, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if calls is not None:
            calls.append(body)
        if reject_think and "think" in body:
            return httpx.Response(400, json={"error": '"tiny" does not support thinking'})
        if status != 200:
            return httpx.Response(status, json={"error": "nope"})
        return httpx.Response(200, json={"message": {"role": "assistant", "content": reply}})

    return httpx.Client(transport=httpx.MockTransport(handler))


def sync(job):
    job()


def test_facts_contain_only_what_the_page_shows():
    trip = Commute("450 Sutter St", 24, at(7, 56), "Dentist")
    facts = build_facts(at(7, 12), EVENTS, WX, trip)
    assert "Monday, December 7, 7:12 am" in facts
    assert "Light rain" in facts and "70% chance of rain" in facts
    assert "leave by 7:56 am" in facts
    assert "- 6:00 am to 6:45 am: Gym (already over)" in facts
    assert "- 8:30 am to 9:15 am: Dentist at 450 Sutter St" in facts
    assert "All day: Trash pickup" in facts
    assert "meet.google.com" not in facts  # links are not useful to read aloud
    assert "Flight" not in facts  # tomorrow is not part of today's brief


def test_facts_for_an_empty_day():
    assert "Events today: none" in build_facts(at(7), [], None, None)


def test_key_ignores_small_weather_drift_but_not_calendar_changes():
    base = facts_key(at(7), EVENTS, WX)
    assert facts_key(at(9), EVENTS, Weather(51, 47, "Light rain", 56, 43, 72, "F")) == base
    assert facts_key(at(7), EVENTS[:-1], WX) != base
    assert facts_key(at(7), EVENTS, Weather(48, 44, "Clear", 56, 43, 0, "F")) != base
    assert facts_key(at(7, day=8), EVENTS, WX) != base


def test_clean_strips_reasoning_markup_and_limits_length():
    assert clean('<think>hmm</think> **Dentist** at 8:30.\n\n"Bring a jacket."') == "Dentist at 8:30. Bring a jacket."
    assert clean("<think>never finished") == ""
    long = "First sentence is here and fairly long to pass the floor. " + "word " * 100
    assert clean(long) == "First sentence is here and fairly long to pass the floor."


def test_generate_sends_facts_to_ollama_with_reasoning_off():
    calls = []
    text = generate("FACTS", CFG, ollama(calls=calls))
    assert text == "Dentist at 8:30. Bring a jacket."
    assert calls[0]["model"] == "tiny" and calls[0]["think"] is False and calls[0]["stream"] is False
    assert calls[0]["messages"][1] == {"role": "user", "content": "FACTS"}


def test_generate_retries_without_reasoning_switch_when_model_rejects_it():
    calls = []
    assert generate("FACTS", CFG, ollama(calls=calls, reject_think=True))
    assert len(calls) == 2 and "think" not in calls[1]


def test_service_generates_once_then_only_when_the_day_changes():
    calls = []
    service = BriefService(CFG, ollama(calls=calls), run=sync)
    assert service.get(at(7), EVENTS, WX, None) == "Dentist at 8:30. Bring a jacket."
    service.get(at(7, 5), EVENTS, WX, None)
    assert len(calls) == 1
    service.get(at(7, 10), EVENTS[:2], WX, None)  # calendar changed
    assert len(calls) == 2


def test_service_returns_nothing_while_first_brief_is_being_written():
    pending = []
    service = BriefService(CFG, ollama(), run=pending.append)
    assert service.get(at(7), EVENTS, WX, None) == ""
    assert service.get(at(7, 1), EVENTS, WX, None) == ""
    assert len(pending) == 1  # no second request while one is running
    pending[0]()
    assert service.get(at(7, 2), EVENTS, WX, None) == "Dentist at 8:30. Bring a jacket."


def test_service_backs_off_after_failure_and_drops_yesterdays_brief():
    clock = [0.0]
    calls = []
    good = BriefService(CFG, ollama(calls=calls), run=sync, clock=lambda: clock[0])
    assert good.get(at(7), EVENTS, WX, None)
    good._client = ollama(calls=calls, status=500)
    assert good.get(at(7, day=8), EVENTS, WX, None) == ""  # new day, model down: no stale brief
    good.get(at(7, 1, day=8), EVENTS, WX, None)
    assert len(calls) == 2  # backing off
    clock[0] = 400
    good.get(at(7, 10, day=8), EVENTS, WX, None)
    assert len(calls) == 3


def make_app(brief_enabled, model_status=200):
    def handler(request):
        if request.url.host == "calendar.test":
            return httpx.Response(200, text=ICS)
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(200, json=WEATHER)
        if request.url.host == "ollama.test":
            if model_status != 200:
                return httpx.Response(model_status)
            return httpx.Response(200, json={"message": {"content": "Dentist & hygienist at 8:30."}})
        return httpx.Response(404)

    config = Config(
        timezone="America/Los_Angeles",
        calendars=(CalendarFeed("", "https://calendar.test/secret.ics"),),
        brief=BriefConfig(enabled=brief_enabled, base_url="http://ollama.test:11434", model="tiny"),
    )
    app = create_app(
        config,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=lambda: at(7, 12),
        brief_runner=sync,
    )
    return TestClient(app)


def test_page_shows_brief_escaped():
    html = make_app(True).get("/").text
    assert '<div class="brief">Dentist &amp; hygienist at 8:30.</div>' in html


def test_page_without_brief_when_disabled_or_model_down():
    assert 'class="brief"' not in make_app(False).get("/").text
    response = make_app(True, model_status=500).get("/")
    assert response.status_code == 200 and 'class="brief"' not in response.text and "8:30" in response.text


def test_preview_does_not_show_or_rewrite_the_brief():
    assert 'class="brief"' not in make_app(True).get("/preview", params={"at": "2026-12-07T18:00"}).text
