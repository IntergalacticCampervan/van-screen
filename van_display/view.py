"""State snapshot -> flat, pre-formatted fields for templates.

Templates contain no logic. Every value here is a ready-to-print string (or a number
only where CSS needs one, like a bar width). Rules applied here, so designers never have
to:
- missing values print as "—"
- estimates carry their qualifier in the text ("at least 180 W", "est. 20 h left")
- stale or waiting sources get ``*_class = "stale"`` and a ``*_stale_text`` saying how old
  the data is; fresh sources get empty strings (hide empty elements with ``:empty``)

Every field is documented in docs/FIELDS.md. Keep the two in step:
tests/test_view.py checks they match.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from .places import describe

DASH = "—"
MINUS = "\u2212"

CHARGE_STATES = {
    "off": "Off",
    "low_power": "Low power",
    "fault": "Fault",
    "bulk": "Bulk",
    "absorption": "Absorption",
    "float": "Float",
    "storage": "Storage",
    "equalize_manual": "Equalise",
    "starting_up": "Starting",
    "repeated_absorption": "Absorption",
    "recondition": "Recondition",
    "battery_safe": "Battery safe",
    "active": "Active",
    "power_supply": "Power supply",
}

ALT_REASONS = {
    "no_shunt": "No battery data",
    "no_mppt": "No solar data",
    "shunt_stale": "Battery data stale",
    "mppt_stale": "Solar data stale",
    "readings_apart": "Waiting for readings",
    "engine_off": "Engine off",
    "not_charging": "Not charging",
}


def _tz(name: str) -> Optional[tzinfo]:
    return ZoneInfo(name) if name else None


def _local(iso_time: Optional[str], tz: Optional[tzinfo]) -> Optional[datetime]:
    if not iso_time:
        return None
    t = datetime.fromisoformat(iso_time)
    return t.astimezone(tz) if tz else t.astimezone()


def _num(value: Optional[float], fmt: str, unit: str = "", signed: bool = False) -> str:
    if value is None:
        return DASH
    text = format(abs(value) if signed else value, fmt)
    if not signed and text.startswith("-") and float(text) == 0:
        text = text[1:]  # no "-0"
    if signed and value < 0 and float(text) != 0:
        text = MINUS + text
    elif signed and value > 0 and float(text) != 0:
        text = "+" + text
    return f"{text} {unit}".strip() if unit else text


def _duration(minutes: Optional[int]) -> str:
    if minutes is None:
        return DASH
    days, rem = divmod(int(minutes), 1440)
    hours, mins = divmod(rem, 60)
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {mins:02d} m"
    return f"{mins} m"


def _ago(age_s: Optional[float]) -> str:
    if age_s is None:
        return ""
    if age_s < 90:
        return f"{int(age_s)} s"
    if age_s < 5400:
        return f"{round(age_s / 60)} min"
    if age_s < 172800:
        return f"{round(age_s / 3600)} h"
    return f"{round(age_s / 86400)} d"


def _source_flags(source: dict[str, Any], tz: Optional[tzinfo]) -> tuple[str, str, str]:
    """-> (css class, stale text, status text) for one source."""
    status = source["status"]
    if status == "ok":
        return "", "", "OK"
    if status == "disabled":
        return "disabled", "Not set up", "off"
    if status == "waiting":
        return "stale", "No data yet", "waiting"
    seen = _local(source["updated_at"], tz)
    when = seen.strftime("%H:%M") if seen else "?"
    return "stale", f"Data from {when} ({_ago(source['age_s'])} old)", "stale"


def _short_age(age_s: Optional[float]) -> str:
    """Seven characters at most, e.g. "10m old" (the Home header has little room)."""
    if age_s is None:
        return ""
    if age_s < 5400:
        return f"{max(1, round(age_s / 60))}m old"
    if age_s < 172800:
        return f"{round(age_s / 3600)}h old"
    return f"{round(age_s / 86400)}d old"


def _rate(mbps: Optional[float], unit: bool = True) -> str:
    if mbps is None:
        return DASH
    text = "0" if mbps < 0.05 else f"{mbps:.1f}" if mbps < 10 else f"{mbps:.0f}"
    return f"{text} Mb/s" if unit else text


def starlink_fields(source: Optional[dict[str, Any]], tz: Optional[tzinfo]) -> dict[str, str]:
    """Starlink. The rates are the traffic passing through the dish right now, not a speed
    test (a test costs data, so none is run)."""
    if source is None or source["status"] == "disabled":
        return {
            "state_text": "Not set up", "class": "disabled", "download_text": DASH, "upload_text": DASH,
            "age_text": "", "big_state_text": "NOT SET UP", "detail_text": "", "obstruction_text": DASH,
            "download_value_text": DASH, "upload_value_text": DASH, "latency_value_text": DASH,
            "alerts_text": "", "contact_text": "", "stale_text": "Not set up",
        }
    data = source["data"] or {}
    online = data.get("online")
    state = "Online" if online else "Offline" if online is False else "Unknown"
    stale = source["status"] != "ok"
    seen = _local(source["updated_at"], tz)
    _, stale_text, _ = _source_flags(source, tz)
    latency = data.get("latency_ms")
    return {
        "state_text": state,
        "class": "stale" if stale else "",
        "download_text": _rate(data.get("download_mbps")),
        "upload_text": _rate(data.get("upload_mbps")),
        "age_text": _short_age(source["age_s"]) if stale else "",
        "big_state_text": state.upper(),
        # Why it's offline, from the dish: Searching, Obstructed, Stowed…
        "detail_text": "" if online or not data.get("state") else data["state"].replace("_", " ").capitalize(),
        "obstruction_text": _num(data.get("obstructed_pct"), ".1f") + ("%" if data.get("obstructed_pct") is not None else ""),
        "download_value_text": _rate(data.get("download_mbps"), unit=False),
        "upload_value_text": _rate(data.get("upload_mbps"), unit=False),
        "latency_value_text": f"{latency:.0f}" if latency is not None else DASH,
        "alerts_text": ", ".join(a.replace("_", " ").capitalize() for a in data.get("alerts") or []),
        "contact_text": f"Last contact {seen.strftime('%H:%M')}" if seen else "No contact yet",
        "stale_text": stale_text,
    }


def common(snapshot: dict[str, Any], tz: Optional[tzinfo]) -> dict[str, str]:
    """Header fields every screen shares."""
    generated = _local(snapshot["generated_at"], tz) or datetime.now(timezone.utc)
    return {
        "date_text": generated.strftime("%a %-d %b"),
        "time_text": generated.strftime("%H:%M"),
        "updated_text": f"Updated {generated.strftime('%H:%M')}",
        "mock_text": "MOCK DATA" if snapshot["mode"] == "mock" else "",
    }


def starlink_screen(snapshot: dict[str, Any], *, timezone_name: str = "") -> dict[str, Any]:
    tz = _tz(timezone_name)
    return {**common(snapshot, tz), "starlink": starlink_fields(snapshot["sources"].get("starlink"), tz)}


def _source_enabled(name: str) -> Callable[[dict[str, Any]], bool]:
    return lambda snapshot: (snapshot["sources"].get(name) or {}).get("status", "disabled") != "disabled"


def van_fields(src: dict[str, Any], tz: Optional[tzinfo]) -> dict[str, str]:
    """GPS and livestream status, shared by Home and Trip."""
    gps = src["gps"]["data"] or {}
    stream = src["stream"]["data"] or {}
    gps_class, gps_stale, gps_status = _source_flags(src["gps"], tz)
    str_class, str_stale, str_status = _source_flags(src["stream"], tz)
    if gps.get("fix"):
        position = f"{gps['lat']:.4f}, {gps['lon']:.4f}"
        fix = "GPS fix"
    elif src["gps"]["status"] in ("ok", "stale"):
        position, fix = DASH, "No GPS fix"
    else:
        position, fix = DASH, "GPS unavailable"

    place = describe(gps["lat"], gps["lon"]) if gps.get("fix") else None
    tunnel = stream.get("tunnel_connected")
    return {
        "position_text": position,
        "place_text": place or DASH,
        "altitude_text": _num(gps.get("alt_m"), ".0f", "m") if gps.get("fix") else DASH,
        "fix_text": fix,
        "gps_class": gps_class,
        "gps_stale_text": gps_stale,
        "gps_status_text": gps_status,
        "camera_text": DASH if not stream else ("Camera on" if stream.get("camera_up") else "Camera off"),
        "tunnel_text": DASH if not stream else ("Stream online" if tunnel else "Stream offline" if tunnel is False else "Stream unknown"),
        "stream_class": str_class,
        "stream_stale_text": str_stale,
        "stream_status_text": str_status,
    }


# Shore charger faults, short enough for the Home diagram (12 characters).
CHARGER_FAULTS = {
    "temperature_battery_high": "Battery hot", "temperature_battery_low": "Battery cold",
    "voltage_high": "Volts high", "high_ripple": "High ripple", "temperature_charger": "Charger hot",
    "overheated": "Charger hot", "internal_temperature_a": "Charger hot", "internal_temperature_b": "Charger hot",
    "over_current": "Over current", "short_circuit": "Short", "over_charge": "Over charge",
    "bulk_time": "Bulk timeout", "fan": "Fan fault", "input_voltage": "Mains volts",
}


def shore_fields(source: Optional[dict[str, Any]], tz: Optional[tzinfo]) -> dict[str, str]:
    """The Victron shore charger. It runs on mains power, so when it isn't heard from the
    van is (almost certainly) unplugged: "off", not a failed sensor. It can't be told apart
    from a charger out of Bluetooth range; docs/FIELDS.md says so."""
    if source is None or source["status"] == "disabled":
        return {"class": "disabled", "current_text": "", "state_text": "", "error_text": ""}
    data = source.get("data") or {}
    if source["status"] != "ok" or not data:
        seen = _local(source.get("updated_at"), tz)
        return {"class": "off", "current_text": "off", "state_text": f"since {seen.strftime('%H:%M')}" if seen else "",
                "error_text": ""}
    amps = data.get("output_current_a")
    error = data.get("error")
    if error:
        return {"class": "fault", "current_text": _num(amps, ".1f", "A"),
                "state_text": CHARGER_FAULTS.get(error, "Fault"),
                "error_text": "Shore charger: " + error.replace("_", " ")}
    return {
        "class": "" if amps is not None and amps > 0.2 else "idle",
        "current_text": _num(amps, ".1f", "A"),
        "state_text": CHARGE_STATES.get(data.get("charge_state") or "", DASH),
        "error_text": "",
    }


def _shore_charging_a(src: dict[str, Any]) -> Optional[float]:
    """The shore charger's output when it's fresh and actually charging, else None."""
    charger = src.get("charger")
    if charger is None or charger["status"] != "ok" or not charger.get("data"):
        return None
    amps = charger["data"].get("output_current_a")
    return amps if amps is not None and amps > 0.2 else None


def home(snapshot: dict[str, Any], *, timezone_name: str = "") -> dict[str, Any]:
    tz = _tz(timezone_name)
    src = snapshot["sources"]
    shunt = src["shunt"]["data"] or {}
    mppt = src["mppt"]["data"] or {}
    gps = src["gps"]["data"] or {}
    stream = src["stream"]["data"] or {}
    alt = snapshot["estimates"]["alternator"]
    generated = _local(snapshot["generated_at"], tz) or datetime.now(timezone.utc)

    bat_class, bat_stale, bat_status = _source_flags(src["shunt"], tz)
    sol_class, sol_stale, sol_status = _source_flags(src["mppt"], tz)

    current = shunt.get("current_a")
    if current is None:
        flow = DASH
    elif current > 0.3:
        flow = "Charging"
    elif current < -0.3:
        flow = "Discharging"
    else:
        flow = "Idle"

    remaining = shunt.get("time_remaining_min")
    aux = shunt.get("aux") or {}
    starter = aux.get("value") if aux.get("mode") == "starter_voltage" else None
    soc = shunt.get("soc_pct")

    # DRAW: the van's own load. Every measured input (solar, shore) goes either into the
    # battery or into the van, so: load = inputs - battery current. With nothing coming in
    # that is just the shunt's discharge, a measurement. With inputs it's worked out from
    # several devices, so it's "est.". Nothing measures the alternator, so unless the
    # engine is known to be off (with shunt and solar readings fresh and taken together,
    # which is what the alternator check's "engine_off" means) DRAW falls back to the
    # shunt's measured discharge.
    if src["shunt"]["status"] != "ok" or current is None:
        draw = DASH
    else:
        inputs_a = (mppt.get("battery_current_a") or 0) + (_shore_charging_a(src) or 0)
        if alt["reason"] == "engine_off" and inputs_a > 0.2:
            draw = f"est. {max(0.0, inputs_a - current):.1f} A"
        else:
            draw = f"{max(0.0, -current):.1f} A"
    return {
        "date_text": generated.strftime("%a %-d %b"),
        "time_text": generated.strftime("%H:%M"),
        "updated_text": f"Updated {generated.strftime('%H:%M')}",
        "mock_text": "MOCK DATA" if snapshot["mode"] == "mock" else "",
        "battery": {
            "soc_text": f"{soc:.0f}%" if soc is not None else DASH,
            "soc_pct": int(round(soc)) if soc is not None else 0,
            "voltage_text": _num(shunt.get("voltage_v"), ".2f", "V"),
            "current_text": _num(current, ".1f", "A", signed=True),
            "power_text": _num(shunt.get("power_w"), ".0f", "W", signed=True),
            "flow_text": flow,
            "consumed_text": f"{_num(shunt.get('consumed_ah'), '.1f', 'Ah')} used" if shunt.get("consumed_ah") is not None else DASH,
            "time_remaining_text": f"est. {_duration(remaining)} left" if remaining is not None else "",
            "starter_text": f"Starter {_num(starter, '.2f', 'V')}" if starter is not None else "",
            "alarm_text": (shunt.get("alarm") or "").replace("_", " ").capitalize(),
            "class": bat_class,
            "stale_text": bat_stale,
            "status_text": bat_status,
        },
        "solar": {
            "power_text": _num(mppt.get("pv_power_w"), ".0f", "W"),
            "current_text": _num(mppt.get("battery_current_a"), ".1f", "A"),
            "yield_today_text": f"{_num(mppt.get('yield_today_kwh'), '.2f', 'kWh')} today" if mppt.get("yield_today_kwh") is not None else DASH,
            "charge_state_text": CHARGE_STATES.get(mppt.get("charge_state") or "", DASH),
            "error_text": (mppt.get("error") or "").replace("_", " ").capitalize(),
            "class": sol_class,
            "stale_text": sol_stale,
            "status_text": sol_status,
        },
        "alternator": {
            "power_text": f"at least {alt['power_w']} W" if alt["available"] and alt["power_w"] is not None else DASH,
            "current_text": f"at least {alt['current_a']:.1f} A" if alt["available"] else DASH,
            "reason_text": "" if alt["available"] else ALT_REASONS.get(alt["reason"], ""),
            "note_text": "Estimate: van loads hide some charging",
            "class": "" if alt["available"] else "inactive",
        },
        "load": {
            "current_text": draw,
        },
        "shore": shore_fields(src.get("charger"), tz),
        "starlink": starlink_fields(src.get("starlink"), tz),
        "van": van_fields(src, tz),
    }


@dataclass(frozen=True)
class Screen:
    """A screen: its field builder, and how the scheduler treats it."""

    fields: Callable[..., dict[str, Any]]
    rotate: bool = True  # shown by timed rotation (Home is shown between the others)
    alert: bool = False  # takes over while available
    available: Callable[[dict[str, Any]], bool] = lambda snapshot: True
    # Extra inputs from the renderer's context, passed as keyword arguments (e.g. "roads").
    needs: tuple[str, ...] = ()
    # An alert's follow-on screens: timed wakes step through the alert and these in turn
    # (e.g. severe weather, then the radar, then the forecast), so they stay fresh.
    follow: tuple[str, ...] = ()
    title: str = ""  # for the settings page; default: the name, capitalised


def __getattr__(name: str) -> Any:
    """``view.SCREENS`` lives in screens.py (it imports every screen module, which import
    this one); loaded on first use so either can be imported first."""
    if name == "SCREENS":
        from .screens import SCREENS

        return SCREENS
    raise AttributeError(name)
