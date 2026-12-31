"""Track log and Trip screen."""
from datetime import datetime
from zoneinfo import ZoneInfo

from conftest import fill

from van_display.track import TrackStore, haversine_m
from van_display.trip_view import BOX, project, scale_bar, trip_screen

TZ = ZoneInfo("Pacific/Auckland")
T0 = datetime(2026, 12, 31, 9, 0, tzinfo=TZ).timestamp()
LAT, LON = -44.0, 170.4
M_PER_DEG_LAT = 111195  # spherical Earth, as haversine uses


def north(metres: float) -> float:
    return LAT + metres / M_PER_DEG_LAT


def track_at(now: float) -> TrackStore:
    return TrackStore(clock=lambda: now)


def test_parked_jitter_is_not_stored_but_a_heartbeat_is():
    t = track_at(T0 + 1000)
    assert t.add(LAT, LON, 700, ts=T0)
    assert not t.add(north(5), LON, 700, ts=T0 + 30)       # 5 m: jitter
    assert t.add(north(5), LON, 700, ts=T0 + 310)          # parked heartbeat
    assert len(t.points_since(0)) == 2


def test_glitch_jump_is_dropped():
    t = track_at(T0 + 100)
    t.add(LAT, LON, 700, ts=T0)
    assert not t.add(north(50_000), LON, 700, ts=T0 + 30)  # 50 km in 30 s
    assert t.add(north(600), LON, 700, ts=T0 + 30)          # 72 km/h: fine


def test_speed_from_the_last_two_fixes():
    t = track_at(T0 + 40)
    t.add(LAT, LON, 700, ts=T0)
    t.add(north(600), LON, 700, ts=T0 + 30)
    assert t.speed_kmh() == 72
    assert track_at(T0 + 40).speed_kmh() is None
    stale = TrackStore(clock=lambda: T0 + 1000)
    stale.add(LAT, LON, 700, ts=T0)
    stale.add(north(600), LON, 700, ts=T0 + 30)
    assert stale.speed_kmh() is None  # last fix too old


def test_today_distance_and_moving_time():
    t = track_at(T0 + 3600)
    for i in range(11):  # 10 x 600 m every 30 s = 6 km in 5 min
        t.add(north(600 * i), LON, 700, ts=T0 + 30 * i)
    t.add(north(6000), LON, 700, ts=T0 + 3000)  # parked heartbeat much later
    day = t.today(TZ)
    assert abs(day["distance_km"] - 6.0) < 0.1
    assert day["moving_s"] == 300
    assert day["start_ts"] == T0 and len(day["points"]) == 12


def test_yesterday_is_not_today():
    t = track_at(T0)
    t.add(LAT, LON, 700, ts=T0 - 86400)
    assert t.today(TZ)["points"] == []


def test_projection_fits_the_box_north_up():
    xy, m_per_px = project([[LAT, LON, 0], [north(20_000), LON + 0.3, 1]])
    x0, y0, x1, y1 = BOX
    assert all(x0 - 0.5 <= x <= x1 + 0.5 and y0 - 0.5 <= y <= y1 + 0.5 for x, y in xy)
    assert xy[1][1] < xy[0][1]  # further north is higher up
    assert xy[1][0] > xy[0][0]  # further east is to the right


def test_scale_bar_is_round_and_fits():
    label, path = scale_bar(100)  # 100 m per px
    assert label == "10 km" and path == "M31 364V374H131V364"
    assert scale_bar(5)[0] == "500 m"


def test_trip_screen_fields(store):
    fill(store)
    t = track_at(T0 + 40)
    t.add(LAT, LON, 700, ts=T0)
    t.add(north(600), LON, 700, ts=T0 + 30)
    store.extras["trip"] = lambda: t.today(TZ)
    f = trip_screen(store.snapshot(), timezone_name="Pacific/Auckland")["trip"]
    assert f["class"] == "" and f["track_path"].startswith("M")
    assert f["distance_text"] == "est. 0.6 km" and f["speed_text"] == "est. 72 km/h"
    assert f["start_text"] == "09:00" and f["fix_time_text"] == "09:00"


def test_trip_screen_without_a_track(store):
    fill(store)
    store.extras["trip"] = lambda: track_at(T0).today(TZ)
    f = trip_screen(store.snapshot())["trip"]
    assert f["class"] == "empty" and f["empty_text"] and f["track_path"] == ""
    assert f["speed_text"] == "—"


def test_haversine():
    assert abs(haversine_m(LAT, LON, north(1000), LON) - 1000) < 2
