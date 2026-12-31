"""Fields for the two alert screens (Low battery, Severe weather). See alerts.py for when
they're active."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .view import DASH, _local, _num, _source_flags, _tz, common

EVENTS = {"rain": "RAIN", "wind": "WIND", "snow": "SNOW", "thunderstorm": "STORMS", "thunderstorms": "STORMS"}
DETAIL_MAX = 44  # characters that fit the detail line


def low_battery_screen(snapshot: dict[str, Any], *, timezone_name: str = "") -> dict[str, Any]:
    tz = _tz(timezone_name)
    src = snapshot["sources"]["shunt"]
    shunt = src["data"] or {}
    reason = ((snapshot.get("alerts") or {}).get("low_battery") or {}).get("reason")
    soc, current, power = shunt.get("soc_pct"), shunt.get("current_a"), shunt.get("power_w")
    if current is not None and current < -0.3:
        flow = f"Discharging {_num(power, '.0f', 'W', signed=True)}"
    elif current is not None and current > 0.3:
        flow = f"Charging {_num(power, '.0f', 'W', signed=True)}"
    else:
        flow = "Idle"
    if reason == "low_voltage":
        flow = f"Low voltage alarm · {_num(shunt.get('voltage_v'), '.2f', 'V')}"
    _, stale_text, _ = _source_flags(src, tz)
    head = common(snapshot, tz)
    return {
        **head,
        "alert": {
            "soc_text": f"{soc:.0f}%" if soc is not None else DASH,
            "detail_text": flow,
            "action_text": "Switch off non-essential loads",
            "footer_text": stale_text or head["updated_text"],
        },
    }


def _clock(iso: str, now: datetime, tz) -> str:
    t = _local(iso, tz)
    return t.strftime("%H:%M") if t.date() == now.astimezone(t.tzinfo).date() else t.strftime("%a %H:%M")


def severe_weather_screen(snapshot: dict[str, Any], *, timezone_name: str = "") -> dict[str, Any]:
    tz = _tz(timezone_name)
    head = common(snapshot, tz)
    alert = (snapshot.get("alerts") or {}).get("severe_weather") or {}
    w = alert.get("warning") or {}
    now = datetime.fromisoformat(snapshot["generated_at"]).astimezone(timezone.utc)
    src = snapshot["sources"].get("warnings") or {"status": "disabled"}

    event = (w.get("event") or "").lower()
    big = EVENTS.get(event) or ("STORMS" if "thunder" in (w.get("headline") or "").lower() else event.upper()[:10]) or DASH
    when = ""
    if w.get("expires"):
        until = _clock(w["expires"], now, tz)
        onset = _local(w.get("onset"), tz)
        when = f"From {_clock(w['onset'], now, tz)} until {until}" if onset and onset > now else f"Until {until}"
    area = w.get("area") or ""
    room = DETAIL_MAX - len(when) - 3
    if len(area) > room:
        area = area[:max(0, room - 1)] + "…"
    footer = f"MetService {(w.get('colour') or '').lower()} warning".replace("  ", " ")
    if w.get("sent"):
        footer += f" · Issued {_clock(w['sent'], now, tz)}"
    if alert.get("more"):
        footer += f" · +{alert['more']} more"
    if src.get("status") == "stale":
        footer += " · offline"
    return {
        **head,
        "alert": {
            "event_text": big,
            "detail_text": "   ".join(t for t in (area, when) if t),
            "action_text": "Red warning: act now" if w.get("colour") == "Red" else "Check the latest warning",
            "footer_text": footer,
        },
    }
