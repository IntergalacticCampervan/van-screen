"""Which alert screens are active. They take over the display while active.

- Low battery: the house battery's SoC at or under VD_LOW_BATTERY_SOC (50%: AGM
  batteries wear quickly below half), or a SmartShunt low-voltage / low-SoC alarm. Not
  while it's charging (over 1 A in). Once on, it stays on until the SoC is 3% above the
  threshold, so it doesn't flicker around 50%. Readings over an hour old don't count.
- Severe weather: an orange or red MetService warning whose area contains the van, from
  when it's issued until it expires.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from .state import SourceState

HOUSE_ALARMS = ("low_voltage", "low_soc")
CHARGING_A = 1.0
CLEAR_MARGIN_PCT = 3.0
MAX_AGE_S = 3600
COLOUR_RANK = {"Red": 0, "Orange": 1}


class Alerts:
    def __init__(self, low_soc_pct: float = 50.0):
        self.low_soc_pct = low_soc_pct
        self.low_battery_on = False

    def low_battery(self, shunt: Optional[SourceState], now: float) -> dict[str, Any]:
        off = {"active": False, "reason": None}
        if shunt is None or not shunt.enabled or not shunt.data or shunt.updated_at is None \
                or now - shunt.updated_at > MAX_AGE_S:
            self.low_battery_on = False
            return off
        soc, current, alarm = shunt.data.get("soc_pct"), shunt.data.get("current_a"), shunt.data.get("alarm")
        charging = current is not None and current > CHARGING_A
        limit = self.low_soc_pct + (CLEAR_MARGIN_PCT if self.low_battery_on else 0)
        low = soc is not None and (soc < limit if self.low_battery_on else soc <= limit)
        if alarm in HOUSE_ALARMS:
            reason = alarm
        elif low and not charging:
            reason = "low_soc"
        else:
            reason = None
        self.low_battery_on = reason is not None
        return {"active": self.low_battery_on, "reason": reason}

    @staticmethod
    def severe_weather(warnings: Optional[SourceState], now: float) -> dict[str, Any]:
        found = []
        if warnings is not None and warnings.enabled and warnings.data:
            for w in warnings.data.get("warnings") or []:
                expires = datetime.fromisoformat(w["expires"]).timestamp() if w.get("expires") else None
                if w.get("takeover") and (expires is None or expires > now):
                    found.append(w)
        found.sort(key=lambda w: (COLOUR_RANK.get(w.get("colour"), 9), w.get("onset") or ""))
        return {"active": bool(found), "warning": found[0] if found else None, "more": max(0, len(found) - 1)}

    def evaluate(self, sources: dict[str, SourceState], now: float) -> dict[str, Any]:
        return {
            "low_battery": self.low_battery(sources.get("shunt"), now),
            "severe_weather": self.severe_weather(sources.get("warnings"), now),
        }
