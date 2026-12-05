#!/usr/bin/env python3
"""Check what the Mirror's camera actually sees, before relying on gestures.

Saves the camera's description, a few preview frames and (optionally) one full still into
./camera-probe/, and reports what the gesture recogniser makes of each frame. The pictures
stay on this machine; delete the folder when you are done.

  export MIRROR_TOKEN=...
  python tools/camera_probe.py --mirror 192.168.1.50 --frames 8 --still

Stand where you normally would and hold up a thumbs-up while it runs. Then look at the
saved pictures: which way is up decides `rotate` in config.toml.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

from mirror_agenda.camera.images import orient
from mirror_agenda.camera.mirror_api import MirrorCamera


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mirror", required=True, help="mirror IP or hostname")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--frames", type=int, default=8)
    parser.add_argument("--still", action="store_true", help="also take one full-resolution photo")
    parser.add_argument("--rotate", type=int, default=0, choices=(0, 90, 180, 270))
    parser.add_argument("--out", default="camera-probe")
    parser.add_argument("--model", default="models/gesture_recognizer.task")
    args = parser.parse_args()

    token = os.environ.get("MIRROR_TOKEN")
    if not token:
        sys.exit("set MIRROR_TOKEN to the token from pairing")
    camera = MirrorCamera(args.mirror, token, httpx.Client(), args.port)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    try:
        info = camera.info()
    except httpx.HTTPStatusError as exc:
        hint = " (is the camera API setting on in the Mirror's controls?)" if exc.response.status_code == 409 else ""
        sys.exit(f"the Mirror answered {exc.response.status_code}{hint}")
    except httpx.HTTPError as exc:
        sys.exit(f"could not reach the Mirror: {exc}")
    (out / "info.json").write_text(json.dumps(info, indent=2))
    print("camera:", json.dumps(info))

    recognizer = None
    try:
        from mirror_agenda.camera.recognizer import MediaPipeRecognizer, ensure_model

        recognizer = MediaPipeRecognizer(ensure_model(Path(args.model)))
    except Exception as exc:  # the probe is still useful without recognition
        print(f"(gesture recogniser unavailable: {exc})")

    for index in range(args.frames):
        started = time.time()
        frame = orient(camera.frame(), args.rotate, mirror=True)
        took = int((time.time() - started) * 1000)
        (out / f"frame-{index:02d}.jpg").write_bytes(frame)
        seen = recognizer.observe(frame) if recognizer else None
        print(f"frame {index}: {len(frame)} bytes, {took} ms" + (f", sees {seen.label or 'no pose'}" if seen else ""))
        time.sleep(0.5)

    if args.still:
        started = time.time()
        still = orient(camera.still(), args.rotate, mirror=True)
        (out / "still.jpg").write_bytes(still)
        print(f"still: {len(still)} bytes, {time.time() - started:.1f} s")
    print(f"saved to {out}/")


if __name__ == "__main__":
    main()
