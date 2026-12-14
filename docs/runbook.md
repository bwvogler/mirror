# Runbook: from dead Mirror to morning agenda

The whole job, in order. Each step ends with a check; do not go on until it passes.

**What has and has not been tested.** The dashboard service is covered by automated tests. Not
yet tried by this project: the camera features (step 9), the Mirror takeover (steps 7 and 8, which follow a community
project's instructions), real Google calendar links, the Google Routes API, and a real local
model. Expect to adjust details there, and please note what you find.

## 0. What you need

| Item | Notes |
| --- | --- |
| The Mirror | Older Qualcomm generation. Step 6 confirms it. |
| An always-on computer ("the host") | Runs the dashboard. Raspberry Pi 5 (8 GB if you want the AI brief), mini PC, or NAS, on the same Wi-Fi as the Mirror. Linux assumed below. |
| A Windows PC | Only for the one-time Mirror takeover; the community tooling is written for Windows. |
| A data-capable USB cable | Mirror to the Windows PC. Charge-only cables will not work. |
| Home Wi-Fi with a normal password | WPA2 personal. Enterprise, open, captive-portal and WPA3-only networks are not supported by the Mirror app. |
| Google Calendar | Personal accounts. One secret link per calendar (step 3). |
| Optional: Google Routes API key | For the "leave by" line. Needs a Google Cloud account with billing enabled. |

Time: about an hour for steps 1 to 5, and an evening for the Mirror itself.

## 1. Install the dashboard on the host

```
sudo mkdir -p /opt/mirror && sudo chown $USER /opt/mirror
git clone https://github.com/bwvogler/mirror /opt/mirror
cd /opt/mirror
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python -m mirror_agenda
```

Needs Python 3.11 or newer (`python3 --version`).

**Check:** from another device on the Wi-Fi, open `http://<host-ip>:8080/demo`. You should see
the sample page. If it does not load, see Troubleshooting. Stop the server with Ctrl+C.

Give the host a fixed address: in your router, reserve its IP (often called "DHCP reservation").
The Mirror will be pointed at this address, so it must not change.

## 2. Basic settings

```
cp config.example.toml config.toml
```

Edit `config.toml`: `timezone` (for example `America/Los_Angeles`), `units`, and under
`[location]` your latitude and longitude (right-click your home in Google Maps to copy them).

**Check:** run the server again and open `http://<host-ip>:8080/`. The clock shows your local
time and the weather matches outside.

## 3. Calendars

For each Google calendar: Google Calendar on the web > **Settings** > pick the calendar under
"Settings for my calendars" > **Integrate calendar** > copy **Secret address in iCal format**.

Create `/opt/mirror/.env` (plain `KEY=value` lines, no `export`, no quotes):

```
MIRROR_ICS_URLS=Me=https://calendar.google.com/calendar/ical/.../basic.ics,Family=https://calendar.google.com/calendar/ical/.../basic.ics
```

Then `chmod 600 .env`. Anyone with these links can read your calendar; never commit or share
them. If one leaks, use "Reset" next to the secret address in Google Calendar and update `.env`.

**Check:** run with the settings loaded and open the page:

```
set -a; . ./.env; set +a; .venv/bin/python -m mirror_agenda
```

Today's events appear with the right times and a tag per calendar. Use
`http://<host-ip>:8080/preview?at=2026-12-08T07:00` (any date and time) to check another day.

## 4. Optional: commute

1. In Google Cloud, create a project, enable **Routes API**, and create an API key restricted to
   that API.
2. Add `GOOGLE_ROUTES_API_KEY=...` to `.env`.
3. In `config.toml` under `[commute]`, set `origin` to your home address, and optionally
   `default_destination`, `buffer_minutes`, `mode`, and the morning window.

**Check:** inside the window, with an upcoming event that has a street address, the page shows
"Leave by ...". Outside the window it is hidden by design; `/preview?at=...` with a morning time
shows it.

## 5. Optional: AI daily brief

On the host (or a stronger machine on the network):

```
curl -fsSL https://ollama.com/install.sh | sh
ollama pull gemma3:1b
ollama run gemma3:1b "Say hello in five words."     # confirms the model runs
```

In `config.toml`:

```
[brief]
enabled = true
model = "gemma3:1b"
base_url = "http://localhost:11434"
```

If Ollama is on a different machine, use that machine's address and start Ollama there with
`OLLAMA_HOST=0.0.0.0`. With 8 GB or more of memory, try `gemma3:4b` for better writing.

**Check:** restart the dashboard, load the page, wait a minute, reload. A sentence or two
appears under the date. Read it against the agenda for a few days; if it gets facts wrong, use a
larger model or turn it off.

## 6. Make it start on its own

```
sudo tee /etc/systemd/system/mirror-agenda.service >/dev/null <<'UNIT'
[Unit]
Description=Mirror morning agenda
After=network-online.target
Wants=network-online.target

[Service]
User=YOUR_USER
WorkingDirectory=/opt/mirror
EnvironmentFile=/opt/mirror/.env
ExecStart=/opt/mirror/.venv/bin/python -m mirror_agenda
Restart=always

[Install]
WantedBy=multi-user.target
UNIT
sudo sed -i "s/YOUR_USER/$USER/" /etc/systemd/system/mirror-agenda.service
sudo systemctl daemon-reload && sudo systemctl enable --now mirror-agenda
```

**Check:** reboot the host; a few minutes later `http://<host-ip>:8080/` loads without you
starting anything. Logs: `journalctl -u mirror-agenda -f`.

## 7. Take over the Mirror

Follow [hardware-setup.md](hardware-setup.md), steps 1 to 3. In short: confirm the firmware
fingerprint, authorize USB debugging with a keyboard sent over USB, install the community
"Mirror Home" app and make it the home screen, join Wi-Fi.

This is the risky part. The bootloader is locked and a bricked unit cannot be re-flashed, so do
exactly what the upstream guide says and nothing more. If the fingerprint does not match, stop:
your unit needs the Raspberry Pi route described at the end of that page.

**Check:** after a reboot the Mirror comes up showing Mirror Home's clock, and its web controls
open from your phone.

## 8. Point the Mirror at the dashboard

In the Mirror's web controls: **Display > What the mirror shows > Web page**, and enter
`http://<host-ip>:8080/demo` first.

**Check (legibility):** stand where you normally would. Can you read the event list? Is the text
too bright or too dim in morning light? Adjust brightness in Mirror Home. If text is too small or
runs off the bottom, tell me what you see and I will tune the layout.

Then switch the address to `http://<host-ip>:8080/`, and set the schedule in the **Schedule**
tab: wake time, sleep time, wake on motion. (Or do both from a computer with
`tools/point_mirror.py`; see hardware-setup.md step 4.)

**Check:** next morning it wakes on time showing today's agenda.

## 9. Optional: camera gestures and daily photo

Experimental and untested on a real Mirror. It needs a **patched build of the Mirror app that
you compile and sign yourself**, and that decision has to be made **before step 7**: a
self-signed build cannot replace the published app later without wiping the Mirror's settings.
If you want this, do step 7 with the patched source from [device/README.md](../device/README.md).
Then follow [camera.md](camera.md), which starts with what the camera can see and where the
pictures go.

## 10. Optional: today's outfit

If you run [Wardrowbe](https://github.com/Anyesh/wardrowbe) for a closet, the mirror can show
its outfit for the day as a fourth view. Not yet tried against a real Wardrowbe server. Follow
[wardrobe.md](wardrobe.md).

**Check:** `curl -X POST http://<host-ip>:8080/control/view/outfit`, and the mirror shows the
outfit (or "Choosing an outfit…" and then the outfit) within a few seconds.

## Day to day

| Task | How |
| --- | --- |
| Mirror gets slow or stops updating | Power-cycle it. The community app has a known memory leak; expect this about every 9 days. |
| Update the dashboard | `cd /opt/mirror && git pull && .venv/bin/pip install -e . && sudo systemctl restart mirror-agenda` |
| Add or remove a calendar | Edit `MIRROR_ICS_URLS` in `.env`, then `sudo systemctl restart mirror-agenda` |
| Change wake/sleep times | Mirror web controls > Schedule |
| Change the model | `ollama pull <model>`, set `model` in `config.toml`, restart the service |

## Troubleshooting

| What you see | Likely cause and fix |
| --- | --- |
| Page will not load from another device | Service not running (`systemctl status mirror-agenda`), wrong IP, or a firewall on the host blocking port 8080 (`sudo ufw allow 8080/tcp` if you use ufw). |
| Mirror shows only a clock | The Mirror cannot reach the host: host is off, its IP changed (step 1), or the two are on different networks (for example a guest Wi-Fi). The Mirror retries every minute. |
| "Calendar unavailable" | No calendar link has ever loaded. Open each link in a browser; it should download an `.ics` file. Check `.env` has no quotes or spaces around the links. |
| "showing older data" in the corner | One source is failing right now and the last good data is shown. `journalctl -u mirror-agenda` names the source. Usually clears by itself. |
| Events at the wrong hour | `timezone` in `config.toml` is wrong. |
| An event is missing | Cancelled events and events on calendars you did not list are not shown. (Events you declined still appear; the calendar link does not say which those are.) Finished events are dropped on days with more than 7. |
| No "Leave by" | No API key, outside the morning window, or the next event has no street address and no `default_destination` is set. |
| No brief | Wait a minute and reload. Then check `ollama list` shows the model, `curl http://localhost:11434/api/tags` answers, and the log for "brief failed". |
| "offline, retrying" in the corner | The Mirror lost contact with the host after loading the page. It recovers when the host is back. |
| Lines or garbage on the Mirror's screen | Reported by another community Mirror project when Android turns the display fully off. Power-cycle, and use Mirror Home's sleep (which dims the backlight) rather than any other display-off setting. |

## Undo

- Dashboard: `sudo systemctl disable --now mirror-agenda`, delete `/opt/mirror`.
- Mirror: the factory launcher is still installed; the commands to switch back are under
  "Going back" in [hardware-setup.md](hardware-setup.md). Note that the factory software no
  longer has a working service behind it.
