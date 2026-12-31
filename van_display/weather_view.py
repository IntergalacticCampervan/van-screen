"""Weather screen fields: current conditions with a wind dial, a six-hour temperature and
rain chart, the next three days, sunrise and sunset, and the battery outlook.

Layout from the designer's Canter Weather design (docs/design/canter-weather/); the
formatting follows their bind_weather.prepare. Data:
- Current conditions and the forecast: Open-Meteo's model for the van's position (not a
  weather station), CC BY 4.0 (credited on screen). Open-Meteo has no cloud base, so
  BASE AGL is always "—".
- Sunrise and sunset: worked out on the Pi from GPS, so they work offline.
- "At sunrise" and "full by": estimates (outlook.py), always with "est.".

Over an hour old, the forecast is shown with a "STALE" banner over the header, and the
estimates that need it are withheld. The night-time "at sunrise" estimate needs only the
battery, so it stays.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Any, Optional

from .outlook import forecast_hours
from .places import locality
from .view import DASH, MINUS, _ago, _local, _tz, common

HOURS, DAYS = 6, 3
ICONS = {"sun", "rain", "cloud", "broken", "fog", "snow", "clear-night", "none"}

# WMO weather codes (as Open-Meteo reports them) -> (description, day icon, night icon)
CODES: dict[int, tuple[str, str, str]] = {
    0: ("Clear", "sun", "clear-night"), 1: ("Mostly clear", "sun", "clear-night"),
    2: ("Partly cloudy", "broken", "cloud"), 3: ("Overcast", "cloud", "cloud"),
    45: ("Fog", "fog", "fog"), 48: ("Freezing fog", "fog", "fog"),
    51: ("Light drizzle", "rain", "rain"), 53: ("Drizzle", "rain", "rain"), 55: ("Heavy drizzle", "rain", "rain"),
    56: ("Freezing drizzle", "rain", "rain"), 57: ("Freezing drizzle", "rain", "rain"),
    61: ("Light rain", "rain", "rain"), 63: ("Rain", "rain", "rain"), 65: ("Heavy rain", "rain", "rain"),
    66: ("Freezing rain", "rain", "rain"), 67: ("Freezing rain", "rain", "rain"),
    71: ("Light snow", "snow", "snow"), 73: ("Snow", "snow", "snow"), 75: ("Heavy snow", "snow", "snow"),
    77: ("Snow grains", "snow", "snow"),
    80: ("Showers", "rain", "rain"), 81: ("Heavy showers", "rain", "rain"), 82: ("Violent showers", "rain", "rain"),
    85: ("Snow showers", "snow", "snow"), 86: ("Snow showers", "snow", "snow"),
    95: ("Thunderstorm", "rain", "rain"), 96: ("Thunder, hail", "rain", "rain"), 99: ("Thunder, hail", "rain", "rain"),
}

# Short reasons for withheld estimates (the line has room for 19 characters).
REASONS = {
    "no_battery": "No battery data", "no_position": "No position", "learning": "Learning load",
    "driving": "Engine running", "no_capacity": "Battery size unset", "no_panel_size": "Panel size unset",
    "no_forecast": "No forecast",
}


def _valid(n: Any) -> bool:
    return isinstance(n, (int, float)) and not isinstance(n, bool) and isfinite(n)


def _number(n: Any, unit: str) -> str:
    return f"{round(n)}{unit}".replace("-", MINUS) if _valid(n) else DASH


def _fit(text: Optional[str], cap: int) -> str:
    if not text:
        return DASH
    return text if len(text) <= cap else text[:cap - 1] + "…"


def _visibility(m: Any) -> str:
    if not _valid(m):
        return DASH
    if m >= 10000:
        return "10+ km"
    if m >= 5000:
        return f"{m / 1000:.0f} km"
    if m >= 1000:
        return f"{m / 1000:.1f} km"
    return f"{m:.0f} m"


def _current(cur: dict[str, Any]) -> dict[str, Any]:
    desc, day_icon, night_icon = CODES.get(cur.get("weather_code"), (None, "none", "none"))
    temp = _number(cur.get("temperature_2m"), "°")
    speed = cur.get("wind_speed_10m")
    speed = speed if _valid(speed) and 0 <= speed < 999 else None
    gust = cur.get("wind_gusts_10m")
    direction = cur.get("wind_direction_10m")
    pointer = _valid(direction) and 0 <= direction <= 360 and speed is not None and round(speed) != 0
    deg = round(direction) % 360 if pointer else 0
    if pointer:
        from_text = f"{('N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW')[int((deg + 22.5) // 45) % 8]} {deg:03}°"
    else:
        from_text = "CALM" if speed is not None and round(speed) == 0 else DASH
    speed_text = _number(speed, " kt")
    return {
        "icon": (night_icon if cur.get("is_day") == 0 else day_icon) if desc else "none",
        "temp_text": temp,
        "temp_size": 64 if len(temp) <= 3 else 49,
        "condition_text": _fit(desc, 16),
        "from_text": from_text,
        "speed_text": speed_text,
        "wind_size": 39 if len(speed_text) <= 5 else 33,
        "gust_text": "GUST " + (_number(gust, " kt") if _valid(gust) and 0 <= gust < 999 else DASH),
        "wind_opacity": int(pointer),
        "wind_deg": deg,
        "visibility_text": _visibility(cur.get("visibility")),
        "base_text": DASH,  # Open-Meteo has no cloud base
        "dew_text": _number(cur.get("dew_point_2m"), "°C"),
        "pressure_text": _number(cur.get("pressure_msl"), " hPa"),
    }


def _hours(weather: dict[str, Any], now: datetime, tz) -> dict[str, Any]:
    """Six slots for the next six whole hours, whatever the data: a missing hour keeps its
    slot and breaks the temperature line."""
    rows = {t: row for t, row in forecast_hours(weather)}
    first = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    slots = []
    for i in range(HOURS):
        t = first + timedelta(hours=i)
        row = rows.get(t, {})
        slots.append((t, row.get("temperature_2m"), row.get("precipitation_probability")))
    temps = [temp for _, temp, _ in slots if _valid(temp)]
    top = max(temps or [0])
    span = max(4, top - min(temps or [0]))
    out: dict[str, Any] = {}
    path, joined = [], False
    for i, (t, temp, rain) in enumerate(slots):
        y = 230 + round(27 * (top - temp) / span) if _valid(temp) else 244
        if _valid(temp):
            path.append(("L" if joined else "M") + f"{164 + i * 113} {y}")
        joined = _valid(temp)
        known = _valid(rain) and 0 <= rain <= 100
        height = max(2, round(0.43 * rain)) if known and round(rain) > 0 else 0
        out[f"hour_{i + 1}"] = {
            "time_text": t.astimezone(tz).strftime("%H:%M") if rows else DASH,
            "temp_text": _number(temp, "°"),
            "dot_y": y, "dot_r": 5 if _valid(temp) else 0, "label_y": y - 10,
            "rain_y": 332 - height, "rain_height": height, "rain_label_y": 325 - height,
            "rain_text": _number(rain, "%") if known else DASH,
        }
    out["trend_path"] = " ".join(path) or "M0 0"
    return out


def _days(weather: dict[str, Any], now: datetime) -> dict[str, dict[str, str]]:
    daily = weather.get("daily") or {}
    today = (now + timedelta(seconds=weather.get("utc_offset_s") or 0)).date()

    def column(name: str, i: int) -> Any:
        values = daily.get(name) or []
        return values[i] if i < len(values) else None

    days = [(datetime.fromisoformat(stamp).date(), i) for i, stamp in enumerate(daily.get("time") or [])]
    days = [(d, i) for d, i in days if d > today][:DAYS]
    out = {}
    for n in range(DAYS):
        if n < len(days):
            day, i = days[n]
            low, high = column("temperature_2m_min", i), column("temperature_2m_max", i)
            code = column("weather_code", i)
            out[f"day_{n + 1}"] = {
                "name_text": day.strftime("%a").upper(),
                "icon": CODES[code][1] if code in CODES else "none",
                "range_text": f"{_number(low, '')} / {_number(high, '°')}" if _valid(low) and _valid(high) else DASH,
            }
        else:
            out[f"day_{n + 1}"] = {"name_text": DASH, "icon": "none", "range_text": DASH}
    return out


def _outlook_text(out: dict[str, Any], now: datetime, tz, weather_ok: bool) -> tuple[str, str]:
    sunrise, sunset = _local(out.get("sunrise"), tz), _local(out.get("sunset"), tz)
    sun_down = bool(sunrise and sunset and sunrise < sunset)
    soc = out.get("soc_at_sunrise_pct")
    # In daylight the sunrise estimate uses the forecast; at night only the battery.
    soc_text = f"est. {soc:.0f}%" if soc is not None and (weather_ok or sun_down) else DASH
    full = _local(out.get("full_by"), tz)
    reason = out.get("full_by_reason")
    if reason == "full_now":
        full_text = "Full now"
    elif not weather_ok:
        full_text = "Weather stale" if out.get("full_by") or reason == "not_today" else REASONS.get(reason or "", "No forecast")
    elif full is not None:
        full_text = f"est. full by {full.strftime('%H:%M')}"
    elif reason == "not_today":
        full_text = "est. not full tmrw" if sun_down else "est. not full today"
    else:
        full_text = REASONS.get(out.get("soc_at_sunrise_reason") or "", "") if soc is None else ""
        full_text = full_text or REASONS.get(reason or "", DASH)
    return soc_text, full_text


def weather_screen(snapshot: dict[str, Any], *, timezone_name: str = "") -> dict[str, Any]:
    tz = _tz(timezone_name)
    head = common(snapshot, tz)
    source = snapshot["sources"].get("weather") or {"status": "disabled", "data": None, "updated_at": None, "age_s": None}
    weather = source.get("data") or {}
    now = datetime.fromisoformat(snapshot["generated_at"]).astimezone(timezone.utc)
    gps = snapshot["sources"]["gps"]["data"] or {}

    status = ""
    if source["status"] == "waiting":
        status = "No data yet"
    elif source["status"] == "disabled":
        status = "Not set up"
    elif source["status"] == "stale":
        seen = _local(source["updated_at"], tz)
        status = f"STALE {seen.strftime('%H:%M')} ({_ago(source['age_s'])} old)"
    place = None
    if gps.get("fix"):
        place = locality(gps["lat"], gps["lon"])
    elif weather.get("lat") is not None:
        place = locality(weather["lat"], weather["lon"])

    out = snapshot.get("outlook") or {}
    sunrise, sunset = _local(out.get("sunrise"), tz), _local(out.get("sunset"), tz)
    soc_text, full_text = _outlook_text(out, now, tz, weather_ok=not status)
    return {
        **head,
        "weather": {
            "place_text": _fit(place.upper() if place else None, 16),
            "mock_opacity": int(bool(head["mock_text"])),
            **_current(weather.get("current") or {}),
            **_hours(weather, now, tz),
            **_days(weather, now),
            "sunrise_text": sunrise.strftime("%H:%M") if sunrise else DASH,
            "sunset_text": sunset.strftime("%H:%M") if sunset else DASH,
            "soc_at_sunrise_text": soc_text,
            "full_by_text": full_text,
            "status_opacity": int(bool(status)),
            "status_text": f"WEATHER   {status}" + ("   MOCK DATA" if head["mock_text"] else "") if status else "",
        },
    }
