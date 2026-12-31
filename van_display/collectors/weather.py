"""Forecast from Open-Meteo (needs internet), cached on disk for offline use.

Every 30 minutes, for the van's last GPS fix. The last good forecast is saved to
var/weather.json and restored at startup with its original time, so offline the Weather
screen keeps showing it, marked with its age.

Open-Meteo: free for non-commercial use, data CC BY 4.0 (attribution on screen).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from ..state import StateStore

log = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
HOURLY = "temperature_2m,precipitation_probability,weather_code,global_tilted_irradiance,wind_gusts_10m"
DAILY = "temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max"
# Current conditions: Open-Meteo's model values for the van's position (not a station).
CURRENT = ("temperature_2m,weather_code,is_day,wind_speed_10m,wind_direction_10m,wind_gusts_10m,"
           "dew_point_2m,pressure_msl,visibility")


def last_position(store: StateStore) -> Optional[tuple[float, float]]:
    gps = store.sources.get("gps")
    if gps is not None and gps.data and gps.data.get("fix"):
        return gps.data["lat"], gps.data["lon"]
    return None


def load_cache(store: StateStore, path: Path) -> None:
    try:
        saved = json.loads(path.read_text())
        store.restore("weather", saved["data"], saved["fetched_at"])
    except (OSError, ValueError, KeyError):
        pass


async def fetch(client: httpx.AsyncClient, lat: float, lon: float, tilt: float, azimuth: float) -> dict[str, Any]:
    response = await client.get(URL, params={
        "latitude": round(lat, 3), "longitude": round(lon, 3),
        "hourly": HOURLY, "daily": DAILY, "current": CURRENT, "wind_speed_unit": "kn",
        "timezone": "auto", "forecast_days": 4,
        "tilt": tilt, "azimuth": azimuth,
    })
    response.raise_for_status()
    body = response.json()
    return {
        "lat": body.get("latitude"), "lon": body.get("longitude"),
        "utc_offset_s": body.get("utc_offset_seconds"),
        "hourly": body["hourly"], "daily": body["daily"], "current": body.get("current") or {},
    }


async def run_weather(store: StateStore, cache_path: Path, poll_s: float = 1800,
                      tilt: float = 0, azimuth: float = 180, *,
                      urgent: Callable[[], bool] = lambda: False, urgent_poll_s: float = 600,
                      clock: Callable[[], float] = time.monotonic) -> None:
    """Fetch every ``poll_s``; every ``urgent_poll_s`` while ``urgent()`` (a severe weather
    warning is up), checked each minute so a new warning brings a fresh forecast promptly."""
    load_cache(store, cache_path)
    async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "van-display"}) as client:
        while True:
            position = last_position(store)
            if position is None:
                await asyncio.sleep(60)  # wait for a first GPS fix
                continue
            try:
                data = await fetch(client, *position, tilt, azimuth)
                store.update("weather", data)
                tmp = cache_path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"fetched_at": time.time(), "data": data}))
                tmp.replace(cache_path)
            except (httpx.HTTPError, ValueError, KeyError) as error:
                store.fail("weather", f"{type(error).__name__}: {error}")
            fetched = clock()
            while clock() - fetched < (urgent_poll_s if urgent() else poll_s):
                await asyncio.sleep(min(60, poll_s))


def mock_forecast(now: float, lat: float, lon: float) -> dict[str, Any]:
    """A plausible four-day forecast in Open-Meteo's shape, for mock mode."""
    import math
    from datetime import datetime, timedelta

    local = datetime.fromtimestamp(now).astimezone()
    offset = int(local.utcoffset().total_seconds())
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    times, temps, rain, codes, gti, gusts = [], [], [], [], [], []
    for h in range(96):
        t = midnight + timedelta(hours=h)
        day, hour = divmod(h, 24)
        sun = max(0.0, math.sin(math.pi * (hour - 6) / 15)) if 6 <= hour <= 21 else 0.0
        cloud = (0.35, 0.9, 0.55, 0.15)[day]
        times.append(t.strftime("%Y-%m-%dT%H:%M"))
        temps.append(round(9 + 9 * sun - 2 * cloud, 1))
        rain.append(int(min(100, 100 * cloud * (0.6 + 0.4 * math.sin(h / 3)))))
        codes.append((2, 63, 3, 0)[day])
        gti.append(round(950 * sun * (1 - 0.75 * cloud)))
        gusts.append(round(18 + 20 * cloud))
    dates = [(midnight + timedelta(days=d)).strftime("%Y-%m-%d") for d in range(4)]
    hour = int((now - midnight.replace(tzinfo=local.tzinfo).timestamp()) // 3600)
    return {
        "lat": lat, "lon": lon, "utc_offset_s": offset,
        "current": {
            "time": times[hour], "temperature_2m": temps[hour], "weather_code": codes[hour],
            "is_day": int(6 <= hour % 24 <= 21), "wind_speed_10m": 14.0, "wind_direction_10m": 310,
            "wind_gusts_10m": 23.0, "dew_point_2m": round(temps[hour] - 5, 1), "pressure_msl": 1016.2,
            "visibility": 24140.0,
        },
        "hourly": {
            "time": times, "temperature_2m": temps, "precipitation_probability": rain,
            "weather_code": codes, "global_tilted_irradiance": gti, "wind_gusts_10m": gusts,
        },
        "daily": {
            "time": dates,
            "temperature_2m_max": [max(temps[d * 24:(d + 1) * 24]) for d in range(4)],
            "temperature_2m_min": [min(temps[d * 24:(d + 1) * 24]) for d in range(4)],
            "weather_code": [(2, 63, 3, 0)[d] for d in range(4)],
            "precipitation_probability_max": [max(rain[d * 24:(d + 1) * 24]) for d in range(4)],
        },
    }
