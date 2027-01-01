"""Alert screens: low battery, MetService severe weather warnings, and takeover."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from conftest import fill

from van_display.alert_view import low_battery_screen, severe_weather_screen
from van_display.alerts import Alerts
from van_display.collectors.warnings import covering, inside, parse_cap, parse_rss
from van_display.schedule import DisplayState, ScheduleConfig, decide
from van_display.state import StateStore
from van_display.view import SCREENS

LAT, LON = -44.004, 170.477  # Lake Tekapo stand-in
NZDT = timezone(timedelta(hours=13))

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Strong Wind Warning - Orange</title><guid>w1</guid>
<link>https://alerts.metservice.com/cap/alert?id=w1</link></item>
<item><title>No link</title><guid>w2</guid></item></channel></rss>"""


def cap(colour="Orange", msg_type="Alert", status="Actual", onset="2026-12-31T10:00:00+13:00",
        expires="2026-12-31T23:00:00+13:00", event="wind"):
    # A box around Lake Tekapo
    polygon = "-43.9,170.3 -43.9,170.7 -44.1,170.7 -44.1,170.3 -43.9,170.3"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2"><identifier>w1</identifier>
<sent>2026-12-31T09:40:00+13:00</sent><status>{status}</status><msgType>{msg_type}</msgType>
<info><event>{event}</event><severity>Moderate</severity><onset>{onset}</onset><expires>{expires}</expires>
<headline>Strong Wind Warning - {colour}</headline>
<parameter><valueName>ColourCode</valueName><value>{colour}</value></parameter>
<area><areaDesc>Mackenzie Basin</areaDesc><polygon>{polygon}</polygon></area></info></alert>"""


def at(hh, mm=0):
    return datetime(2026, 12, 31, hh, mm, tzinfo=NZDT).timestamp()


# -- MetService CAP ------------------------------------------------------------

def test_rss_lists_alerts_with_links():
    assert parse_rss(RSS) == [("w1", "https://alerts.metservice.com/cap/alert?id=w1")]


def test_cap_is_parsed_and_cancellations_dropped():
    w = parse_cap(cap())
    assert (w["event"], w["colour"], w["areas"][0]["desc"]) == ("wind", "Orange", "Mackenzie Basin")
    assert w["areas"][0]["polygons"][0][0] == [-43.9, 170.3]
    assert parse_cap(cap(msg_type="Cancel")) is None
    assert parse_cap(cap(status="Exercise")) is None


def test_point_in_polygon():
    square = [[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]
    assert inside(0.5, 0.5, square) and not inside(1.5, 0.5, square)


def test_covering_keeps_warnings_over_the_van_until_they_expire():
    w = parse_cap(cap())
    found = covering([w], LAT, LON, at(12))
    assert len(found) == 1 and found[0]["area"] == "Mackenzie Basin" and found[0]["takeover"]
    assert "areas" not in found[0]  # polygons stay out of /api/state
    assert covering([w], -41.29, 174.78, at(12)) == []  # Wellington: not in the area
    assert covering([w], LAT, LON, at(23, 30)) == []  # expired


def test_yellow_watches_dont_take_over():
    assert not covering([parse_cap(cap(colour="Yellow"))], LAT, LON, at(12))[0]["takeover"]


# -- alert state ---------------------------------------------------------------

def shunt_store(clock, **shunt):
    store = StateStore({"shunt": 60, "mppt": 60, "gps": 120, "stream": 180, "warnings": 1800}, clock=clock)
    fill(store, shunt={"soc_pct": 60.0, "current_a": -3.0, "power_w": -38, "alarm": None, **shunt})
    return store


def test_low_battery_at_threshold_with_hysteresis(clock):
    alerts = Alerts(50)
    store = shunt_store(clock, soc_pct=50.0)
    assert alerts.evaluate(store.sources, clock.now)["low_battery"]["active"]
    store.update("shunt", {**store.sources["shunt"].data, "soc_pct": 52.0})
    assert alerts.evaluate(store.sources, clock.now)["low_battery"]["active"]  # still within 3%
    store.update("shunt", {**store.sources["shunt"].data, "soc_pct": 53.0})
    assert not alerts.evaluate(store.sources, clock.now)["low_battery"]["active"]
    store.update("shunt", {**store.sources["shunt"].data, "soc_pct": 51.0})
    assert not alerts.evaluate(store.sources, clock.now)["low_battery"]["active"]  # needs <= 50 again


def test_low_battery_quiet_while_charging_but_alarm_always_counts(clock):
    alerts = Alerts(50)
    assert not alerts.evaluate(shunt_store(clock, soc_pct=40.0, current_a=8.0).sources, clock.now)["low_battery"]["active"]
    lb = alerts.evaluate(shunt_store(clock, soc_pct=70.0, alarm="low_voltage").sources, clock.now)["low_battery"]
    assert lb == {"active": True, "reason": "low_voltage"}
    assert not alerts.evaluate(shunt_store(clock, alarm="low_starter_voltage").sources, clock.now)["low_battery"]["active"]


def test_low_battery_ignores_readings_over_an_hour_old(clock):
    store = shunt_store(clock, soc_pct=30.0)
    clock.advance(3700)
    assert not Alerts(50).evaluate(store.sources, clock.now)["low_battery"]["active"]


def test_severe_weather_picks_red_over_orange(clock):
    store = shunt_store(clock)
    future = datetime.fromtimestamp(clock.now + 7200, NZDT).isoformat()
    orange = {"colour": "Orange", "takeover": True, "expires": future, "onset": "a", "event": "rain"}
    red = {"colour": "Red", "takeover": True, "expires": future, "onset": "b", "event": "wind"}
    yellow = {"colour": "Yellow", "takeover": False, "expires": future, "onset": "c", "event": "snow"}
    store.update("warnings", {"warnings": [orange, yellow, red]})
    sw = Alerts().evaluate(store.sources, clock.now)["severe_weather"]
    assert sw["active"] and sw["warning"]["event"] == "wind" and sw["more"] == 1


# -- screens ---------------------------------------------------------------------

def snap(store, alerts):
    s = store.snapshot()
    s["alerts"] = alerts.evaluate(store.sources, store.clock())
    return s


def test_low_battery_screen_fields(clock):
    store = shunt_store(clock, soc_pct=9.0, power_w=-52)
    a = low_battery_screen(snap(store, Alerts()))["alert"]
    assert a["soc_text"] == "9%" and a["detail_text"] == "Discharging \u221252 W"
    assert a["action_text"] == "Switch off non-essential loads" and a["footer_text"].startswith("Updated ")


def test_low_battery_screen_marks_stale_data(clock):
    store = shunt_store(clock, soc_pct=9.0)
    clock.advance(600)
    assert low_battery_screen(snap(store, Alerts()))["alert"]["footer_text"].startswith("Data from ")


def test_severe_weather_screen_fields(clock):
    store = shunt_store(clock)
    now = datetime.fromtimestamp(clock.now, NZDT)
    w = {"event": "wind", "colour": "Orange", "takeover": True, "area": "Mackenzie Basin",
         "sent": (now - timedelta(hours=2)).isoformat(), "onset": (now + timedelta(hours=1)).isoformat(),
         "expires": (now + timedelta(hours=3)).isoformat()}
    store.update("warnings", {"warnings": [w]})
    a = severe_weather_screen(snap(store, Alerts()), timezone_name="Pacific/Auckland")["alert"]
    assert a["event_text"] == "WIND"
    start, end = (now + timedelta(hours=1)).strftime("%H:%M"), (now + timedelta(hours=3)).strftime("%H:%M")
    assert a["detail_text"].startswith("Mackenzie Basin   ")
    assert a["detail_text"].endswith(end) and ("From " + start in a["detail_text"] or "Fri" in a["detail_text"])
    assert a["footer_text"].startswith("MetService orange warning · Issued ")
    assert a["action_text"] == "Check the latest warning"


def test_long_area_names_are_shortened_to_fit(clock):
    store = shunt_store(clock)
    now = datetime.fromtimestamp(clock.now, NZDT)
    w = {"event": "rain", "colour": "Red", "takeover": True, "area": "Westland Ranges south of Otira and north of Haast",
         "onset": (now - timedelta(hours=1)).isoformat(), "expires": (now + timedelta(hours=3)).isoformat()}
    store.update("warnings", {"warnings": [w]})
    a = severe_weather_screen(snap(store, Alerts()))["alert"]
    assert len(a["detail_text"]) <= 44 and "…" in a["detail_text"]
    assert a["action_text"] == "Red warning: act now"


# -- takeover ----------------------------------------------------------------------

def decide_now(snapshot, state, action="timer"):
    return decide(snapshot, SCREENS, state, action=action, now=datetime(2026, 12, 31, 12, tzinfo=NZDT),
                  battery_v=4.1, config=ScheduleConfig())


def test_active_alert_takes_over_and_shortens_sleep(clock):
    store = shunt_store(clock, soc_pct=30.0)
    d = decide_now(snap(store, Alerts()), DisplayState())
    assert d["screen"] == "low_battery" and d["sleep_s"] == 300 and d["reason"].startswith("alert")


def test_inactive_alerts_are_not_shown_or_browsable(clock):
    store = shunt_store(clock)
    state = DisplayState()
    seen = {decide_now(snap(store, Alerts()), state, "next")["screen"] for _ in range(10)}
    assert "low_battery" not in seen and "severe_weather" not in seen


def test_two_alerts_take_turns(clock):
    store = shunt_store(clock, soc_pct=30.0)
    future = datetime.fromtimestamp(clock.now + 7200, NZDT).isoformat()
    store.update("warnings", {"warnings": [{"colour": "Orange", "takeover": True, "expires": future, "event": "rain"}]})
    state, alerts = DisplayState(), Alerts()
    shown = [decide_now(snap(store, alerts), state)["screen"] for _ in range(4)]
    assert shown == ["low_battery", "severe_weather", "home", "low_battery"]  # no radar/weather source here


def test_alert_is_only_offered_once_its_image_exists(clock, tmp_path):
    from van_display.render.renderer import Frame, Renderer

    store = shunt_store(clock, soc_pct=30.0)
    alerts = Alerts()
    store.extras["alerts"] = lambda: alerts.evaluate(store.sources, clock.now)
    settings = SimpleNamespace(renderer="cli", chromium_executable=lambda: None, output_dir=tmp_path,
                               timezone="", mono_threshold=192)
    r = Renderer(store, settings)
    assert r.alert_pending()
    d = decide(store.snapshot(), r.showable(), DisplayState(), action="timer",
               now=datetime(2026, 12, 31, 12, tzinfo=NZDT), battery_v=None, config=ScheduleConfig())
    assert d["screen"] != "low_battery"
    r.frames["low_battery"] = Frame(b"", b"", 0)
    assert not r.alert_pending()
    d = decide(store.snapshot(), r.showable(), DisplayState(), action="timer",
               now=datetime(2026, 12, 31, 12, tzinfo=NZDT), battery_v=None, config=ScheduleConfig())
    assert d["screen"] == "low_battery"


@pytest.mark.parametrize("scenario", ["storm"])
def test_mock_storm_warning_covers_the_van_and_takes_over(scenario, clock):
    from van_display.collectors.mock import mock_warning

    store = shunt_store(clock)
    store.update("warnings", {"warnings": [mock_warning(clock.now)]})
    assert decide_now(snap(store, Alerts()), DisplayState())["screen"] == "severe_weather"
