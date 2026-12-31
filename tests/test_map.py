"""Roads under the Trip map, and the place name."""
import json

import httpx
import pytest

from conftest import fill

from van_display.mapdata import FRAME, LEVELS, MapView, RoadCache, cells_for, parse_overpass, road_paths
from van_display.places import describe
from van_display.trip_view import trip_screen

LAT, LON = -44.004, 170.477  # Lake Tekapo stand-in
PLACES = (
    ("Lake Tekapo", -44.00641, 170.48033, 330, "place"),
    ("Fairlie", -44.1, 170.83333, 940, "place"),
    ("Kimbell", -44.05, 170.75, 0, "place"),
    ("Burkes Pass", -44.07, 170.63, 0, "place"),
)


# -- place names -----------------------------------------------------------

def test_in_a_place_says_its_name():
    assert describe(LAT, LON, PLACES) == "Lake Tekapo"


def test_between_places_prefers_the_town_people_know():
    # Kimbell is nearest (~4 km) but Fairlie, a little further, is the bigger place.
    assert describe(-44.08, 170.79, PLACES) == "4 km NW of Fairlie"


def test_far_from_anywhere_gives_distance_and_direction():
    assert describe(-43.80, 170.48, PLACES) == "23 km N of Lake Tekapo"


def test_shipped_place_list_loads():
    assert describe(LAT, LON) == "Lake Tekapo"


def test_place_text_on_screens_and_dash_without_a_fix(store):
    fill(store)
    assert trip_screen(store.snapshot())["van"]["place_text"] == "Lake Tekapo"
    fill(store, gps={"fix": False, "lat": None, "lon": None, "alt_m": None})
    assert trip_screen(store.snapshot())["van"]["place_text"] == "—"


# -- roads -----------------------------------------------------------------

def overpass(*ways):
    return {"elements": [
        {"type": "way", "tags": {"highway": hw}, "geometry": [{"lat": la, "lon": lo} for la, lo in pts]}
        for hw, pts in ways
    ]}


def test_parse_overpass_ranks_roads_and_drops_others():
    body = overpass(
        ("primary", [(LAT, LON), (LAT + 0.01, LON)]),
        ("primary_link", [(LAT, LON), (LAT, LON + 0.01)]),
        ("tertiary", [(LAT, LON), (LAT, LON + 0.02)]),
        ("residential", [(LAT, LON), (LAT, LON - 0.01)]),
        ("footway", [(LAT, LON), (LAT, LON + 0.03)]),
        ("primary", [(LAT, LON)]),  # too short to draw
    )
    assert [rank for rank, _ in parse_overpass(body)] == [0, 0, 1, 2]


def test_detail_follows_the_scale():
    town = MapView([[LAT, LON, 0]])  # parked: the minimum 2 km extent
    assert town.level().number == 2
    region = MapView([[LAT, LON, 0], [LAT - 0.4, LON - 0.5, 1]])
    assert region.level().number == 0


def test_projection_round_trips():
    view = MapView([[LAT, LON, 0], [LAT - 0.1, LON + 0.2, 1]])
    x, y = view.xy(LAT - 0.05, LON + 0.05)
    lat, lon = view.latlon(x, y)
    assert (lat, lon) == pytest.approx((LAT - 0.05, LON + 0.05), abs=1e-9)


def test_cells_cover_the_frame_nearest_first():
    view = MapView([[LAT, LON, 0]])
    level, cells = cells_for(view)
    s, w, n, e = view.bounds()
    size = level.cell_deg
    assert cells[0] == (int(LAT // size), int(LON // size))
    for lat in (s, n):
        for lon in (w, e):
            assert (int(lat // size), int(lon // size)) in cells


def test_road_paths_skip_roads_outside_the_frame():
    view = MapView([[LAT, LON, 0]])
    ways = [
        [0, [[LAT - 0.005, LON], [LAT + 0.005, LON]]],     # through the middle
        [2, [[LAT + 1, LON], [LAT + 1.01, LON]]],          # far north: skipped
    ]
    paths = road_paths(view, ways)
    assert paths[0].startswith("M") and "L" in paths[0]
    assert paths[2] == ""


def make_cache(tmp_path, view, ways):
    cache = RoadCache(tmp_path)
    level, cells = cells_for(view)
    path = cache.path(level, cells[0])
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"fetched_at": 0, "ways": ways}))
    return cache


def test_trip_draws_cached_roads_and_credits_osm(store, tmp_path, clock):
    fill(store)
    store.extras["trip"] = lambda: {"points": [[LAT, LON, clock.now]], "start_ts": clock.now, "last_ts": clock.now}
    view = MapView([[LAT, LON, clock.now]])
    cache = make_cache(tmp_path, view, [[1, [[LAT - 0.005, LON], [LAT + 0.005, LON + 0.001]]]])
    trip = trip_screen(store.snapshot(), roads=cache)["trip"]
    assert trip["roads_path"] and trip["main_roads_path"] == ""
    assert trip["map_credit_text"] == "© OpenStreetMap contributors"


def test_trip_without_cached_roads_has_no_credit(store, tmp_path, clock):
    fill(store)
    store.extras["trip"] = lambda: {"points": [[LAT, LON, clock.now]], "start_ts": clock.now, "last_ts": clock.now}
    trip = trip_screen(store.snapshot(), roads=RoadCache(tmp_path))["trip"]
    assert trip["roads_path"] == trip["streets_path"] == trip["map_credit_text"] == ""


async def test_fetch_writes_the_cell_and_a_failure_backs_off(tmp_path):
    calls = []

    def handler(request):
        calls.append(request.content.decode())
        if len(calls) > 1:
            return httpx.Response(429)
        return httpx.Response(200, json=overpass(("primary", [(LAT, LON), (LAT + 0.01, LON)])))

    view = MapView([[LAT, LON, 0]])
    cache = RoadCache(tmp_path)
    level, cells = cells_for(view)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await cache.fetch(client, level, cells[0]) == 1
        assert "residential" in calls[0]  # town scale asks for streets
        assert cells[0] not in [c for _, c in cache.missing(view)]
        with pytest.raises(RuntimeError):
            await cache.fetch(client, level, cells[1])
    assert cells[1] not in [c for _, c in cache.missing(view)]  # not retried straight away
    assert len(cache.roads(view)) == 1


def test_levels_get_coarser_as_the_map_widens():
    assert [lvl.number for lvl in LEVELS] == [2, 1, 0]
    assert LEVELS[0].cell_deg < LEVELS[1].cell_deg < LEVELS[2].cell_deg
    assert FRAME[0] < FRAME[2] and FRAME[1] < FRAME[3]
