"""Running averages of live readings, for estimates that need more than one sample."""
from __future__ import annotations

import math
from typing import Optional


class Ema:
    """Exponential moving average with a time constant, tolerant of uneven sampling."""

    def __init__(self, tau_s: float):
        self.tau_s = tau_s
        self.value: Optional[float] = None
        self.last_ts: Optional[float] = None
        self.span_s = 0.0  # how much history the average covers

    def update(self, x: float, ts: float) -> None:
        if self.value is None or self.last_ts is None or ts - self.last_ts > 3 * self.tau_s:
            self.value, self.span_s = x, 0.0  # first sample, or after a long gap
        else:
            dt = max(0.0, ts - self.last_ts)
            k = 1 - math.exp(-dt / self.tau_s)
            self.value += k * (x - self.value)
            self.span_s += dt
        self.last_ts = ts


class BatteryHistory:
    """30-minute average of the shunt's battery current (negative = discharging)."""

    def __init__(self, tau_s: float = 1800):
        self.current = Ema(tau_s)

    def listener(self, name: str, data: dict, ts: float) -> None:
        if name == "shunt" and data.get("current_a") is not None:
            self.current.update(data["current_a"], ts)

    def summary(self) -> dict:
        return {
            "avg_current_a": round(self.current.value, 2) if self.current.value is not None else None,
            "avg_span_s": int(self.current.span_s),
        }
