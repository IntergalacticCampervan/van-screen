"""Trip screen fields: today's track projected into the plot, plus distance and speed.

Speed, distance and moving time come from successive GPS fixes (gps-api has no speed),
so they're estimates and carry "est.".
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from .mapdata import BOX, MapView, RoadCache, road_paths  # noqa: F401 (BOX: tests)
from .view import DASH, _duration, _local, _tz, common, van_fields

SCALE_X0, SCALE_MAX_PX = 31, 140
NICE_KM = (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500)
GAP_S = 600  # a longer gap between points starts a new line
OSM_CREDIT = "© OpenStreetMap contributors"


def project(points: list[list[float]]) -> tuple[list[tuple[float, float]], float]:
    """lat/lon -> canvas x/y (north up, one scale for both axes). Returns (xy, metres per px)."""
    view = MapView(points)
    return [view.xy(p[0], p[1]) for p in points], view.m_per_px


def scale_bar(m_per_px: float) -> tuple[str, str]:
    """Pick a round distance whose bar fits; -> (label, SVG path)."""
    km = NICE_KM[0]
    for candidate in NICE_KM:
        if candidate * 1000 / m_per_px <= SCALE_MAX_PX:
            km = candidate
    px = round(km * 1000 / m_per_px)
    label = f"{km:g} km" if km >= 1 else f"{int(km * 1000)} m"
    return label, f"M{SCALE_X0} 364V374H{SCALE_X0 + px}V364"


def _clamp(v: float, lo: float, hi: float) -> int:
    return int(round(min(max(v, lo), hi)))


LABEL_W, LABEL_H = 52, 17  # "08:12" at 17px


def _label(name: str, x: float, y: float, *, prefer_below: bool) -> dict[str, int]:
    """Put a time label beside its marker: right of it if there's room, else left;
    below or above as preferred, flipping when that side would leave the frame."""
    lx = x + 16 if x + 16 + LABEL_W <= 500 else x - 16 - LABEL_W
    below, above = y + 16 + LABEL_H, y - 16
    if prefer_below:
        ly = below if below <= 395 else above
    else:
        ly = above if above - LABEL_H >= 68 else below
    return {f"{name}_x": _clamp(lx, 18, 500 - LABEL_W), f"{name}_y": _clamp(ly, 68 + LABEL_H, 395)}


def trip_screen(snapshot: dict[str, Any], *, timezone_name: str = "", roads: Optional[RoadCache] = None) -> dict[str, Any]:
    tz = _tz(timezone_name)
    trip = snapshot.get("trip") or {}
    points = trip.get("points") or []

    def clock(ts: Optional[float]) -> str:
        if ts is None:
            return ""
        t = datetime.fromtimestamp(ts, tz) if tz else datetime.fromtimestamp(ts).astimezone()
        return t.strftime("%H:%M")

    fields: dict[str, Any] = {
        "track_path": "",
        "start_x": 0, "start_y": 0, "end_x": 0, "end_y": 0,
        "start_label_x": 0, "start_label_y": 0, "end_label_x": 0, "end_label_y": 0,
        "start_text": "", "fix_time_text": "",
        "scale_text": "", "scale_path": "",
        "class": "empty",
        "empty_text": "No driving logged today",
        "main_roads_path": "", "roads_path": "", "streets_path": "",
        "map_credit_text": "",
    }
    if points:
        view = MapView(points)
        xy, m_per_px = [view.xy(p[0], p[1]) for p in points], view.m_per_px
        ways = roads.roads(view) if roads is not None else []
        if ways:
            paths = road_paths(view, ways)
            fields.update({
                "main_roads_path": paths[0], "roads_path": paths[1], "streets_path": paths[2],
                "map_credit_text": OSM_CREDIT,
            })
        parts = []
        for i, ((x, y), p) in enumerate(zip(xy, points)):
            new_line = i == 0 or p[2] - points[i - 1][2] > GAP_S
            parts.append(f"{'M' if new_line else 'L'}{x:.0f} {y:.0f}")
        (sx, sy), (ex, ey) = xy[0], xy[-1]
        scale_text, scale_path = scale_bar(m_per_px)
        fields.update({
            "track_path": " ".join(parts),
            "start_x": round(sx), "start_y": round(sy), "end_x": round(ex), "end_y": round(ey),
            **_label("start_label", sx, sy, prefer_below=True),
            **_label("end_label", ex, ey, prefer_below=False),
            "start_text": clock(trip.get("start_ts")),
            "fix_time_text": clock(trip.get("last_ts")),
            "scale_text": scale_text, "scale_path": scale_path,
            "class": "",
            "empty_text": "",
        })

    speed = trip.get("speed_kmh")
    distance = trip.get("distance_km")
    moving = trip.get("moving_s")
    fields.update({
        "distance_text": f"est. {distance:.1f} km" if distance is not None else DASH,
        "speed_text": DASH if speed is None else ("Parked" if speed == 0 else f"est. {speed:.0f} km/h"),
        "moving_text": f"est. {_duration(moving // 60)}" if moving is not None else DASH,
    })
    return {**common(snapshot, tz), "trip": fields, "van": van_fields(snapshot["sources"], tz)}
