"""Weather screen fields: the next 6 hours, the next 3 days, sunrise and sunset, and the
battery outlook ("at sunrise", "full by"), which are estimates and carry "est.".

The forecast is Open-Meteo's (CC BY 4.0; the template credits it). Offline, the last one
is shown from cache, marked stale; hours already past are skipped.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .outlook import forecast_hours
from .view import DASH, _local, _source_flags, _tz, common

HOURS, DAYS = 6, 3

# WMO weather codes, as Open-Meteo reports them, in words that fit the day rows.
WEATHER_WORDS = [
    ((0,), "Clear"), ((1,), "Fair"), ((2,), "Part cloud"), ((3,), "Cloud"),
    ((45, 48), "Fog"), ((51, 53, 55, 56, 57), "Drizzle"), ((61, 63, 65, 66, 67), "Rain"),
    ((71, 73, 75, 77), "Snow"), ((80, 81, 82), "Showers"), ((85, 86), "Snow"),
    ((95, 96, 99), "Thunder"),
]

SUNRISE_REASONS = {
    "no_panel_size": "Needs panel size (VD_SOLAR_WP)",
    "no_forecast": "Needs a forecast until sunset",
    "learning": "Learning the overnight draw",
    "driving": "Engine running",
    "no_capacity": "Needs battery size (VD_BATTERY_AH)",
    "no_battery": "No battery data",
    "no_position": "No position yet",
}
FULL_BY_TEXT = {
    "full_now": "Full now",
    "not_today": "est. not full by sunset",
    "no_panel_size": "Full-by needs VD_SOLAR_WP",
    "no_forecast": "Full-by needs a forecast",
    "no_battery": "",
    "no_position": "",
}


def weather_words(code: Optional[int]) -> str:
    for codes, words in WEATHER_WORDS:
        if code in codes:
            return words
    return DASH


def _temp(value: Optional[float]) -> str:
    if value is None:
        return DASH
    text = f"{value:.0f}"
    return ("0" if text == "-0" else text.replace("-", "\u2212")) + "°"


def _hours(weather: dict[str, Any], now: datetime, tz) -> dict[str, dict[str, str]]:
    upcoming = [(t, row) for t, row in forecast_hours(weather) if t > now][:HOURS]
    out = {}
    for i in range(HOURS):
        if i < len(upcoming):
            t, row = upcoming[i]
            rain = row.get("precipitation_probability")
            out[f"hour_{i + 1}"] = {
                "time_text": t.astimezone(tz).strftime("%H:%M"),
                "temp_text": _temp(row.get("temperature_2m")),
                "rain_text": f"{rain:.0f}%" if rain is not None else DASH,
            }
        else:
            out[f"hour_{i + 1}"] = {"time_text": DASH, "temp_text": DASH, "rain_text": DASH}
    return out


def _days(weather: dict[str, Any], now: datetime) -> dict[str, dict[str, str]]:
    daily = weather.get("daily") or {}
    # "Tomorrow" in the forecast place's own calendar.
    today = (now + timedelta(seconds=weather.get("utc_offset_s") or 0)).date()
    rows = []
    for i, stamp in enumerate(daily.get("time") or []):
        day = datetime.fromisoformat(stamp).date()
        if day > today:
            rows.append((day, i))
    out = {}
    for n in range(DAYS):
        if n < len(rows):
            day, i = rows[n]
            low = (daily.get("temperature_2m_min") or [None] * (i + 1))[i]
            high = (daily.get("temperature_2m_max") or [None] * (i + 1))[i]
            out[f"day_{n + 1}"] = {
                "name_text": day.strftime("%a").upper(),
                "summary_text": weather_words((daily.get("weather_code") or [None] * (i + 1))[i]),
                "range_text": f"{_temp(low).rstrip('°')} / {_temp(high)}" if low is not None and high is not None else DASH,
            }
        else:
            out[f"day_{n + 1}"] = {"name_text": DASH, "summary_text": "", "range_text": ""}
    return out


def weather_screen(snapshot: dict[str, Any], *, timezone_name: str = "") -> dict[str, Any]:
    tz = _tz(timezone_name)
    source = snapshot["sources"].get("weather") or {"status": "disabled", "data": None, "updated_at": None, "age_s": None}
    weather = source.get("data") or {}
    now = datetime.fromisoformat(snapshot["generated_at"]).astimezone(timezone.utc)
    css, stale_text, _ = _source_flags(source, tz)
    if source["status"] == "waiting":
        stale_text = "No forecast yet: needs internet"
    out = snapshot.get("outlook") or {}

    sunrise, sunset = _local(out.get("sunrise"), tz), _local(out.get("sunset"), tz)
    soc = out.get("soc_at_sunrise_pct")
    full = _local(out.get("full_by"), tz)
    if full is not None and full.date() == now.astimezone(full.tzinfo).date():
        full_text = f"est. full by {full.strftime('%H:%M')}"
    elif full is not None:
        full_text = f"est. full {full.strftime('%a %H:%M')}"  # tomorrow
    else:
        full_text = FULL_BY_TEXT.get(out.get("full_by_reason") or "", "")

    return {
        **common(snapshot, tz),
        "weather": {
            **_hours(weather, now, tz),
            **_days(weather, now),
            "class": css,
            "stale_text": stale_text,
            "sunrise_text": f"Sunrise {sunrise.strftime('%H:%M')}" if sunrise else f"Sunrise {DASH}",
            "sunset_text": f"Sunset {sunset.strftime('%H:%M')}" if sunset else f"Sunset {DASH}",
            "soc_at_sunrise_text": f"est. {soc:.0f}%" if soc is not None else DASH,
            "soc_at_sunrise_note_text": SUNRISE_REASONS.get(out.get("soc_at_sunrise_reason") or "", ""),
            "full_by_text": full_text,
        },
    }
