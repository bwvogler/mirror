#!/usr/bin/env python3
"""Stitch the confirmed daily photos into a video. Needs ffmpeg on the PATH.

  python tools/timelapse.py --photos photos --out timelapse.mp4 --fps 12
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--photos", default="photos")
    parser.add_argument("--out", default="timelapse.mp4")
    parser.add_argument("--fps", type=int, default=12, help="photos per second of video")
    args = parser.parse_args()

    photos = sorted(Path(args.photos).glob("????-??-??.jpg"))  # dated names sort by day
    if len(photos) < 2:
        sys.exit(f"need at least two photos in {args.photos}/, found {len(photos)}")
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is not installed (sudo apt install ffmpeg)")

    with tempfile.TemporaryDirectory() as tmp:
        listing = Path(tmp) / "photos.txt"
        lines = [f"file '{photo.resolve()}'\nduration {1 / args.fps:.4f}\n" for photo in photos]
        listing.write_text("".join(lines) + f"file '{photos[-1].resolve()}'\n")
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
             "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p", "-r", "30", args.out],
            check=True,
        )
    print(f"{len(photos)} photos ({photos[0].stem} to {photos[-1].stem}) -> {args.out}")


if __name__ == "__main__":
    main()
