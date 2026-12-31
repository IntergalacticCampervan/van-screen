"""Settings changed from the settings page, kept in var/settings.json.

They override the matching VD_ values from .env, and take effect without a restart.
Only the settings listed in FIELDS can be changed this way; secrets (Victron keys, Wi-Fi)
never pass through here.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Field:
    kind: type
    low: Optional[int] = None
    high: Optional[int] = None


FIELDS: dict[str, Field] = {
    "low_battery_soc": Field(int, 20, 90),
    "refresh_alert_s": Field(int, 60, 3600),
    "refresh_driving_s": Field(int, 60, 3600),
    "refresh_day_s": Field(int, 120, 3600),
    "refresh_night_s": Field(int, 300, 7200),
    "refresh_night_from_hour": Field(int, 18, 23),
    "screen_order": Field(list),  # screen names, button and rotation order
    "rotation_off": Field(list),  # screens left out of timed rotation (buttons still reach them)
    "alert_follow": Field(bool),  # severe weather is followed by Radar and Weather
    "mesh_target": Field(str),
}


class SettingsError(ValueError):
    pass


def validate(changes: dict[str, Any], screens: list[str],
             check_mesh: Callable[[str], Any]) -> dict[str, Any]:
    """Checked, normalised changes, or SettingsError naming the first bad one."""
    clean: dict[str, Any] = {}
    for key, value in changes.items():
        field = FIELDS.get(key)
        if field is None:
            raise SettingsError(f"{key} can't be changed here")
        if field.kind is int:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
                raise SettingsError(f"{key} must be a whole number")
            value = int(value)
            if not field.low <= value <= field.high:
                raise SettingsError(f"{key} must be {field.low}–{field.high}")
        elif field.kind is bool:
            if not isinstance(value, bool):
                raise SettingsError(f"{key} must be true or false")
        elif field.kind is str:
            if not isinstance(value, str) or len(value) > 200:
                raise SettingsError(f"{key} must be text")
            value = value.strip()
            if key == "mesh_target" and value:
                try:
                    check_mesh(value)
                except ValueError as error:
                    raise SettingsError(str(error)) from None
        elif field.kind is list:
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise SettingsError(f"{key} must be a list of screen names")
            unknown = [v for v in value if v not in screens]
            if unknown:
                raise SettingsError(f"no screen called {unknown[0]!r}")
            if len(set(value)) != len(value):
                raise SettingsError(f"{key} lists a screen twice")
            if key == "rotation_off" and "home" in value:
                raise SettingsError("Home is always shown between the others")
        clean[key] = value
    return clean


def load(path: Path) -> dict[str, Any]:
    """Saved overrides; unknown or broken entries are dropped (logged), never fatal."""
    try:
        saved = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        log.warning("ignoring %s: %s", path, error)
        return {}
    if not isinstance(saved, dict):
        return {}
    return {k: v for k, v in saved.items() if k in FIELDS}


def save(path: Path, values: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(values, indent=2, sort_keys=True))
    tmp.replace(path)
