"""Sunrise and sunset, computed locally (no internet), from the NOAA solar equations.

Accurate to about a minute, which is plenty for a display. Returns aware datetimes.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Optional


def _sun_times_utc(day: date, lat: float, lon: float) -> tuple[Optional[datetime], Optional[datetime]]:
    """(sunrise, sunset) in UTC for ``day``, or None for polar day/night."""
    n = day.timetuple().tm_yday
    gamma = 2 * math.pi / 365 * (n - 1)
    eqtime = 229.18 * (
        0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma)
    )
    zenith = math.radians(90.833)  # includes refraction and the sun's radius
    phi = math.radians(lat)
    cos_ha = math.cos(zenith) / (math.cos(phi) * math.cos(decl)) - math.tan(phi) * math.tan(decl)
    if not -1 <= cos_ha <= 1:
        return None, None
    ha = math.degrees(math.acos(cos_ha))
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    sunrise = midnight + timedelta(minutes=720 - 4 * (lon + ha) - eqtime)
    sunset = midnight + timedelta(minutes=720 - 4 * (lon - ha) - eqtime)
    return sunrise, sunset


def next_sun_events(now: datetime, lat: float, lon: float) -> tuple[Optional[datetime], Optional[datetime]]:
    """The next sunrise and next sunset after ``now`` (aware), in ``now``'s time zone."""
    rise = sett = None
    local_day = now.date()
    for offset in (-1, 0, 1, 2):
        r, s = _sun_times_utc(local_day + timedelta(days=offset), lat, lon)
        if r and r > now and rise is None:
            rise = r
        if s and s > now and sett is None:
            sett = s
    tz = now.tzinfo
    return (rise.astimezone(tz) if rise else None, sett.astimezone(tz) if sett else None)


def is_dark(now: datetime, lat: float, lon: float, margin_min: float = 30) -> Optional[bool]:
    """True between sunset+margin and sunrise-margin. None if it can't be worked out."""
    rise, sett = next_sun_events(now, lat, lon)
    if rise is None or sett is None:
        return None
    # If the next sunrise comes before the next sunset, the sun is down now.
    sun_down = rise < sett
    if sun_down:
        last_sunset = sett - timedelta(days=1)
        return now >= last_sunset + timedelta(minutes=margin_min) and now <= rise - timedelta(minutes=margin_min)
    return False
