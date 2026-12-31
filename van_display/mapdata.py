"""Roads under the Trip map, from OpenStreetMap (via the Overpass API), cached on disk.

A background task looks at the area the Trip map currently shows and fetches any road
cells it doesn't have yet, one at a time, when there's internet. Rendering only reads
the cache, so it never waits and keeps working offline for places already seen.

Detail follows the map's scale: at town scale every street, at region scale only the
main roads. Data © OpenStreetMap contributors, ODbL; the Trip screen credits it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

log = logging.getLogger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# The plot on the 800x480 canvas: the inner box the track must stay inside (clear of the
# corner labels), and the whole frame the roads fill.
BOX = (50, 95, 480, 340)  # x0, y0, x1, y1
FRAME = (16, 67, 504, 398)
MIN_EXTENT_M = 2000  # a short track still gets a sensible zoom

# Road ranks: 0 main roads (drawn heavier), 1 secondary roads, 2 local streets.
RANKS = {
    "motorway": 0, "trunk": 0, "primary": 0,
    "secondary": 1, "tertiary": 1,
    "unclassified": 2, "residential": 2, "living_street": 2, "road": 2,
}


@dataclass(frozen=True)
class Level:
    number: int
    cell_deg: float  # cache cell size
    max_width_m: float  # used while the frame is at most this wide
    highways: str  # Overpass regex


LEVELS = (
    Level(2, 0.05, 8_000, "motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|road"),
    Level(1, 0.2, 60_000, "motorway|trunk|primary|secondary|tertiary"),
    Level(0, 0.5, math.inf, "motorway|trunk|primary|secondary"),
)
MAX_CELLS = 16  # beyond this the map is too big to fill; nearest cells first


class MapView:
    """lat/lon <-> canvas pixels for the Trip plot: north up, one scale on both axes,
    fitted so all ``points`` sit inside BOX."""

    def __init__(self, points: list[list[float]]):
        self.lat0 = sum(p[0] for p in points) / len(points)
        self.kx = 111320 * math.cos(math.radians(self.lat0))
        self.ky = 110540
        xs = [p[1] * self.kx for p in points]
        ys = [p[0] * self.ky for p in points]
        x0, y0, x1, y1 = BOX
        w_m = max(max(xs) - min(xs), MIN_EXTENT_M)
        h_m = max(max(ys) - min(ys), MIN_EXTENT_M)
        self.m_per_px = max(w_m / (x1 - x0), h_m / (y1 - y0))
        self.cx_m, self.cy_m = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        self.cx, self.cy = (x0 + x1) / 2, (y0 + y1) / 2
        self.last = points[-1]

    def xy(self, lat: float, lon: float) -> tuple[float, float]:
        return (self.cx + (lon * self.kx - self.cx_m) / self.m_per_px,
                self.cy - (lat * self.ky - self.cy_m) / self.m_per_px)

    def latlon(self, x: float, y: float) -> tuple[float, float]:
        return ((self.cy_m - (y - self.cy) * self.m_per_px) / self.ky,
                (self.cx_m + (x - self.cx) * self.m_per_px) / self.kx)

    def bounds(self) -> tuple[float, float, float, float]:
        """(south, west, north, east) of the whole frame."""
        north, west = self.latlon(FRAME[0], FRAME[1])
        south, east = self.latlon(FRAME[2], FRAME[3])
        return south, west, north, east

    def level(self) -> Level:
        width_m = (FRAME[2] - FRAME[0]) * self.m_per_px
        return next(level for level in LEVELS if width_m <= level.max_width_m)


def cells_for(view: MapView) -> tuple[Level, list[tuple[int, int]]]:
    level = view.level()
    s, w, n, e = view.bounds()
    size = level.cell_deg
    cells = [(i, j) for i in range(math.floor(s / size), math.floor(n / size) + 1)
             for j in range(math.floor(w / size), math.floor(e / size) + 1)]
    lat, lon = view.last[0], view.last[1]
    cells.sort(key=lambda c: ((c[0] + 0.5) * size - lat) ** 2 + ((c[1] + 0.5) * size - lon) ** 2)
    return level, cells[:MAX_CELLS]


def parse_overpass(body: dict[str, Any]) -> list[list[Any]]:
    """Overpass JSON -> [[rank, [[lat, lon], ...]], ...], coordinates to ~1 m."""
    ways = []
    for el in body.get("elements") or []:
        highway = (el.get("tags") or {}).get("highway", "").removesuffix("_link")
        geometry = el.get("geometry") or []
        if highway not in RANKS or len(geometry) < 2:
            continue
        ways.append([RANKS[highway], [[round(g["lat"], 5), round(g["lon"], 5)] for g in geometry if g]])
    return ways


class RoadCache:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._loaded: dict[Path, tuple[float, list]] = {}
        self._failed: dict[Path, float] = {}

    def path(self, level: Level, cell: tuple[int, int]) -> Path:
        return self.root / f"L{level.number}" / f"{cell[0]}_{cell[1]}.json"

    def missing(self, view: MapView) -> list[tuple[Level, tuple[int, int]]]:
        level, cells = cells_for(view)
        now = time.time()
        return [(level, c) for c in cells
                if not self.path(level, c).exists() and now - self._failed.get(self.path(level, c), 0) > 900]

    def roads(self, view: MapView) -> list[list[Any]]:
        """The cached roads in view (whatever cells are there; missing ones are skipped)."""
        level, cells = cells_for(view)
        ways: list[list[Any]] = []
        for cell in cells:
            path = self.path(level, cell)
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            cached = self._loaded.get(path)
            if cached is None or cached[0] != mtime:
                try:
                    cached = (mtime, json.loads(path.read_text())["ways"])
                except (OSError, ValueError, KeyError):
                    continue
                self._loaded[path] = cached
            ways.extend(cached[1])
        return ways

    async def fetch(self, client: httpx.AsyncClient, level: Level, cell: tuple[int, int]) -> int:
        size = level.cell_deg
        s, w = cell[0] * size, cell[1] * size
        query = (f'[out:json][timeout:90];way["highway"~"^({level.highways})(_link)?$"]'
                 f"({s:.4f},{w:.4f},{s + size:.4f},{w + size:.4f});out tags geom qt;")
        path = self.path(level, cell)
        try:
            response = await client.post(OVERPASS_URL, data={"data": query})
            response.raise_for_status()
            ways = parse_overpass(response.json())
        except (httpx.HTTPError, ValueError) as error:
            self._failed[path] = time.time()
            raise RuntimeError(f"roads {path.name}: {type(error).__name__}: {error}") from error
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fetched_at": time.time(), "ways": ways}, separators=(",", ":")))
        tmp.replace(path)
        return len(ways)


async def run_map(cache: RoadCache, points: Callable[[], list[list[float]]], idle_s: float = 60) -> None:
    """Fetch missing road cells for the area the Trip map shows, politely: one at a time."""
    async with httpx.AsyncClient(timeout=120.0, headers={"User-Agent": "van-display"}) as client:
        while True:
            pts = points()
            todo = cache.missing(MapView(pts)) if pts else []
            if not todo:
                await asyncio.sleep(idle_s)
                continue
            level, cell = todo[0]
            try:
                count = await cache.fetch(client, level, cell)
                log.info("roads: cached %d ways for level %d cell %s", count, level.number, cell)
                await asyncio.sleep(30)  # Overpass allows few requests per IP
            except Exception as error:  # noqa: BLE001 - the map must never stop the service
                log.warning("%s", error)
                await asyncio.sleep(idle_s)


def road_paths(view: MapView, ways: list[list[Any]]) -> dict[int, str]:
    """SVG path per road rank, projected and thinned to whole pixels; ways entirely
    outside the frame are skipped (the template clips the rest)."""
    x0, y0, x1, y1 = FRAME
    out: dict[int, list[str]] = {0: [], 1: [], 2: []}
    for rank, coords in ways:
        pts = [view.xy(lat, lon) for lat, lon in coords]
        if all(x < x0 for x, _ in pts) or all(x > x1 for x, _ in pts) \
                or all(y < y0 for _, y in pts) or all(y > y1 for _, y in pts):
            continue
        parts, last = [], None
        for x, y in pts:
            p = (round(x), round(y))
            if p != last:
                parts.append(f"{'L' if parts else 'M'}{p[0]} {p[1]}")
                last = p
        if len(parts) > 1:
            out[rank].append("".join(parts))
    return {rank: "".join(paths) for rank, paths in out.items()}
