"""Severe weather warnings from MetService's public CAP feed (CC BY 4.0), for the van's
position.

Every 10 minutes: read the RSS list of current alerts, fetch each new alert's CAP XML
once, and keep those whose area polygon contains the van. Only orange and red warnings
take over the display; yellow watches and advisories are kept but don't.

Everything fetched is saved to var/warnings.json. Offline, saved warnings keep counting
until they expire, re-checked against the van's position.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import httpx

from ..state import StateStore

log = logging.getLogger(__name__)

FEED_URL = "https://alerts.metservice.com/cap/rss"
NS = {"cap": "urn:oasis:names:tc:emergency:cap:1.2"}
TAKEOVER = ("Orange", "Red")


def parse_rss(text: str) -> list[tuple[str, str]]:
    """-> [(guid, CAP XML link)]"""
    root = ET.fromstring(text)
    items = []
    for item in root.iter("item"):
        guid, link = item.findtext("guid"), item.findtext("link")
        if guid and link:
            items.append((guid.strip(), link.strip()))
    return items


def _polygon(text: str) -> list[list[float]]:
    points = []
    for pair in text.split():
        lat, lon = pair.split(",")
        points.append([float(lat), float(lon)])
    return points


def parse_cap(text: str) -> Optional[dict[str, Any]]:
    """CAP 1.2 alert -> the fields we use, or None for a cancellation / no info."""
    root = ET.fromstring(text)
    if root.findtext("cap:msgType", namespaces=NS) == "Cancel" or root.findtext("cap:status", namespaces=NS) != "Actual":
        return None
    info = root.find("cap:info", NS)
    if info is None:
        return None
    params = {p.findtext("cap:valueName", namespaces=NS): p.findtext("cap:value", namespaces=NS)
              for p in info.findall("cap:parameter", NS)}
    areas = []
    for area in info.findall("cap:area", NS):
        polygons = [_polygon(p.text) for p in area.findall("cap:polygon", NS) if p.text]
        areas.append({"desc": area.findtext("cap:areaDesc", default="", namespaces=NS).strip(), "polygons": polygons})
    return {
        "id": root.findtext("cap:identifier", namespaces=NS),
        "sent": root.findtext("cap:sent", namespaces=NS),
        "event": info.findtext("cap:event", default="", namespaces=NS).strip(),
        "headline": info.findtext("cap:headline", default="", namespaces=NS).strip(),
        "severity": info.findtext("cap:severity", default="", namespaces=NS),
        "onset": info.findtext("cap:onset", namespaces=NS),
        "expires": info.findtext("cap:expires", namespaces=NS),
        "colour": params.get("ColourCode") or "",
        "areas": areas,
    }


def inside(lat: float, lon: float, polygon: list[list[float]]) -> bool:
    """Ray casting; polygons are small enough to treat lat/lon as flat."""
    hit = False
    j = len(polygon) - 1
    for i in range(len(polygon)):
        (yi, xi), (yj, xj) = polygon[i], polygon[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def _ts(iso: Optional[str]) -> Optional[float]:
    return datetime.fromisoformat(iso).timestamp() if iso else None


def covering(warnings: list[dict[str, Any]], lat: float, lon: float, now: float) -> list[dict[str, Any]]:
    """Unexpired warnings whose area contains the van, without their polygons."""
    out = []
    for w in warnings:
        expires = _ts(w.get("expires"))
        if expires is not None and expires <= now:
            continue
        for area in w["areas"]:
            if any(inside(lat, lon, poly) for poly in area["polygons"]):
                out.append({k: v for k, v in w.items() if k != "areas"} | {"area": area["desc"],
                                                                            "takeover": w["colour"] in TAKEOVER})
                break
    return out


def _position(store: StateStore) -> Optional[tuple[float, float]]:
    gps = store.sources.get("gps")
    if gps is not None and gps.data and gps.data.get("fix"):
        return gps.data["lat"], gps.data["lon"]
    return None


async def run_warnings(store: StateStore, cache_path: Path, poll_s: float = 600) -> None:
    try:
        saved = json.loads(cache_path.read_text())
        known: dict[str, Optional[dict]] = saved["alerts"]
        fetched_at: Optional[float] = saved["fetched_at"]
    except (OSError, ValueError, KeyError):
        known, fetched_at = {}, None
    restored = False
    async with httpx.AsyncClient(timeout=30.0, headers={"User-Agent": "van-display"}) as client:
        while True:
            position = _position(store)
            if position is None:
                await asyncio.sleep(60)
                continue
            if not restored and fetched_at is not None:  # offline start: last known warnings
                alerts = [a for a in known.values() if a]
                store.restore("warnings", {"warnings": covering(alerts, *position, time.time())}, fetched_at)
                restored = True
            try:
                response = await client.get(FEED_URL)
                response.raise_for_status()
                items = parse_rss(response.text)
                current: dict[str, Optional[dict]] = {}
                for guid, link in items:
                    if guid in known:
                        current[guid] = known[guid]
                        continue
                    cap = await client.get(link)
                    cap.raise_for_status()
                    current[guid] = parse_cap(cap.text)
                known, fetched_at = current, time.time()
                tmp = cache_path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"fetched_at": fetched_at, "alerts": known}))
                tmp.replace(cache_path)
                alerts = [a for a in known.values() if a]
                store.update("warnings", {"warnings": covering(alerts, *position, time.time()),
                                          "in_force_nz": len(alerts)})
            except (httpx.HTTPError, ET.ParseError, ValueError, KeyError) as error:
                store.fail("warnings", f"{type(error).__name__}: {error}")
            await asyncio.sleep(poll_s)
