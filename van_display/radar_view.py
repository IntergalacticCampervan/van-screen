"""Radar screen fields: the latest RainViewer frame as a 1-bit overlay, the coastline and
lakes, a few towns for orientation, the van's position, and how old the frame is.

Over 30 minutes old the frame is marked stale; over 3 hours, or with none at all, the
screen switches to "Radar unavailable" with the reason.
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Optional

from .radar_motion import compass
from .mapdata import FRAME
from .places import _load as load_places
from .radar import RadarCache, RadarView, coast_lines
from .trip_view import scale_bar
from .view import _ago, _tz, common, van_fields

STALE_S = 90 * 60  # New Zealand's picture changes about hourly: stale after a missed update
UNAVAILABLE_S = 3 * 3600
TOWNS, TOWN_MIN_POP, TOWN_SPACING_PX = 4, 1000, 90
CHAR_W = 9.6  # 16px JetBrains Mono
# Keep town labels clear of the north arrow, scale bar, credit and van marker.
KEEP_CLEAR = ((16, 67, 64, 112), (16, 336, 184, 398), (300, 67, 504, 90))


@lru_cache(maxsize=1)
def _coast() -> dict[str, list]:
    return coast_lines()


def _path(view: RadarView, lines: list[list[list[float]]]) -> str:
    x0, y0, x1, y1 = FRAME
    out = []
    for line in lines:
        pts = [view.xy(lat, lon) for lat, lon in line]
        if all(x < x0 for x, _ in pts) or all(x > x1 for x, _ in pts) \
                or all(y < y0 for _, y in pts) or all(y > y1 for _, y in pts):
            continue
        parts, last = [], None
        for x, y in pts:
            p = (round(x), round(y))
            if p != last:
                parts.append(f"{'L' if parts else 'M'}{p[0]} {p[1]}")
                last = p
        if len(parts) > 1:
            out.append("".join(parts))
    return "".join(out)


def _clear(x0: float, y0: float, x1: float, y1: float, boxes) -> bool:
    return all(x1 < bx0 or x0 > bx1 or y1 < by0 or y0 > by1 for bx0, by0, bx1, by1 in boxes)


def _towns(view: RadarView, van: tuple[float, float]) -> dict[str, dict[str, Any]]:
    fx0, fy0, fx1, fy1 = FRAME
    chosen: list[dict[str, Any]] = []
    taken = list(KEEP_CLEAR) + [(van[0] - 24, van[1] - 24, van[0] + 24, van[1] + 24)]
    candidates = sorted((p for p in load_places() if p[4] == "place" and p[3] >= TOWN_MIN_POP), key=lambda p: -p[3])
    for name, lat, lon, _, _ in candidates:
        if len(chosen) == TOWNS:
            break
        x, y = view.xy(lat, lon)
        if not (fx0 + 8 < x < fx1 - 8 and fy0 + 8 < y < fy1 - 8):
            continue
        if any((x - c["x"]) ** 2 + (y - c["y"]) ** 2 < TOWN_SPACING_PX ** 2 for c in chosen):
            continue
        width = len(name) * CHAR_W
        lx = x + 12 if x + 12 + width <= fx1 - 4 else x - 12 - width
        label = (lx, y - 12, lx + width, y + 5)
        if not _clear(x - 5, y - 5, x + 5, y + 5, taken) or not _clear(*label, taken):
            continue
        taken += [label, (x - 5, y - 5, x + 5, y + 5)]
        chosen.append({"class": "", "x": round(x), "y": round(y), "label_x": round(lx), "label_y": round(y + 5),
                       "name_text": name})
    empty = {"class": "none", "x": 0, "y": 0, "label_x": 0, "label_y": 0, "name_text": ""}
    return {f"town_{i + 1}": chosen[i] if i < len(chosen) else dict(empty) for i in range(TOWNS)}


def radar_screen(snapshot: dict[str, Any], *, timezone_name: str = "",
                 radar_image: Optional[RadarCache] = None) -> dict[str, Any]:
    tz = _tz(timezone_name)
    source = snapshot["sources"].get("radar") or {"status": "disabled", "data": None, "error": None}
    meta = source.get("data") or {}
    now = datetime.fromisoformat(snapshot["generated_at"]).timestamp()
    gps = snapshot["sources"]["gps"]["data"] or {}
    image = radar_image.data_uri() if radar_image is not None else ""
    # When the picture last changed (RainViewer repeats it between updates), not the
    # newest frame's time: the rain is never shown as newer than it is.
    frame_time = meta.get("data_time") or meta.get("frame_time")
    age = now - frame_time if frame_time else None

    fields: dict[str, Any] = {
        "class": "unavailable", "image_url": "", "frame_time_text": "", "age_text": "", "stale_text": "",
        "unavailable_text": "Radar unavailable", "reason_text": "",
        "coast_path": "", "lakes_path": "", "van_x": 0, "van_y": 0,
        "scale_text": "", "scale_path": "", "credit_text": "",
        "motion_class": "still", "motion_rotate": 0, "motion_text": "",
        **_towns_empty(),
    }
    if not image or age is None or age > UNAVAILABLE_S:
        if age is not None and age > UNAVAILABLE_S:
            fields["reason_text"] = f"Last radar {_ago(age)} old"
        elif not gps.get("fix"):
            fields["reason_text"] = "Waiting for GPS"
        elif source.get("error"):
            fields["reason_text"] = "No internet"
        else:
            fields["reason_text"] = "Waiting for the first frame"
        return {**common(snapshot, tz), "radar": fields, "van": van_fields(snapshot["sources"], tz)}

    view = RadarView(tuple(meta["center"]))
    van = view.xy(gps["lat"], gps["lon"]) if gps.get("fix") else view.xy(*meta["center"])
    van = (min(max(van[0], FRAME[0] + 14), FRAME[2] - 14), min(max(van[1], FRAME[1] + 14), FRAME[3] - 14))
    taken = datetime.fromtimestamp(frame_time, timezone.utc).astimezone(tz)
    scale_text, scale_path = scale_bar(view.m_per_px)
    stale = age > STALE_S
    fields.update({
        "class": "stale" if stale else "",
        "image_url": image,
        "frame_time_text": taken.strftime("%H:%M"),
        "age_text": f"{max(1, round(age / 60))} min old" if age < 5400 else f"{_ago(age)} old",
        "stale_text": f"Radar from {taken.strftime('%H:%M')} ({_ago(age)} old)" if stale else "",
        "unavailable_text": "", "reason_text": "",
        "coast_path": _path(view, _coast()["coast"]),
        "lakes_path": _path(view, _coast()["lakes"]),
        "van_x": round(van[0]), "van_y": round(van[1]),
        "scale_text": scale_text, "scale_path": scale_path,
        "credit_text": "Weather data by RainViewer",
        **_motion(meta.get("motion")),
        **_towns(view, van),
    })
    return {**common(snapshot, tz), "radar": fields, "van": van_fields(snapshot["sources"], tz)}


MOTION_TEXT = {
    "still": "Barely moving",
    "little_rain": "Too little rain",
    "unclear": "No clear movement",
}


def _motion(motion: Optional[dict[str, Any]]) -> dict[str, Any]:
    """The arrow points the way the rain is heading (measured from two radar frames,
    so it's labelled an estimate)."""
    if not motion:
        return {"motion_class": "still", "motion_rotate": 0, "motion_text": ""}
    if motion.get("status") != "ok":
        return {"motion_class": "still", "motion_rotate": 0,
                "motion_text": MOTION_TEXT.get(motion.get("status"), "")}
    return {
        "motion_class": "",
        "motion_rotate": int(motion["bearing_deg"]),
        "motion_text": f"{compass(motion['bearing_deg'])} · est. {motion['speed_kmh']} km/h",
    }


def _towns_empty() -> dict[str, dict[str, Any]]:
    return {f"town_{i + 1}": {"class": "none", "x": 0, "y": 0, "label_x": 0, "label_y": 0, "name_text": ""}
            for i in range(TOWNS)}
