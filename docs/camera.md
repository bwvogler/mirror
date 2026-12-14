# Camera: gestures and the daily photo

Two optional features that use the Mirror's built-in camera:

- **Swipe to switch views**: today, tomorrow, this week.
- **Daily photo for a time-lapse**: taken only when you ask, shown on the mirror, and kept
  only if you give a thumbs up.

Both are off by default and need the patched Mirror Home app in [device/](../device/README.md).

**Status.** The host side is tested, including full runs with the real gesture recogniser
against a simulated Mirror. Nothing has been tried with the real camera. How well gestures are
recognised through the mirror glass in bedroom light is unknown; step 3 below is how you find
out, and it may turn out not to be good enough.

## What the camera can see and where pictures go

Read this before turning it on, particularly for a bedroom.

- With the Mirror's camera API on and `[camera] enabled = true` here, the host fetches a
  640x480 picture from the Mirror about four times a second, **while the mirror is awake and
  inside the hours you set**. That is how it sees gestures.
- Those pictures travel over your home network **unencrypted** (the Mirror's API is plain
  HTTP), authenticated by the pairing token. Anyone with that token on your network could
  fetch them too.
- On the host they are examined in memory and dropped. They are never written to disk.
- A full photo is taken only after the photo gesture and a visible 3-second countdown. It is
  held in memory while shown. **Thumbs up** writes it to `photos/YYYY-MM-DD.jpg` on the host.
  Thumbs down, or 15 seconds without an answer, discards it. There is no network endpoint
  that takes or saves a photo; only gestures can.
- A small red dot shows in the top right corner of the glass whenever the host is reading
  camera pictures.
- Two independent off switches: the Mirror's setting (`tools/camera_setting.py ... off`) and
  `enabled = false` here. Either one stops everything. Motion-based wake does not need any of
  this.

## Gestures

Hold a pose for about a second. One hand, facing the mirror, roughly at chest height.

| Gesture | What happens |
| --- | --- |
| Open palm, swept sideways | Next view (sweep right) or previous view (sweep left). Returns to today after a minute. |
| Index finger pointing up | "Take my photo": a 3, 2, 1 countdown, then the photo is shown. |
| Thumbs up | Keep the photo shown. On the outfit view: wear this outfit. |
| Thumbs down | Cancel the countdown, or discard the photo shown. On the outfit view: suggest another. |

Thumbs down is the pose the recogniser misses most often in testing. That is why doing nothing
also discards the photo. If index-up triggers by accident, set `photo_gesture = "Victory"`
(peace sign), which is harder to trigger but also harder to recognise at a distance.

With a [wardrobe](wardrobe.md) configured, today's outfit is a fourth view, one sweep left of today.

Views can also be switched without the camera: `curl -X POST http://<host>:8080/control/view/next`.

## Setup

1. **Patched app on the Mirror.** See [device/README.md](../device/README.md).
2. **Host packages.**
   ```
   sudo apt install libegl1 libgles2 ffmpeg
   cd /opt/mirror && .venv/bin/pip install -e '.[camera]'
   ```
   The gesture library is large and needs a 64-bit OS. The first start downloads an 8 MB model
   into `models/`.
3. **Probe the camera.** With `MIRROR_TOKEN` set:
   ```
   .venv/bin/python tools/camera_setting.py --mirror <mirror-ip> on
   .venv/bin/python tools/camera_probe.py --mirror <mirror-ip> --frames 12 --still
   ```
   Stand where you normally would and hold a thumbs up. It prints what the recogniser sees in
   each frame and saves the pictures to `camera-probe/`. Look at them:
   - Sideways or upside down? Re-run with `--rotate 90` (or 180, 270) until upright; that
     number goes in the config.
   - Too dark to make out a hand, or "no pose" on every frame? Gestures will not work in
     that light. Try with the room lights on before giving up.
   Delete `camera-probe/` afterwards.
4. **Configure.** Add `MIRROR_TOKEN=...` to `.env`, and in `config.toml`:
   ```
   [camera]
   enabled = true
   mirror_host = "<mirror-ip>"
   rotate = 0
   active_start = "06:00"
   active_end = "09:00"
   ```
   Keep the active hours as narrow as your routine allows.
5. `sudo systemctl restart mirror-agenda`, then try a swipe.

## Time-lapse

```
.venv/bin/python tools/timelapse.py --photos photos --out timelapse.mp4 --fps 12
```

One photo per day; retaking on the same day replaces it. The `photos/` folder is ordinary
files on the host: back it up or delete from it as you like.

## Tuning

| Setting | Effect |
| --- | --- |
| `hold_seconds` | How long a pose must be held. Raise it if things trigger by accident. |
| `photo_gesture` | `Pointing_Up` (default) or `Victory`. |
| `countdown_seconds`, `confirm_seconds` | Countdown before the photo; how long it waits for an answer. |
| `frames_per_second` | 1 to 10. Lower is lighter on the Mirror and the network; swipes need about 4. |
| `mirror_image` | `true` shows the photo as a mirror would. `false` saves it as others see you. |

## Troubleshooting

| What you see | Likely cause |
| --- | --- |
| No red dot, gestures do nothing | Outside active hours, mirror asleep, camera API off on the Mirror, or `MIRROR_TOKEN` missing. `journalctl -u mirror-agenda` shows "camera loop" warnings. |
| Service will not start: `libEGL.so.1` | `sudo apt install libegl1 libgles2`. |
| Swipes go the wrong way | Toggle `mirror_image`. |
| "Photo failed" | The Mirror did not return a picture. Check `tools/camera_probe.py --still`. |
| Photo is small (640x480) | The Mirror's camera would not take a still and fell back to a preview frame. |
