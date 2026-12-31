"""Alternator estimate: shunt current minus solar current, only when positive, "at least"."""
import pytest
from conftest import fill


def alt(store):
    return store.snapshot()["estimates"]["alternator"]


def test_positive_remainder_is_a_lower_bound(store):
    fill(store)  # shunt +25 A, solar 9 A, starter 14.0 V
    a = alt(store)
    assert a["available"] is True
    assert a["kind"] == "lower_bound"
    assert a["label"] == "at least"
    assert a["current_a"] == 16.0
    assert a["power_w"] == round(16.0 * 13.3)
    assert a["reason"] is None


@pytest.mark.parametrize("battery_a", [9.0, 5.0, -10.0])
def test_zero_or_negative_remainder_is_not_shown(store, battery_a):
    fill(store, shunt={"current_a": battery_a})
    a = alt(store)
    assert a["available"] is False
    assert a["reason"] == "not_charging"
    assert a["current_a"] is None and a["power_w"] is None


def test_tiny_remainder_below_noise_threshold_is_not_shown(store):
    fill(store, shunt={"current_a": 9.4})
    assert alt(store)["reason"] == "not_charging"


def test_engine_off_by_starter_voltage(store):
    fill(store, shunt={"aux": {"mode": "starter_voltage", "value": 24.6, "unit": "V"}})
    a = alt(store)
    assert a["available"] is False and a["reason"] == "engine_off"


def test_without_starter_voltage_positive_remainder_is_still_shown(store):
    fill(store, shunt={"aux": None})
    assert alt(store)["available"] is True


def test_other_aux_modes_do_not_gate(store):
    fill(store, shunt={"aux": {"mode": "temperature", "value": 20.0, "unit": "°C"}})
    assert alt(store)["available"] is True


def test_stale_shunt_gives_no_estimate(store, clock):
    fill(store)
    clock.advance(61)
    store.update("mppt", {"battery_current_a": 9.0})
    assert alt(store)["reason"] == "shunt_stale"


def test_stale_mppt_gives_no_estimate_rather_than_assuming_zero_solar(store, clock):
    fill(store)
    clock.advance(61)
    store.update("shunt", {"current_a": 25.0, "voltage_v": 13.3, "aux": None})
    a = alt(store)
    assert a["available"] is False and a["reason"] == "mppt_stale"


def test_readings_too_far_apart(store, clock):
    fill(store)
    clock.advance(20)
    store.update("shunt", {"current_a": 25.0, "voltage_v": 13.3, "aux": None})
    assert alt(store)["reason"] == "readings_apart"


def test_missing_sources(store):
    assert alt(store)["reason"] == "no_shunt"
    store.update("shunt", {"current_a": 25.0, "voltage_v": 13.3})
    assert alt(store)["reason"] == "no_mppt"


def test_null_currents(store):
    fill(store, mppt={"battery_current_a": None})
    assert alt(store)["reason"] == "no_mppt"


def test_missing_voltage_gives_current_but_no_power(store):
    fill(store, shunt={"voltage_v": None})
    a = alt(store)
    assert a["available"] and a["current_a"] == 16.0 and a["power_w"] is None
