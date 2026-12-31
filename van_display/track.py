"""van-display's own GPS track, for the Trip screen.

Built from the fixes the GPS collector already polls from Mount Zoom's gps-api (local
HTTP). Kept in van-display's own SQLite file; Mount Zoom's database is never touched.

gps-api gives position and altitude only, so speed, distance and moving time are worked
out from successive fixes. They're estimates, and the screen labels them so.
"""
from __future__ import annotations

import math
import sqlite3
import threading
import time
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, Optional

MIN_MOVE_M = 15         # closer than this to the last stored point: parked (GPS jitter)
PARKED_EVERY_S = 300    # still store a point this often when parked
MAX_SPEED_KMH = 200     # faster than this between fixes: a GPS glitch, skip the point
MOVING_KMH = 5          # segments slower than this don't count as moving
MAX_GAP_S = 600         # longer gaps don't count towards moving time
KEEP_DAYS = 14


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class TrackStore:
    def __init__(self, path: str | Path = ":memory:", clock=time.time):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        self.clock = clock
        self.last_raw: list[tuple[float, float, float]] = []  # last two fixes (ts, lat, lon)
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("CREATE TABLE IF NOT EXISTS points (ts REAL PRIMARY KEY, lat REAL, lon REAL, alt REAL)")

    def _last_stored(self) -> Optional[tuple[float, float, float]]:
        with self.lock:
            return self.db.execute("SELECT ts, lat, lon FROM points ORDER BY ts DESC LIMIT 1").fetchone()

    def add(self, lat: float, lon: float, alt: Optional[float], ts: Optional[float] = None) -> bool:
        """Record a fix. Returns True if it was stored as a track point."""
        ts = self.clock() if ts is None else ts
        last = self._last_stored()
        if last is not None:
            dt = ts - last[0]
            if dt <= 0:
                return False
            moved = haversine_m(last[1], last[2], lat, lon)
            if moved / dt * 3.6 > MAX_SPEED_KMH:
                return False  # glitch
        self.last_raw = (self.last_raw + [(ts, lat, lon)])[-2:]
        if last is not None and moved < MIN_MOVE_M and dt < PARKED_EVERY_S:
            return False
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO points VALUES (?,?,?,?)", (ts, lat, lon, alt))
        return True

    def points_since(self, since: float) -> list[tuple[float, float, float, Optional[float]]]:
        with self.lock:
            return self.db.execute("SELECT ts, lat, lon, alt FROM points WHERE ts >= ? ORDER BY ts", (since,)).fetchall()

    def prune(self) -> None:
        with self.lock:
            self.db.execute("DELETE FROM points WHERE ts < ?", (self.clock() - KEEP_DAYS * 86400,))

    def speed_kmh(self) -> Optional[float]:
        """Estimated speed from the last two fixes, if they're recent and close together."""
        if len(self.last_raw) < 2:
            return None
        (t1, la1, lo1), (t2, la2, lo2) = self.last_raw
        if self.clock() - t2 > 120 or not 0 < t2 - t1 <= 120:
            return None
        kmh = haversine_m(la1, lo1, la2, lo2) / (t2 - t1) * 3.6
        return 0.0 if kmh < MOVING_KMH else round(kmh)

    def today(self, tz: Optional[tzinfo] = None, max_points: int = 400) -> dict[str, Any]:
        """Summary of today's track (since local midnight)."""
        now = datetime.fromtimestamp(self.clock(), tz) if tz else datetime.fromtimestamp(self.clock()).astimezone()
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        pts = self.points_since(midnight.timestamp())
        distance = moving = 0.0
        for (t1, la1, lo1, _), (t2, la2, lo2, _) in zip(pts, pts[1:]):
            d = haversine_m(la1, lo1, la2, lo2)
            distance += d
            dt = t2 - t1
            if dt <= MAX_GAP_S and d / dt * 3.6 >= MOVING_KMH:
                moving += dt
        step = max(1, math.ceil(len(pts) / max_points))
        thinned = pts[::step] + ([pts[-1]] if pts and (len(pts) - 1) % step else [])
        return {
            "points": [[round(la, 6), round(lo, 6), t] for t, la, lo, _ in thinned],
            "distance_km": round(distance / 1000, 1),
            "moving_s": int(moving),
            "speed_kmh": self.speed_kmh(),
            "start_ts": pts[0][0] if pts else None,
            "last_ts": pts[-1][0] if pts else None,
        }


def seed_mock_drive(track: TrackStore, start: tuple[float, float], now: float, tz: Optional[tzinfo] = None) -> None:
    """Mock mode: a plausible drive earlier today, ending at ``start``."""
    import random

    rng = random.Random(3)
    today = datetime.fromtimestamp(now, tz) if tz else datetime.fromtimestamp(now).astimezone()
    t = (today.replace(hour=8, minute=12, second=0, microsecond=0)).timestamp()
    end_t = min(now - 600, (today.replace(hour=11, minute=40)).timestamp())
    if end_t <= t:
        return
    n = int((end_t - t) / 30)
    origin = (start[0] - 0.42, start[1] - 0.55)
    for i in range(n + 1):
        f = i / n
        if (i // 40) % 6 == 5:
            continue  # a stop: no new points
        wiggle = 0.03 * math.sin(f * 9) + rng.uniform(-0.002, 0.002)
        lat = origin[0] + f * (start[0] - origin[0]) + wiggle
        lon = origin[1] + f * (start[1] - origin[1]) - wiggle
        track.add(lat, lon, 700 + 80 * math.sin(i / 25), ts=t + i * 30)
