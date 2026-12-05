from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .cache import TTLCache
from .config import Config, load_config
from .demo import DEMO_BRIEF, SCENARIOS, demo_data
from .page import build_context, day_bounds
from .sources import calendar, commute, weather
from .sources.brief import BriefService

HERE = Path(__file__).parent
CALENDAR_TTL = 300
WEATHER_TTL = 900
COMMUTE_TTL = 300


def create_app(
    config: Config | None = None,
    client: httpx.Client | None = None,
    clock: Callable[[], datetime] | None = None,
    brief_runner: Callable | None = None,
) -> FastAPI:
    config = config or load_config()
    client = client or httpx.Client(timeout=10)
    clock = clock or (lambda: datetime.now(config.tz))
    cache = TTLCache()
    templates = Jinja2Templates(directory=HERE / "templates")
    briefs = BriefService(config.brief, client, **({"run": brief_runner} if brief_runner else {}))

    app = FastAPI(title="mirror-agenda", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def render(
        request: Request, now: datetime, events, weather_now, trip, stale=frozenset(), show_tags=None, brief=""
    ) -> HTMLResponse:
        context = build_context(
            now,
            events,
            weather_now,
            trip,
            clock_24h=config.clock_24h,
            refresh_seconds=config.refresh_seconds,
            location_name=config.location_name,
            stale=stale,
            brief=brief,
            show_tags=config.show_calendar_tags if show_tags is None else show_tags,
        )
        response = templates.TemplateResponse(request, "morning.html", context)
        response.headers["Cache-Control"] = "no-store"
        return response

    def live_page(request: Request, now: datetime, use_brief: bool = True) -> HTMLResponse:
        stale: set[str] = set()
        start, end = day_bounds(now)
        end += timedelta(days=1)  # include tomorrow for the evening preview

        # Each calendar is cached on its own, so one broken feed does not hide the others.
        per_feed = []
        for index, feed in enumerate(config.calendars):
            got = cache.get(
                f"calendar:{index}:{start.date()}",
                lambda feed=feed: calendar.fetch_feed(feed, start, end, config.tz, client),
                CALENDAR_TTL,
            )
            if got.value is not None:
                per_feed.append(got.value)
            if got.stale:
                stale.add("calendar")
        events = calendar.merge(per_feed) if per_feed or not config.calendars else None

        got = cache.get(
            "weather",
            lambda: weather.fetch_weather(config.latitude, config.longitude, config.timezone, config.units, client),
            WEATHER_TTL,
        )
        weather_now = got.value
        if got.stale:
            stale.add("weather")

        trip = None
        if config.commute.enabled and commute.in_window(now, config.commute):
            target = commute.pick_target(events or [], now, config.commute)
            if target:
                destination, event = target
                got = cache.get(
                    f"commute:{destination}",
                    lambda: commute.fetch_minutes(destination, config.commute, client),
                    COMMUTE_TTL,
                )
                if got.value is not None:
                    trip = commute.build_commute(destination, event, got.value, config.commute)
                if got.stale:
                    stale.add("commute")

        # Only brief on real data for the real "now"; /preview must not rewrite it.
        brief = ""
        if config.brief.enabled and events is not None and use_brief:
            brief = briefs.get(now, events, weather_now, trip)

        return render(request, now, events, weather_now, trip, frozenset(stale), brief=brief)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return live_page(request, clock())

    @app.get("/preview", response_class=HTMLResponse)
    def preview(request: Request, at: str):
        """Render the live page as it would look at another time, e.g. ?at=2026-12-07T07:15"""
        try:
            when = datetime.fromisoformat(at)
        except ValueError:
            raise HTTPException(400, "at must be an ISO date-time, e.g. 2026-12-07T07:15")
        when = when.replace(tzinfo=config.tz) if when.tzinfo is None else when.astimezone(config.tz)
        return live_page(request, when, use_brief=False)

    @app.get("/demo", response_class=HTMLResponse)
    def demo(request: Request, scenario: str = "busy"):
        if scenario not in SCENARIOS:
            raise HTTPException(400, f"scenario must be one of {', '.join(SCENARIOS)}")
        now, events, weather_now, trip = demo_data(scenario, config.tz)
        stale = frozenset({"calendar", "weather"}) if scenario == "down" else frozenset()
        brief = DEMO_BRIEF if scenario == "busy" else ""
        return render(request, now, events, weather_now, trip, stale, show_tags=True, brief=brief)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    return app
