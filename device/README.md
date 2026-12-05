# Mirror Home patch: camera API

`patches/0001-Camera-API-for-paired-devices-off-by-default.patch` adds a camera API to the
community [Mirror Home](https://github.com/TimStewartJ/lululemon-mirror-repurpose) app
(Apache-2.0). The gesture and daily-photo features in this repo need it; nothing else does.

**Status: never compiled as an app and never run on a Mirror.** What was checked: the patch
applies cleanly to upstream commit `41221bf`; the main changed class type-checks against
hand-written stand-ins for the Android classes it uses; the new unit test passes under plain
Java. A full Android build, upstream's own checks, and everything about the real camera are
still to do, and you would be the first to do them.

## What it changes

- A new setting, **off by default**. While off, the app behaves as before and no image can
  leave the Mirror.
- With it on, paired devices (bearer token) can call:
  - `GET /api/v1/camera`: setting, camera state, sizes, sensor orientation. No image.
  - `PUT /api/v1/camera` with `{"enabled": true|false}`.
  - `GET /api/v1/camera/frame`: newest preview frame, JPEG, about 640x480.
  - `POST /api/v1/camera/still`: one photograph, JPEG, about 1280x960.
- With it on, the camera runs even if motion sensing is off, at 640x480 instead of 160x120.
- There is no switch for it in the Mirror's web controls; use `tools/camera_setting.py`.

Things I could not determine without hardware, in rough order of risk:

1. Whether taking a still works on this camera stack. If it does not, the app falls back to
   the newest preview frame, so photos would be 640x480.
2. After a still the camera is closed and reopened. If the reopen fails, the app's existing
   30-second retry applies and motion sensing pauses until then.
3. Extra load from the larger preview on a 1 GB device that already has a memory leak.
4. Picture orientation. The host fixes it with the `rotate` setting.

## Build and install

Follow upstream's [getting-started guide](https://github.com/TimStewartJ/lululemon-mirror-repurpose/blob/main/docs/getting-started.md),
with these differences:

```
git clone https://github.com/TimStewartJ/lululemon-mirror-repurpose
cd lululemon-mirror-repurpose
git checkout 41221bf
git am /path/to/mirror/device/patches/*.patch
```

Then, before installing anything, run upstream's checks on the patched tree
(`python tools/check.py`), which compile the app and run its tests. If they fail, stop and
send me the output.

**You must install your own signed build, from the start.** Android will not install a build
signed with your key over the published APK (or the reverse) without uninstalling, which
wipes pairings and settings. So at stage 4 of the upstream guide, use the owner-signed source
build (`tools\mirror.ps1 install-home --variant release`) from this patched tree, and keep
the keystore safe: every later update must be signed with it.

If upstream has moved on and the patch no longer applies, stay on `41221bf` or ask me to
rebase it.

## Turn it on, check it, turn it off

```
export MIRROR_TOKEN=...
python tools/camera_setting.py --mirror <mirror-ip> on
python tools/camera_probe.py --mirror <mirror-ip> --frames 8 --still
python tools/camera_setting.py --mirror <mirror-ip> off
```

Next: [docs/camera.md](../docs/camera.md).
