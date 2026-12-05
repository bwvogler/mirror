"""Turn per-frame hand observations into deliberate commands.

A single frame proves nothing: a pose must be held, and a swipe must travel, before
anything happens. This module is pure logic so it can be tested without a camera.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

# Labels as produced by the MediaPipe gesture recognizer.
OPEN_PALM = "Open_Palm"
VICTORY = "Victory"
POINTING_UP = "Pointing_Up"
THUMB_UP = "Thumb_Up"
THUMB_DOWN = "Thumb_Down"

# Commands this module emits.
NEXT, PREVIOUS, PHOTO, CONFIRM, REJECT = "next", "previous", "photo", "confirm", "reject"



@dataclass(frozen=True)
class Observation:
    """What was seen in one frame: the pose of the clearest hand, and where it is."""

    label: str | None = None  # None: no hand, or no recognised pose
    x: float | None = None  # hand centre, 0 (left of image) to 1 (right)


class GestureInterpreter:
    def __init__(
        self,
        hold_seconds: float = 1.0,
        swipe_distance: float = 0.25,
        swipe_seconds: float = 0.9,
        cooldown_seconds: float = 1.5,
        gap_seconds: float = 0.6,
        photo_label: str = POINTING_UP,
    ):
        # Index finger up asks for a photo: in testing it was recognised more reliably
        # at a distance than the peace sign. Thumbs down is the least reliable pose,
        # which is why an unanswered photo is discarded rather than kept.
        self._held_commands = {photo_label: PHOTO, THUMB_UP: CONFIRM, THUMB_DOWN: REJECT}
        self.hold_seconds = hold_seconds
        self.swipe_distance = swipe_distance
        self.swipe_seconds = swipe_seconds
        self.cooldown_seconds = cooldown_seconds
        self.gap_seconds = gap_seconds  # a pose survives this long without being seen
        self._label: str | None = None
        self._since = 0.0
        self._last_seen = 0.0
        self._fired = False
        self._palm: deque[tuple[float, float]] = deque()
        self._quiet_until = 0.0

    def update(self, obs: Observation, now: float) -> str | None:
        """Feed one frame; returns a command when a gesture completes, else None."""
        command = self._held(obs, now) or self._swipe(obs, now)
        if command is None or now < self._quiet_until:
            return None
        self._quiet_until = now + self.cooldown_seconds
        self._palm.clear()
        return command

    def _held(self, obs: Observation, now: float) -> str | None:
        label = obs.label if obs.label in self._held_commands else None
        if label is None:
            # Recognition flickers; only a real gap ends the hold.
            if self._label and now - self._last_seen > self.gap_seconds:
                self._label, self._fired = None, False
            return None
        if label != self._label:
            self._label, self._since, self._fired = label, now, False
        self._last_seen = now
        if not self._fired and now - self._since >= self.hold_seconds:
            self._fired = True  # once per hold; the hand must drop before it can fire again
            return self._held_commands[label]
        return None

    def _swipe(self, obs: Observation, now: float) -> str | None:
        if obs.label != OPEN_PALM or obs.x is None:
            if self._palm and now - self._palm[-1][0] > self.gap_seconds:
                self._palm.clear()
            return None
        self._palm.append((now, obs.x))
        while self._palm and now - self._palm[0][0] > self.swipe_seconds:
            self._palm.popleft()
        travel = obs.x - self._palm[0][1]
        if abs(travel) >= self.swipe_distance:
            return NEXT if travel > 0 else PREVIOUS
        return None
