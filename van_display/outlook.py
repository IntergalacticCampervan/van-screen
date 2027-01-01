"""Battery outlook: sunrise and sunset, "SoC at sunrise" and "full by". All estimates.

- Sunrise/sunset: computed locally from the van's position (no internet needed).
- SoC at sunrise: needs the battery's capacity: VD_BATTERY_AH, or derived from the
  SmartShunt (Ah used / fraction used) when it isn't set.
  At night: today's SoC plus the last 30 minutes' average battery current, carried on
  until sunrise. In daylight (needs VD_SOLAR_WP and a forecast): the forecast's solar until
  sunset, less the van's current load, then that load alone until sunrise.
- Full by: the forecast's sunlight on the panels (Open-Meteo global tilted irradiance) ×
  panel watts × a derate, capped at the controller's output current, minus the van's current
  load, until the Ah used since full is back. Up to the next sunset only.

Each value is None with a reason code when it can't be estimated honestly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .state import SourceState
from .sun import next_sun_events

MIN_HISTORY_S = 600  # need 10 minutes of current readings before projecting overnight


def position(sources: dict[str, SourceState]) -> Optional[tuple[float, float]]:
    gps = sources.get("gps")
    if gps is not None and gps.data and gps.data.get("fix"):
        return gps.data["lat"], gps.data["lon"]
    weather = sources.get("weather")
    if weather is not None and weather.data and weather.data.get("lat") is not None:
        return weather.data["lat"], weather.data["lon"]
    return None


def capacity_ah(shunt: dict[str, Any], configured: float) -> Optional[float]:
    if configured > 0:
        return configured
    soc, used = shunt.get("soc_pct"), shunt.get("consumed_ah")
    if soc is None or used is None or soc > 97 or abs(used) < 2:
        return None  # too close to full for the ratio to mean much
    return abs(used) / (1 - soc / 100)


def forecast_hours(weather: dict[str, Any]) -> list[tuple[datetime, dict[str, Any]]]:
    """Open-Meteo's hourly arrays -> [(UTC time, {variable: value})]. Times in the
    response are local to the forecast's place; utc_offset_s converts them."""
    hourly = weather.get("hourly") or {}
    offset = timedelta(seconds=weather.get("utc_offset_s") or 0)
    rows = []
    for i, stamp in enumerate(hourly.get("time") or []):
        t = (datetime.fromisoformat(stamp) - offset).replace(tzinfo=timezone.utc)
        rows.append((t, {k: v[i] for k, v in hourly.items() if k != "time" and i < len(v)}))
    return rows


def solar_amps(row: dict[str, Any], volts: float, *, solar_wp: float, derate: float, max_charge_a: float) -> float:
    watts = (row.get("global_tilted_irradiance") or 0) / 1000 * solar_wp * derate
    return min(max_charge_a, watts / volts)


def daylight_slots(weather: dict[str, Any], now: datetime, sunset: datetime):
    """(hours, forecast row) for each slice of the forecast between now and sunset."""
    for end, row in forecast_hours(weather):
        start = end - timedelta(hours=1)  # irradiance is the mean over the preceding hour
        if end <= now:
            continue
        slot_start = max(start, now)
        if slot_start >= sunset:
            return
        yield slot_start, (min(end, sunset) - slot_start).total_seconds() / 3600, row


def shore_amps(charger: Optional[SourceState], ts: float) -> float:
    """What the shore charger is putting in now; 0 when it's silent (unplugged)."""
    if charger is not None and charger.data and not charger.is_stale(ts):
        return charger.data.get("output_current_a") or 0.0
    return 0.0


def van_load_a(shunt: dict[str, Any], mppt: Optional[SourceState], avg_current_a: Optional[float], ts: float,
               shore_a: float = 0.0) -> float:
    """The van's own load: what the chargers send minus what reaches the battery."""
    if mppt is not None and mppt.data and not mppt.is_stale(ts) and shunt.get("current_a") is not None:
        return max(0.0, (mppt.data.get("battery_current_a") or 0) + shore_a - shunt["current_a"])
    return max(0.0, -(avg_current_a or 0))


class Inputs:
    """Everything the two estimates need, read once."""

    def __init__(self, sources: dict[str, SourceState], history: dict[str, Any], now: datetime, settings: Any):
        self.now, self.settings = now, settings
        ts = now.timestamp()
        shunt = sources.get("shunt")
        self.shunt = shunt.data if shunt is not None and shunt.data and not shunt.is_stale(ts) else None
        weather = sources.get("weather")
        self.weather = weather.data if weather is not None and weather.data else None
        self.avg_current_a = history.get("avg_current_a")
        self.avg_span_s = history.get("avg_span_s") or 0
        self.shore_a = shore_amps(sources.get("charger"), ts)
        self.load_a = van_load_a(self.shunt, sources.get("mppt"), self.avg_current_a, ts, self.shore_a) \
            if self.shunt else 0.0
        self.sunrise = self.sunset = None
        pos = position(sources)
        if pos is not None:
            self.sunrise, self.sunset = next_sun_events(now, *pos)

    def amps(self, row: dict[str, Any]) -> float:
        s = self.settings
        return solar_amps(row, self.shunt["voltage_v"], solar_wp=s.solar_wp, derate=s.solar_derate, max_charge_a=s.solar_max_a)


def soc_at_sunrise(x: Inputs) -> tuple[Optional[float], Optional[str]]:
    if x.shunt is None or x.shunt.get("soc_pct") is None:
        return None, "no_battery"
    if x.sunrise is None or x.sunset is None:
        return None, "no_position"
    aux = x.shunt.get("aux") or {}
    if aux.get("mode") == "starter_voltage" and (aux.get("value") or 0) >= x.settings.engine_running_v:
        return None, "driving"
    cap = capacity_ah(x.shunt, x.settings.battery_ah)
    if cap is None:
        return None, "no_capacity"
    soc = x.shunt["soc_pct"]

    if x.sunrise < x.sunset:  # the sun is down: carry on the measured average
        if x.avg_current_a is None or x.avg_span_s < MIN_HISTORY_S:
            return None, "learning"
        hours = (x.sunrise - x.now).total_seconds() / 3600
        return max(0.0, min(100.0, soc + x.avg_current_a * hours / cap * 100)), None

    # Daylight: forecast solar until sunset, then the load alone overnight.
    if x.settings.solar_wp <= 0:
        return None, "no_panel_size"
    if x.weather is None:
        return None, "no_forecast"
    if not x.shunt.get("voltage_v"):
        return None, "no_battery"
    ah = soc / 100 * cap
    for _, hours, row in daylight_slots(x.weather, x.now, x.sunset):
        ah = min(cap, ah + (x.amps(row) - x.load_a) * hours)
    ah -= x.load_a * (x.sunrise - max(x.sunset, x.now)).total_seconds() / 3600
    return max(0.0, min(100.0, ah / cap * 100)), None


def full_by(x: Inputs) -> tuple[Optional[datetime], Optional[str]]:
    if x.shunt is None or not x.shunt.get("voltage_v"):
        return None, "no_battery"
    used = abs(x.shunt.get("consumed_ah") or 0)
    if (x.shunt.get("soc_pct") or 0) >= 99.5 or used <= 0.1:
        return None, "full_now"
    if x.settings.solar_wp <= 0:
        return None, "no_panel_size"
    if x.weather is None:
        return None, "no_forecast"
    if x.sunset is None:
        return None, "no_position"
    remaining = used
    for start, hours, row in daylight_slots(x.weather, x.now, x.sunset):
        net_a = x.amps(row) - x.load_a
        if net_a > 0 and net_a * hours >= remaining:
            return start + timedelta(hours=remaining / net_a), None
        remaining -= net_a * hours  # grows overnight, with the draw before sunrise
    return None, "not_today"


def outlook(sources: dict[str, SourceState], history: dict[str, Any], now: datetime, settings: Any) -> dict[str, Any]:
    x = Inputs(sources, history, now, settings)
    if x.shore_a > 0.2:
        # Both estimates assume solar is the only charger: not true on shore power.
        soc, soc_reason, full, full_reason = None, "on_shore", None, "on_shore"
    else:
        soc, soc_reason = soc_at_sunrise(x)
        # "Full by" looks ahead to the next sunset: today's in daylight, tomorrow's at night.
        full, full_reason = full_by(x)
    return {
        "sunrise": x.sunrise.isoformat() if x.sunrise else None,
        "sunset": x.sunset.isoformat() if x.sunset else None,
        "soc_at_sunrise_pct": round(soc, 1) if soc is not None else None,
        "soc_at_sunrise_reason": soc_reason,
        "full_by": full.isoformat(timespec="minutes") if full else None,
        "full_by_reason": full_reason,
    }
