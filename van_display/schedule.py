"""What the display shows next, and how long it sleeps: priority-based refresh.

The display calls ``GET /api/display?action=…&battery=…`` each time it wakes:

- ``timer`` (scheduled wake) or ``boot``: an active alert takes over. Otherwise Home
  alternates with the next screen in the rotation, so Home is never more than one wake
  away.
- ``next`` / ``prev`` (buttons): step through the available screens.
- ``refresh`` (button): the current screen again.

Sleep length follows priority: alert < driving < daytime < night. A low display battery
stretches every interval.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from . import sun


@dataclass
class ScheduleConfig:
    alert_s: int = 300
    driving_s: int = 300
    day_s: int = 900
    night_s: int = 2700
    low_display_battery_v: float = 3.55
    engine_running_v: float = 26.5


@dataclass
class DisplayState:
    current: str = "home"
    rotation_pos: int = -1  # last non-Home screen shown by the rotation
    last_battery_v: Optional[float] = None
    last_seen: Optional[datetime] = None
    history: list[str] = field(default_factory=list)


def driving(snapshot: dict[str, Any], engine_running_v: float) -> bool:
    shunt = snapshot["sources"].get("shunt") or {}
    aux = (shunt.get("data") or {}).get("aux") or {}
    if not shunt.get("stale") and aux.get("mode") == "starter_voltage" and aux.get("value") is not None:
        if aux["value"] >= engine_running_v:
            return True
    trip = snapshot.get("trip") or {}
    speed = trip.get("speed_kmh")
    return speed is not None and speed >= 10


def dark(snapshot: dict[str, Any], now: datetime) -> bool:
    gps = (snapshot["sources"].get("gps") or {}).get("data") or {}
    if not gps.get("fix"):
        return False  # unknown: treat as day (refresh more, not less)
    return bool(sun.is_dark(now, gps["lat"], gps["lon"]))


def decide(
    snapshot: dict[str, Any],
    screens: dict[str, Any],
    state: DisplayState,
    *,
    action: str,
    now: datetime,
    battery_v: Optional[float],
    config: ScheduleConfig,
) -> dict[str, Any]:
    """Return {"screen", "url", "sleep_s", "reason"} and update ``state``."""
    available = [name for name, s in screens.items() if s.available(snapshot)]
    alerts = [name for name in available if screens[name].alert]
    browsable = [name for name in available if not screens[name].alert] + alerts
    rotation = [name for name in available if screens[name].rotate and name != "home" and not screens[name].alert]

    if action in ("next", "prev") and browsable:
        start = browsable.index(state.current) if state.current in browsable else 0
        screen = browsable[(start + (1 if action == "next" else -1)) % len(browsable)]
        reason = f"button {action}"
    elif action == "refresh" and state.current in available:
        screen, reason = state.current, "button refresh"
    elif alerts:  # several at once: take turns
        nxt = (alerts.index(state.current) + 1) % len(alerts) if state.current in alerts else 0
        screen, reason = alerts[nxt], "alert"
    elif state.current == "home" and rotation and action == "timer":
        state.rotation_pos = (state.rotation_pos + 1) % len(rotation)
        screen, reason = rotation[state.rotation_pos], "rotation"
    else:
        screen, reason = "home", "home"

    if alerts:
        sleep_s, why = config.alert_s, "alert active"
    elif driving(snapshot, config.engine_running_v):
        sleep_s, why = config.driving_s, "driving"
    elif dark(snapshot, now):
        sleep_s, why = config.night_s, "night"
    else:
        sleep_s, why = config.day_s, "day"
    if battery_v is not None and 2.5 < battery_v < config.low_display_battery_v:
        sleep_s, why = min(sleep_s * 2, 3600), why + ", display battery low"

    state.current = screen
    state.last_battery_v = battery_v
    state.last_seen = now
    state.history = (state.history + [screen])[-20:]
    return {"screen": screen, "url": f"/screen/{screen}.png?depth=1", "sleep_s": sleep_s, "reason": f"{reason}; {why}"}
