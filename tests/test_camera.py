import io
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from mirror_agenda.app import create_app
from mirror_agenda.camera import gestures as g
from mirror_agenda.camera.gestures import GestureInterpreter, Observation
from mirror_agenda.camera.loop import CameraLoop
from mirror_agenda.camera.mirror_api import MirrorCamera
from mirror_agenda.camera.session import MirrorState
from mirror_agenda.config import Config, load_config
from mirror_agenda.model import DayForecast, Event, Weather
from mirror_agenda.page import build_context

TZ = ZoneInfo("America/Los_Angeles")


def feed(interp, label, start, seconds, x=0.5, step=0.25):
    """Show the same pose for a while; return every command produced."""
    out, t = [], start
    while t <= start + seconds + 1e-9:
        command = interp.update(Observation(label, x), t)
        if command:
            out.append(command)
        t += step
    return out


# ---- gestures ---------------------------------------------------------------

def test_pose_must_be_held_and_fires_once():
    interp = GestureInterpreter(hold_seconds=1.0)
    assert feed(interp, g.THUMB_UP, 0, 0.75) == []  # too short
    assert feed(interp, g.THUMB_UP, 1.0, 3.0) == [g.CONFIRM]  # still held: only once


def test_each_pose_maps_to_its_command():
    for label, command in [(g.POINTING_UP, g.PHOTO), (g.THUMB_UP, g.CONFIRM), (g.THUMB_DOWN, g.REJECT)]:
        assert feed(GestureInterpreter(), label, 0, 1.25) == [command]


def test_hold_survives_a_flicker_but_not_a_real_gap():
    interp = GestureInterpreter(hold_seconds=1.0, gap_seconds=0.6)
    interp.update(Observation(g.POINTING_UP, 0.5), 0.0)
    interp.update(Observation(None), 0.25)  # recogniser missed a frame
    interp.update(Observation(g.POINTING_UP, 0.5), 0.5)
    assert interp.update(Observation(g.POINTING_UP, 0.5), 1.0) == g.PHOTO

    interp = GestureInterpreter(hold_seconds=1.0, gap_seconds=0.6)
    interp.update(Observation(g.POINTING_UP, 0.5), 0.0)
    interp.update(Observation(None), 0.9)  # hand really went away
    assert interp.update(Observation(g.POINTING_UP, 0.5), 1.0) is None


def test_changing_pose_restarts_the_hold():
    interp = GestureInterpreter(hold_seconds=1.0)
    interp.update(Observation(g.THUMB_DOWN, 0.5), 0.0)
    interp.update(Observation(g.THUMB_DOWN, 0.5), 0.75)
    assert interp.update(Observation(g.THUMB_UP, 0.5), 1.0) is None


def test_swipe_direction_and_cooldown():
    interp = GestureInterpreter()
    assert interp.update(Observation(g.OPEN_PALM, 0.30), 0.0) is None
    assert interp.update(Observation(g.OPEN_PALM, 0.45), 0.25) is None
    assert interp.update(Observation(g.OPEN_PALM, 0.62), 0.5) == g.NEXT
    assert interp.update(Observation(g.OPEN_PALM, 0.90), 0.75) is None  # cooling down
    interp = GestureInterpreter()
    interp.update(Observation(g.OPEN_PALM, 0.8), 0.0)
    assert interp.update(Observation(g.OPEN_PALM, 0.5), 0.5) == g.PREVIOUS


def test_still_or_slow_palm_is_not_a_swipe():
    interp = GestureInterpreter()
    assert feed(interp, g.OPEN_PALM, 0, 5) == []
    slow = GestureInterpreter()
    assert [slow.update(Observation(g.OPEN_PALM, 0.2 + 0.03 * i), i * 0.5) for i in range(12)] == [None] * 12


def test_photo_pose_is_configurable():
    assert feed(GestureInterpreter(photo_label=g.VICTORY), g.VICTORY, 0, 1.25) == [g.PHOTO]
    assert feed(GestureInterpreter(photo_label=g.VICTORY), g.POINTING_UP, 0, 3) == []


def test_unknown_poses_do_nothing():
    assert feed(GestureInterpreter(), "ILoveYou", 0, 3) == []
    assert feed(GestureInterpreter(), None, 0, 3, x=None) == []


# ---- photo session ----------------------------------------------------------

def make_state(tmp_path, still=b"JPEGDATA", **kw):
    shots = []

    def take():
        shots.append(1)
        if isinstance(still, Exception):
            raise still
        return still

    state = MirrorState(tmp_path / "photos", take, today=lambda: date(2026, 12, 7), **kw)
    return state, shots


def saved(tmp_path):
    folder = tmp_path / "photos"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_photo_is_saved_only_after_thumbs_up(tmp_path):
    state, shots = make_state(tmp_path)
    state.command(g.PHOTO, 0)
    assert state.photo == "countdown" and not shots
    state.tick(2.9)
    assert not shots  # still counting down
    state.tick(3.0)
    assert state.photo == "preview" and state.pending_photo() == b"JPEGDATA"
    assert saved(tmp_path) == []  # shown, but not on disk
    state.command(g.CONFIRM, 5)
    assert state.photo == "saved" and state.pending_photo() is None
    assert saved(tmp_path) == ["2026-12-07.jpg"]
    assert (tmp_path / "photos" / "2026-12-07.jpg").read_bytes() == b"JPEGDATA"
    state.tick(8.1)
    assert state.photo == "idle"


def test_thumbs_down_discards(tmp_path):
    state, _ = make_state(tmp_path)
    state.command(g.PHOTO, 0)
    state.tick(3)
    state.command(g.REJECT, 4)
    assert state.photo == "discarded" and state.pending_photo() is None and saved(tmp_path) == []


def test_no_answer_discards(tmp_path):
    state, _ = make_state(tmp_path, confirm_seconds=15)
    state.command(g.PHOTO, 0)
    state.tick(3)
    state.tick(17.9)
    assert state.photo == "preview"
    state.tick(18)
    assert state.photo == "discarded" and state.pending_photo() is None and saved(tmp_path) == []


def test_countdown_can_be_cancelled_before_any_capture(tmp_path):
    state, shots = make_state(tmp_path)
    state.command(g.PHOTO, 0)
    state.command(g.REJECT, 1)
    state.tick(10)
    assert not shots and saved(tmp_path) == []


def test_thumbs_up_without_a_pending_photo_does_nothing(tmp_path):
    state, shots = make_state(tmp_path)
    state.command(g.CONFIRM, 0)
    state.tick(10)
    assert state.photo == "idle" and not shots and saved(tmp_path) == []


def test_other_gestures_are_ignored_while_a_photo_waits(tmp_path):
    state, shots = make_state(tmp_path)
    state.command(g.PHOTO, 0)
    state.tick(3)
    state.command(g.NEXT, 4)
    state.command(g.PHOTO, 4)
    assert state.view == "today" and state.photo == "preview" and len(shots) == 1


def test_capture_failure_is_reported_and_keeps_nothing(tmp_path):
    state, _ = make_state(tmp_path, still=RuntimeError("camera busy"))
    state.command(g.PHOTO, 0)
    state.tick(3)
    assert state.photo == "failed" and state.pending_photo() is None and saved(tmp_path) == []


def test_camera_going_off_drops_a_pending_photo(tmp_path):
    state, _ = make_state(tmp_path)
    state.set_camera_active(True)
    state.command(g.PHOTO, 0)
    state.tick(3)
    state.set_camera_active(False)
    assert state.pending_photo() is None and saved(tmp_path) == []


def test_retake_replaces_the_days_photo(tmp_path):
    state, _ = make_state(tmp_path)
    for start in (0, 100):
        state.command(g.PHOTO, start)
        state.tick(start + 3)
        state.command(g.CONFIRM, start + 4)
        state.tick(start + 10)
    assert saved(tmp_path) == ["2026-12-07.jpg"]


def test_views_cycle_and_return_to_today(tmp_path):
    state, _ = make_state(tmp_path, view_seconds=60)
    before = state.version
    state.command(g.NEXT, 0)
    assert state.view == "tomorrow" and state.version > before
    state.command(g.NEXT, 1)
    assert state.view == "week"
    state.command(g.PREVIOUS, 2)
    assert state.view == "tomorrow"
    state.tick(61.9)
    assert state.view == "tomorrow"
    state.tick(62)
    assert state.view == "today"


def test_photo_gesture_is_inert_without_a_camera(tmp_path):
    state = MirrorState(tmp_path)
    state.command(g.PHOTO, 0)
    assert state.photo == "idle"


# ---- loop -------------------------------------------------------------------

class FakeMirror:
    def __init__(self, sleeping=False, fail=False):
        self.frames = 0
        self._sleeping, self._fail = sleeping, fail

    def frame(self):
        if self._fail:
            raise httpx.ConnectError("mirror off")
        self.frames += 1
        return b"frame"

    def sleeping(self):
        return self._sleeping


def make_loop(tmp_path, mirror, script, hour=7):
    clock = [0.0]
    state, shots = make_state(tmp_path)
    poses = iter(script)
    loop = CameraLoop(
        mirror,
        lambda jpeg: next(poses, Observation()),
        state,
        GestureInterpreter(),
        wall_clock=lambda: datetime(2026, 12, 7, hour, 0, tzinfo=TZ),
        monotonic=lambda: clock[0],
    )

    def run(steps):
        for _ in range(steps):
            loop.step()
            clock[0] += 0.25

    return loop, state, shots, run


def test_loop_runs_a_full_photo_session(tmp_path):
    script = [Observation(g.POINTING_UP, 0.5)] * 6 + [Observation()] * 14 + [Observation(g.THUMB_UP, 0.5)] * 6
    loop, state, shots, run = make_loop(tmp_path, FakeMirror(), script)
    run(6)
    assert state.photo == "countdown" and state.camera_active
    run(14)
    assert state.photo == "preview" and len(shots) == 1
    run(6)
    assert state.photo == "saved" and saved(tmp_path) == ["2026-12-07.jpg"]


def test_loop_reads_nothing_outside_hours_or_while_mirror_sleeps(tmp_path):
    mirror = FakeMirror()
    loop, state, _, run = make_loop(tmp_path, mirror, [], hour=2)
    run(8)
    assert mirror.frames == 0 and not state.camera_active

    asleep = FakeMirror(sleeping=True)
    loop, state, _, run = make_loop(tmp_path, asleep, [])
    run(8)
    assert asleep.frames == 0 and not state.camera_active


def test_loop_pauses_after_an_error(tmp_path):
    mirror = FakeMirror(fail=True)
    loop, state, _, run = make_loop(tmp_path, mirror, [])
    run(4)
    assert not state.camera_active
    mirror._fail = False
    run(4)  # still inside the pause
    assert mirror.frames == 0
    run(20)
    assert mirror.frames > 0 and state.camera_active


# ---- mirror client, config, pages -------------------------------------------

def test_mirror_client_sends_token_and_parses_answers():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path.endswith("/automation"):
            return httpx.Response(200, json={"sleeping": True})
        if request.url.path.endswith("/camera"):
            return httpx.Response(200, json={"enabled": True})
        return httpx.Response(200, content=b"\xff\xd8jpeg")

    cam = MirrorCamera("mirror.test", "tok", httpx.Client(transport=httpx.MockTransport(handler)))
    assert cam.frame() == b"\xff\xd8jpeg" and cam.still() == b"\xff\xd8jpeg"
    assert cam.sleeping() is True and cam.info() == {"enabled": True}
    assert ("POST", "/api/v1/camera/still", "Bearer tok") in seen
    assert all(auth == "Bearer tok" for _, _, auth in seen)


def test_mirror_client_raises_when_camera_setting_is_off():
    cam = MirrorCamera("m", "t", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(409))))
    with pytest.raises(httpx.HTTPStatusError):
        cam.frame()


def test_camera_config_defaults_off_and_needs_host_and_token(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("")
    assert not load_config(path, env={}).camera.enabled
    path.write_text('[camera]\nenabled = true\nmirror_host = "192.168.1.50"\nrotate = 90\n')
    assert not load_config(path, env={}).camera.ready  # no token
    cfg = load_config(path, env={"MIRROR_TOKEN": "t"}).camera
    assert cfg.ready and cfg.rotate == 90 and cfg.active_start == time(5, 30)
    path.write_text("[camera]\nrotate = 45\n")
    with pytest.raises(ValueError):
        load_config(path, env={})


def test_orient_rotates_and_mirrors():
    from PIL import Image

    from mirror_agenda.camera.images import orient

    image = Image.new("RGB", (40, 20), "black")
    image.paste((255, 255, 255), (0, 0, 10, 10))  # white block top-left
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95)
    out = Image.open(io.BytesIO(orient(buffer.getvalue(), rotate=90, mirror=False)))
    assert out.size == (20, 40) and out.getpixel((17, 3))[0] > 200  # block moved to top-right
    flipped = Image.open(io.BytesIO(orient(buffer.getvalue(), rotate=0, mirror=True)))
    assert flipped.getpixel((37, 3))[0] > 200 and flipped.getpixel((3, 3))[0] < 60


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


EVENTS = [
    Event("Dentist", at(7, 8, 30), at(7, 9, 15)),
    Event("Flight", at(8, 8, 5), at(8, 10, 20), location="SFO", calendar="Family"),
    Event("Conference", at(8, 0), at(10, 0), all_day=True),
    Event("Book club", at(10, 19), at(10, 21)),
]
WX = Weather(48, 44, "Light rain", 56, 43, 70, "F", (DayForecast(date(2026, 12, 8), "Overcast", 54, 44, 30),))


def test_tomorrow_view():
    view = build_context(at(7, 7, 12), EVENTS, WX, None, view="tomorrow", show_tags=True)["tomorrow_view"]
    assert view["date"] == "Tuesday, December 8"
    assert [(r.time, r.title, r.tag) for r in view["rows"]] == [("8:05", "Flight", "Family")]
    assert view["all_day"] == [("Conference", "")]
    assert view["forecast"].description == "Overcast"


def test_week_view():
    week = build_context(at(7, 7, 12), EVENTS, WX, None, view="week")["week"]
    assert len(week) == 7 and week[0]["name"] == "Today" and week[1]["name"] == "Tue"
    assert [i["title"] for i in week[0]["items"]] == ["Dentist"]
    assert [i["title"] for i in week[1]["items"]] == ["Conference", "Flight"]  # all-day first
    assert [i["title"] for i in week[2]["items"]] == ["Conference"]
    assert week[3]["items"][0]["time"] == "7:00" and week[4]["items"] == []
    assert week[1]["forecast"].high == 54 and week[0]["forecast"] is None


def test_week_view_caps_items_per_day():
    busy = [Event(f"E{h}", at(7, h), at(7, h + 1)) for h in range(8, 14)]
    today = build_context(at(7, 7), busy, None, None, view="week")["week"][0]
    assert len(today["items"]) == 3 and today["more"] == 3


def make_app(tmp_path, take_still=lambda: b"\xff\xd8photo"):
    state = MirrorState(tmp_path / "photos", take_still, today=lambda: date(2026, 12, 7))
    handler = lambda request: httpx.Response(503)  # noqa: E731 - no calendar or weather needed
    app = create_app(
        Config(timezone="America/Los_Angeles"),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=lambda: at(7, 7, 12),
        state=state,
    )
    return TestClient(app), state


def test_state_endpoint_and_view_switching(tmp_path):
    client, state = make_app(tmp_path)
    first = client.get("/state").json()
    assert first["view"] == "today" and first["photo"] == "idle" and first["camera_active"] is False
    assert client.post("/control/view/next").json() == {"view": "tomorrow"}
    assert client.get("/state").json()["version"] > first["version"]
    assert "Tomorrow" in client.get("/").text and "view-tomorrow" in client.get("/").text
    client.post("/control/view/next")
    assert "This week" in client.get("/").text
    assert client.post("/control/view/sideways").status_code == 400


def test_pending_photo_is_served_only_while_waiting(tmp_path):
    import time as real_time

    client, state = make_app(tmp_path)
    assert client.get("/camera/pending.jpg").status_code == 404
    now = real_time.monotonic()
    state.command(g.PHOTO, now - 10)  # countdown already over
    state.tick(now)
    response = client.get("/camera/pending.jpg")
    assert response.status_code == 200 and response.content == b"\xff\xd8photo"
    assert response.headers["cache-control"] == "no-store"
    page = client.get("/").text
    assert "Keep this photo?" in page and "/camera/pending.jpg?v=" in page
    state.command(g.REJECT, real_time.monotonic())
    assert client.get("/camera/pending.jpg").status_code == 404
    assert "Discarded" in client.get("/").text
    assert not (tmp_path / "photos").exists()


def test_there_is_no_endpoint_that_takes_or_saves_a_photo(tmp_path):
    client, state = make_app(tmp_path)
    paths = {(m, r.path) for r in client.app.routes for m in getattr(r, "methods", [])}
    writes = {p for m, p in paths if m in ("POST", "PUT", "DELETE", "PATCH")}
    assert writes == {"/control/view/{direction}", "/control/outfit/{answer}"}  # neither touches the camera


def test_demo_views_and_photo_screens_render(tmp_path):
    client, _ = make_app(tmp_path)
    assert "This week" in client.get("/demo", params={"view": "week"}).text
    assert "Holiday party" in client.get("/demo", params={"view": "week"}).text
    assert "Flight to Seattle" in client.get("/demo", params={"view": "tomorrow"}).text
    assert "Keep this photo?" in client.get("/demo", params={"photo": "preview"}).text
    assert "camera-dot" in client.get("/demo", params={"photo": "countdown"}).text
    assert client.get("/demo/photo.jpg").headers["content-type"] == "image/jpeg"
    assert client.get("/demo", params={"view": "month"}).status_code == 400
