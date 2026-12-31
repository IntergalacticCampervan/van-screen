"""Convert a screenshot to e-ink output.

- ``to_grey4``: exactly four grey levels (0, 85, 170, 255), no dithering, so text stays
  crisp. This is the master image, served at /screen/<name>.png.
- ``to_mono``: 1-bit, black and white. Pure black and white pixels stay exactly as they
  are; only grey areas are dithered (Floyd–Steinberg). ESPHome can't drive the E1001
  panel in 4-grey mode yet, so the display fetches this one (?depth=1).
"""
from __future__ import annotations

import io

from PIL import Image

LEVELS = (0, 85, 170, 255)
WIDTH, HEIGHT = 800, 480


def _nearest(value: int) -> int:
    return min(LEVELS, key=lambda level: abs(level - value))


_LUT = [_nearest(v) for v in range(256)]


def to_grey4(image: Image.Image) -> Image.Image:
    grey = image.convert("L")
    if grey.size != (WIDTH, HEIGHT):
        grey = grey.resize((WIDTH, HEIGHT))
    return grey.point(_LUT)


def to_mono(grey4: Image.Image) -> Image.Image:
    return grey4.convert("L").convert("1", dither=Image.Dither.FLOYDSTEINBERG)


def png_bytes(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()
