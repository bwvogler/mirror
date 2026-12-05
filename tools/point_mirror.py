#!/usr/bin/env python3
"""Point a Mirror running the community "Mirror Home" app at this dashboard.

Uses the LAN API described in the upstream docs
(https://github.com/TimStewartJ/lululemon-mirror-repurpose, docs/automation.md).
Those endpoints have not been tested by this project against a real unit.

  export MIRROR_TOKEN=...        # from pairing; never pass it on the command line
  python tools/point_mirror.py --mirror 192.168.1.50 --url http://192.168.1.10:8080/ \
      --wake 06:30 --sleep 22:00
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def call(base: str, token: str, method: str, path: str, body: dict) -> None:
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode(),
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            print(f"{method} {path}: {response.status}")
    except urllib.error.HTTPError as exc:
        sys.exit(f"{method} {path} failed: {exc.code} {exc.read().decode(errors='replace')[:300]}")
    except urllib.error.URLError as exc:
        sys.exit(f"could not reach the mirror at {base}: {exc.reason}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mirror", required=True, help="mirror IP or hostname")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--url", required=True, help="dashboard URL as reachable from the mirror")
    parser.add_argument("--wake", help="daily wake time HH:MM (sets the schedule when given with --sleep)")
    parser.add_argument("--sleep", help="daily sleep time HH:MM")
    parser.add_argument("--brightness", type=int, default=180, help="wake brightness 0-255")
    parser.add_argument("--no-motion", action="store_true", help="do not wake on motion")
    args = parser.parse_args()

    token = os.environ.get("MIRROR_TOKEN")
    if not token:
        sys.exit("set MIRROR_TOKEN to the token from pairing")
    if bool(args.wake) != bool(args.sleep):
        sys.exit("give both --wake and --sleep, or neither")

    base = f"http://{args.mirror}:{args.port}/api/v1"
    call(base, token, "PUT", "/dashboard", {"url": args.url})
    if args.wake:
        call(
            base,
            token,
            "PUT",
            "/automation",
            {
                "enabled": True,
                "wakeTime": args.wake,
                "sleepTime": args.sleep,
                "wakeBrightness": args.brightness,
                "motionEnabled": not args.no_motion,
                "motionTimeoutSeconds": 300,
                "motionSensitivity": 6,
            },
        )


if __name__ == "__main__":
    main()
