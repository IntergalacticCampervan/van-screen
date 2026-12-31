"""Collector parsing, mock realism and greyscale output, without hardware."""
import io

import pytest
from PIL import Image, ImageDraw
from victron_ble.devices.base import ChargerError, OperationMode
from victron_ble.devices.battery_monitor import AlarmReason, AuxMode

from van_display.collectors.gps import parse_location
from van_display.collectors.mock import VanSim
from van_display.collectors.victron import normalize_mppt, normalize_shunt
from van_display.render.greyscale import LEVELS, png_bytes, to_grey4, to_mono


class FakeShunt:
    def __init__(self, aux_mode=AuxMode.STARTER_VOLTAGE, **kw):
        self.kw, self.aux_mode = kw, aux_mode

    def get_soc(self): return 87.4
    def get_voltage(self): return 13.21
    def get_current(self): return -4.2
    def get_consumed_ah(self): return -12.6
    def get_remaining_mins(self): return self.kw.get("remaining", 1210)
    def get_alarm(self): return AlarmReason.NO_ALARM
    def get_aux_mode(self): return self.aux_mode
    def get_starter_voltage(self): return 12.62
    def get_midpoint_voltage(self): return 6.6
    def get_temperature(self): return 21.5


class FakeMppt:
    def get_solar_power(self): return 142
    def get_battery_voltage(self): return 13.24
    def get_battery_charging_current(self): return 10.6
    def get_yield_today(self): return 420
    def get_charge_state(self): return OperationMode.BULK
    def get_charger_error(self): return ChargerError.NO_ERROR
    def get_external_device_load(self): return None


def test_normalize_shunt_with_starter_battery():
    d = normalize_shunt(FakeShunt())
    assert d["soc_pct"] == 87.4 and d["voltage_v"] == 13.21 and d["current_a"] == -4.2
    assert d["consumed_ah"] == 12.6  # positive "Ah used"
    assert d["power_w"] == round(13.21 * -4.2)
    assert d["time_remaining_min"] == 1210
    assert d["alarm"] is None
    assert d["aux"] == {"mode": "starter_voltage", "value": 12.62, "unit": "V"}


def test_normalize_shunt_without_aux():
    assert normalize_shunt(FakeShunt(aux_mode=AuxMode.DISABLED))["aux"] is None


def test_normalize_mppt():
    d = normalize_mppt(FakeMppt())
    assert d == {
        "pv_power_w": 142, "battery_voltage_v": 13.24, "battery_current_a": 10.6,
        "yield_today_kwh": 0.42, "charge_state": "bulk", "error": None, "load_current_a": None,
    }


@pytest.mark.parametrize("body,fix", [
    ({"lat": -44.004, "lon": 170.477, "alt": 712.0}, True),
    ({"lat": None, "lon": None, "alt": None}, False),
    ({"lat": 0.0, "lon": 0.0, "alt": 0.0}, False),  # "Null Island": a lost fix
    ({}, False),
])
def test_parse_gps(body, fix):
    d = parse_location(body)
    assert d["fix"] is fix
    if not fix:
        assert d["lat"] is None and d["lon"] is None and d["alt_m"] is None


def test_mock_numbers_agree_with_each_other():
    sim = VanSim(scenario="driving")
    r = sim.step(1_800_000_000.0, 2.0)
    shunt, mppt = r["shunt"], r["mppt"]
    assert 0 <= shunt["soc_pct"] <= 100
    assert 12.0 < shunt["voltage_v"] < 14.6
    assert shunt["aux"]["value"] > 26.5  # engine running (24 V chassis)
    assert shunt["power_w"] == round(shunt["current_a"] * shunt["voltage_v"])
    assert mppt["pv_power_w"] > 0


def test_mock_night_has_no_solar_and_discharges():
    sim = VanSim(scenario="night")
    r = sim.step(1_800_000_000.0, 2.0)
    assert r["mppt"]["pv_power_w"] == 0
    assert r["shunt"]["current_a"] < 0
    assert r["shunt"]["time_remaining_min"] is not None


def test_grey4_has_only_four_levels_and_mono_two():
    img = Image.new("RGB", (800, 480), "white")
    draw = ImageDraw.Draw(img)
    for i in range(256):
        draw.line([(i * 3, 0), (i * 3, 479)], fill=(i, i, i))
    grey = to_grey4(img)
    assert grey.size == (800, 480)
    assert {c for _, c in grey.getcolors()} <= set(LEVELS)
    mono = Image.open(io.BytesIO(png_bytes(to_mono(grey)))).convert("L")
    assert {c for _, c in mono.getcolors()} <= {0, 255}


def test_mono_threshold():
    img = Image.new("L", (800, 480), 255)
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 200, 100], fill=0)
    draw.rectangle([300, 10, 400, 100], fill=170)  # #aaa -> black
    draw.rectangle([500, 10, 600, 100], fill=220)  # lighter than 75% grey -> white
    mono = to_mono(img).convert("L")
    assert mono.getpixel((50, 50)) == 0 and mono.getpixel((700, 300)) == 255
    assert mono.getpixel((350, 50)) == 0 and mono.getpixel((550, 50)) == 255
    assert to_mono(img, threshold=128).convert("L").getpixel((350, 50)) == 255
