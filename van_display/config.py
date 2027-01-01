"""Settings, read from environment variables (prefix VD_) and .env."""
from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="VD_", extra="ignore")

    mode: Literal["mock", "live"] = "mock"
    mock_scenario: Literal["auto", "day", "night", "driving", "low", "storm", "shore", "failing"] = "auto"

    host: str = "0.0.0.0"
    port: int = 8090
    timezone: str = ""

    # Victron Instant Readout
    shunt_mac: str = ""
    shunt_key: str = ""
    mppt_mac: str = ""
    mppt_key: str = ""
    # Shore charger (Victron Blue Smart IP22/IP65/IP67). Silent when unplugged: it runs on mains.
    charger_mac: str = ""
    charger_key: str = ""

    # Mount Zoom, local HTTP only
    gps_url: str = "http://127.0.0.1:5000/gps/location"
    gps_poll_s: float = 30
    camera_url: str = "http://127.0.0.1:8080/?action=snapshot"
    tunnel_ready_url: str = "http://127.0.0.1:20241/ready"
    stream_poll_s: float = 60

    # Starlink dish local gRPC API. Empty to disable.
    starlink_target: str = "192.168.100.1:9200"
    starlink_poll_s: float = 30

    # Meshtastic node: tcp:<host> (port 4403) or serial:/dev/serial/by-id/<...>. Empty to disable.
    # Never auto-detected: the GPS is a serial device too.
    mesh_target: str = ""

    # Forecast from Open-Meteo (needs internet; the last one is kept for offline use)
    weather_enabled: bool = True
    weather_poll_s: float = 1800
    weather_warning_poll_s: float = 600  # while a severe weather warning is showing

    # Alerts that take over the display
    low_battery_soc: float = 50  # house battery SoC (%) at or under which to warn. AGM: 50
    warnings_enabled: bool = True  # MetService severe weather warnings (needs internet)
    warnings_poll_s: float = 600

    # Rain radar from RainViewer (needs internet)
    radar_enabled: bool = True
    radar_poll_s: float = 300

    # Roads under the Trip map, from OpenStreetMap (needs internet; kept for offline use)
    map_enabled: bool = True

    # Battery outlook estimates (Weather screen)
    battery_ah: float = 0  # house battery capacity; 0 = work it out from the SmartShunt
    solar_wp: float = 0  # total panel watts (peak); 0 = no "full by" estimate
    solar_tilt: float = 0  # panel tilt in degrees; 0 = flat on the roof
    solar_azimuth: float = 180  # Open-Meteo convention: 0 = facing south, 180 = north
    solar_derate: float = 0.75  # real output vs rated: heat, dirt, wiring
    solar_max_a: float = 20  # the controller's maximum charge current (MPPT 100/20: 20 A)

    # A source is stale when its newest reading is older than this
    victron_stale_s: float = 60
    gps_stale_s: float = 120
    stream_stale_s: float = 180
    starlink_stale_s: float = 120
    weather_stale_s: float = 3600  # current conditions: over an hour old is stale
    radar_stale_s: float = 1800
    warnings_stale_s: float = 1800
    mesh_stale_s: float = 90  # the node's link, not the last message

    # Alternator estimate
    engine_running_v: float = 26.5  # 24 V chassis; 13.2 for a 12 V one
    alt_min_current_a: float = 0.5
    alt_max_skew_s: float = 10

    # Display refresh (seconds), by priority
    refresh_alert_s: int = 300
    refresh_driving_s: int = 300
    refresh_day_s: int = 900
    refresh_night_s: int = 2700
    refresh_night_from_hour: int = 22  # night (slower refresh) runs from this hour to sunrise

    # Rendering
    render: bool = True
    renderer: Literal["playwright", "cli"] = "playwright"
    chromium_path: str = ""
    render_min_interval_s: float = 300
    render_startup_delay_s: float = 10
    # Hold Chromium open between renders: faster, but ~300 MB resident on the Pi.
    keep_browser_open: bool = False
    # 1-bit image: pixels darker than this (0-255) become black. Higher = bolder text.
    mono_threshold: int = 192
    output_dir: Path = Path("var/screens")

    def victron_devices(self) -> dict[str, tuple[str, str]]:
        """MAC -> (source name, key) for each configured Victron device."""
        devices = {}
        if self.shunt_mac and self.shunt_key:
            devices[self.shunt_mac] = ("shunt", self.shunt_key)
        if self.mppt_mac and self.mppt_key:
            devices[self.mppt_mac] = ("mppt", self.mppt_key)
        if self.charger_mac and self.charger_key:
            devices[self.charger_mac] = ("charger", self.charger_key)
        return devices

    def stale_after(self) -> dict[str, float]:
        return {
            "shunt": self.victron_stale_s,
            "mppt": self.victron_stale_s,
            "charger": self.victron_stale_s,  # unheard = unplugged (or out of range)
            "gps": self.gps_stale_s,
            "stream": self.stream_stale_s,
            "starlink": self.starlink_stale_s,
            "weather": self.weather_stale_s,
            "radar": self.radar_stale_s,
            "warnings": self.warnings_stale_s,
            "mesh": self.mesh_stale_s,
        }

    def chromium_executable(self) -> Optional[str]:
        return self.chromium_path or None
