"""What the mirror is showing and the daily-photo flow.

A photo is only ever taken after a deliberate gesture, is held in memory while it is
shown, and reaches the disk only after a second, confirming gesture.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import date
from pathlib import Path
from typing import Callable

from . import gestures as g

log = logging.getLogger(__name__)

VIEWS = ("today", "tomorrow", "week")
OUTFIT = "outfit"  # added after VIEWS when a wardrobe is configured: one swipe back from today
IDLE, COUNTDOWN, PREVIEW, SAVED, DISCARDED, FAILED = "idle", "countdown", "preview", "saved", "discarded", "failed"


class MirrorState:
    """Thread-safe. `version` changes whenever the page should redraw."""

    def __init__(
        self,
        photos_dir: Path | str = "photos",
        take_still: Callable[[], bytes] | None = None,
        today: Callable[[], date] = date.today,
        countdown_seconds: float = 3,
        confirm_seconds: float = 15,
        notice_seconds: float = 3,
        view_seconds: float = 60,
        views: tuple[str, ...] = VIEWS,
        linger: dict[str, float] | None = None,
        on_outfit_answer: Callable[[bool], object] | None = None,
    ):
        self._lock = threading.RLock()
        self._photos_dir = Path(photos_dir)
        self._take_still = take_still
        self._today = today
        self.countdown_seconds = countdown_seconds
        self.confirm_seconds = confirm_seconds
        self.notice_seconds = notice_seconds
        self.view_seconds = view_seconds
        self.views = views
        self._linger = linger or {}  # per-view override of view_seconds
        self.on_outfit_answer = on_outfit_answer
        self.version = 0
        self.view = views[0]
        self.photo = IDLE
        self.camera_active = False
        self._view_until = 0.0
        self._until = 0.0
        self._pending: bytes | None = None

    # ---- reading ---------------------------------------------------------
    def snapshot(self, now: float) -> dict:
        with self._lock:
            return {
                "version": self.version,
                "view": self.view,
                "photo": self.photo,
                "seconds_left": max(0.0, round(self._until - now, 1)) if self.photo in (COUNTDOWN, PREVIEW) else 0,
                "camera_active": self.camera_active,
            }

    def pending_photo(self) -> bytes | None:
        with self._lock:
            return self._pending

    # ---- changes ---------------------------------------------------------
    def _bump(self) -> None:
        self.version += 1

    def set_camera_active(self, active: bool) -> None:
        with self._lock:
            if active != self.camera_active:
                self.camera_active = active
                self._bump()
            if not active and self.photo in (COUNTDOWN, PREVIEW):
                self._finish(DISCARDED, 0.0)  # never leave a photo pending with the camera off

    def bump(self) -> None:
        """Something outside this class changed what the page shows."""
        with self._lock:
            self._bump()

    def switch_view(self, step: int, now: float) -> None:
        self.show(self.views[(self.views.index(self.view) + step) % len(self.views)], now)

    def show(self, view: str, now: float) -> None:
        with self._lock:
            self.view = view
            self._view_until = now + self._linger.get(view, self.view_seconds)
            self._bump()

    def command(self, command: str, now: float) -> None:
        """Apply a gesture command."""
        with self._lock:
            if self.photo == PREVIEW:
                if command == g.CONFIRM:
                    self._save(now)
                elif command == g.REJECT:
                    self._finish(DISCARDED, now)
                return  # nothing else is accepted while a photo awaits an answer
            if self.photo == COUNTDOWN:
                if command == g.REJECT:
                    self._finish(DISCARDED, now)
                return
            if command == g.PHOTO and self._take_still is not None:
                self.photo, self._until = COUNTDOWN, now + self.countdown_seconds
                self._bump()
            elif command == g.NEXT:
                self.switch_view(1, now)
            elif command == g.PREVIOUS:
                self.switch_view(-1, now)
            elif command in (g.CONFIRM, g.REJECT) and self.view == OUTFIT and self.on_outfit_answer:
                self._view_until = now + self._linger.get(OUTFIT, self.view_seconds)
                self.on_outfit_answer(command == g.CONFIRM)

    def tick(self, now: float) -> None:
        """Advance timers. Call often."""
        with self._lock:
            if self.view != self.views[0] and now >= self._view_until and self.photo == IDLE:
                self.view = self.views[0]
                self._bump()
            if self.photo == COUNTDOWN and now >= self._until:
                self._capture(now)
            elif self.photo == PREVIEW and now >= self._until:
                self._finish(DISCARDED, now)  # silence is not consent
            elif self.photo in (SAVED, DISCARDED, FAILED) and now >= self._until:
                self.photo = IDLE
                self._bump()

    # ---- internals -------------------------------------------------------
    def _capture(self, now: float) -> None:
        try:
            self._pending = self._take_still()
        except Exception as exc:
            log.warning("photo capture failed: %s", exc)
            self._finish(FAILED, now)
            return
        self.photo, self._until = PREVIEW, now + self.confirm_seconds
        self._bump()

    def _save(self, now: float) -> None:
        try:
            self._photos_dir.mkdir(parents=True, exist_ok=True)
            target = self._photos_dir / f"{self._today().isoformat()}.jpg"
            partial = target.with_suffix(".part")
            partial.write_bytes(self._pending or b"")
            os.replace(partial, target)  # one photo per day; a retake replaces it
        except OSError as exc:
            log.warning("could not save photo: %s", exc)
            self._finish(FAILED, now)
            return
        self._finish(SAVED, now)

    def _finish(self, outcome: str, now: float) -> None:
        self._pending = None
        self.photo, self._until = outcome, now + self.notice_seconds
        self._bump()
