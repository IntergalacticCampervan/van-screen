"""GPS position from Mount Zoom's gps-api (local HTTP, read-only).

``GET /gps/location`` returns {"lat", "lon", "alt"} and nothing else: no fix time, fix
mode, speed or heading. With no fix, lat/lon are null. A receiver that has lost its fix
can also report 0,0, which we treat as no fix too.
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import httpx

from ..state import StateStore


def parse_location(body: dict[str, Any]) -> dict[str, Any]:
    lat: Optional[float] = body.get("lat")
    lon: Optional[float] = body.get("lon")
    alt: Optional[float] = body.get("alt")
    fix = lat is not None and lon is not None and not (abs(lat) < 1 and abs(lon) < 1)
    return {
        "fix": fix,
        "lat": round(lat, 6) if fix else None,
        "lon": round(lon, 6) if fix else None,
        "alt_m": round(alt, 1) if fix and alt is not None else None,
    }


async def run_gps(store: StateStore, url: str, poll_s: float, track=None) -> None:
    polls = 0
    async with httpx.AsyncClient(timeout=5.0) as client:
        while True:
            try:
                response = await client.get(url)
                response.raise_for_status()
                fix = parse_location(response.json())
                store.update("gps", fix)
                if track is not None and fix["fix"]:
                    track.add(fix["lat"], fix["lon"], fix["alt_m"])
                    polls += 1
                    if polls % 1000 == 0:
                        track.prune()
            except (httpx.HTTPError, ValueError) as error:
                store.fail("gps", f"{type(error).__name__}: {error}")
            await asyncio.sleep(poll_s)
