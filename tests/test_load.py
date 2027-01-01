"""Battery draw, Starlink fields and font embedding."""
import pytest
from conftest import fill

from van_display.state import SourceState
from van_display.view import home, starlink_fields

ENGINE_OFF = {"aux": {"mode": "starter_voltage", "value": 24.6, "unit": "V"}}


@pytest.mark.parametrize("current,text", [(-2.9, "2.9 A"), (-0.04, "0.0 A"), (0.0, "0.0 A"), (25.0, "0.0 A")])
def test_draw_is_the_shunt_discharge_current(store, current, text):
    fill(store, shunt={"current_a": current})
    assert home(store.snapshot())["load"]["current_text"] == text


def test_draw_is_a_dash_when_the_shunt_is_stale(store, clock):
    fill(store, shunt={"current_a": -2.9})
    clock.advance(61)
    assert home(store.snapshot())["load"]["current_text"] == "—"


def test_starlink_defaults_to_not_set_up(store):
    fill(store)
    store.sources["starlink"] = SourceState("starlink", 120, enabled=False)
    fields = home(store.snapshot())["starlink"]
    assert {k: fields[k] for k in ("state_text", "class", "download_text", "upload_text", "age_text")} == {
        "state_text": "Not set up", "class": "disabled",
        "download_text": "—", "upload_text": "—", "age_text": "",
    }


def test_starlink_stale_keeps_last_rates_with_short_age():
    source = {"status": "stale", "age_s": 600, "updated_at": "2026-12-31T19:43:00+13:00",
              "data": {"online": True, "download_mbps": 65, "upload_mbps": 7.25, "latency_ms": 41.6, "obstructed_pct": 1.4}}
    fields = starlink_fields(source, None)
    assert {k: fields[k] for k in ("state_text", "class", "download_text", "upload_text", "age_text")} == {
        "state_text": "Online", "class": "stale", "download_text": "65 Mb/s",
        "upload_text": "7.2 Mb/s", "age_text": "10m old"}
    assert fields["latency_value_text"] == "42" and fields["obstruction_text"] == "1.4%"
    assert fields["stale_text"].startswith("Data from ")


def test_starlink_offline_reason_and_zero_rate():
    source = {"status": "ok", "age_s": 5, "updated_at": "2026-12-31T19:43:00+13:00",
              "data": {"state": "SEARCHING", "online": False, "download_mbps": 0.0, "upload_mbps": None}}
    fields = starlink_fields(source, None)
    assert fields["state_text"] == "Offline" and fields["big_state_text"] == "OFFLINE"
    assert fields["detail_text"] == "Searching"
    assert fields["download_text"] == "0 Mb/s" and fields["upload_text"] == "—"


def test_parse_dish_status():
    from van_display.collectors.starlink import parse_status

    d = parse_status(
        {"state": "CONNECTED", "downlink_throughput_bps": 3849322.5, "uplink_throughput_bps": 199103.6,
         "pop_ping_latency_ms": 17.747, "fraction_obstructed": 0.11553, "signal_quality": 0.97},
        {"alert_is_heating": True, "alert_motors_stuck": False},
    )
    assert d == {"state": "CONNECTED", "online": True, "download_mbps": 3.85, "upload_mbps": 0.2,
                 "latency_ms": 17.7, "obstructed_pct": 11.6, "signal_quality": 0.97, "alerts": ["is_heating"]}


def test_bundled_font_is_embedded(store):
    from van_display.render.renderer import render_html

    fill(store)
    html = render_html("home", home(store.snapshot()))
    assert '@font-face{font-family:"JetBrains Mono"' in html
    assert "data:font/ttf;base64," in html
    assert "http://" not in html.replace("http://www.w3.org", "")


def _draw(store, shunt_a, solar_a, aux=ENGINE_OFF["aux"]):
    fill(store, shunt={"current_a": shunt_a, "aux": aux}, mppt={"battery_current_a": solar_a})
    return home(store.snapshot())["load"]["current_text"]


def test_draw_is_inputs_minus_battery_current(store):
    # solar 9.0 A in, battery takes 6.5 A -> the van uses 2.5 A (worked out, so "est.")
    assert _draw(store, 6.5, 9.0) == "est. 2.5 A"
    # solar covers part of a bigger load: 3 A from the panels, 2 A from the battery
    assert _draw(store, -2.0, 3.0) == "est. 5.0 A"


def test_draw_with_no_inputs_is_the_measured_discharge(store):
    assert _draw(store, -2.9, 0.0) == "2.9 A"


def test_draw_is_measured_while_the_engine_may_be_charging(store):
    # the alternator is measured by nothing, so the load can't be separated from it
    assert _draw(store, 20.0, 9.0, aux={"mode": "starter_voltage", "value": 28.1, "unit": "V"}) == "0.0 A"
    assert _draw(store, -1.0, 3.0, aux=None) == "1.0 A"  # engine state unknown


def test_draw_is_measured_when_solar_is_stale(store, clock):
    fill(store, shunt={"current_a": -1.0, **ENGINE_OFF})
    clock.advance(61)
    store.update("shunt", {**store.sources["shunt"].data})  # shunt fresh again, solar not
    assert home(store.snapshot())["load"]["current_text"] == "1.0 A"
