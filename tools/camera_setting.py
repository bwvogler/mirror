#!/usr/bin/env python3
"""Turn the Mirror's camera API on or off, or show its state.

The camera API exists only in the patched Mirror Home app (see device/README.md). While it
is off, no picture can leave the Mirror.

  export MIRROR_TOKEN=...
  python tools/camera_setting.py --mirror 192.168.1.50 status
  python tools/camera_setting.py --mirror 192.168.1.50 on
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mirror", required=True, help="mirror IP or hostname")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("action", choices=("status", "on", "off"))
    args = parser.parse_args()

    token = os.environ.get("MIRROR_TOKEN")
    if not token:
        sys.exit("set MIRROR_TOKEN to the token from pairing")
    url = f"http://{args.mirror}:{args.port}/api/v1/camera"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    if args.action == "status":
        request = urllib.request.Request(url, headers=headers)
    else:
        body = json.dumps({"enabled": args.action == "on"}).encode()
        request = urllib.request.Request(url, data=body, method="PUT", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            print(json.dumps(json.load(response), indent=2))
    except urllib.error.HTTPError as exc:
        hint = " (this Mirror is not running the patched app)" if exc.code == 404 else ""
        sys.exit(f"the Mirror answered {exc.code}{hint}")
    except urllib.error.URLError as exc:
        sys.exit(f"could not reach the Mirror: {exc.reason}")


if __name__ == "__main__":
    main()
