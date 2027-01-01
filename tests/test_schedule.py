"""Priority-based refresh and screen rotation."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from conftest import fill

from van_display.schedule import DisplayState, ScheduleConfig, decide
from van_display.sun import next_sun_events
from van_display.view import Screen

TZ = ZoneInfo("Pacific/Auckland")
NOON = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
MIDNIGHT = datetime(2026, 12, 31, 23, 50, tzinfo=TZ)
ENGINE_OFF = {"aux": {"mode": "starter_voltage", "value": 24.6, "unit": "V"}}


def screens(alert_on=False, mesh_on=True):
    noop = lambda *a, **k: {}  # noqa: E731
    return {
        "home": Screen(noop),
        "trip": Screen(noop),
        "weather": Screen(noop),
        "mesh": Screen(noop, available=lambda s: mesh_on),
        "alert": Screen(noop, rotate=False, alert=True, available=lambda s: alert_on),
    }


def run(store, state, action="timer", now=NOON, battery=4.0, **kw):
    return decide(store.snapshot(), screens(**kw), state, action=action, now=now, battery_v=battery, config=ScheduleConfig())


@pytest.fixture
def parked(store):
    fill(store, shunt=ENGINE_OFF)
    return store


def test_timer_wakes_alternate_home_with_the_rotation(parked):
    state = DisplayState()
    shown = [run(parked, state)["screen"] for _ in range(7)]
    assert shown == ["trip", "home", "weather", "home", "mesh", "home", "trip"]


def test_unavailable_screens_are_skipped(parked):
    state = DisplayState()
    shown = [run(parked, state, mesh_on=False)["screen"] for _ in range(5)]
    assert "mesh" not in shown


def test_alert_takes_over_and_refreshes_often(parked):
    state = DisplayState()
    d = run(parked, state, alert_on=True)
    assert d["screen"] == "alert" and d["sleep_s"] == 300
    home = run(parked, state, alert_on=True)  # every alert loop ends on Home
    assert home["screen"] == "home" and home["sleep_s"] == 300
    assert run(parked, state, alert_on=True)["screen"] == "alert"


def test_buttons_can_leave_an_alert_but_the_timer_brings_it_back(parked):
    state = DisplayState()
    run(parked, state, alert_on=True)
    assert run(parked, state, action="next", alert_on=True)["screen"] == "home"
    assert run(parked, state, action="timer", alert_on=True)["screen"] == "alert"


def test_next_prev_refresh(parked):
    state = DisplayState()
    assert run(parked, state, action="boot")["screen"] == "home"
    assert run(parked, state, action="next")["screen"] == "trip"
    assert run(parked, state, action="next")["screen"] == "weather"
    assert run(parked, state, action="prev")["screen"] == "trip"
    assert run(parked, state, action="refresh")["screen"] == "trip"
    assert run(parked, state, action="prev")["screen"] == "home"
    assert run(parked, state, action="prev")["screen"] == "mesh"  # wraps


def test_url_points_at_the_one_bit_image(parked):
    assert run(parked, DisplayState(), action="boot")["url"] == "/screen/home.png?depth=1"


def test_sleep_by_priority(store):
    fill(store)  # starter 28.1 V: engine running
    assert run(store, DisplayState())["sleep_s"] == 300
    fill(store, shunt=ENGINE_OFF)
    assert run(store, DisplayState(), now=NOON)["sleep_s"] == 900
    assert run(store, DisplayState(), now=MIDNIGHT)["sleep_s"] == 2700


@pytest.mark.parametrize("hh, mm, sleep_s", [
    (21, 30, 900),   # dark already (sunset ~21:23) but before 22:00: still day
    (22, 0, 2700),   # night from 22:00
    (3, 0, 2700),
    (5, 30, 2700),   # before sunrise (~05:57)
    (6, 30, 900),    # after sunrise
    (19, 0, 900),
])
def test_night_runs_from_ten_pm_to_sunrise(store, hh, mm, sleep_s):
    fill(store, shunt=ENGINE_OFF)
    assert run(store, DisplayState(), now=datetime(2026, 12, 31, hh, mm, tzinfo=TZ))["sleep_s"] == sleep_s


def test_without_gps_night_ends_at_six(store):
    fill(store, shunt=ENGINE_OFF, gps={"fix": False, "lat": None, "lon": None, "alt_m": None})
    assert run(store, DisplayState(), now=MIDNIGHT)["sleep_s"] == 2700
    assert run(store, DisplayState(), now=datetime(2026, 12, 31, 6, 30, tzinfo=TZ))["sleep_s"] == 900


def test_watch_closely_at_night_when_the_battery_nears_the_low_alert(store):
    fill(store, shunt={**ENGINE_OFF, "soc_pct": 54.0, "current_a": -3.0})
    d = run(store, DisplayState(), now=MIDNIGHT)
    assert d["sleep_s"] == 300 and d["reason"].endswith("battery near low")
    fill(store, shunt={**ENGINE_OFF, "soc_pct": 54.0, "current_a": 4.0})  # charging: no need
    assert run(store, DisplayState(), now=MIDNIGHT)["sleep_s"] == 2700
    fill(store, shunt={**ENGINE_OFF, "soc_pct": 70.0, "current_a": -3.0})
    assert run(store, DisplayState(), now=MIDNIGHT)["sleep_s"] == 2700


def test_watch_closely_on_any_shunt_alarm(store):
    fill(store, shunt={**ENGINE_OFF, "alarm": "low_starter_voltage"})
    d = run(store, DisplayState(), now=MIDNIGHT)
    assert d["sleep_s"] == 300 and d["reason"].endswith("battery alarm")


def test_low_display_battery_stretches_sleep(parked):
    d = run(parked, DisplayState(), battery=3.45)
    assert d["sleep_s"] == 1800 and "display battery low" in d["reason"]
    assert run(parked, DisplayState(), now=MIDNIGHT, battery=3.45)["sleep_s"] == 3600  # capped


def test_sunrise_sunset_tekapo_midsummer():
    rise, sett = next_sun_events(datetime(2026, 12, 31, 3, 0, tzinfo=TZ), -44.004, 170.477)
    assert rise.strftime("%H:%M") in ("05:56", "05:57", "05:58")
    assert sett.strftime("%H:%M") in ("21:22", "21:23", "21:24", "21:25")


def test_api_display(tmp_path):
    from fastapi.testclient import TestClient

    from van_display.app import create_app
    from van_display.config import Settings

    app = create_app(Settings(_env_file=None, mode="mock", output_dir=tmp_path, timezone="Pacific/Auckland"), start_background=False)
    with TestClient(app) as c:
        body = c.get("/api/display?action=boot&battery=3.9").json()
        assert body["screen"] == "home" and body["sleep_s"] > 0 and body["url"].startswith("/screen/")
        assert c.get("/api/display?action=dance").status_code == 400
        assert c.get("/healthz").json()["display"]["battery_v"] == 3.9


def test_severe_weather_takes_turns_with_its_follow_on_screens(parked):
    noop = lambda *a, **k: {}  # noqa: E731
    shown = {
        "home": Screen(noop),
        "weather": Screen(noop),
        "radar": Screen(noop),
        "severe_weather": Screen(noop, rotate=False, alert=True, follow=("radar", "weather")),
    }
    state = DisplayState()
    decisions = [decide(parked.snapshot(), shown, state, action="timer", now=NOON, battery_v=4.0,
                        config=ScheduleConfig()) for _ in range(5)]
    assert [d["screen"] for d in decisions] == ["severe_weather", "radar", "weather", "home", "severe_weather"]
    assert all(d["sleep_s"] == 300 for d in decisions)
    assert decisions[1]["reason"].startswith("after severe_weather")


def test_unavailable_follow_on_screens_are_skipped(parked):
    noop = lambda *a, **k: {}  # noqa: E731
    shown = {
        "home": Screen(noop),
        "radar": Screen(noop, available=lambda s: False),
        "severe_weather": Screen(noop, rotate=False, alert=True, follow=("radar", "weather")),
    }
    state = DisplayState()
    screens_shown = [decide(parked.snapshot(), shown, state, action="timer", now=NOON, battery_v=4.0,
                            config=ScheduleConfig())["screen"] for _ in range(3)]
    assert screens_shown == ["severe_weather", "home", "severe_weather"]


def test_follow_on_screens_can_be_turned_off(parked):
    noop = lambda *a, **k: {}  # noqa: E731
    shown = {
        "home": Screen(noop), "radar": Screen(noop),
        "severe_weather": Screen(noop, rotate=False, alert=True, follow=("radar",)),
    }
    state = DisplayState()
    config = ScheduleConfig(alert_follow=False)
    screens_shown = [decide(parked.snapshot(), shown, state, action="timer", now=NOON, battery_v=4.0,
                            config=config)["screen"] for _ in range(3)]
    assert screens_shown == ["severe_weather", "home", "severe_weather"]
