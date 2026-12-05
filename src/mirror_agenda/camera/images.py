"""Orientation fixes. The Mirror's camera is mounted sideways relative to the portrait
panel on some units; the right values are found with tools/camera_probe.py."""
from __future__ import annotations

import io

from PIL import Image, ImageOps


def orient(jpeg: bytes, rotate: int = 0, mirror: bool = True, quality: int = 90) -> bytes:
    """Rotate clockwise by `rotate` degrees, then flip left-right so it reads like a mirror."""
    if rotate == 0 and not mirror:
        return jpeg
    image = Image.open(io.BytesIO(jpeg))
    image.load()
    if rotate:
        image = image.rotate(-rotate, expand=True)
    if mirror:
        image = ImageOps.mirror(image)
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()
