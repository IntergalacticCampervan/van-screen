"""House load estimate, Starlink defaults and font embedding."""
import pytest
from conftest import fill

from van_display.estimates import house_load
from van_display.view import home, starlink_fields

ENGINE_OFF = {"aux": {"mode": "starter_voltage", "value": 24.6, "unit": "V"}}


def load(store, enabled=True):
    s = store.sources
    return house_load(s["shunt"], s["mppt"], now=store.clock(), enabled=enabled, engine_running_v=26.5, max_skew_s=10)


def test_estimate_is_solar_minus_battery_when_engine_off(store):
    fill(store, shunt={**ENGINE_OFF, "current_a": 6.8}, mppt={"battery_current_a": 13.1})
    result = load(store)
    assert result["available"] and result["kind"] == "estimate"
    assert result["current_a"] == 6.3


def test_night_with_no_solar(store):
    fill(store, shunt={**ENGINE_OFF, "current_a": -5.3}, mppt={"battery_current_a": 0.0})
    assert load(store)["current_a"] == 5.3


def test_off_unless_enabled(store):
    fill(store, shunt=ENGINE_OFF)
    assert load(store, enabled=False)["reason"] == "disabled"


def test_engine_running_means_the_orion_may_be_charging(store):
    fill(store)  # starter 28.1 V
    assert load(store)["reason"] == "engine_running"


def test_unknown_engine_state(store):
    fill(store, shunt={"aux": None})
    assert load(store)["reason"] == "engine_unknown"


def test_more_charge_than_solar_means_another_charger(store):
    fill(store, shunt={**ENGINE_OFF, "current_a": 20.0}, mppt={"battery_current_a": 9.0})
    assert load(store)["reason"] == "other_charging"


def test_stale_or_unaligned_readings(store, clock):
    fill(store, shunt=ENGINE_OFF)
    clock.advance(61)
    assert load(store)["reason"] == "shunt_stale"
    store.update("shunt", {**store.sources["shunt"].data})
    assert load(store)["reason"] == "mppt_stale"


@pytest.mark.parametrize("enabled,text", [(True, "est. 6.3 A"), (False, "—")])
def test_view_text(store, enabled, text):
    store.estimate_config = {"engine_running_v": 26.5, "load_estimate": enabled}
    fill(store, shunt={**ENGINE_OFF, "current_a": 6.8}, mppt={"battery_current_a": 13.1})
    assert home(store.snapshot())["load"]["current_text"] == text


def test_starlink_defaults_to_not_set_up(store):
    fill(store)
    assert home(store.snapshot())["starlink"] == {
        "state_text": "Not set up", "class": "disabled",
        "download_text": "—", "upload_text": "—", "age_text": "",
    }


def test_starlink_stale_keeps_last_rates_with_short_age():
    source = {"status": "stale", "age_s": 600, "data": {"online": True, "download_mbps": 65, "upload_mbps": 7}}
    fields = starlink_fields(source, None)
    assert fields == {"state_text": "Online", "class": "stale", "download_text": "65 Mb/s",
                      "upload_text": "7 Mb/s", "age_text": "10m old"}


def test_bundled_font_is_embedded(store):
    from van_display.render.renderer import render_html

    fill(store)
    html = render_html("home", home(store.snapshot()))
    assert '@font-face{font-family:"JetBrains Mono"' in html
    assert "data:font/ttf;base64," in html
    assert "http://" not in html.replace("http://www.w3.org", "")
