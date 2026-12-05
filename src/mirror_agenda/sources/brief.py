"""A short written brief of the day, produced by a local model served by Ollama.

The model only ever sees the same facts the page shows. Generation runs in the
background so a slow model never delays the page.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from datetime import datetime
from typing import Callable

import httpx

from ..config import BriefConfig
from ..model import Commute, Event, Weather
from ..page import fmt_ampm, fmt_date, fmt_time
from .commute import is_physical

log = logging.getLogger(__name__)

SYSTEM = (
    "You write the note at the top of a bathroom-mirror display that someone reads while "
    "getting ready. Write one or two short plain sentences, at most 40 words, telling them "
    "what matters about their day: the first commitment and when, anything that needs "
    "preparation such as rain, travel or back-to-back events. Use only the facts given. "
    "Do not invent events, places, people or advice. Do not list every event. No greeting, "
    "no emoji, no markdown, no quotation marks."
)


def _clock(value: datetime) -> str:
    return f"{fmt_time(value, False)} {fmt_ampm(value, False)}"


def build_facts(now: datetime, events: list[Event], weather: Weather | None, commute: Commute | None) -> str:
    """The day as plain text. This is everything the model is told."""
    lines = [f"Now: {fmt_date(now)}, {_clock(now)}"]
    if weather:
        rain = "" if weather.rain_chance is None else f", {weather.rain_chance}% chance of rain"
        lines.append(
            f"Weather: {weather.description or 'no description'}, {round(weather.temperature)} now, "
            f"high {round(weather.high)}, low {round(weather.low)} degrees {weather.unit}{rain}"
        )
    if commute and commute.leave_by:
        lines.append(
            f"Travel: {commute.minutes} minutes to {commute.event_title}; leave by {_clock(commute.leave_by)}"
        )
    today = [e for e in events if e.start.date() <= now.date() < e.end.date() or e.start.date() == now.date()]
    all_day = [e.title for e in today if e.all_day]
    timed = [e for e in today if not e.all_day]
    if all_day:
        lines.append("All day: " + "; ".join(all_day))
    if timed:
        lines.append("Events today:")
        for event in timed:
            status = " (already over)" if event.end <= now else ""
            where = f" at {event.location}" if is_physical(event.location) else ""
            lines.append(f"- {_clock(event.start)} to {_clock(event.end)}: {event.title}{where}{status}")
    else:
        lines.append("Events today: none")
    return "\n".join(lines)


def facts_key(now: datetime, events: list[Event], weather: Weather | None) -> str:
    """Changes when the brief should be rewritten: a new day, a calendar change, or a
    meaningful weather change. Small temperature drift does not count."""
    parts = [now.date().isoformat()]
    parts += [f"{e.title}|{e.start.isoformat()}|{e.end.isoformat()}" for e in events]
    if weather:
        rain = -1 if weather.rain_chance is None else weather.rain_chance // 25
        parts.append(f"{weather.description}|{round(weather.high / 5)}|{round(weather.low / 5)}|{rain}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def clean(text: str, max_chars: int = 280) -> str:
    """Make model output safe to show: no reasoning blocks, no markup, bounded length."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    text = re.sub(r"<think>.*", "", text, flags=re.S | re.I)  # unterminated reasoning
    text = re.sub("[*_#`<>\"\u201c\u201d]+", "", text)
    text = " ".join(text.split())
    if len(text) > max_chars:
        cut = text[:max_chars]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[: end + 1] if end > 40 else cut.rsplit(" ", 1)[0] + "…"
    return text


def generate(facts: str, config: BriefConfig, client: httpx.Client) -> str:
    """Ask Ollama for the brief. Uses its native chat API so reasoning can be turned off."""
    body = {
        "model": config.model,
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {"temperature": 0.3, "num_predict": 120},
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": facts}],
    }
    url = config.base_url.rstrip("/") + "/api/chat"
    response = client.post(url, json=body, timeout=config.timeout_seconds)
    if response.status_code == 400 and "think" in response.text.lower():
        # Some models reject the reasoning switch; ask again without it.
        del body["think"]
        response = client.post(url, json=body, timeout=config.timeout_seconds)
    response.raise_for_status()
    text = clean(response.json()["message"]["content"])
    if not text:
        raise ValueError("model returned an empty brief")
    return text


def _in_thread(job: Callable[[], None]) -> None:
    threading.Thread(target=job, name="brief", daemon=True).start()


class BriefService:
    """Keeps the latest brief and rewrites it in the background when the day changes."""

    RETRY_SECONDS = 300

    def __init__(
        self,
        config: BriefConfig,
        client: httpx.Client,
        run: Callable[[Callable[[], None]], None] = _in_thread,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._config = config
        self._client = client
        self._run = run
        self._clock = clock
        self._lock = threading.Lock()
        self._key = ""
        self._day = None
        self._text = ""
        self._busy = False
        self._failed_at: float | None = None

    def get(self, now: datetime, events: list[Event], weather: Weather | None, commute: Commute | None) -> str:
        """Return the brief to show now ("" if none yet). Never waits for the model."""
        key = facts_key(now, events, weather)
        with self._lock:
            current = self._text if self._day == now.date() else ""
            backing_off = self._failed_at is not None and self._clock() - self._failed_at < self.RETRY_SECONDS
            if key == self._key or self._busy or backing_off:
                return current
            self._busy = True
        facts = build_facts(now, events, weather, commute)

        def job() -> None:
            try:
                text = generate(facts, self._config, self._client)
            except Exception as exc:  # model down or slow: keep the page working
                log.warning("brief failed: %s", exc)
                with self._lock:
                    self._failed_at, self._busy = self._clock(), False
                return
            with self._lock:
                self._key, self._day, self._text = key, now.date(), text
                self._failed_at, self._busy = None, False

        self._run(job)
        with self._lock:
            return self._text if self._day == now.date() else ""
