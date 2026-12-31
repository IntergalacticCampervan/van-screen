"""Build van_display/data/coast.json: New Zealand's coastline and large lakes, simplified,
from Natural Earth 1:10m (public domain). Drawn under the radar, offline.

    curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_coastline.geojson
    curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_lakes.geojson
    python scripts/build_coast.py ne_10m_coastline.geojson ne_10m_lakes.geojson
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "van_display" / "data" / "coast.json"
BBOX = (-53.0, 165.0, -33.0, 180.0)  # south, west, north, east: NZ and its islands
TOLERANCE_M = 150  # finer than a pixel at the radar's ~440 m per pixel


def _lines(feature: dict) -> list[list[list[float]]]:
    geom = feature["geometry"]
    if geom is None:
        return []
    kind, coords = geom["type"], geom["coordinates"]
    if kind == "LineString":
        return [coords]
    if kind in ("MultiLineString", "Polygon"):
        return list(coords)
    if kind == "MultiPolygon":
        return [ring for poly in coords for ring in poly]
    return []


def _inside(line: list[list[float]]) -> bool:
    s, w, n, e = BBOX
    return any(s <= lat <= n and w <= lon <= e for lon, lat in line)


def _simplify(points: list[tuple[float, float]], tol_m: float) -> list[tuple[float, float]]:
    """Douglas-Peucker on (lat, lon), with distances in metres (local flat approximation)."""
    if len(points) < 3:
        return points
    lat0 = math.radians(points[0][0])
    kx, ky = 111320 * math.cos(lat0), 110540
    xy = [(lon * kx, lat * ky) for lat, lon in points]
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = xy[a], xy[b]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        best, index = 0.0, None
        for i in range(a + 1, b):
            px, py = xy[i]
            if length < 1e-6:  # a closed ring: measure from its start point
                d = math.hypot(px - ax, py - ay)
            else:
                d = abs(dy * (px - ax) - dx * (py - ay)) / length
            if d > best:
                best, index = d, i
        if index is not None and best > tol_m:
            keep[index] = True
            stack += [(a, index), (index, b)]
    return [p for p, k in zip(points, keep) if k]


def main(coast_path: str, lakes_path: str) -> None:
    out = {"source": "Natural Earth 1:10m (public domain). Built by scripts/build_coast.py",
           "coast": [], "lakes": []}
    for key, path in (("coast", coast_path), ("lakes", lakes_path)):
        for feature in json.loads(Path(path).read_text())["features"]:
            for line in _lines(feature):
                if not _inside(line):
                    continue
                pts = _simplify([(lat, lon) for lon, lat in line], TOLERANCE_M)
                if len(pts) >= 2:
                    out[key].append([[round(lat, 4), round(lon, 4)] for lat, lon in pts])
    OUT.write_text(json.dumps(out, separators=(",", ":")))
    print(f"wrote {len(out['coast'])} coast lines, {len(out['lakes'])} lake outlines, "
          f"{OUT.stat().st_size // 1024} KB to {OUT}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
