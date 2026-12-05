"""Background loop: read frames from the Mirror, recognise gestures, drive the state.

Frames are held in memory for one recognition pass and then dropped. Nothing in this
module writes an image anywhere.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, time as clock_time
from typing import Callable, Protocol

from .gestures import GestureInterpreter, Observation
from .session import MirrorState

log = logging.getLogger(__name__)


class FrameSource(Protocol):
    def frame(self) -> bytes: ...
    def sleeping(self) -> bool: ...


class CameraLoop:
    SLEEP_CHECK_SECONDS = 10
    ERROR_PAUSE_SECONDS = 5

    def __init__(
        self,
        source: FrameSource,
        observe: Callable[[bytes], Observation],
        state: MirrorState,
        interpreter: GestureInterpreter | None = None,
        *,
        active_start: clock_time = clock_time(5, 30),
        active_end: clock_time = clock_time(23, 0),
        frames_per_second: float = 4,
        prepare: Callable[[bytes], bytes] = lambda jpeg: jpeg,
        wall_clock: Callable[[], datetime] = datetime.now,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self._source = source
        self._observe = observe
        self._state = state
        self._interpreter = interpreter or GestureInterpreter()
        self._start, self._end = active_start, active_end
        self._interval = 1.0 / frames_per_second
        self._prepare = prepare
        self._wall_clock = wall_clock
        self._monotonic = monotonic
        self._sleeping = False
        self._sleep_checked = float("-inf")
        self._paused_until = 0.0
        self._stop = threading.Event()

    def in_hours(self) -> bool:
        return self._start <= self._wall_clock().time() < self._end

    def step(self) -> bool:
        """One pass. Returns True if a frame was read."""
        now = self._monotonic()
        self._state.tick(now)
        if not self.in_hours() or now < self._paused_until:
            self._state.set_camera_active(False)
            return False
        try:
            if now - self._sleep_checked >= self.SLEEP_CHECK_SECONDS:
                self._sleeping, self._sleep_checked = self._source.sleeping(), now
            if self._sleeping:
                self._state.set_camera_active(False)
                return False
            observation = self._observe(self._prepare(self._source.frame()))
        except Exception as exc:
            log.warning("camera loop: %s", exc)
            self._paused_until = now + self.ERROR_PAUSE_SECONDS
            self._state.set_camera_active(False)
            return False
        self._state.set_camera_active(True)
        command = self._interpreter.update(observation, now)
        if command:
            self._state.command(command, now)
        return True

    def run(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            self.step()
            self._stop.wait(max(0.05, self._interval - (time.monotonic() - started)))
        self._state.set_camera_active(False)

    def start(self) -> None:
        threading.Thread(target=self.run, name="camera-loop", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
