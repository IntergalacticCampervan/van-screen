"""Where the van is, in words ("Lake Tekapo", "8 km NE of Fairlie"), offline.

From a list of New Zealand's populated places (GeoNames, CC BY 4.0) shipped in
data/places.tsv; rebuild it with scripts/build_places.py.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Optional

PLACES = Path(__file__).resolve().parent / "data" / "places.tsv"
AT_KM = 2.0  # this close to a place, the van is "at" it
MAX_LEN = 25  # characters the screens have room for (Home's GPS block)
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


@lru_cache(maxsize=1)
def _load(path: Path = PLACES) -> tuple[tuple[str, float, float, int, str], ...]:
    rows = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or not line:
                continue
            name, lat, lon, pop, kind = line.split("\t")
            rows.append((name, float(lat), float(lon), int(pop), kind))
    except OSError:
        pass
    return tuple(rows)


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    deg = math.degrees(math.atan2(math.sin(dl) * math.cos(p2),
                                  math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)))
    return COMPASS[round((deg % 360) / 45) % 8]


def _reference(lat: float, lon: float, places=None):
    """-> (km, place, at) for the place to describe the position by: the nearest when the
    van is in it, else the most populous place not much further than the nearest."""
    places = _load() if places is None else places
    near = sorted(((_km(lat, lon, p[1], p[2]), p) for p in places), key=lambda t: t[0])[:40]
    if not near:
        return None
    nearest_km, nearest = near[0]
    if nearest_km <= AT_KM:
        return nearest_km, nearest, True
    # Prefer a town people know to a nearer locality: anything within 1.5x the nearest.
    km, ref = max((t for t in near if t[0] <= max(nearest_km * 1.5, nearest_km + 3) and t[1][4] != "suburb"),
                  key=lambda t: t[1][3], default=near[0])
    return km, ref, False


def _fit(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def describe(lat: float, lon: float, places=None) -> Optional[str]:
    """"Lake Tekapo" in a place, otherwise "8 km NE of Fairlie". None with no places."""
    found = _reference(lat, lon, places)
    if found is None:
        return None
    km, ref, at = found
    return _fit(ref[0] if at else f"{km:.0f} km {_bearing(ref[1], ref[2], lat, lon)} of {ref[0]}", MAX_LEN)


def locality(lat: float, lon: float, limit: int = 16, places=None) -> Optional[str]:
    """Just the place's name, for headings ("Fairlie" when 8 km away)."""
    found = _reference(lat, lon, places)
    return _fit(found[1][0], limit) if found else None
