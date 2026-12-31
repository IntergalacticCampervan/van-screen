import pytest

from van_display.state import StateStore


class Clock:
    def __init__(self, now: float = 1_800_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(clock) -> StateStore:
    return StateStore({"shunt": 60, "mppt": 60, "gps": 120, "stream": 180}, clock=clock, mode="mock")


SHUNT = {
    "soc_pct": 82.4, "voltage_v": 13.3, "current_a": 25.0, "power_w": 333,
    "consumed_ah": 35.2, "time_remaining_min": None, "alarm": None,
    "aux": {"mode": "starter_voltage", "value": 28.1, "unit": "V"},
}
MPPT = {
    "pv_power_w": 120, "battery_voltage_v": 13.32, "battery_current_a": 9.0,
    "yield_today_kwh": 0.42, "charge_state": "bulk", "error": None, "load_current_a": None,
}
GPS = {"fix": True, "lat": -44.004, "lon": 170.477, "alt_m": 712.0}
STREAM = {"camera_up": True, "tunnel_connected": True}


def fill(store, **overrides):
    for name, data in {"shunt": SHUNT, "mppt": MPPT, "gps": GPS, "stream": STREAM}.items():
        store.update(name, {**data, **overrides.get(name, {})})
