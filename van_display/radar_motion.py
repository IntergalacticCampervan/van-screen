"""Which way the rain is moving, from the latest radar picture and the one before it.
(For New Zealand RainViewer's picture changes about hourly, so they're ~an hour apart.)

Finds the shift that best lines up the older frame's rain with the newer one's
(normalised cross-correlation of the rain bands): coarse over the whole plausible range,
then fine around the best match. The result is an estimate, and is withheld when there
isn't enough rain to track, or no shift clearly fits (rain forming and dying in place).

Uses Pillow's C code for the arithmetic, so it's quick on the Pi (well under a second
for a 244 x 166 frame).
"""
from __future__ import annotations

import math
from typing import Any, Optional

from PIL import Image, ImageChops, ImageStat

MAX_SPEED_KMH = 130  # fronts rarely move faster
COARSE = 4  # coarse search on a 1/4-size image
MIN_RAIN_FRACTION = 0.01  # at least 1% of the frame must have rain, in both frames
MIN_SCORE = 0.45  # best correlation needed to trust the match
STILL_KMH = 5
POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def _intensity(bands: Image.Image) -> Image.Image:
    """Bands 0-3 -> 0, 80, 160, 240, so heavier rain counts for more."""
    return bands.point(lambda v: min(v, 3) * 80)


def _rain_fraction(img: Image.Image) -> float:
    hist = img.histogram()
    return 1 - hist[0] / (img.width * img.height)


def _energy(img: Image.Image) -> float:
    return ImageStat.Stat(ImageChops.multiply(img, img)).sum[0]


def _score(a: Image.Image, b: Image.Image, dx: int, dy: int, norm: float) -> float:
    """Correlation of ``a`` moved by (dx, dy) with ``b``. Normalised by the whole frames,
    not the overlap, so a big shift that overlaps a sliver of rain can't score well."""
    w, h = a.size
    if abs(dx) >= w // 2 or abs(dy) >= h // 2:
        return -1.0
    box_b = (max(0, dx), max(0, dy), w + min(0, dx), h + min(0, dy))
    box_a = (max(0, -dx), max(0, -dy), w + min(0, -dx), h + min(0, -dy))
    return ImageStat.Stat(ImageChops.multiply(a.crop(box_a), b.crop(box_b))).sum[0] / norm


def _best(a: Image.Image, b: Image.Image, cx: int, cy: int, radius: int) -> tuple[float, int, int]:
    norm = math.sqrt(_energy(a) * _energy(b)) or 1.0
    return max((_score(a, b, dx, dy, norm), dx, dy)
               for dx in range(cx - radius, cx + radius + 1)
               for dy in range(cy - radius, cy + radius + 1))


def track(old_bands: Image.Image, new_bands: Image.Image, span_s: float,
          m_per_px: float) -> dict[str, Any]:
    """-> {"status": "ok"|"still"|"little_rain"|"unclear", and for ok: bearing_deg (the
    direction it's moving towards, from north), speed_kmh, span_min, score}.
    ``m_per_px`` is metres per pixel of the band images."""
    old, new = _intensity(old_bands), _intensity(new_bands)
    if min(_rain_fraction(old), _rain_fraction(new)) < MIN_RAIN_FRACTION:
        return {"status": "little_rain"}
    reach = math.ceil(MAX_SPEED_KMH / 3.6 * span_s / m_per_px)  # pixels
    small = [img.resize((max(1, img.width // COARSE), max(1, img.height // COARSE)), Image.BOX)
             for img in (old, new)]
    r = math.ceil(reach / COARSE)
    score, sx, sy = _best(small[0], small[1], 0, 0, r)
    if score < MIN_SCORE or max(abs(sx), abs(sy)) >= r:  # no fit, or at the edge of the range
        return {"status": "unclear"}
    score, dx, dy = _best(old, new, sx * COARSE, sy * COARSE, COARSE + 1)
    if score < MIN_SCORE:
        return {"status": "unclear"}
    east, north = dx * m_per_px, -dy * m_per_px
    speed = math.hypot(east, north) / span_s * 3.6
    if speed < STILL_KMH:
        return {"status": "still", "score": round(score, 2), "span_min": round(span_s / 60)}
    return {
        "status": "ok",
        "bearing_deg": round(math.degrees(math.atan2(east, north)) % 360),
        "speed_kmh": round(speed),
        "span_min": round(span_s / 60),
        "score": round(score, 2),
    }


def compass(bearing: float) -> str:
    return POINTS[round(bearing / 45) % 8]


def data_times(frames: list[dict[str, Any]], hashes: dict[str, str]) -> dict[str, Any]:
    """When the picture actually changed. RainViewer lists a frame every 10 minutes, but
    for New Zealand the picture changes only about hourly: the frames between repeat it.

    ``frames``: RainViewer's past frames, oldest first; ``hashes``: path -> picture hash.
    -> {"data_time": when the latest picture first appeared (the start of the window if
    it never changed in it), "previous": the frame where the picture before it first
    appeared, or None if that's unknown (it started before the window)}."""
    seq = [(f, hashes[f["path"]]) for f in frames]
    i = len(seq) - 1
    while i > 0 and seq[i - 1][1] == seq[i][1]:
        i -= 1
    if i == 0:
        return {"data_time": seq[0][0]["time"], "previous": None}
    j = i - 1
    while j > 0 and seq[j - 1][1] == seq[j][1]:
        j -= 1
    return {"data_time": seq[i][0]["time"], "previous": seq[j][0] if j > 0 else None}
