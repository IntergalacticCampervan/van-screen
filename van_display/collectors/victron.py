"""Victron SmartShunt, SmartSolar MPPT and Blue Smart shore charger over Bluetooth
Instant Readout.

One BLE scanner hears every device; each advertisement is decrypted with that device's
key and written to its own source ("shunt", "mppt" or "charger"). The charger runs on
mains power, so it's silent (and its source goes stale) whenever shore power is off.
"""
from __future__ import annotations

import asyncio
import logging
import time
from enum import Enum
from typing import Any, Optional

from ..state import StateStore

log = logging.getLogger(__name__)

WATCHDOG_S = 300  # restart the scanner if no device has been heard for this long


def _name(value: Optional[Enum]) -> Optional[str]:
    if value is None:
        return None
    # Combined flags (e.g. two alarms at once) have no single name.
    return value.name.lower() if value.name else str(int(value))


def normalize_shunt(d) -> dict[str, Any]:
    """BatteryMonitorData -> our schema. Current is positive when charging."""
    aux_mode = _name(d.get_aux_mode())
    aux: Optional[dict[str, Any]] = None
    if aux_mode == "starter_voltage":
        aux = {"mode": "starter_voltage", "value": d.get_starter_voltage(), "unit": "V"}
    elif aux_mode == "midpoint_voltage":
        aux = {"mode": "midpoint_voltage", "value": d.get_midpoint_voltage(), "unit": "V"}
    elif aux_mode == "temperature":
        aux = {"mode": "temperature", "value": d.get_temperature(), "unit": "°C"}

    voltage, current = d.get_voltage(), d.get_current()
    consumed = d.get_consumed_ah()
    alarm = d.get_alarm()
    return {
        "soc_pct": d.get_soc(),
        "voltage_v": voltage,
        "current_a": current,
        "power_w": round(voltage * current) if voltage is not None and current is not None else None,
        # victron-ble reports consumed Ah as a negative number; we store Ah used, positive.
        "consumed_ah": abs(consumed) if consumed is not None else None,
        # The shunt's own estimate, from its averaged discharge current. None when charging.
        "time_remaining_min": d.get_remaining_mins(),
        "alarm": _name(alarm) if alarm is not None and alarm.value else None,
        "aux": aux,
    }


def normalize_mppt(d) -> dict[str, Any]:
    """SolarChargerData -> our schema."""
    yield_wh = d.get_yield_today()
    error = d.get_charger_error()
    return {
        "pv_power_w": d.get_solar_power(),
        "battery_voltage_v": d.get_battery_voltage(),
        "battery_current_a": d.get_battery_charging_current(),
        "yield_today_kwh": round(yield_wh / 1000, 2) if yield_wh is not None else None,
        "charge_state": _name(d.get_charge_state()),
        "error": _name(error) if error is not None and error.value else None,
        "load_current_a": d.get_external_device_load(),
    }


def normalize_charger(d) -> dict[str, Any]:
    """AcChargerData -> our schema. Chargers with several outputs: currents are summed,
    voltage is output 1's (the house battery's)."""
    currents = [c for c in (d.get_output_current1(), d.get_output_current2(), d.get_output_current3())
                if c is not None]
    error = d.get_charger_error()
    return {
        "output_voltage_v": d.get_output_voltage1(),
        "output_current_a": round(sum(currents), 1) if currents else None,
        "charge_state": _name(d.get_charge_state()),
        "error": _name(error) if error is not None and error.value else None,
        "ac_current_a": d.get_ac_current(),
        "temperature_c": d.get_temperature(),
    }


async def run_victron(store: StateStore, devices: dict[str, tuple[str, str]]) -> None:
    """``devices`` maps MAC address -> (source name, encryption key)."""
    from victron_ble.devices import AcCharger, BatteryMonitor, SolarCharger
    from victron_ble.scanner import BaseScanner

    kinds = {"shunt": (BatteryMonitor, normalize_shunt), "mppt": (SolarCharger, normalize_mppt),
             "charger": (AcCharger, normalize_charger)}
    parsers = {}
    for mac, (source, key) in devices.items():
        klass, normalize = kinds[source]
        parsers[mac.lower()] = (source, klass(key), normalize)
    last_heard = time.monotonic()
    reported_errors: set[str] = set()

    class Scanner(BaseScanner):
        def callback(self, ble_device, raw_data: bytes, advertisement) -> None:
            nonlocal last_heard
            entry = parsers.get(ble_device.address.lower())
            if entry is None:
                return
            source, parser, normalize = entry
            try:
                store.update(source, normalize(parser.parse(raw_data)))
                last_heard = time.monotonic()
                reported_errors.discard(source)
            except Exception as error:  # noqa: BLE001 - usually a wrong key
                store.fail(source, f"could not read advertisement (check the key): {error}")
                if source not in reported_errors:
                    log.warning("%s: could not parse advertisement: %s", source, error)
                    reported_errors.add(source)

    scanner = Scanner()
    await scanner.start()
    log.info("Victron scanner started for %s", sorted(s for s, _, _ in parsers.values()))
    try:
        while True:
            await asyncio.sleep(30)
            if time.monotonic() - last_heard > WATCHDOG_S:
                raise RuntimeError(f"no Victron advertisements for {WATCHDOG_S}s; restarting scanner")
    finally:
        await scanner.stop()
