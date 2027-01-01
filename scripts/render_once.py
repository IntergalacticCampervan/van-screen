"""Render every screen for each mock scenario to var/preview/, without running the server.

    python scripts/render_once.py            # all scenarios
    python scripts/render_once.py night low  # just these

Writes <screen>-<scenario>.png (4-grey), -mono.png (what the E1001 shows) and .html.
"""
from __future__ import annotations

import asyncio
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from van_display.app import build_store  # noqa: E402
from van_display.alerts import Alerts  # noqa: E402
from van_display.collectors.mesh import mock_mesh  # noqa: E402
from van_display.collectors.mock import START, VanSim, mock_warning  # noqa: E402
from van_display.collectors.weather import mock_forecast  # noqa: E402
from van_display.mapdata import RoadCache  # noqa: E402
from van_display.radar import SCALE, RadarCache, RadarView, mock_bands, overlay  # noqa: E402
from van_display.radar_motion import track as track_rain  # noqa: E402
from van_display.outlook import outlook  # noqa: E402
from van_display.track import TrackStore, seed_mock_drive  # noqa: E402
from van_display.config import Settings  # noqa: E402
from van_display.render.renderer import Renderer, render_html  # noqa: E402

SCENARIOS = ["day", "night", "driving", "low", "storm", "shore", "failing"]
OUT = Path("var/preview")


async def preview(scenario: str) -> None:
    # A made-up panel size, so the preview shows a "full by" estimate.
    settings = Settings(_env_file=None, mode="mock", output_dir=OUT / "tmp", solar_wp=400)
    clock = [time.time()]
    store = build_store(settings)
    store.clock = lambda: clock[0]
    sim = VanSim(scenario="day" if scenario in ("failing", "storm") else scenario)
    readings = sim.step(clock[0], 2.0)
    for source, data in readings.items():
        store.update(source, data)
    if scenario == "failing":
        clock[0] += 600  # ten minutes of silence from the MPPT, GPS and stream
        store.update("shunt", sim.step(clock[0], 2.0)["shunt"])
    track = TrackStore(clock=lambda: clock[0])
    seed_mock_drive(track, START, clock[0])
    store.extras["trip"] = lambda: track.today()
    if scenario == "failing":
        store.restore("weather", mock_forecast(clock[0], *START), clock[0] - 5 * 3600)  # offline: old cache
    else:
        store.update("weather", mock_forecast(clock[0], *START))
    store.update("warnings", {"warnings": [mock_warning(clock[0])] if scenario == "storm" else []})
    if scenario == "failing":  # node unplugged 20 minutes ago: its last messages, stale
        store.restore("mesh", mock_mesh(clock[0] - 1200, START), clock[0] - 1200)
    else:
        store.update("mesh", mock_mesh(clock[0], START))
    alerts = Alerts(settings.low_battery_soc)
    store.extras["alerts"] = lambda: alerts.evaluate(store.sources, clock[0])
    history = {"avg_current_a": readings["shunt"]["current_a"], "avg_span_s": 1800}
    store.extras["outlook"] = lambda: outlook(
        store.sources, history, datetime.fromtimestamp(clock[0]).astimezone(), settings)
    renderer = Renderer(store, settings)
    renderer.context["roads"] = RoadCache(Path("var/map"))  # whatever the server has cached
    radar = RadarCache(OUT / "tmp" / f"radar-{scenario}")
    renderer.context["radar_image"] = radar
    if scenario != "failing":  # failing: no internet, so no radar
        view = RadarView(START)
        motion = track_rain(mock_bands(clock[0] - 1800), mock_bands(clock[0]), 1800, view.m_per_px * SCALE)
        meta = {"frame_time": int(clock[0] // 600 * 600), "center": list(START), "fetched_at": clock[0],
                "motion": motion}
        radar.save(overlay(mock_bands(clock[0])), meta)
        store.update("radar", meta)
    else:
        store.fail("radar", "mock: no internet")
    try:
        for name, screen in renderer.screens.items():
            if not screen.available(store.snapshot()):
                continue  # e.g. an alert that isn't active in this scenario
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
