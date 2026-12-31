"""Derived values. Everything here is an estimate, never a measurement.

Alternator charging (via the non-smart Orion DC-DC, which reports nothing):

    alternator current >= shunt battery current - MPPT battery current

The SmartShunt measures the net current into the battery (positive = charging). The MPPT
reports what solar is putting in. Whatever is left over came from somewhere else, the
Orion while driving. Van loads draw from the same bus and are hidden inside the shunt's
net figure, so the real alternator current is higher: the result is a lower bound and is
always labelled "at least".
"""
from __future__ import annotations

from typing import Any, Optional

DEFAULTS = {"engine_running_v": 26.5, "min_current_a": 0.5, "max_skew_s": 10.0}


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "available": False,
        "kind": "lower_bound",
        "label": "at least",
        "current_a": None,
        "power_w": None,
        "inputs": ["shunt", "mppt"],
        "reason": reason,
    }


def alternator_lower_bound(
    shunt,
    mppt,
    *,
    now: float,
    engine_running_v: float = DEFAULTS["engine_running_v"],
    min_current_a: float = DEFAULTS["min_current_a"],
    max_skew_s: float = DEFAULTS["max_skew_s"],
) -> dict[str, Any]:
    """Estimate alternator charging from shunt and MPPT ``SourceState``s.

    ``reason`` when unavailable: no_shunt, no_mppt, shunt_stale, mppt_stale,
    readings_apart, engine_off, not_charging.
    """
    if shunt is None or shunt.data is None:
        return _unavailable("no_shunt")
    if mppt is None or mppt.data is None:
        return _unavailable("no_mppt")
    if shunt.is_stale(now):
        return _unavailable("shunt_stale")
    if mppt.is_stale(now):
        return _unavailable("mppt_stale")
    if abs(shunt.updated_at - mppt.updated_at) > max_skew_s:
        return _unavailable("readings_apart")

    battery_a: Optional[float] = shunt.data.get("current_a")
    solar_a: Optional[float] = mppt.data.get("battery_current_a")
    volts: Optional[float] = shunt.data.get("voltage_v")
    if battery_a is None:
        return _unavailable("no_shunt")
    if solar_a is None:
        return _unavailable("no_mppt")

    # With the aux input on the starter battery we can tell whether the engine is charging.
    # Without it we can't, and a positive remainder is still shown (as "at least").
    aux = shunt.data.get("aux") or {}
    if aux.get("mode") == "starter_voltage" and aux.get("value") is not None:
        if aux["value"] < engine_running_v:
            return _unavailable("engine_off")

    current = battery_a - solar_a
    if current <= min_current_a:
        return _unavailable("not_charging")

    return {
        "available": True,
        "kind": "lower_bound",
        "label": "at least",
        "current_a": round(current, 1),
        "power_w": round(current * volts) if volts is not None else None,
        "inputs": ["shunt", "mppt"],
        "reason": None,
    }


def house_load(
    shunt,
    mppt,
    *,
    now: float,
    enabled: bool = False,
    engine_running_v: float = DEFAULTS["engine_running_v"],
    max_skew_s: float = DEFAULTS["max_skew_s"],
) -> dict[str, Any]:
    """Estimate the van's total load current, when nothing but solar can be charging.

        load = MPPT charge current - SmartShunt battery current

    There's no load meter. This only holds if solar is the sole charge source, so it
    needs: the estimate switched on (``VD_LOAD_ESTIMATE``, i.e. no shore charger or other
    charger fitted), fresh readings taken together, and the starter battery confirming
    the engine (and so the Orion) is off. Otherwise: unavailable, shown as "—".

    ``reason`` when unavailable: disabled, no_shunt, no_mppt, shunt_stale, mppt_stale,
    readings_apart, engine_unknown, engine_running, other_charging.
    """

    def unavailable(reason: str) -> dict[str, Any]:
        return {"available": False, "kind": "estimate", "current_a": None, "inputs": ["shunt", "mppt"], "reason": reason}

    if not enabled:
        return unavailable("disabled")
    if shunt is None or shunt.data is None or shunt.data.get("current_a") is None:
        return unavailable("no_shunt")
    if mppt is None or mppt.data is None or mppt.data.get("battery_current_a") is None:
        return unavailable("no_mppt")
    if shunt.is_stale(now):
        return unavailable("shunt_stale")
    if mppt.is_stale(now):
        return unavailable("mppt_stale")
    if abs(shunt.updated_at - mppt.updated_at) > max_skew_s:
        return unavailable("readings_apart")
    aux = shunt.data.get("aux") or {}
    if aux.get("mode") != "starter_voltage" or aux.get("value") is None:
        return unavailable("engine_unknown")
    if aux["value"] >= engine_running_v:
        return unavailable("engine_running")

    load = mppt.data["battery_current_a"] - shunt.data["current_a"]
    if load < 0:
        # More is going in than solar explains: some other charger is on.
        return unavailable("other_charging")
    return {"available": True, "kind": "estimate", "current_a": round(load, 1), "inputs": ["shunt", "mppt"], "reason": None}
