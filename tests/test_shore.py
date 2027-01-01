"""The Victron shore charger: parsing, Home fields, estimates and the wake schedule."""
from datetime import datetime
from enum import IntEnum
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from conftest import Clock, fill

from van_display.collectors.mock import VanSim
from van_display.collectors.victron import normalize_charger
from van_display.config import Settings
from van_display.outlook import outlook, van_load_a
from van_display.schedule import ScheduleConfig, watch_closely
from van_display.state import StateStore
from van_display.view import home, shore_fields

TZ = "Pacific/Auckland"
CHARGING = {"output_voltage_v": 13.9, "output_current_a": 12.4, "charge_state": "absorption",
            "error": None, "ac_current_a": 0.8, "temperature_c": 31}


class State(IntEnum):
    ABSORPTION = 4


class Err(IntEnum):
    NO_ERROR = 0
    TEMPERATURE_CHARGER = 17


def fake(**kw):
    values = dict(output_voltage1=13.9, output_voltage2=None, output_voltage3=None, output_current1=10.0,
                  output_current2=2.4, output_current3=None, charge_state=State.ABSORPTION,
                  charger_error=Err.NO_ERROR, ac_current=0.8, temperature=31)
    values.update(kw)
    return SimpleNamespace(**{f"get_{k}": (lambda v=v: v) for k, v in values.items()})


def make_store(clock, charger=None):
    store = StateStore({"shunt": 60, "mppt": 60, "charger": 60, "gps": 120, "stream": 180}, clock=clock, mode="live")
    fill(store)
    if charger is not None:
        store.update("charger", charger)
    return store


def test_normalize_sums_outputs_and_names_state_and_error():
    d = normalize_charger(fake())
    assert d["output_current_a"] == 12.4 and d["output_voltage_v"] == 13.9
    assert d["charge_state"] == "absorption" and d["error"] is None
    assert normalize_charger(fake(charger_error=Err.TEMPERATURE_CHARGER))["error"] == "temperature_charger"
    assert normalize_charger(fake(output_current1=None, output_current2=None))["output_current_a"] is None


def test_settings_add_the_charger_to_the_victron_scanner():
    s = Settings(_env_file=None, charger_mac="AA:BB", charger_key="k")
    assert s.victron_devices() == {"AA:BB": ("charger", "k")}
    assert s.stale_after()["charger"] == s.victron_stale_s


def test_charging_idle_off_fault_and_disabled(clock):
    store = make_store(clock, CHARGING)
    f = home(store.snapshot(), timezone_name=TZ)["shore"]
    assert f == {"class": "", "current_text": "12.4 A", "state_text": "Absorption", "error_text": ""}

    store.update("charger", {**CHARGING, "output_current_a": 0.0, "charge_state": "float"})
    f = home(store.snapshot(), timezone_name=TZ)["shore"]
    assert f["class"] == "idle" and f["current_text"] == "0.0 A" and f["state_text"] == "Float"

    store.update("charger", {**CHARGING, "error": "temperature_charger"})
    f = home(store.snapshot(), timezone_name=TZ)["shore"]
    assert f["class"] == "fault" and f["state_text"] == "Charger hot"
    assert f["error_text"] == "Shore charger: temperature charger"

    clock.advance(600)  # unplugged: the charger goes silent
    fill(store)
    f = home(store.snapshot(), timezone_name=TZ)["shore"]
    assert f["class"] == "off" and f["current_text"] == "off" and f["state_text"].startswith("since ")

    assert shore_fields(None, None)["class"] == "disabled"
    never = make_store(Clock())
    assert home(never.snapshot(), timezone_name=TZ)["shore"]["state_text"] == ""  # off, never heard


def test_alternator_estimate_leaves_out_shore_current(clock):
    store = make_store(clock)  # shunt +25 A, solar 9 A
    assert store.snapshot()["estimates"]["alternator"]["current_a"] == 16.0
    store.update("charger", {**CHARGING, "output_current_a": 10.0})
    assert store.snapshot()["estimates"]["alternator"]["current_a"] == 6.0
    store.update("charger", {**CHARGING, "output_current_a": 20.0})
    assert store.snapshot()["estimates"]["alternator"]["reason"] == "not_charging"


def test_van_load_counts_shore_current():
    mppt = SimpleNamespace(data={"battery_current_a": 5.0}, is_stale=lambda ts: False)
    assert van_load_a({"current_a": 12.0}, mppt, None, 0, shore_a=10.0) == 3.0


def test_outlook_is_withheld_on_shore_power(clock):
    store = make_store(clock, CHARGING)
    settings = SimpleNamespace(battery_ah=240, solar_wp=350, solar_derate=0.75, solar_max_a=20,
                               solar_tilt=0, solar_azimuth=180)
    now = datetime.fromtimestamp(clock.now, ZoneInfo(TZ))
    o = outlook(store.sources, {"avg_current_a": 5.0, "avg_span_s": 1800}, now, settings)
    assert o["soc_at_sunrise_reason"] == "on_shore" and o["full_by_reason"] == "on_shore"
    assert o["soc_at_sunrise_pct"] is None and o["full_by"] is None


def test_a_charger_fault_means_watch_closely(clock):
    store = make_store(clock, {**CHARGING, "error": "overheated"})
    assert watch_closely(store.snapshot(), ScheduleConfig()) == "charger fault"
    store.update("charger", CHARGING)
    assert watch_closely(store.snapshot(), ScheduleConfig()) is None


def test_mock_shore_scenario_charges_and_only_it_has_a_charger():
    readings = VanSim(scenario="shore").step(1_800_000_700, 2.0)  # clear of the mock kettle
    assert readings["charger"]["output_current_a"] == 15.0 and readings["shunt"]["current_a"] > 0
    assert "charger" not in VanSim(scenario="day").step(1_800_000_000, 2.0)


@pytest.mark.parametrize("error", ["temperature_charger", "short_circuit", "some_new_error"])
def test_fault_text_fits_the_diagram(clock, error):
    store = make_store(clock, {**CHARGING, "error": error})
    assert len(home(store.snapshot(), timezone_name=TZ)["shore"]["state_text"]) <= 12


def test_on_shore_draw_is_the_estimated_van_load():
    clock = Clock(1_800_000_000)
    # charger 4.0 A + solar 0.6 A, battery gains 2.5 A -> the van uses about 2.1 A
    store = make_store(clock, {**CHARGING, "output_current_a": 4.0})
    store.update("shunt", {"current_a": 2.5})
    store.update("mppt", {"battery_current_a": 0.6})
    assert home(store.snapshot())["load"]["current_text"] == "est. 2.1 A"


@pytest.mark.parametrize("charger", [None, {**CHARGING, "output_current_a": 0.1}])
def test_draw_stays_measured_without_shore_charging(charger):
    store = make_store(Clock(1_800_000_000), charger)
    assert home(store.snapshot())["load"]["current_text"] == "0.0 A"


def test_on_shore_draw_is_measured_when_solar_is_unknown():
    clock = Clock(1_800_000_000)
    store = make_store(clock)
    clock.advance(61)  # shunt, mppt and everything else stale; refresh shunt and charger only
    store.update("shunt", {**store.sources["shunt"].data, "current_a": 2.5})
    store.update("charger", CHARGING)
    assert home(store.snapshot())["load"]["current_text"] == "0.0 A"
