# mirror

A morning agenda for a retired lululemon Mirror: time, weather, when to leave, and today's
calendar, drawn in white on black so the rest of the glass stays a mirror.

<img src="docs/preview.png" width="320" alt="The morning page">

The Mirror's own computer keeps running Android and shows this page full-screen through the
community [Mirror Home](https://github.com/TimStewartJ/lululemon-mirror-repurpose) app. This repo
is only the page: a small web service you run on any always-on machine on your Wi-Fi.

- **Start here:** [docs/runbook.md](docs/runbook.md) walks through the whole setup in order, with a check after each step, plus upkeep and troubleshooting.
- **Camera gestures and daily photo (optional, experimental):** [docs/camera.md](docs/camera.md)
- **Today's outfit from a Wardrowbe closet (optional, untested against a real server):** [docs/wardrobe.md](docs/wardrobe.md)
- **Mirror takeover details:** [docs/hardware-setup.md](docs/hardware-setup.md)
- **Status:** the service is tested; it has not yet been tried on a real Mirror.

## Run it

Needs Python 3.11+.

```
python -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python -m mirror_agenda            # serves on :8080
```

Open `http://localhost:8080/demo` to see sample data (`?scenario=busy|empty|down`). Narrow the
browser window to a tall portrait shape; the layout scales with width.

## Configure

```
cp config.example.toml config.toml           # timezone, location, home address
export MIRROR_ICS_URLS="Me=https://calendar.google.com/calendar/ical/.../basic.ics,Family=https://calendar.google.com/calendar/ical/.../basic.ics"
export GOOGLE_ROUTES_API_KEY="..."           # optional
```

| What | Source | Needs |
| --- | --- | --- |
| Calendar | iCal feeds, recurrences expanded | One secret iCal URL per calendar (see below). |
| Weather | [Open-Meteo](https://open-meteo.com) | Latitude and longitude in `config.toml`. No key. |
| Commute | Google Routes API | A home address in `config.toml` and an API key. Without the key the line is hidden. |

### Calendars

Each Google calendar has its own secret link: in Google Calendar on the web, **Settings >
(pick the calendar under "Settings for my calendars") > Integrate calendar > Secret address in
iCal format**. This works for calendars in different Google accounts and for shared calendars
you own or manage. Some work accounts disable it. To check a link, open it in a browser: it
should download an `.ics` file.

List them in `MIRROR_ICS_URLS` as `Name=URL`, separated by commas or new lines:

- With two or more calendars, the name appears as a small tag beside each event. A bare URL
  with no `Name=` is merged in untagged.
- An invite that shows up in several calendars (same title, start and end) is listed once,
  tagged with whichever calendar comes first in the list.
- If one calendar cannot be fetched, the others still show.

"Leave by" is the start of your first upcoming in-person event, minus live travel time, minus
`buffer_minutes`. Events whose location is a meeting link are ignored; if the next event has no
address, `default_destination` is used and only the travel time is shown. Traffic is queried
only inside the configured morning window.

### Daily brief (local model)

One or two sentences at the top of the page that sum up the day, written by a model running on
your own hardware through [Ollama](https://ollama.com). It is free, and your calendar never
leaves your network. Off by default.

1. Install Ollama on the machine that runs this service, or any machine on your network.
2. Pull a model: `ollama pull gemma3:1b`
3. In `config.toml`:

   ```
   [brief]
   enabled = true
   model = "gemma3:1b"
   base_url = "http://localhost:11434"   # or http://<other-machine>:11434
   ```

Choosing a model: `gemma3:1b` needs roughly 1 to 2 GB of memory and is a reasonable fit for a
Raspberry Pi 5. On a mini PC or laptop with 8 GB or more, a 4B-class model (for example
`gemma3:4b`) writes noticeably better and sticks to the facts more reliably. Newer small models
appear often; anything in the [Ollama library](https://ollama.com/library) works by changing
`model`. If Ollama runs on another machine, start it with `OLLAMA_HOST=0.0.0.0` so it accepts
connections from the network.

How it behaves:

- The model is told only what the page already shows (today's events, weather, leave-by time)
  and is instructed not to add anything. Small models can still get details wrong; the agenda
  below the brief is always the source of truth.
- It is written in the background, so the page never waits. The first brief of the day appears
  on a later refresh: a few seconds on a PC, up to a minute or so on a Pi.
- It is rewritten only when the date, the calendar, or the forecast meaningfully changes.
- If Ollama is unreachable, the page simply shows no brief and tries again in 5 minutes.
- On days with more than 7 events, finished ones are dropped from the list to keep everything
  on screen.

The secret iCal URLs give read access to your calendar. Keep them in the environment (or an
untracked `.env` you load yourself), not in `config.toml`.

`/` is the live page, `/preview?at=2026-12-07T18:30` shows it as of another time, `/healthz` is
used by the page to decide when to reload.

## Views

<img src="docs/views.png" width="720" alt="Today, tomorrow, week and photo countdown screens">

Besides today's page there is a **tomorrow** view and a **week** view. Switch with
`curl -X POST http://<host>:8080/control/view/next` (or `previous`), or by hand gesture if you
set up the camera. The page returns to today after a minute.

## Behaviour worth knowing

- Each source is cached (each calendar 5 min, weather 15 min, commute 5 min). If a source fails, the
  last good data stays up, slightly dimmed, with "showing older data" in the corner.
- The page reloads itself every `refresh_seconds`, but only after the server answers, so a
  server outage leaves the last page on screen instead of a browser error.
- The page uses only old-browser-safe HTML/CSS/JS because the Mirror's Android 6 WebView is
  dated. A test enforces this.
- There is no authentication. Run it on your home network only.

## Keep it running (Linux, systemd)

```
# /etc/systemd/system/mirror-agenda.service
[Unit]
Description=Mirror morning agenda
After=network-online.target

[Service]
WorkingDirectory=/opt/mirror
EnvironmentFile=/opt/mirror/.env
ExecStart=/opt/mirror/.venv/bin/python -m mirror_agenda
Restart=always

[Install]
WantedBy=multi-user.target
```

## Develop

```
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

## Next

- Trying the camera features on a real Mirror; they are untested there.
- Voice questions through the Mirror's microphone and speakers, via Mirror Home's companion server.
