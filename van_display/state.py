"""Shared state: the latest reading from each source, with staleness.

Collectors call ``update`` with fresh data or ``fail`` with an error. A failure keeps the
last good data (so screens can still show it, marked stale) and records the error.
A source is stale when it has never reported, or its newest reading is older than its
``stale_after_s``.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from . import estimates

SCHEMA_VERSION = 1


def iso(epoch: Optional[float]) -> Optional[str]:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass
class SourceState:
    name: str
    stale_after_s: float
    enabled: bool = True
    data: Optional[dict[str, Any]] = None
    updated_at: Optional[float] = None  # when the newest good reading arrived
    error: Optional[str] = None
    error_at: Optional[float] = None

    def is_stale(self, now: float) -> bool:
        if self.updated_at is None:
            return True
        return now - self.updated_at > self.stale_after_s

    def status(self, now: float) -> str:
        if not self.enabled:
            return "disabled"
        if self.updated_at is None:
            return "waiting"
        return "stale" if self.is_stale(now) else "ok"

    def snapshot(self, now: float) -> dict[str, Any]:
        return {
            "status": self.status(now),
            "stale": self.is_stale(now),
            "updated_at": iso(self.updated_at),
            "age_s": None if self.updated_at is None else round(now - self.updated_at, 1),
            "error": self.error,
            "data": self.data,
        }


class StateStore:
    def __init__(
        self,
        stale_after: dict[str, float],
        *,
        enabled: Optional[dict[str, bool]] = None,
        clock: Callable[[], float] = time.time,
        mode: str = "mock",
        estimate_config: Optional[dict[str, float]] = None,
    ):
        enabled = enabled or {}
        self.sources = {
            name: SourceState(name, after, enabled.get(name, True)) for name, after in stale_after.items()
        }
        self.clock = clock
        self.mode = mode
        self.estimate_config = estimate_config or {}
        self.version = 0
        self._changed: Optional[asyncio.Event] = None
        # Extra snapshot sections computed on demand, e.g. "trip" from the track log.
        self.extras: dict[str, Callable[[], dict[str, Any]]] = {}
        # Called with (source name, data, time) on every update, e.g. to keep averages.
        self.listeners: list[Callable[[str, dict[str, Any], float], None]] = []

    # -- writes ------------------------------------------------------------
    def update(self, name: str, data: dict[str, Any]) -> None:
        source = self.sources[name]
        source.data = data
        source.updated_at = self.clock()
        source.error = None
        source.error_at = None
        for listener in self.listeners:
            listener(name, data, source.updated_at)
        self._bump()

    def restore(self, name: str, data: dict[str, Any], updated_at: float) -> None:
        """Load data saved earlier (e.g. a cached forecast), keeping its original time,
        so it's correctly marked stale if it's old."""
        source = self.sources[name]
        source.data = data
        source.updated_at = updated_at
        self._bump()

    def fail(self, name: str, error: str) -> None:
        source = self.sources[name]
        source.error = error
        source.error_at = self.clock()
        self._bump()

    def _bump(self) -> None:
        self.version += 1
        if self._changed is not None:
            self._changed.set()

    # -- reads -------------------------------------------------------------
    async def wait_changed(self, timeout: float) -> None:
        """Wait until any source changes, or ``timeout`` seconds pass."""
        if self._changed is None:
            self._changed = asyncio.Event()
        try:
            await asyncio.wait_for(self._changed.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        self._changed.clear()

    def snapshot(self) -> dict[str, Any]:
        now = self.clock()
        sources = {name: s.snapshot(now) for name, s in self.sources.items()}
        extras = {}
        for name, build in self.extras.items():
            try:
                extras[name] = build()
            except Exception as error:  # noqa: BLE001 - an extra must never break the snapshot
                extras[name] = {"error": f"{type(error).__name__}: {error}"}
        return {
            **extras,
            "schema_version": SCHEMA_VERSION,
            "generated_at": iso(now),
            "mode": self.mode,
            "sources": sources,
            "estimates": {
                "alternator": estimates.alternator_lower_bound(
                    self.sources.get("shunt"), self.sources.get("mppt"), now=now,
                    charger=self.sources.get("charger"), **self.estimate_config
                ),
            },
        }
