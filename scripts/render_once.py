"""Render every screen for each mock scenario to var/preview/, without running the server.

    python scripts/render_once.py            # all scenarios
    python scripts/render_once.py night low  # just these

Writes <screen>-<scenario>.png (4-grey), -mono.png (what the E1001 shows) and .html.
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from van_display.app import build_store  # noqa: E402
from van_display.collectors.mock import VanSim  # noqa: E402
from van_display.config import Settings  # noqa: E402
from van_display.render.renderer import Renderer, render_html  # noqa: E402

SCENARIOS = ["day", "night", "driving", "low", "failing"]
OUT = Path("var/preview")


async def preview(scenario: str) -> None:
    settings = Settings(mode="mock", output_dir=OUT / "tmp")
    clock = [time.time()]
    store = build_store(settings)
    store.clock = lambda: clock[0]
    sim = VanSim(scenario="day" if scenario == "failing" else scenario)
    readings = sim.step(clock[0], 2.0)
    for source, data in readings.items():
        store.update(source, data)
    if scenario == "failing":
        clock[0] += 600  # ten minutes of silence from the MPPT, GPS and stream
        store.update("shunt", sim.step(clock[0], 2.0)["shunt"])
    renderer = Renderer(store, settings)
    try:
        for name in renderer.screens:
            fields = renderer.fields(name)
            frame = await renderer.render(name, fields)
            (OUT / f"{name}-{scenario}.png").write_bytes(frame.grey4)
            (OUT / f"{name}-{scenario}-mono.png").write_bytes(frame.mono)
            (OUT / f"{name}-{scenario}.html").write_text(render_html(name, fields))
            print(f"wrote {OUT / f'{name}-{scenario}.png'}")
    finally:
        await renderer.backend.close()


async def main(names: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for scenario in names or SCENARIOS:
        await preview(scenario)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
