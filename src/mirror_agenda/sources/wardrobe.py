"""Today's outfit, read from a Wardrowbe server (https://github.com/Anyesh/wardrowbe).

Wardrowbe keeps the closet and picks the outfits; this module only reads the day's outfit,
passes on a yes or no, and fetches the item pictures so the Mirror never talks to Wardrowbe
itself. Everything slow runs in the background so the page never waits.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import date
from typing import Callable

import httpx

from ..config import WardrobeConfig
from ..model import Outfit, OutfitItem

log = logging.getLogger(__name__)

API = "/api/v1"
MAX_ITEMS = 9  # what fits on the panel
MAX_REASONING = 260
# Wardrowbe stores pictures as "<user uuid>/<file>"; nothing else is ever requested.
IMAGE_PATH = re.compile(r"^[0-9a-fA-F-]{36}/[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$")
AWAITING = ("pending", "sent", "viewed")


class SuggestionRefused(Exception):
    """Wardrowbe answered, and will not suggest an outfit (too few clothes, AI switched off)."""


def _shorten(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[: end + 1] if end > 40 else cut.rsplit(" ", 1)[0] + "…"


def _label(item: dict) -> str:
    if item.get("name"):
        return _shorten(item["name"], 40)
    kind = (item.get("subtype") or item.get("type") or "item").replace("_", " ").replace("-", " ")
    colour = (item.get("primary_color") or "").replace("_", " ").replace("-", " ")
    return _shorten(f"{colour} {kind}".strip().capitalize(), 40)


def parse_outfit(data: dict) -> Outfit:
    items = []
    for item in sorted(data.get("items") or [], key=lambda i: i.get("position", 0)):
        path = item.get("thumbnail_path") or item.get("image_path") or ""
        items.append(
            OutfitItem(
                label=_label(item),
                kind=(item.get("subtype") or item.get("type") or "").replace("_", " "),
                image_path=path if IMAGE_PATH.match(path) else "",
            )
        )
    feedback = data.get("feedback") or {}
    return Outfit(
        id=str(data["id"]),
        items=tuple(items[:MAX_ITEMS]),
        status=str(data.get("status") or "pending"),
        name=_shorten(data.get("name") or "", 60),
        occasion=str(data.get("occasion") or "").replace("_", " ").replace("-", " "),
        reasoning=_shorten(data.get("reasoning") or "", MAX_REASONING),
        highlights=tuple(_shorten(h, 80) for h in (data.get("highlights") or []) if isinstance(h, str))[:3],
        # Wardrowbe refuses a yes or no on outfits built by hand or already worn.
        answerable=data.get("source") != "manual" and not feedback.get("worn_at"),
    )


def choose(outfits: list[dict]) -> Outfit | None:
    """Pick the outfit to show from the day's list (newest first): a chosen one, else an open one."""
    usable = [o for o in outfits if o.get("source") != "pairing" and o.get("items")]
    for wanted in (("accepted",), AWAITING):
        for outfit in usable:
            if outfit.get("status") in wanted:
                return parse_outfit(outfit)
    return None


class WardrowbeClient:
    def __init__(self, config: WardrobeConfig, client: httpx.Client):
        self._config = config
        self._client = client
        self._base = config.base_url.rstrip("/") + API
        self._token = config.token
        self._lock = threading.Lock()

    # ---- signing in --------------------------------------------------------
    def _sign_in(self) -> str:
        """Get a session token the way Wardrowbe's own web page does. Tokens last 7 days."""
        config = self._config
        name = config.email.split("@")[0]
        if config.forward_auth_secret:
            # Wardrowbe is behind an authenticating proxy; present what that proxy would.
            response = self._client.post(
                self._base + "/auth/sync",
                headers={
                    "X-Forward-Auth-Secret": config.forward_auth_secret,
                    "Remote-User": config.user or name,
                    "Remote-Email": config.email,
                },
                timeout=15,
            )
        else:
            # Development login, Wardrowbe's default. The id must match the one its web page
            # derives from the email, or signing in here would sign the web page out.
            response = self._client.post(
                self._base + "/auth/sync",
                json={
                    "external_id": re.sub(r"[^a-z0-9]", "-", config.email, flags=re.I).lower(),
                    "email": config.email,
                    "display_name": name,
                },
                timeout=15,
            )
        response.raise_for_status()
        return response.json()["access_token"]

    def _request(self, method: str, path: str, *, timeout: float = 15, **kwargs) -> httpx.Response:
        for attempt in (1, 2):
            with self._lock:
                if not self._token:
                    self._token = self._sign_in()
                token = self._token
            response = self._client.request(
                method, self._base + path, headers={"Authorization": f"Bearer {token}"}, timeout=timeout, **kwargs
            )
            # An expired token: sign in again once. A pasted token cannot be renewed.
            if response.status_code == 401 and attempt == 1 and not self._config.token:
                with self._lock:
                    if self._token == token:
                        self._token = ""
                continue
            return response
        return response

    # ---- outfits -----------------------------------------------------------
    def outfit_for(self, day: date) -> Outfit | None:
        response = self._request(
            "GET", "/outfits", params={"date_from": day.isoformat(), "date_to": day.isoformat(), "page_size": 20}
        )
        response.raise_for_status()
        return choose(response.json().get("outfits") or [])

    def suggest(self) -> Outfit:
        body = {"occasion": self._config.occasion} if self._config.occasion else {}
        response = self._request("POST", "/outfits/suggest", json=body, timeout=self._config.timeout_seconds)
        if response.status_code == 400 or "AI_SUGGESTIONS_DISABLED" in response.text:
            raise SuggestionRefused(response.text[:200])
        response.raise_for_status()
        return parse_outfit(response.json())

    def answer(self, outfit_id: str, accept: bool) -> None:
        response = self._request("POST", f"/outfits/{outfit_id}/{'accept' if accept else 'reject'}")
        if response.status_code != 409:  # 409: already answered elsewhere, which is fine
            response.raise_for_status()

    def image(self, path: str) -> tuple[bytes, str]:
        if not IMAGE_PATH.match(path):
            raise ValueError("unexpected image path")
        response = self._request("GET", f"/images/{path}")
        response.raise_for_status()
        return response.content, response.headers.get("content-type", "image/jpeg")


@dataclass(frozen=True)
class OutfitNow:
    outfit: Outfit | None
    note: str = ""  # what to say when there is no outfit to show
    stale: bool = False  # Wardrowbe could not be reached; this is what was last known


def _in_thread(job: Callable[[], None]) -> None:
    threading.Thread(target=job, name="wardrobe", daemon=True).start()


class OutfitService:
    """Keeps the day's outfit in memory and refreshes it in the background."""

    FRESH_SECONDS = 120
    RETRY_SECONDS = 60
    MAX_IMAGES = 40

    def __init__(
        self,
        config: WardrobeConfig,
        client: httpx.Client,
        on_change: Callable[[], None] = lambda: None,
        run: Callable[[Callable[[], None]], None] = _in_thread,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._config = config
        self._api = WardrowbeClient(config, client)
        self._on_change = on_change
        self._run = run
        self._clock = clock
        self._lock = threading.Lock()
        self._day: date | None = None
        self._outfit: Outfit | None = None
        self._checked_at: float | None = None
        self._failed_at: float | None = None
        self._refused = False  # Wardrowbe will not suggest today; do not keep asking
        self._busy = False
        self._images: dict[str, tuple[bytes, str]] = {}

    # ---- reading -----------------------------------------------------------
    def get(self, day: date, wanted: bool = False) -> OutfitNow:
        """The outfit to show now. Never waits. `wanted` is True while the outfit view is up:
        only then is Wardrowbe asked to come up with an outfit, since that costs model time."""
        with self._lock:
            if day != self._day:
                self._day, self._outfit, self._checked_at, self._refused = day, None, None, False
                self._images.clear()
            now = self._clock()
            fresh = self._checked_at is not None and now - self._checked_at < self.FRESH_SECONDS
            backing_off = self._failed_at is not None and now - self._failed_at < self.RETRY_SECONDS
            may_suggest = wanted and self._config.suggest and not self._refused
            start = not self._busy and not backing_off and (not fresh or (self._outfit is None and may_suggest))
            if start:
                self._busy = True
        if start:
            self._run(lambda: self._refresh(day, may_suggest))
        return self._now()

    def _now(self) -> OutfitNow:
        with self._lock:
            stale = self._failed_at is not None
            if self._outfit is not None:
                return OutfitNow(self._outfit, stale=stale)
            if self._busy:
                return OutfitNow(None, "Choosing an outfit…")
            if stale:
                return OutfitNow(None, "Wardrobe unavailable", stale=True)
            if self._refused:
                return OutfitNow(None, "No outfit yet. Add more clothes in Wardrowbe.")
            return OutfitNow(None, "No outfit chosen for today")

    def image(self, index: int) -> tuple[bytes, str] | None:
        """The picture of one item of the outfit on show, or None."""
        with self._lock:
            items = self._outfit.items if self._outfit else ()
            path = items[index].image_path if 0 <= index < len(items) else ""
            cached = self._images.get(path)
        if not path:
            return None
        if cached is None:
            try:
                cached = self._api.image(path)
            except Exception as exc:
                log.warning("wardrobe picture failed: %s", exc)
                return None
            with self._lock:
                if len(self._images) >= self.MAX_IMAGES:
                    self._images.clear()
                self._images[path] = cached
        return cached

    # ---- changes -----------------------------------------------------------
    def answer(self, accept: bool) -> bool:
        """Thumbs up or down on the outfit on show. Returns False if there is nothing to answer."""
        with self._lock:
            outfit = self._outfit
            if outfit is None or not outfit.awaiting_answer or self._busy:
                return False
            self._busy = True
            # Show the answer at once; Wardrowbe hears about it in the background.
            self._outfit = replace(outfit, status="accepted") if accept else None
        self._on_change()
        self._run(lambda: self._send_answer(outfit, accept))
        return True

    # ---- background jobs ---------------------------------------------------
    def _refresh(self, day: date, may_suggest: bool) -> None:
        refused = False
        try:
            outfit = self._api.outfit_for(day)
            if outfit is None and may_suggest:
                try:
                    outfit = self._api.suggest()
                except SuggestionRefused as exc:
                    log.info("wardrobe: no suggestion: %s", exc)
                    refused = True
        except Exception as exc:  # Wardrowbe down or slow: keep the page working
            log.warning("wardrobe failed: %s", exc)
            self._finish(lambda: None, failed=True)
            return
        self._store(day, outfit, refused)

    def _send_answer(self, outfit: Outfit, accept: bool) -> None:
        day = self._day
        try:
            self._api.answer(outfit.id, accept)
            if accept:
                shown, refused = replace(outfit, status="accepted"), False
            else:
                shown, refused = None, False
                if self._config.suggest:
                    try:
                        shown = self._api.suggest()
                    except SuggestionRefused as exc:
                        log.info("wardrobe: no suggestion: %s", exc)
                        refused = True
        except Exception as exc:
            log.warning("wardrobe answer failed: %s", exc)

            def undo() -> None:
                # Not known to have reached Wardrowbe: forget the answer and look again later.
                self._checked_at = None
                if self._day == day:
                    self._outfit = outfit

            self._finish(undo, failed=True)
            return
        self._store(day, shown, refused)

    def _store(self, day: date | None, outfit: Outfit | None, refused: bool) -> None:
        def keep() -> None:
            if day != self._day:
                return  # midnight passed while Wardrowbe was thinking
            self._outfit, self._checked_at = outfit, self._clock()
            self._refused = self._refused or refused

        self._finish(keep, failed=False)

    def _finish(self, change: Callable[[], None], failed: bool) -> None:
        """End a background job, and have the page redraw if what it shows has changed."""
        before = self._now()
        with self._lock:
            self._busy = False
            self._failed_at = self._clock() if failed else None
            change()
        if self._now() != before:
            self._on_change()
