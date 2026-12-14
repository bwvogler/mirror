from __future__ import annotations

import logging
from contextlib import asynccontextmanager
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .cache import TTLCache
from .camera.session import OUTFIT, VIEWS, MirrorState
from .config import Config, load_config
from .demo import DEMO_BRIEF, DEMO_GARMENTS, DEMO_OUTFIT, SCENARIOS, demo_data
from .page import build_context, day_bounds, outfit_view
from .sources import calendar, commute, weather
from .sources.brief import BriefService
from .sources.wardrobe import OutfitService

HERE = Path(__file__).parent
CALENDAR_TTL = 300
WEATHER_TTL = 900
COMMUTE_TTL = 300
log = logging.getLogger(__name__)


def create_app(
    config: Config | None = None,
    client: httpx.Client | None = None,
    clock: Callable[[], datetime] | None = None,
    brief_runner: Callable | None = None,
    state: MirrorState | None = None,
    start_camera: bool = True,
    wardrobe_runner: Callable | None = None,
) -> FastAPI:
    config = config or load_config()
    client = client or httpx.Client(timeout=10)
    clock = clock or (lambda: datetime.now(config.tz))
    cache = TTLCache()
    templates = Jinja2Templates(directory=HERE / "templates")
    briefs = BriefService(config.brief, client, **({"run": brief_runner} if brief_runner else {}))

    state = state or MirrorState(
        photos_dir=config.camera.photos_dir,
        today=lambda: clock().date(),
        countdown_seconds=config.camera.countdown_seconds,
        confirm_seconds=config.camera.confirm_seconds,
    )

    outfits = None
    if config.wardrobe.ready:
        outfits = OutfitService(
            config.wardrobe, client, on_change=state.bump, **({"run": wardrobe_runner} if wardrobe_runner else {})
        )
        # The outfit view sits after the others, so it is one swipe back from today.
        state.views = VIEWS + (OUTFIT,)
        state._linger[OUTFIT] = config.wardrobe.view_seconds
        state.on_outfit_answer = outfits.answer
    elif config.wardrobe.enabled:
        log.warning("wardrobe is enabled but base_url, or both email and WARDROWBE_TOKEN, are missing; it is off")
    poll_ms = 1000 if config.camera.ready else 4000

    def live_state() -> dict:
        state.tick(time.monotonic())
        return {**state.snapshot(time.monotonic()), "poll_ms": poll_ms, "photo_url": "/camera/pending.jpg"}

    loop = None
    if config.camera.ready and start_camera:
        # Imported here so the gesture library is only needed when the feature is on.
        from .camera.gestures import GestureInterpreter
        from .camera.images import orient
        from .camera.loop import CameraLoop
        from .camera.mirror_api import MirrorCamera
        from .camera.recognizer import MediaPipeRecognizer, ensure_model

        cam = config.camera
        mirror = MirrorCamera(cam.mirror_host, cam.token, client, cam.mirror_port)

        def fix(jpeg: bytes) -> bytes:
            return orient(jpeg, cam.rotate, cam.mirror_image)

        state._take_still = lambda: fix(mirror.still())
        loop = CameraLoop(
            mirror,
            MediaPipeRecognizer(ensure_model(Path(cam.model_path))).observe,
            state,
            GestureInterpreter(hold_seconds=cam.hold_seconds, photo_label=cam.photo_gesture),
            active_start=cam.active_start,
            active_end=cam.active_end,
            frames_per_second=cam.frames_per_second,
            prepare=fix,
            wall_clock=clock,
        )
    elif config.camera.enabled and not config.camera.ready:
        log.warning("camera is enabled but mirror_host or MIRROR_TOKEN is missing; camera features are off")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if loop:
            loop.start()
        yield
        if loop:
            loop.stop()

    app = FastAPI(title="mirror-agenda", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def render(
        request: Request, now: datetime, events, weather_now, trip, stale=frozenset(), show_tags=None, brief="",
        view=None, live=None, outfit=None,
    ) -> HTMLResponse:
        live = live or live_state()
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
            view=view or live["view"],
            live=live,
            outfit=outfit,
            show_tags=config.show_calendar_tags if show_tags is None else show_tags,
        )
        response = templates.TemplateResponse(request, "morning.html", context)
        response.headers["Cache-Control"] = "no-store"
        return response

    def live_page(request: Request, now: datetime, is_now: bool = True) -> HTMLResponse:
        stale: set[str] = set()
        start, end = day_bounds(now)
        end += timedelta(days=6)  # the week view needs seven days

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
        if config.brief.enabled and events is not None and is_now:
            brief = briefs.get(now, events, weather_now, trip)

        live = live_state()
        outfit = None
        if outfits and is_now:
            # Looked up on every view so it is ready when asked for; a new suggestion is only
            # requested while the outfit view is up.
            current = outfits.get(now.date(), wanted=live["view"] == OUTFIT)
            outfit = outfit_view(current.outfit, current.note, current.stale, "/outfit/image")
        elif live["view"] == OUTFIT:
            live = {**live, "view": VIEWS[0]}  # /preview of another day has no outfit to show

        return render(request, now, events, weather_now, trip, frozenset(stale), brief=brief, live=live, outfit=outfit)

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
        return live_page(request, when, is_now=False)

    @app.get("/demo", response_class=HTMLResponse)
    def demo(request: Request, scenario: str = "busy", view: str = "today", photo: str = "idle"):
        if scenario not in SCENARIOS:
            raise HTTPException(400, f"scenario must be one of {', '.join(SCENARIOS)}")
        now, events, weather_now, trip = demo_data(scenario, config.tz)
        stale = frozenset({"calendar", "weather"}) if scenario == "down" else frozenset()
        brief = DEMO_BRIEF if scenario == "busy" else ""
        if view not in VIEWS + (OUTFIT,) or photo not in ("idle", "countdown", "preview", "saved", "discarded", "failed"):
            raise HTTPException(400, "unknown view or photo state")
        live = {
            "version": 0,
            "view": view,
            "photo": photo,
            "seconds_left": {"countdown": 3, "preview": 12}.get(photo, 0),
            "camera_active": photo != "idle",
            "poll_ms": 0,
            "photo_url": "/demo/photo.jpg",
        }
        outfit = outfit_view(DEMO_OUTFIT if scenario == "busy" else None, "No outfit chosen for today", False, "/demo/outfit")
        return render(
            request, now, events, weather_now, trip, stale, show_tags=True, brief=brief, live=live, outfit=outfit
        )

    @app.get("/demo/outfit/{index}")
    def demo_outfit_image(index: int):
        """A stand-in garment picture for trying the outfit view."""
        import io

        from PIL import Image, ImageDraw

        if not 0 <= index < len(DEMO_GARMENTS):
            raise HTTPException(404, "no such picture")
        image = Image.new("RGB", (400, 400), (0, 0, 0))
        ImageDraw.Draw(image).rounded_rectangle((70, 40, 330, 360), radius=40, fill=DEMO_GARMENTS[index][1])
        out = io.BytesIO()
        image.save(out, "JPEG", quality=85)
        return Response(out.getvalue(), media_type="image/jpeg")

    @app.get("/demo/photo.jpg")
    def demo_photo():
        """A stand-in picture for trying the photo screens."""
        import io

        from PIL import Image, ImageDraw

        image = Image.new("RGB", (720, 960), (58, 52, 48))
        draw = ImageDraw.Draw(image)
        draw.ellipse((250, 180, 470, 440), fill=(150, 128, 112))
        draw.rounded_rectangle((170, 470, 550, 960), radius=120, fill=(88, 98, 120))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=85)
        return Response(out.getvalue(), media_type="image/jpeg")

    @app.get("/state")
    def get_state():
        live = live_state()
        return {key: live[key] for key in ("version", "view", "photo", "seconds_left", "camera_active")}

    @app.get("/camera/pending.jpg")
    def pending_photo():
        """The photo awaiting a thumbs up. Held in memory only; gone once answered."""
        photo = state.pending_photo()
        if photo is None:
            raise HTTPException(404, "no photo is waiting")
        return Response(photo, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/outfit/image/{index}")
    def outfit_image(index: int):
        """A picture of one item of today's outfit, fetched from Wardrowbe on the page's behalf."""
        picture = outfits.image(index) if outfits else None
        if picture is None:
            raise HTTPException(404, "no such picture")
        return Response(picture[0], media_type=picture[1], headers={"Cache-Control": "private, max-age=3600"})

    @app.post("/control/view/{direction}")
    def control_view(direction: str):
        """Switch views without a gesture, e.g. from a phone: curl -X POST .../control/view/next
        A view's own name works too: .../control/view/outfit"""
        if direction in state.views:
            state.show(direction, time.monotonic())
        elif direction in ("next", "previous"):
            state.switch_view(1 if direction == "next" else -1, time.monotonic())
        else:
            raise HTTPException(400, f"expected next, previous or one of: {', '.join(state.views)}")
        return {"view": state.view}

    @app.post("/control/outfit/{answer}")
    def control_outfit(answer: str):
        """Answer today's outfit without a gesture: accept keeps it, reject asks for another."""
        if answer not in ("accept", "reject"):
            raise HTTPException(400, "answer must be accept or reject")
        if not outfits:
            raise HTTPException(404, "no wardrobe is configured")
        if not outfits.answer(answer == "accept"):
            raise HTTPException(409, "there is no outfit waiting for an answer")
        return {"ok": True}

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    return app
