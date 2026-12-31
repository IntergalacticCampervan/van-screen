"""Every screen, in button order, and how the scheduler treats each."""
from __future__ import annotations

from typing import Any, Callable

from .mesh_view import mesh_screen
from .alert_view import low_battery_screen, severe_weather_screen
from .radar_view import radar_screen
from .trip_view import trip_screen
from .view import Screen, _source_enabled, home, starlink_screen
from .weather_view import weather_screen


def _alert_active(name: str) -> Callable[[dict[str, Any]], bool]:
    return lambda snapshot: bool(((snapshot.get("alerts") or {}).get(name) or {}).get("active"))


# Order = button order.
SCREENS: dict[str, Screen] = {
    "home": Screen(home),
    "trip": Screen(trip_screen, available=_source_enabled("gps"), needs=("roads",)),
    "weather": Screen(weather_screen, available=_source_enabled("weather")),
    "radar": Screen(radar_screen, available=_source_enabled("radar"), needs=("radar_image",)),
    "starlink": Screen(starlink_screen, available=_source_enabled("starlink")),
    "mesh": Screen(mesh_screen, available=_source_enabled("mesh"), title="Meshtastic"),
    # Alerts: only available while active, and then they take over.
    "low_battery": Screen(low_battery_screen, rotate=False, alert=True, available=_alert_active("low_battery")),
    "severe_weather": Screen(severe_weather_screen, rotate=False, alert=True, available=_alert_active("severe_weather"),
                             follow=("radar", "weather")),
}
