"""Rain radar from RainViewer, as a 1-bit overlay for the Radar screen.

Every 5 minutes: read RainViewer's frame index; when there's a newer frame (they come
every 10 minutes) or the van has moved, fetch the few zoom-7 tiles around the van, turn
the colours into three bands and draw them as black-and-white patterns (the display is
1-bit, so greys won't do): dots = light, hatching = moderate, solid = heavy.

- Zoom 7 is the most RainViewer's free API serves; drawn at 2x that's ~440 m per pixel,
  so the map is about 215 km across.
- Bands from RainViewer's published colour table ("Universal Blue", the only scheme the
  free API serves): light 15-29 dBZ (~0.5-2.5 mm/h), moderate 30-39, heavy 40+.
  Below 15 dBZ (drizzle, ground clutter) isn't drawn.
- RainViewer lists a frame every 10 minutes, but New Zealand's picture changes only about
  hourly (the frames between repeat it). The screen shows when the picture last changed,
  not the newest frame's time, so the rain is never shown as newer than it is.
- Which way the rain is moving: this picture against the one before it (radar_motion.py),
  shown as an arrow and an estimated speed.
- The last frame is kept on disk; offline it's shown with its age, and after 3 hours
  the screen says the radar is unavailable instead.

Data: RainViewer (personal use; credited on screen). Coastline: Natural Earth
(public domain), shipped in data/coast.json.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import math
import time
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
from PIL import Image, ImageChops, ImageFilter

from .mapdata import FRAME
from .radar_motion import data_times, track
from .track import haversine_m

log = logging.getLogger(__name__)

INDEX_URL = "https://api.rainviewer.com/public/weather-maps.json"
ZOOM = 7
SCALE = 2  # screen pixels per zoom-7 pixel
WIDTH, HEIGHT = FRAME[2] - FRAME[0], FRAME[3] - FRAME[1]  # 488 x 331
REFETCH_MOVED_M = 10_000
COAST = Path(__file__).resolve().parent / "data" / "coast.json"

# RainViewer "Universal Blue": opaque colour -> dBZ (from rainviewer_api_colors_table.csv)
UNIVERSAL_BLUE = {
    "88ddee": 15, "6cd1eb": 16, "51c5e8": 17, "36bae5": 18, "1baee2": 19, "00a3e0": 20,
    "009ad5": 21, "0091ca": 22, "0088bf": 23, "007fb4": 24, "0077aa": 25, "0070a3": 26,
    "00699c": 27, "006295": 28, "005b8e": 29, "005588": 30, "005180": 31, "004e78": 32,
    "004a70": 33, "004768": 34, "ffee00": 35, "ffe000": 36, "ffd200": 37, "ffc500": 38,
    "ffb700": 39, "ffaa00": 40, "ff9f00": 41, "ff9500": 42, "ff8b00": 43, "ff8100": 44,
    "ff4400": 45, "f23600": 46, "e62800": 47, "d91b00": 48, "cd0d00": 49, "c10000": 50,
    "a80000": 51, "8f0000": 52, "760000": 53, "5d0000": 54, "ffaaff": 55, "ff9fff": 56,
    "ff95ff": 57, "ff8bff": 58, "ff81ff": 59, "ff77ff": 60, "ff6cff": 61, "ff62ff": 62,
    "ff58ff": 63, "ff4eff": 64, "ffffff": 65,
}
_RGB = {tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)): dbz for h, dbz in UNIVERSAL_BLUE.items()}
BANDS = ((40, 3), (30, 2), (15, 1))  # (from dBZ, band)


# -- geometry (Web Mercator, as the tiles use) ----------------------------------

def world_px(lat: float, lon: float, zoom: int = ZOOM) -> tuple[float, float]:
    n = 256 * 2 ** zoom
    phi = math.radians(max(-85.05, min(85.05, lat)))
    return (lon + 180) / 360 * n, (1 - math.log(math.tan(phi) + 1 / math.cos(phi)) / math.pi) / 2 * n


def latlon_of(x: float, y: float, zoom: int = ZOOM) -> tuple[float, float]:
    n = 256 * 2 ** zoom
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n)))), x / n * 360 - 180


class RadarView:
    """Screen pixels <-> lat/lon for a radar frame centred on ``center``."""

    def __init__(self, center: tuple[float, float]):
        self.center = center
        cx, cy = world_px(*center)
        # Whole zoom-7 pixels, so tiles drop in without resampling.
        self.ox = round(cx - WIDTH / (2 * SCALE))
        self.oy = round(cy - HEIGHT / (2 * SCALE))
        self.m_per_px = 156543.03 * math.cos(math.radians(center[0])) / 2 ** ZOOM / SCALE

    def xy(self, lat: float, lon: float) -> tuple[float, float]:
        wx, wy = world_px(lat, lon)
        return FRAME[0] + (wx - self.ox) * SCALE, FRAME[1] + (wy - self.oy) * SCALE

    def tiles(self) -> list[tuple[int, int]]:
        x1, y1 = self.ox + math.ceil(WIDTH / SCALE), self.oy + math.ceil(HEIGHT / SCALE)
        return [(tx, ty) for tx in range(self.ox // 256, x1 // 256 + 1) for ty in range(self.oy // 256, y1 // 256 + 1)]


# -- colours -> bands -> overlay --------------------------------------------------

def band_of(rgba: tuple[int, int, int, int]) -> int:
    if rgba[3] < 255:
        return 0  # translucent: below 15 dBZ
    dbz = _RGB.get(rgba[:3])
    if dbz is None:  # not in the table: nearest colour
        dbz = min(_RGB.items(), key=lambda kv: sum((a - b) ** 2 for a, b in zip(kv[0], rgba[:3])))[1]
    return next((band for start, band in BANDS if dbz >= start), 0)


def classify(mosaic: Image.Image) -> Image.Image:
    """RGBA radar image -> 'L' image of bands 0-3."""
    rgba = mosaic.convert("RGBA")
    cache: dict[tuple, int] = {}
    out = Image.new("L", rgba.size, 0)
    raw = rgba.tobytes()
    pixels = zip(raw[0::4], raw[1::4], raw[2::4], raw[3::4])
    out.putdata([cache[p] if p in cache else cache.setdefault(p, band_of(p)) if p[3] else 0 for p in pixels])
    return out


def _pattern(kind: str) -> Image.Image:
    img = Image.new("L", (WIDTH, HEIGHT), 0)
    px = img.load()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if kind == "dots" and x % 4 == (0 if y % 4 == 0 else 2) and y % 2 == 0:
                px[x, y] = 255
            elif kind == "hatch" and (x + y) % 4 == 0:
                px[x, y] = 255
    return img


_PATTERNS: dict[str, Image.Image] = {}


def overlay(bands_small: Image.Image) -> bytes:
    """Bands at zoom-7 resolution -> the screen overlay, a PNG with black patterns on
    white where it rains and transparent elsewhere."""
    if not _PATTERNS:
        _PATTERNS.update(dots=_pattern("dots"), hatch=_pattern("hatch"))
    bands = bands_small.resize((bands_small.width * SCALE, bands_small.height * SCALE), Image.NEAREST)
    bands = bands.crop((0, 0, WIDTH, HEIGHT))
    masks = {k: bands.point(lambda v, k=k: 255 if v == k else 0) for k in (1, 2, 3)}
    rain = bands.point(lambda v: 255 if v else 0)
    outline = ImageChops.subtract(rain, rain.filter(ImageFilter.MinFilter(3)))
    black = ImageChops.lighter(
        ImageChops.lighter(ImageChops.multiply(masks[1], _PATTERNS["dots"]),
                           ImageChops.multiply(masks[2], _PATTERNS["hatch"])),
        ImageChops.lighter(masks[3], outline))
    lum = ImageChops.invert(black)
    buf = io.BytesIO()
    Image.merge("LA", (lum, rain)).save(buf, "PNG", optimize=True)
    return buf.getvalue()


# -- cache --------------------------------------------------------------------

class RadarCache:
    """The latest overlay and its metadata, on disk."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self._uri: Optional[tuple[float, str]] = None

    @property
    def png(self) -> Path:
        return self.root / "overlay.png"

    @property
    def meta_path(self) -> Path:
        return self.root / "frame.json"

    def save(self, png: bytes, meta: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for path, data in ((self.png, png), (self.meta_path, json.dumps(meta).encode())):
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)

    def save_meta(self, meta: dict[str, Any]) -> None:
        tmp = self.meta_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta))
        tmp.replace(self.meta_path)

    def meta(self) -> Optional[dict[str, Any]]:
        try:
            return json.loads(self.meta_path.read_text())
        except (OSError, ValueError):
            return None

    def data_uri(self) -> str:
        try:
            mtime = self.png.stat().st_mtime
        except OSError:
            return ""
        if self._uri is None or self._uri[0] != mtime:
            self._uri = (mtime, "data:image/png;base64," + base64.b64encode(self.png.read_bytes()).decode())
        return self._uri[1]


def load_cache(store, cache: RadarCache) -> None:
    meta = cache.meta()
    if meta and cache.png.exists():
        store.restore("radar", meta, meta.get("fetched_at", 0))


# -- fetching -------------------------------------------------------------------

async def fetch_frame(client: httpx.AsyncClient, host: str, path: str, view: RadarView) -> Image.Image:
    """Stitch the zoom-7 tiles covering ``view`` and crop to it (zoom-7 pixels)."""
    tiles = view.tiles()
    tx0, ty0 = min(t[0] for t in tiles), min(t[1] for t in tiles)
    tx1, ty1 = max(t[0] for t in tiles), max(t[1] for t in tiles)
    mosaic = Image.new("RGBA", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256))
    n = 2 ** ZOOM
    for tx, ty in tiles:
        # color 2 = Universal Blue; smooth 0 keeps colours exact; snow 0 = all as rain.
        url = f"{host}{path}/256/{ZOOM}/{tx % n}/{ty}/2/0_0.png"
        response = await client.get(url)
        response.raise_for_status()
        tile = Image.open(io.BytesIO(response.content)).convert("RGBA")
        mosaic.paste(tile, ((tx - tx0) * 256, (ty - ty0) * 256))
    left, top = view.ox - tx0 * 256, view.oy - ty0 * 256
    return mosaic.crop((left, top, left + math.ceil(WIDTH / SCALE), top + math.ceil(HEIGHT / SCALE)))


class FrameHashes:
    """A hash of each past frame's picture around the van, to see when it really changed.
    Remembered by path and view, so each frame's tiles are fetched once."""

    def __init__(self):
        self.known: dict[tuple, str] = {}

    async def get(self, client: httpx.AsyncClient, host: str, frames: list[dict], view: RadarView) -> dict[str, str]:
        keep = {(f["path"], view.ox, view.oy) for f in frames}
        self.known = {k: v for k, v in self.known.items() if k in keep}
        out = {}
        for f in frames:
            key = (f["path"], view.ox, view.oy)
            if key not in self.known:
                image = await fetch_frame(client, host, f["path"], view)
                self.known[key] = hashlib.md5(image.tobytes()).hexdigest()
            out[f["path"]] = self.known[key]
        return out


async def _motion(client: httpx.AsyncClient, host: str, previous: Optional[dict], data_time: int,
                  view: RadarView, bands: Image.Image) -> dict[str, Any]:
    """Which way the rain is moving: this picture against the one before it, same view.
    A failure here never costs the radar image."""
    if previous is None:
        return {"status": "unclear"}
    try:
        old = await asyncio.to_thread(classify, await fetch_frame(client, host, previous["path"], view))
        return await asyncio.to_thread(track, old, bands, data_time - previous["time"], view.m_per_px * SCALE)
    except (httpx.HTTPError, ValueError, OSError) as error:
        log.warning("radar motion: %s", error)
        return {"status": "unclear"}


def _position(store) -> Optional[tuple[float, float]]:
    gps = store.sources.get("gps")
    if gps is not None and gps.data and gps.data.get("fix"):
        return gps.data["lat"], gps.data["lon"]
    return None


async def run_radar(store, cache: RadarCache, poll_s: float = 300) -> None:
    load_cache(store, cache)
    hashes = FrameHashes()
    async with httpx.AsyncClient(timeout=30.0, headers={"User-Agent": "van-display"}) as client:
        while True:
            position = _position(store)
            if position is None:
                await asyncio.sleep(60)
                continue
            try:
                index = (await client.get(INDEX_URL)).raise_for_status().json()
                latest = index["radar"]["past"][-1]
                old = cache.meta()
                moved = old is None or haversine_m(*old["center"], *position) > REFETCH_MOVED_M
                if moved or old.get("frame_time") != latest["time"]:
                    view = RadarView(position)
                    frames = index["radar"]["past"]
                    seen = await hashes.get(client, index["host"], frames, view)
                    if not moved and old.get("picture") == seen[latest["path"]]:
                        # A new frame in the index, but the same picture: nothing to redraw.
                        meta = {**old, "frame_time": latest["time"], "checked_at": time.time()}
                        cache.save_meta(meta)
                    else:
                        when = data_times(frames, seen)
                        bands = await asyncio.to_thread(
                            classify, await fetch_frame(client, index["host"], latest["path"], view))
                        png = await asyncio.to_thread(overlay, bands)
                        meta = {"frame_time": latest["time"], "data_time": when["data_time"],
                                "picture": seen[latest["path"]], "center": list(position), "fetched_at": time.time(),
                                "motion": await _motion(client, index["host"], when["previous"], when["data_time"],
                                                        view, bands)}
                        cache.save(png, meta)
                    store.update("radar", meta)
                else:
                    store.update("radar", {**old, "checked_at": time.time()})
            except (httpx.HTTPError, ValueError, KeyError, IndexError, OSError) as error:
                store.fail("radar", f"{type(error).__name__}: {error}")
            await asyncio.sleep(poll_s)


# -- mock ---------------------------------------------------------------------

def mock_bands(now: float) -> Image.Image:
    """Two rain cells drifting east, for mock mode."""
    w, h = math.ceil(WIDTH / SCALE), math.ceil(HEIGHT / SCALE)
    drift = now / 60  # cells wrap around the frame below, so no jumps
    cells = ((40 + drift * 0.5, 50, 28, 45), (150 + drift * 0.3, 120, 18, 36))  # x, y, radius, peak dBZ
    img = Image.new("L", (w, h), 0)
    px = img.load()
    for y in range(h):
        for x in range(w):
            dbz = 0.0
            for cx, cy, r, peak in cells:
                dx = (x - cx) % w
                dx = dx - w if dx > w / 2 else dx  # wrap around as the cells drift
                dbz = max(dbz, peak * math.exp(-dx * dx / (2 * r * r) - (y - cy) ** 2 / (2 * (r * 0.6) ** 2)))
            px[x, y] = next((band for start, band in BANDS if dbz >= start), 0)
    return img


async def run_radar_mock(store, cache: RadarCache, center: Callable[[], Optional[tuple[float, float]]]) -> None:
    while True:
        position = center()
        if position is not None:
            now = time.time()
            frame_time = int(now // 600 * 600)
            bands = mock_bands(now)
            png = await asyncio.to_thread(overlay, bands)
            motion = await asyncio.to_thread(track, mock_bands(now - 1800), bands, 1800,
                                             RadarView(position).m_per_px * SCALE)
            meta = {"frame_time": frame_time, "center": list(position), "fetched_at": now, "motion": motion}
            cache.save(png, meta)
            store.update("radar", meta)
        await asyncio.sleep(600 if position else 30)


def coast_lines() -> dict[str, list]:
    try:
        return json.loads(COAST.read_text())
    except (OSError, ValueError):
        return {"coast": [], "lakes": []}
