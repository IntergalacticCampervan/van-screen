"""Mock mode: realistic, self-consistent van data with no hardware.

A small simulation of a 12 V system with a 200 Ah lithium battery:
- solar follows the local time of day (a summer sun, with passing cloud)
- loads: a cycling fridge, a base draw, and occasional bursts (kettle via inverter)
- driving periods, when the Orion puts in ~20 A and the starter battery sits at ~14 V
- the battery SoC is integrated from the net current, so every number agrees

Each source is written through the same ``StateStore`` calls as the live collectors.

Scenarios (``VD_MOCK_SCENARIO``):
  auto     follows the real clock; drives 09:00-09:40 and 15:00-16:10 each day
  day      sunny midday, parked
  night    dark, parked, fridge running
  driving  midday, engine on
  low      night with a nearly empty battery
  storm    like day, with an orange MetService wind warning over the van
  failing  like auto, but the MPPT goes silent after 90 s and GPS loses its fix,
           to exercise stale handling
"""
from __future__ import annotations

import asyncio
import math
import random
import time
from dataclasses import dataclass, field
from datetime import datetime

from ..state import StateStore
from .mesh import mock_mesh
from .weather import mock_forecast

CAPACITY_AH = 200.0
TICK_S = 2.0
START = (-44.0040, 170.4770)  # Lake Tekapo, a stand-in location


@dataclass
class VanSim:
    scenario: str = "auto"
    soc: float = 82.0
    yield_wh: float = 0.0
    lat: float = START[0]
    lon: float = START[1]
    heading: float = 40.0
    started: float = field(default_factory=time.time)
    rng: random.Random = field(default_factory=lambda: random.Random(7))
    cloud: float = 1.0

    def __post_init__(self) -> None:
        if self.scenario == "low":
            self.soc = 14.0

    def hour(self, now: float) -> float:
        fixed = {"day": 12.5, "night": 23.0, "driving": 12.0, "low": 2.0, "shore": 18.5}
        if self.scenario in fixed:
            return fixed[self.scenario]
        t = datetime.fromtimestamp(now)
        return t.hour + t.minute / 60 + t.second / 3600

    def driving(self, now: float) -> bool:
        if self.scenario == "driving":
            return True
        if self.scenario in ("day", "night", "low", "shore"):
            return False
        h = self.hour(now)
        return 9.0 <= h < 9.67 or 15.0 <= h < 16.17

    def solar_w(self, now: float) -> float:
        h = self.hour(now)
        if not 6.0 < h < 21.0:
            return 0.0
        sun = math.sin(math.pi * (h - 6.0) / 15.0)
        self.cloud = min(1.0, max(0.35, self.cloud + self.rng.uniform(-0.04, 0.04)))
        return max(0.0, 300.0 * sun**1.5 * self.cloud)  # ~300 W of panels

    def load_a(self, now: float) -> float:
        fridge = 4.2 if (now // 60) % 5 < 2 else 0.0  # 2 min on, 3 min off
        base = 1.1 + self.rng.uniform(-0.1, 0.1)
        burst = 0.0
        if self.scenario not in ("night", "low") and (now // 600) % 6 == 0 and (now % 600) < 120:
            burst = 60.0  # kettle on the inverter for two minutes every hour
        return base + fridge + burst

    def step(self, now: float, dt: float) -> dict:
        volts_rest = 12.9 + 0.5 * (self.soc / 100) ** 2  # simple LiFePO4-ish curve
        pv_w = self.solar_w(now)
        driving = self.driving(now)

        # Solar charge current, tapering as the battery fills
        solar_a = pv_w / max(volts_rest, 12.0) * 0.96
        if self.soc > 98:
            solar_a = min(solar_a, 1.5)
        orion_a = 20.0 if driving and self.soc < 99.5 else 0.0
        # Shore scenario: a 15 A Blue Smart charger, tapering in absorption.
        shore = self.scenario == "shore"
        shore_a = (15.0 if self.soc < 95 else 4.0 if self.soc < 99.5 else 0.6) if shore else 0.0
        load = self.load_a(now)
        net = solar_a + orion_a + shore_a - load
        if self.soc >= 100 and net > 0:
            net, solar_a = 0.0, max(0.0, load - orion_a)
        self.soc = min(100.0, max(0.0, self.soc + net * dt / 3600 / CAPACITY_AH * 100))
        self.yield_wh += solar_a * volts_rest * dt / 3600
        volts = volts_rest + net * 0.004  # a little internal resistance

        if solar_a > 0.2:
            state = "float" if self.soc > 99 else "absorption" if self.soc > 95 else "bulk"
        else:
            state = "off"
        consumed = (100 - self.soc) / 100 * CAPACITY_AH
        remaining = None
        if net < -0.3:
            remaining = int(self.soc / 100 * CAPACITY_AH / -net * 60)

        if driving:
            self.heading += self.rng.uniform(-6, 6)
            step_m = 22.0 * dt  # ~80 km/h
            self.lat += step_m * math.cos(math.radians(self.heading)) / 111_320
            self.lon += step_m * math.sin(math.radians(self.heading)) / (111_320 * math.cos(math.radians(self.lat)))

        readings = {
            "shunt": {
                "soc_pct": round(self.soc, 1),
                "voltage_v": round(volts, 2),
                "current_a": round(net, 2),
                "power_w": round(net * volts),
                "consumed_ah": round(consumed, 1),
                "time_remaining_min": remaining,
                "alarm": "low_soc" if self.soc < 10 else None,
                "aux": {
                    "mode": "starter_voltage",
                    "value": round(28.1 if driving else 24.62 + self.rng.uniform(-0.02, 0.02), 2),
                    "unit": "V",
                },
            },
            "mppt": {
                "pv_power_w": round(pv_w),
                "battery_voltage_v": round(volts + 0.02, 2),
                "battery_current_a": round(solar_a, 1),
                "yield_today_kwh": round(self.yield_wh / 1000, 2),
                "charge_state": state,
                "error": None,
                "load_current_a": None,
            },
            "gps": {"fix": True, "lat": round(self.lat, 6), "lon": round(self.lon, 6), "alt_m": 712.0},
            "stream": {"camera_up": True, "tunnel_connected": True},
            "starlink": {
                "state": "CONNECTED", "online": True,
                "download_mbps": round(self.rng.uniform(0.2, 6.0), 2),
                "upload_mbps": round(self.rng.uniform(0.1, 2.5), 2),
                "latency_ms": round(self.rng.uniform(22, 45), 1),
                "obstructed_pct": 1.4, "signal_quality": 0.95, "alerts": [],
            },
        }
        if shore:  # the charger is silent (runs on mains) in every other scenario
            readings["charger"] = {
                "output_voltage_v": round(volts + 0.05, 2), "output_current_a": round(shore_a, 1),
                "charge_state": "bulk" if self.soc < 95 else "absorption" if self.soc < 99.5 else "float",
                "error": None, "ac_current_a": round(shore_a * volts / 230 / 0.9, 1), "temperature_c": 31,
            }
        return readings


async def run_mock(store: StateStore, scenario: str = "auto", track=None) -> None:
    sim = VanSim(scenario="day" if scenario == "storm" else scenario)
    # Start yield part-way through the day so "today" looks plausible.
    sim.yield_wh = 900.0 * max(0.0, min(1.0, (sim.hour(time.time()) - 6) / 15))
    last_slow = 0.0
    last_weather = 0.0
    while True:
        now = time.time()
        readings = sim.step(now, TICK_S)
        failing = scenario == "failing" and now - sim.started > 90
        store.update("shunt", readings["shunt"])
        if "charger" in readings:
            store.update("charger", readings["charger"])
        if not failing:
            store.update("mppt", readings["mppt"])
        if now - last_slow >= 30:  # GPS and stream are polled slowly, like live mode
            last_slow = now
            if failing:
                store.update("gps", {"fix": False, "lat": None, "lon": None, "alt_m": None})
                store.update("stream", {"camera_up": True, "tunnel_connected": False})
                store.fail("starlink", "mock: dish not answering")
                store.fail("mesh", "mock: node unplugged")
            else:
                store.update("gps", readings["gps"])
                if track is not None:
                    track.add(readings["gps"]["lat"], readings["gps"]["lon"], readings["gps"]["alt_m"])
                store.update("stream", readings["stream"])
                store.update("starlink", readings["starlink"])
                store.update("mesh", mock_mesh(now, (sim.lat, sim.lon)))
            if failing:
                store.fail("warnings", "mock: no internet")
            else:
                store.update("warnings", {"warnings": [mock_warning(now)] if scenario == "storm" else [],
                                          "in_force_nz": 1 if scenario == "storm" else 0})
            if failing:
                store.fail("weather", "mock: no internet")
            elif now - last_weather >= 1800:
                last_weather = now
                store.update("weather", mock_forecast(now, sim.lat, sim.lon))
        await asyncio.sleep(TICK_S)


def mock_warning(now: float) -> dict:
    """An orange wind warning over the van, already covering it (as the collector reports)."""
    from datetime import datetime, timedelta

    t = datetime.fromtimestamp(now).astimezone()
    return {
        "id": "mock.warning.1", "event": "wind", "headline": "Strong Wind Warning - Orange",
        "severity": "Moderate", "colour": "Orange", "area": "Mackenzie Basin", "takeover": True,
        "sent": (t - timedelta(hours=2)).isoformat(timespec="seconds"),
        "onset": (t - timedelta(hours=1)).isoformat(timespec="seconds"),
        "expires": (t + timedelta(hours=5)).replace(minute=0, second=0, microsecond=0).isoformat(timespec="seconds"),
    }
