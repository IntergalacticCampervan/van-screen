"""Collector supervision: each collector runs in its own task, restarted on crash."""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Iterable

from ..state import StateStore

log = logging.getLogger(__name__)


async def supervise(
    name: str,
    run: Callable[[], Awaitable[None]],
    store: StateStore,
    sources: Iterable[str],
    max_backoff_s: float = 300,
) -> None:
    """Run ``run`` forever. If it raises, mark its sources failed and retry with backoff.

    A failing collector never takes down the service or other collectors; its sources go
    stale on their own once their data ages out.
    """
    sources = list(sources)
    backoff = 5.0
    while True:
        try:
            await run()
            backoff = 5.0
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - a collector must never crash the service
            log.exception("collector %s failed; retrying in %.0fs", name, backoff)
            for source in sources:
                store.fail(source, f"{type(error).__name__}: {error}")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, max_backoff_s)
