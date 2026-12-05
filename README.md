# mirror

A morning agenda for a retired lululemon Mirror: time, weather, when to leave, and today's
calendar, drawn in white on black so the rest of the glass stays a mirror.

<img src="docs/preview.png" width="320" alt="The morning page">

The Mirror's own computer keeps running Android and shows this page full-screen through the
community [Mirror Home](https://github.com/TimStewartJ/lululemon-mirror-repurpose) app. This repo
is only the page: a small web service you run on any always-on machine on your Wi-Fi.

- **Getting the Mirror to display it:** [docs/hardware-setup.md](docs/hardware-setup.md)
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

The secret iCal URLs give read access to your calendar. Keep them in the environment (or an
untracked `.env` you load yourself), not in `config.toml`.

`/` is the live page, `/preview?at=2026-12-07T18:30` shows it as of another time, `/healthz` is
used by the page to decide when to reload.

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

- A short AI-written brief of the day at the top of the page.
- Voice questions through the Mirror's microphone and speakers, via Mirror Home's companion server.
