import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

from mirror_agenda.app import create_app
from mirror_agenda.camera import gestures as g
from mirror_agenda.camera.session import MirrorState
from mirror_agenda.config import Config, WardrobeConfig, load_config
from mirror_agenda.sources.wardrobe import OutfitService, WardrowbeClient, choose, parse_outfit

TZ = ZoneInfo("America/Los_Angeles")
DAY = date(2026, 12, 7)
USER = "0b0e7c1e-3f1f-4c55-9a59-1d2f6a4f9b11"


def item(position, name=None, **extra):
    return {
        "id": f"00000000-0000-0000-0000-00000000000{position}",
        "type": "top",
        "subtype": "sweater",
        "name": name,
        "primary_color": "cream",
        "thumbnail_path": f"{USER}/pic{position}_thumb.jpg",
        "image_path": f"{USER}/pic{position}.jpg",
        "position": position,
        **extra,
    }


def outfit(outfit_id="a1", status="pending", source="on_demand", **extra):
    return {
        "id": outfit_id,
        "occasion": "casual",
        "status": status,
        "source": source,
        "reasoning": "Warm layers for a wet morning.",
        "items": [item(1, "Trench coat"), item(0)],
        **extra,
    }


class FakeWardrowbe:
    """Just enough of Wardrowbe's API, with a record of what was asked of it."""

    def __init__(self, outfits=(), suggestions=(), mode="dev"):
        self.outfits = list(outfits)
        self.suggestions = list(suggestions)
        self.mode = mode
        self.calls = []
        self.sign_ins = []
        self.valid = {"token-1"}
        self.down = False
        self.refuse = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        self.calls.append((request.method, path))
        if self.down:
            raise httpx.ConnectError("down")
        if path == "/auth/sync":
            self.sign_ins.append(request)
            token = f"token-{len(self.sign_ins)}"
            self.valid = {token}
            return httpx.Response(200, json={"access_token": token})
        if request.headers.get("Authorization", "").removeprefix("Bearer ") not in self.valid:
            return httpx.Response(401, json={"detail": "Invalid or expired token"})
        if path == "/outfits" and request.method == "GET":
            assert request.url.params["date_from"] == request.url.params["date_to"] == DAY.isoformat()
            return httpx.Response(200, json={"outfits": self.outfits})
        if path == "/outfits/suggest":
            if self.refuse or not self.suggestions:
                return httpx.Response(400, json={"detail": "Not enough items", "error_code": "INSUFFICIENT_WARDROBE"})
            new = self.suggestions.pop(0)
            self.outfits.insert(0, new)
            return httpx.Response(200, json=new)
        if path.endswith(("/accept", "/reject")):
            _, _, outfit_id, verb = path.split("/")
            for o in self.outfits:
                if o["id"] == outfit_id:
                    o["status"] = verb + "ed"
            return httpx.Response(200, json={})
        if path.startswith("/images/"):
            return httpx.Response(200, content=b"PIC:" + path.encode(), headers={"content-type": "image/jpeg"})
        return httpx.Response(404)

    def count(self, method, path):
        return self.calls.count((method, path))


def make_service(fake, clock=None, **config):
    changes = []
    now = clock or [0.0]
    service = OutfitService(
        WardrobeConfig(enabled=True, base_url="http://wardrobe.test", **{"email": "Ada.L@example.com", **config}),
        httpx.Client(transport=httpx.MockTransport(fake)),
        on_change=lambda: changes.append(1),
        run=lambda job: job(),
        clock=lambda: now[0],
    )
    return service, changes, now


# ---- reading Wardrowbe's answers ---------------------------------------------

def test_parse_orders_items_and_names_unnamed_ones():
    parsed = parse_outfit(outfit(highlights=["Rain ready", 7], reasoning="x" * 900))
    assert [i.label for i in parsed.items] == ["Cream sweater", "Trench coat"]
    assert parsed.items[0].image_path == f"{USER}/pic0_thumb.jpg"
    assert parsed.highlights == ("Rain ready",)
    assert len(parsed.reasoning) <= 261 and parsed.awaiting_answer


def test_parse_drops_image_paths_that_are_not_wardrowbe_storage_paths():
    parsed = parse_outfit(outfit(items=[item(0, thumbnail_path="../../auth/session", image_path=None)]))
    assert parsed.items[0].image_path == ""


def test_choose_prefers_the_accepted_outfit_then_the_newest_open_one():
    listed = [outfit("new"), outfit("old", status="accepted"), outfit("no", status="rejected")]
    assert choose(listed).id == "old"
    assert choose([outfit("no", status="rejected"), outfit("p", source="pairing"), outfit("open", status="sent")]).id == "open"
    assert choose([outfit("no", status="skipped"), outfit("gone", status="expired")]) is None


def test_hand_built_and_worn_outfits_cannot_be_answered():
    assert not parse_outfit(outfit(source="manual")).awaiting_answer
    assert not parse_outfit(outfit(feedback={"worn_at": "2026-12-07"})).awaiting_answer


# ---- signing in --------------------------------------------------------------

def test_dev_sign_in_uses_the_same_identity_as_wardrowbes_web_page():
    fake = FakeWardrowbe([outfit()])
    service, _, _ = make_service(fake)
    assert service.get(DAY).outfit.id == "a1"
    body = json.loads(fake.sign_ins[0].content)
    assert body == {"external_id": "ada-l-example-com", "email": "Ada.L@example.com", "display_name": "Ada.L"}


def test_forward_auth_sign_in_sends_the_proxy_headers():
    fake = FakeWardrowbe([outfit()])
    service, _, _ = make_service(fake, forward_auth_secret="s" * 32, user="ada")
    service.get(DAY)
    headers = fake.sign_ins[0].headers
    assert headers["X-Forward-Auth-Secret"] == "s" * 32
    assert headers["Remote-User"] == "ada" and headers["Remote-Email"] == "Ada.L@example.com"
    assert fake.sign_ins[0].content == b""


def test_an_expired_token_is_renewed_once():
    fake = FakeWardrowbe([outfit()])
    service, _, now = make_service(fake)
    service.get(DAY)
    fake.valid = set()  # the 7 days are up
    now[0] += 500
    assert service.get(DAY).outfit.id == "a1"
    assert len(fake.sign_ins) == 2


def test_a_pasted_token_is_used_as_is_and_never_renewed():
    fake = FakeWardrowbe([outfit()])
    service, _, now = make_service(fake, token="token-1", email="")
    assert service.get(DAY).outfit.id == "a1" and not fake.sign_ins
    fake.valid = set()
    now[0] += 500
    assert service.get(DAY).stale and not fake.sign_ins


# ---- the day's outfit --------------------------------------------------------

def test_outfit_is_cached_and_refreshed_after_two_minutes():
    fake = FakeWardrowbe([outfit()])
    service, changes, now = make_service(fake)
    service.get(DAY)
    service.get(DAY)
    assert fake.count("GET", "/outfits") == 1 and len(changes) == 1
    now[0] += 121
    service.get(DAY)
    assert fake.count("GET", "/outfits") == 2 and len(changes) == 1  # nothing new: no redraw


def test_a_suggestion_is_only_requested_while_the_outfit_view_is_up():
    fake = FakeWardrowbe(suggestions=[outfit("s1")])
    service, _, _ = make_service(fake)
    assert service.get(DAY).note == "No outfit chosen for today"
    assert fake.count("POST", "/outfits/suggest") == 0
    assert service.get(DAY, wanted=True).outfit.id == "s1"
    assert fake.count("POST", "/outfits/suggest") == 1


def test_suggest_can_be_turned_off_and_occasion_is_passed_on():
    fake = FakeWardrowbe(suggestions=[outfit("s1")])
    service, _, _ = make_service(fake, suggest=False)
    assert service.get(DAY, wanted=True).outfit is None and fake.count("POST", "/outfits/suggest") == 0

    seen = []

    def handler(request):
        if request.url.path.endswith("/suggest"):
            seen.append(json.loads(request.content))
        return fake(request)

    client = WardrowbeClient(
        WardrobeConfig(enabled=True, base_url="http://w.test", email="a@b.co", occasion="office"),
        httpx.Client(transport=httpx.MockTransport(handler)),
    )
    client.suggest()
    assert seen == [{"occasion": "office"}]


def test_a_refused_suggestion_is_not_asked_for_again_that_day():
    fake = FakeWardrowbe()
    service, _, now = make_service(fake)
    assert "Add more clothes" in service.get(DAY, wanted=True).note
    now[0] += 500
    service.get(DAY, wanted=True)
    assert fake.count("POST", "/outfits/suggest") == 1
    fake.suggestions.append(outfit("tomorrow"))
    assert service.get(date(2026, 12, 8), wanted=True).outfit is None  # the fake only lists DAY
    assert fake.count("POST", "/outfits/suggest") == 1


def test_wardrowbe_being_down_keeps_the_last_outfit_and_backs_off():
    fake = FakeWardrowbe([outfit()])
    service, _, now = make_service(fake)
    service.get(DAY)
    fake.down = True
    now[0] += 121
    shown = service.get(DAY)
    assert shown.outfit.id == "a1" and shown.stale
    calls = len(fake.calls)
    now[0] += 30
    service.get(DAY)
    assert len(fake.calls) == calls  # still backing off
    fake.down = False
    now[0] += 31
    assert not service.get(DAY).stale


def test_down_from_the_start_says_so():
    fake = FakeWardrowbe()
    fake.down = True
    service, _, _ = make_service(fake)
    assert service.get(DAY, wanted=True).note == "Wardrobe unavailable"


def test_a_slow_suggestion_shows_a_waiting_note_meanwhile():
    fake = FakeWardrowbe(suggestions=[outfit("s1")])
    jobs = []
    service = OutfitService(
        WardrobeConfig(enabled=True, base_url="http://w.test", email="a@b.co"),
        httpx.Client(transport=httpx.MockTransport(fake)),
        run=jobs.append,
    )
    assert service.get(DAY, wanted=True).note == "Choosing an outfit…"
    assert service.get(DAY, wanted=True).note == "Choosing an outfit…" and len(jobs) == 1
    jobs.pop()()
    assert service.get(DAY, wanted=True).outfit.id == "s1"


# ---- answering ---------------------------------------------------------------

def test_thumbs_up_accepts_in_wardrowbe():
    fake = FakeWardrowbe([outfit()])
    service, changes, _ = make_service(fake)
    service.get(DAY)
    assert service.answer(True)
    assert fake.outfits[0]["status"] == "accepted"
    shown = service.get(DAY).outfit
    assert shown.status == "accepted" and not shown.awaiting_answer
    assert not service.answer(True)  # nothing left to answer
    assert fake.count("POST", "/outfits/a1/accept") == 1


def test_thumbs_down_rejects_and_brings_another():
    fake = FakeWardrowbe([outfit()], suggestions=[outfit("s2")])
    service, _, _ = make_service(fake)
    service.get(DAY)
    assert service.answer(False)
    assert fake.outfits[1]["status"] == "rejected"
    assert service.get(DAY).outfit.id == "s2"


def test_an_answer_that_did_not_reach_wardrowbe_is_undone():
    fake = FakeWardrowbe([outfit()])
    service, _, _ = make_service(fake)
    service.get(DAY)
    fake.down = True
    assert service.answer(True)
    shown = service.get(DAY)
    assert shown.outfit.status == "pending" and shown.stale


def test_no_answer_without_an_outfit():
    service, _, _ = make_service(FakeWardrowbe())
    assert not service.answer(True)


# ---- pictures ----------------------------------------------------------------

def test_pictures_are_fetched_with_the_token_and_cached():
    fake = FakeWardrowbe([outfit()])
    service, _, _ = make_service(fake)
    assert service.image(0) is None  # no outfit known yet
    service.get(DAY)
    content, kind = service.image(0)
    assert content == f"PIC:/images/{USER}/pic0_thumb.jpg".encode() and kind == "image/jpeg"
    service.image(0)
    assert fake.count("GET", f"/images/{USER}/pic0_thumb.jpg") == 1
    assert service.image(5) is None and service.image(-1) is None


# ---- state and gestures ------------------------------------------------------

def test_outfit_view_is_one_swipe_back_and_lingers(tmp_path):
    answers = []
    state = MirrorState(tmp_path, views=("today", "tomorrow", "week", "outfit"), linger={"outfit": 300},
                        on_outfit_answer=answers.append)
    state.command(g.CONFIRM, 0)
    assert answers == []  # thumbs mean nothing on other views
    state.command(g.PREVIOUS, 0)
    assert state.view == "outfit"
    state.tick(200)
    assert state.view == "outfit"
    state.command(g.REJECT, 200)
    state.command(g.CONFIRM, 210)
    assert answers == [False, True]
    state.tick(509)
    assert state.view == "outfit"  # an answer restarts the wait
    state.tick(510)
    assert state.view == "today"


def test_thumbs_still_answer_the_photo_first(tmp_path):
    answers = []
    state = MirrorState(tmp_path / "photos", lambda: b"JPEG", views=("today", "outfit"), on_outfit_answer=answers.append)
    state.show("outfit", 0)
    state.command(g.PHOTO, 0)
    state.tick(3)
    state.command(g.CONFIRM, 4)
    assert state.photo == "saved" and answers == []


# ---- the app -----------------------------------------------------------------

def make_app(fake, tmp_path, **wardrobe):
    def handler(request):
        if request.url.host == "wardrobe.test":
            return fake(request)
        return httpx.Response(503)

    config = Config(
        timezone="America/Los_Angeles",
        wardrobe=WardrobeConfig(enabled=True, base_url="http://wardrobe.test", **{"email": "ada@example.com", **wardrobe}),
    )
    state = MirrorState(tmp_path / "photos")
    app = create_app(
        config,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock=lambda: datetime(2026, 12, 7, 7, 12, tzinfo=TZ),
        state=state,
        wardrobe_runner=lambda job: job(),
    )
    return TestClient(app), state


def test_outfit_view_renders_and_proxies_pictures(tmp_path):
    fake = FakeWardrowbe([outfit(reasoning="Warm <b>layers</b>")])
    client, state = make_app(fake, tmp_path)
    assert "view-outfit" not in client.get("/").text
    assert client.post("/control/view/outfit").json() == {"view": "outfit"}
    page = client.get("/").text
    assert "view-outfit" in page and "Trench coat" in page and "Cream sweater" in page
    assert "Warm &lt;b&gt;layers&lt;/b&gt;" in page  # model text is never trusted as markup
    assert '/outfit/image/0?o=a1' in page and "wardrobe.test" not in page
    assert "Thumbs up" not in page  # no camera, no gesture hint
    picture = client.get("/outfit/image/1")
    assert picture.content == f"PIC:/images/{USER}/pic1_thumb.jpg".encode()
    assert client.get("/outfit/image/7").status_code == 404
    # previous from today lands on the outfit too
    state.show("today", 0)
    assert client.post("/control/view/previous").json() == {"view": "outfit"}


def test_outfit_can_be_answered_over_http_and_the_page_redraws(tmp_path):
    fake = FakeWardrowbe([outfit()], suggestions=[outfit("s2", items=[item(0, "Rain jacket")])])
    client, state = make_app(fake, tmp_path)
    client.post("/control/view/outfit")
    client.get("/")
    before = client.get("/state").json()["version"]
    assert client.post("/control/outfit/reject").json() == {"ok": True}
    assert client.get("/state").json()["version"] > before
    assert "Rain jacket" in client.get("/").text
    client.post("/control/outfit/accept")
    assert "Chosen for today" in client.get("/").text
    assert client.post("/control/outfit/accept").status_code == 409
    assert client.post("/control/outfit/maybe").status_code == 400


def test_gesture_answers_reach_wardrowbe(tmp_path):
    fake = FakeWardrowbe([outfit()])
    client, state = make_app(fake, tmp_path)
    client.post("/control/view/outfit")
    client.get("/")
    state.command(g.CONFIRM, 1)
    assert fake.outfits[0]["status"] == "accepted"


def test_preview_of_another_day_never_shows_or_fetches_the_outfit(tmp_path):
    fake = FakeWardrowbe([outfit()])
    client, _ = make_app(fake, tmp_path)
    client.post("/control/view/outfit")
    page = client.get("/preview", params={"at": "2026-12-20T07:00"}).text
    assert "view-today" in page and fake.calls == []


def test_without_a_wardrobe_there_is_no_outfit_view(tmp_path):
    app = create_app(Config(), client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))),
                     state=MirrorState(tmp_path))
    client = TestClient(app)
    assert client.post("/control/view/outfit").status_code == 400
    assert client.post("/control/view/previous").json() == {"view": "week"}
    assert client.post("/control/outfit/accept").status_code == 404
    assert client.get("/outfit/image/0").status_code == 404


def test_demo_outfit_view(tmp_path):
    client, _ = make_app(FakeWardrowbe(), tmp_path)
    page = client.get("/demo", params={"view": "outfit"}).text
    assert "Camel trench coat" in page and "/demo/outfit/0?o=demo" in page
    assert client.get("/demo/outfit/0").headers["content-type"] == "image/jpeg"
    assert client.get("/demo/outfit/9").status_code == 404
    assert "No outfit chosen" in client.get("/demo", params={"view": "outfit", "scenario": "empty"}).text


def test_config_reads_wardrobe_settings_and_secrets(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[wardrobe]\nenabled = true\nbase_url = "http://nas:8000"\nemail = "ada@example.com"\nview_seconds = 5\n')
    config = load_config(path, env={"WARDROWBE_FORWARD_AUTH_SECRET": "sec"})
    assert config.wardrobe.ready and config.wardrobe.forward_auth_secret == "sec"
    assert config.wardrobe.view_seconds == 30 and config.wardrobe.suggest
    assert not load_config(tmp_path / "none.toml", env={}).wardrobe.ready
    path.write_text('[wardrobe]\nenabled = true\n')
    assert not load_config(path, env={}).wardrobe.ready  # no account named
    assert load_config(path, env={"WARDROWBE_TOKEN": "t"}).wardrobe.ready
    path.write_text('[wardrobe]\nbase_url = "nas:8000"\n')
    try:
        load_config(path, env={})
    except ValueError as exc:
        assert "base_url" in str(exc)
    else:
        raise AssertionError("a base_url without http:// must be refused")
