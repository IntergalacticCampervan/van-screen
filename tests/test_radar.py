"""Radar: geometry, colour bands, the 1-bit overlay, cache and screen fields."""
import io
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from PIL import Image

from conftest import fill

from van_display.mapdata import FRAME
from van_display.radar import (
    HEIGHT, SCALE, WIDTH, RadarCache, RadarView, band_of, classify, fetch_frame, latlon_of,
    load_cache, mock_bands, overlay, world_px,
)
from van_display.radar_view import radar_screen
from van_display.state import StateStore

CENTER = (-44.004, 170.477)  # Lake Tekapo stand-in
SMALL = (WIDTH // SCALE, -(-HEIGHT // SCALE))  # zoom-7 pixels behind the frame


def test_mercator_round_trips():
    x, y = world_px(*CENTER)
    assert latlon_of(x, y) == pytest.approx(CENTER, abs=1e-9)


def test_view_puts_the_centre_in_the_middle_of_the_frame():
    view = RadarView(CENTER)
    x, y = view.xy(*CENTER)
    assert abs(x - (FRAME[0] + FRAME[2]) / 2) <= SCALE and abs(y - (FRAME[1] + FRAME[3]) / 2) <= SCALE
    assert 400 < view.m_per_px < 480  # zoom 7 drawn at 2x, at this latitude
    assert 1 <= len(view.tiles()) <= 4


@pytest.mark.parametrize("rgba, band", [
    ((0x88, 0xdd, 0xee, 255), 1),   # 15 dBZ
    ((0x00, 0x5b, 0x8e, 255), 1),   # 29
    ((0x00, 0x55, 0x88, 255), 2),   # 30
    ((0xff, 0xb7, 0x00, 255), 2),   # 39
    ((0xff, 0xaa, 0x00, 255), 3),   # 40
    ((0xff, 0x4e, 0xff, 255), 3),   # 64
    ((0xde, 0xd0, 0x97, 190), 0),   # 14 dBZ, translucent: drizzle, not drawn
    ((0x01, 0x5c, 0x8f, 255), 1),   # not in the table: nearest colour
])
def test_bands_follow_rainviewers_colour_table(rgba, band):
    assert band_of(rgba) == band


def test_overlay_patterns_light_moderate_heavy_and_leaves_dry_ground_clear():
    bands = Image.new("L", SMALL, 0)
    bands.paste(1, (0, 0, 40, 40))
    bands.paste(2, (60, 0, 100, 40))
    bands.paste(3, (120, 0, 160, 40))
    img = Image.open(io.BytesIO(overlay(bands)))
    assert img.size == (WIDTH, HEIGHT) and img.mode == "LA"

    def coverage(x0, x1):  # share of black pixels inside a band (away from its outline)
        px = [img.getpixel((x, y)) for x in range(x0 + 4, x1 - 4) for y in range(4, 70)]
        return sum(1 for lum, alpha in px if lum == 0 and alpha == 255) / len(px)

    light, moderate, heavy = coverage(0, 80), coverage(120, 200), coverage(240, 320)
    assert 0.05 < light < moderate < heavy == 1.0
    assert img.getpixel((400, 200)) == (255, 0)  # dry: transparent
    assert img.getpixel((40, 40))[1] == 255  # raining: opaque (white under the pattern)


def test_classify_reads_tile_colours():
    tile = Image.new("RGBA", (4, 1))
    for x, rgba in enumerate([(0, 0, 0, 0), (0x88, 0xdd, 0xee, 255), (0x00, 0x55, 0x88, 255), (0xff, 0xaa, 0x00, 255)]):
        tile.putpixel((x, 0), rgba)
    assert list(classify(tile).tobytes()) == [0, 1, 2, 3]


async def test_fetch_frame_stitches_tiles_around_the_van():
    asked = []

    def handler(request):
        asked.append(request.url.path)
        buf = io.BytesIO()
        Image.new("RGBA", (256, 256), (0xff, 0xaa, 0x00, 255)).save(buf, "PNG")
        return httpx.Response(200, content=buf.getvalue())

    view = RadarView(CENTER)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        frame = await fetch_frame(client, "https://tiles.example", "/v2/radar/abc", view)
    assert frame.size == SMALL
    assert all(p.startswith("/v2/radar/abc/256/7/") and p.endswith("/2/0_0.png") for p in asked)
    assert len(asked) == len(view.tiles())
    assert set(classify(frame).tobytes()) == {3}


def test_cache_round_trip_and_restore(tmp_path):
    cache = RadarCache(tmp_path)
    assert cache.data_uri() == "" and cache.meta() is None
    cache.save(overlay(Image.new("L", SMALL, 0)), {"frame_time": 100, "center": list(CENTER), "fetched_at": 1000.0})
    assert cache.data_uri().startswith("data:image/png;base64,")
    store = StateStore({"radar": 1800}, clock=lambda: 1000.0 + 3600)
    load_cache(store, cache)
    assert store.snapshot()["sources"]["radar"]["status"] == "stale"


# -- screen ------------------------------------------------------------------

def radar_store(clock, now_frame_age_s=None, error=None, fix=True):
    store = StateStore({"shunt": 60, "mppt": 60, "gps": 120, "stream": 180, "radar": 1800}, clock=clock)
    fill(store, gps={} if fix else {"fix": False, "lat": None, "lon": None, "alt_m": None})
    if now_frame_age_s is not None:
        store.update("radar", {"frame_time": clock.now - now_frame_age_s, "center": list(CENTER), "fetched_at": clock.now})
    if error:
        store.fail("radar", error)
    return store


@pytest.fixture
def image(tmp_path):
    cache = RadarCache(tmp_path)
    cache.save(overlay(mock_bands(0)), {})
    return cache


def test_radar_screen_shows_the_frame_its_age_and_the_van(clock, image):
    store = radar_store(clock, now_frame_age_s=8 * 60)
    r = radar_screen(store.snapshot(), timezone_name="Pacific/Auckland", radar_image=image)["radar"]
    assert r["class"] == "" and r["image_url"].startswith("data:image/png")
    taken = datetime.fromtimestamp(clock.now - 480, timezone.utc).astimezone(ZoneInfo("Pacific/Auckland"))
    assert r["frame_time_text"] == taken.strftime("%H:%M") and r["age_text"] == "8 min old"
    assert r["credit_text"] == "Weather data by RainViewer"
    assert abs(r["van_x"] - 260) <= SCALE and abs(r["van_y"] - 232) <= SCALE  # van at the centre
    assert r["coast_path"].startswith("M") and r["lakes_path"].startswith("M")
    assert r["scale_text"].endswith("km")


def test_towns_are_labelled_and_spaced(clock, image):
    r = radar_screen(radar_store(clock, now_frame_age_s=60).snapshot(), radar_image=image)["radar"]
    towns = [r[f"town_{i}"] for i in range(1, 5) if r[f"town_{i}"]["class"] == ""]
    assert towns and "Twizel" in [t["name_text"] for t in towns]
    for a in towns:
        for b in towns:
            if a is not b:
                assert (a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2 >= 90 ** 2


def test_old_frame_is_stale_then_unavailable(clock, image):
    r = radar_screen(radar_store(clock, now_frame_age_s=60 * 60).snapshot(), radar_image=image)["radar"]
    assert r["class"] == ""  # an hour-old picture is normal: it changes hourly
    r = radar_screen(radar_store(clock, now_frame_age_s=100 * 60).snapshot(), radar_image=image)["radar"]
    assert r["class"] == "stale" and r["stale_text"].endswith("(2 h old)")
    r = radar_screen(radar_store(clock, now_frame_age_s=5 * 3600).snapshot(), radar_image=image)["radar"]
    assert r["class"] == "unavailable" and r["reason_text"] == "Last radar 5 h old" and r["image_url"] == ""


@pytest.mark.parametrize("kwargs, reason", [
    ({"error": "ConnectError: no route"}, "No internet"),
    ({"fix": False}, "Waiting for GPS"),
    ({}, "Waiting for the first frame"),
])
def test_unavailable_says_why(clock, tmp_path, kwargs, reason):
    r = radar_screen(radar_store(clock, **kwargs).snapshot(), radar_image=RadarCache(tmp_path))["radar"]
    assert r["class"] == "unavailable" and r["unavailable_text"] == "Radar unavailable"
    assert r["reason_text"] == reason


class _Stop(Exception):
    pass


def test_collector_dates_the_picture_and_tracks_it_across_repeats(tmp_path, monkeypatch, clock):
    """RainViewer repeats New Zealand's picture in its 10-minute frames, changing it about
    hourly. The collector shows when it last changed and tracks movement between the
    last two different pictures."""
    import asyncio

    from PIL import ImageDraw

    from van_display import radar as radar_mod

    # Frames 0..12, oldest first: picture "a" until frame 1, "b" from 1, "c" from 7.
    pictures = ["a"] + ["b"] * 6 + ["c"] * 6
    frames = [{"time": 1_800_000_000 + 600 * i, "path": f"/v2/radar/f{i}"} for i in range(13)]
    offset = {"a": 0, "b": 40, "c": 52}  # the cell moves 12 zoom-7 px east from b to c

    def tile(picture):
        img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        x = offset[picture]
        ImageDraw.Draw(img).ellipse((60 + x, 80, 140 + x, 150), fill=(0x00, 0x55, 0x88, 255))  # 30 dBZ
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()

    requests = []

    def handler(request):
        requests.append(request.url.path)
        if request.url.path.endswith("weather-maps.json"):
            return httpx.Response(200, json={"host": "https://tiles.example", "radar": {"past": frames}})
        i = int(request.url.path.split("/f")[1].split("/")[0])
        return httpx.Response(200, content=tile(pictures[i]))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(radar_mod.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler)))

    snapshots = []

    async def next_poll(_):
        snapshots.append(cache.meta())
        if len(snapshots) == 2:
            raise _Stop
        # Next poll: a new frame 13 that repeats "c".
        frames.append({"time": frames[-1]["time"] + 600, "path": "/v2/radar/f13"})
        pictures.append("c")
        requests.clear()

    monkeypatch.setattr(radar_mod.asyncio, "sleep", next_poll)
    store = StateStore({"gps": 120, "radar": 1800}, clock=clock)
    store.update("gps", {"fix": True, "lat": CENTER[0], "lon": CENTER[1], "alt_m": 700.0})
    cache = RadarCache(tmp_path / "radar")
    with pytest.raises(_Stop):
        asyncio.run(radar_mod.run_radar(store, cache))
    first, second = snapshots
    assert first["frame_time"] == frames[12]["time"]
    assert first["data_time"] == frames[7]["time"]  # when "c" first appeared
    motion = first["motion"]
    assert motion["status"] == "ok" and motion["bearing_deg"] == 90 and motion["span_min"] == 60

    # The repeat: only frame 13's tiles are fetched, the picture keeps its time and motion.
    tiles = [p for p in requests if "/f" in p]
    assert tiles and all("/f13/" in p for p in tiles)
    assert second["frame_time"] == frames[13]["time"] and second["data_time"] == frames[7]["time"]
    assert second["motion"] == motion
