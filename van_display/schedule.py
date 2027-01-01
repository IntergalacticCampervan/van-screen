"""What the display shows next, and how long it sleeps: priority-based refresh.

The display calls ``GET /api/display?action=…&battery=…`` each time it wakes:

- ``timer`` (scheduled wake) or ``boot``: an active alert takes over, taking turns with
  its follow-on screens (severe weather: then Radar, then Weather), and every loop ends
  on Home. Otherwise Home
  alternates with the next screen in the rotation, so Home is never more than one wake
  away.
- ``next`` / ``prev`` (buttons): step through the available screens.
- ``refresh`` (button): the current screen again.

Sleep length follows priority: alert, driving and "watch closely" (battery nearing the
low alert, a SmartShunt alarm, or a shore charger fault) 5 min; daytime 15 min; night (22:00 until sunrise)
45 min. A low display battery doubles every interval (to at most an hour). The Pi can't wake the display, so a change shows at its
next wake.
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
    night_from_hour: int = 22  # night starts at this local hour and lasts until sunrise
    low_display_battery_v: float = 3.55
    engine_running_v: float = 26.5
    # Watch closely (alert_s) when the house battery is this close to the low alert...
    low_battery_soc: float = 50.0
    watch_margin_pct: float = 5.0
    # From the settings page:
    order: tuple[str, ...] = ()  # button and rotation order; screens not listed keep theirs, after
    rotation_off: frozenset[str] = frozenset()  # not in timed rotation (buttons still reach them)
    alert_follow: bool = True  # alerts take turns with their follow-on screens


@dataclass
class DisplayState:
    current: str = "home"
    rotation_pos: int = -1  # last non-Home screen shown by the rotation
    last_battery_v: Optional[float] = None
    last_seen: Optional[datetime] = None
    history: list[str] = field(default_factory=list)
    pinned: Optional[str] = None  # shown at the next wake, once (from the settings page)
    last_sleep_s: Optional[int] = None


def driving(snapshot: dict[str, Any], engine_running_v: float) -> bool:
    shunt = snapshot["sources"].get("shunt") or {}
    aux = (shunt.get("data") or {}).get("aux") or {}
    if not shunt.get("stale") and aux.get("mode") == "starter_voltage" and aux.get("value") is not None:
        if aux["value"] >= engine_running_v:
            return True
    trip = snapshot.get("trip") or {}
    speed = trip.get("speed_kmh")
    return speed is not None and speed >= 10


def watch_closely(snapshot: dict[str, Any], config: ScheduleConfig) -> Optional[str]:
    """Something may need attention before the next normal wake: the house battery nearing
    the low alert while discharging, any SmartShunt alarm (e.g. a low starter battery), or
    a shore charger fault. The display can't be woken from the Pi, so the only lever is a
    shorter sleep."""
    charger = snapshot["sources"].get("charger") or {}
    if charger.get("status") == "ok" and (charger.get("data") or {}).get("error"):
        return "charger fault"
    shunt = snapshot["sources"].get("shunt") or {}
    data = shunt.get("data") or {}
    if shunt.get("stale") or not data:
        return None
    if data.get("alarm"):
        return "battery alarm"
    soc, current = data.get("soc_pct"), data.get("current_a")
    if soc is not None and current is not None and current < -0.3 \
            and soc <= config.low_battery_soc + config.watch_margin_pct:
        return "battery near low"
    return None


def night(snapshot: dict[str, Any], now: datetime, from_hour: int = 22) -> bool:
    """From ``from_hour`` (22:00) until sunrise, local time. Without a GPS fix to work
    out sunrise, until 06:00."""
    if now.hour >= from_hour:
        return True
    if now.hour >= 12:
        return False
    gps = (snapshot["sources"].get("gps") or {}).get("data") or {}
    if not gps.get("fix"):
        return now.hour < 6
    rise, sett = sun.next_sun_events(now, gps["lat"], gps["lon"])
    return bool(rise and sett and rise < sett)  # morning, before sunrise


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
    names = list(screens)
    rank = {name: i for i, name in enumerate(config.order)}
    names.sort(key=lambda n: (rank.get(n, len(rank)), list(screens).index(n)))
    available = [name for name in names if screens[name].available(snapshot)]
    alerts = [name for name in available if screens[name].alert]
    browsable = [name for name in available if not screens[name].alert] + alerts
    rotation = [name for name in available if screens[name].rotate and name != "home"
                and not screens[name].alert and name not in config.rotation_off]

    if action in ("timer", "boot") and state.pinned is not None:  # a button press keeps it for later
        pinned, state.pinned = state.pinned, None
    else:
        pinned = None
    if pinned in available:
        screen, reason = pinned, "chosen in settings"
    elif action in ("next", "prev") and browsable:
        start = browsable.index(state.current) if state.current in browsable else 0
        screen = browsable[(start + (1 if action == "next" else -1)) % len(browsable)]
        reason = f"button {action}"
    elif action == "refresh" and state.current in available:
        screen, reason = state.current, "button refresh"
    elif alerts:  # each alert, then its follow-on screens; several alerts take turns
        cycle = []
        for name in alerts:
            cycle.append((name, "alert"))
            if config.alert_follow:
                cycle += [(f, f"after {name}") for f in screens[name].follow
                          if f in available and f not in [c for c, _ in cycle]]
        if "home" in available:  # every loop ends on the van
            cycle.append(("home", "alert loop"))
        names = [c for c, _ in cycle]
        nxt = (names.index(state.current) + 1) % len(cycle) if state.current in names else 0
        screen, reason = cycle[nxt]
    elif state.current == "home" and rotation and action == "timer":
        state.rotation_pos = (state.rotation_pos + 1) % len(rotation)
        screen, reason = rotation[state.rotation_pos], "rotation"
    else:
        screen, reason = "home", "home"

    if alerts:
        sleep_s, why = config.alert_s, "alert active"
    elif driving(snapshot, config.engine_running_v):
        sleep_s, why = config.driving_s, "driving"
    elif (watch := watch_closely(snapshot, config)) is not None:
        sleep_s, why = config.alert_s, watch
    elif night(snapshot, now, config.night_from_hour):
        sleep_s, why = config.night_s, "night"
    else:
        sleep_s, why = config.day_s, "day"
    if battery_v is not None and 2.5 < battery_v < config.low_display_battery_v:
        sleep_s, why = min(sleep_s * 2, 3600), why + ", display battery low"

    state.current = screen
    state.last_sleep_s = sleep_s
    state.last_battery_v = battery_v
    state.last_seen = now
    state.history = (state.history + [screen])[-20:]
    return {"screen": screen, "url": f"/screen/{screen}.png?depth=1", "sleep_s": sleep_s, "reason": f"{reason}; {why}"}
