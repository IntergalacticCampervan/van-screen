"""Template fields: estimates labelled, stale marked, and every field documented."""
import re
from pathlib import Path

from conftest import fill

from van_display.view import home

FIELDS_DOC = Path(__file__).resolve().parent.parent / "docs" / "FIELDS.md"


def flatten(d, prefix=""):
    for key, value in d.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            yield from flatten(value, path + ".")
        else:
            yield path, value


def test_alternator_text_says_at_least(store):
    fill(store)
    v = home(store.snapshot())
    assert v["alternator"]["power_text"] == f"at least {round(16 * 13.3)} W"
    assert v["alternator"]["current_text"] == "at least 16.0 A"
    assert v["alternator"]["reason_text"] == ""


def test_alternator_unavailable_shows_reason_not_a_number(store):
    fill(store, shunt={"aux": {"mode": "starter_voltage", "value": 24.6, "unit": "V"}})
    v = home(store.snapshot())
    assert v["alternator"]["power_text"] == "—"
    assert v["alternator"]["reason_text"] == "Engine off"
    assert v["alternator"]["class"] == "inactive"


def test_time_remaining_is_labelled_as_estimate(store):
    fill(store, shunt={"current_a": -5.0, "time_remaining_min": 1210})
    assert home(store.snapshot())["battery"]["time_remaining_text"] == "est. 20 h 10 m left"


def test_time_remaining_hidden_when_unknown(store):
    fill(store)
    assert home(store.snapshot())["battery"]["time_remaining_text"] == ""


def test_no_unlabelled_estimate_anywhere(store):
    """Fields fed by estimates must carry their qualifier."""
    fill(store, shunt={"current_a": 25.0, "time_remaining_min": 600})
    v = home(store.snapshot())
    for text in (v["alternator"]["power_text"], v["alternator"]["current_text"]):
        assert text.startswith("at least")
    assert v["battery"]["time_remaining_text"].startswith("est.")


def test_fresh_sources_have_no_stale_markers(store):
    fill(store)
    v = home(store.snapshot())
    assert v["battery"]["class"] == "" and v["battery"]["stale_text"] == ""
    assert v["van"]["gps_class"] == "" and v["van"]["stream_class"] == ""


def test_stale_source_is_marked_and_still_shows_last_values(store, clock):
    fill(store)
    clock.advance(600)
    store.update("shunt", {**store.sources["shunt"].data})
    v = home(store.snapshot(), timezone_name="Pacific/Auckland")
    assert v["solar"]["class"] == "stale"
    assert v["solar"]["stale_text"].startswith("Data from ") and "10 min old" in v["solar"]["stale_text"]
    assert v["solar"]["power_text"] == "120 W"  # last known value, shown, but flagged
    assert v["solar"]["status_text"] == "stale"
    assert v["battery"]["class"] == ""


def test_waiting_sources_render_without_data(store):
    v = home(store.snapshot())
    assert v["battery"]["soc_text"] == "—"
    assert v["battery"]["class"] == "stale"
    assert v["battery"]["stale_text"] == "No data yet"
    assert v["van"]["fix_text"] == "GPS unavailable"


def test_formatting(store):
    fill(store, shunt={"current_a": -4.25, "power_w": -56})
    b = home(store.snapshot())["battery"]
    assert b["soc_text"] == "82%" and b["soc_pct"] == 82
    assert b["voltage_text"] == "13.30 V"
    assert b["current_text"] == "\u22124.2 A" or b["current_text"] == "\u22124.3 A"
    assert b["power_text"] == "\u221256 W"
    assert b["flow_text"] == "Discharging"
    assert b["starter_text"] == "Starter 28.10 V"


def test_no_gps_fix(store):
    fill(store, gps={"fix": False, "lat": None, "lon": None, "alt_m": None})
    v = home(store.snapshot())["van"]
    assert v["fix_text"] == "No GPS fix" and v["position_text"] == "—"


def test_every_field_is_a_string_or_int(store):
    fill(store)
    for path, value in flatten(home(store.snapshot())):
        assert isinstance(value, (str, int)), path


def test_every_field_is_documented_and_every_documented_field_exists(store):
    from van_display.view import SCREENS

    fill(store)
    fields = set()
    for screen in SCREENS.values():
        fields |= {path for path, _ in flatten(screen.fields(store.snapshot()))}
    documented = set()
    for row in re.findall(r"^\| (`[^|]+`) \|", FIELDS_DOC.read_text(), re.M):
        documented |= set(re.findall(r"`([a-z0-9_.]+)`", row))
    assert fields - documented == set(), "add these to docs/FIELDS.md"
    assert documented - fields == set(), "docs/FIELDS.md lists fields that don't exist"


def test_template_uses_only_real_fields(store):
    """StrictUndefined makes a misspelt field fail here."""
    from van_display.render.renderer import render_html

    fill(store)
    html = render_html("home", home(store.snapshot()))
    assert "at least" in html


def test_every_screen_renders_with_only_real_fields(store):
    """StrictUndefined: any template naming a missing field fails here."""
    from van_display.render.renderer import render_html
    from van_display.view import SCREENS

    fill(store)
    for name, screen in SCREENS.items():
        html = render_html(name, screen.fields(store.snapshot()))
        assert "{{" not in html, name
