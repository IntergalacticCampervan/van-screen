"""HTTP API.

GET /api/state               all data, with a timestamp and stale flag per source
GET /api/screens             screen names, in button order
GET /api/display?action=…    the display asks what to show next and how long to sleep
GET /screen/<name>.png       latest finished 4-grey image (never waits for a render)
GET /screen/<name>.png?depth=1   the same image, 1-bit (thresholded), for the E1001
GET /screen/<name>.html      live HTML of a screen, for designers to preview in a browser
GET /api/view/<name>         the fields a screen's template receives
GET /healthz                 liveness, plus renderer status
GET /                        the settings page (phone-friendly): screens, wake times, rotation
GET/POST /api/settings       settings the page can change (saved in var/settings.json)
DELETE /api/settings         back to the .env values
POST /api/display/next       {"screen": name} shown at the display's next timed wake, once
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from email.utils import formatdate
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse

from .collectors.base import supervise
from .config import Settings
from .alerts import Alerts
from .history import BatteryHistory
from .mapdata import RoadCache
from .radar import RadarCache
from .outlook import outlook
from .render.renderer import Renderer, render_html
from . import runtime
from .schedule import DisplayState, ScheduleConfig, decide
from .state import StateStore
from .track import TrackStore

log = logging.getLogger(__name__)


def build_store(settings: Settings) -> StateStore:
    enabled = {}
    if settings.mode == "live":
        enabled = {
            "shunt": bool(settings.shunt_mac and settings.shunt_key),
            "mppt": bool(settings.mppt_mac and settings.mppt_key),
            "charger": bool(settings.charger_mac and settings.charger_key),
            "starlink": bool(settings.starlink_target),
            "weather": settings.weather_enabled,
            "radar": settings.radar_enabled,
            "warnings": settings.warnings_enabled,
            "mesh": bool(settings.mesh_target),
        }
    return StateStore(
        settings.stale_after(),
        enabled=enabled,
        mode=settings.mode,
        estimate_config={
            "engine_running_v": settings.engine_running_v,
            "min_current_a": settings.alt_min_current_a,
            "max_skew_s": settings.alt_max_skew_s,
        },
    )


def build_track(settings: Settings) -> TrackStore:
    """Live: van-display's own track file. Mock: in memory, with a made-up drive today."""
    if settings.mode == "live":
        return TrackStore(Path(settings.output_dir).parent / "track.db")
    import time

    from .collectors.mock import START
    from .track import seed_mock_drive

    track = TrackStore()
    tz = ZoneInfo(settings.timezone) if settings.timezone else None
    seed_mock_drive(track, START, time.time(), tz)
    return track


def collector_tasks(store: StateStore, settings: Settings, track: Optional[TrackStore] = None,
                    roads: Optional[RoadCache] = None, radar: Optional[RadarCache] = None) -> list[asyncio.Task]:
    tasks = []
    if radar is not None and settings.radar_enabled:
        from .radar import run_radar, run_radar_mock

        if settings.mode == "mock":
            def center():
                gps = store.sources["gps"].data or {}
                return (gps["lat"], gps["lon"]) if gps.get("fix") else None

            tasks.append(asyncio.create_task(run_radar_mock(store, radar, center), name="radar"))
        else:
            tasks.append(asyncio.create_task(
                supervise("radar", lambda: run_radar(store, radar, settings.radar_poll_s), store, ["radar"]), name="radar"))
    if roads is not None and track is not None and settings.map_enabled:
        from .mapdata import run_map

        tz = ZoneInfo(settings.timezone) if settings.timezone else None
        tasks.append(asyncio.create_task(run_map(roads, lambda: track.today(tz)["points"]), name="map"))

    # Each cache path gets its own name: the lambdas below run later, after this returns.
    var = Path(settings.output_dir).parent

    def start(name, run, sources):
        tasks.append(asyncio.create_task(supervise(name, run, store, sources), name=name))

    if settings.mode == "mock":
        from .collectors.mock import run_mock

        start("mock", lambda: run_mock(store, settings.mock_scenario, track),
              ["shunt", "mppt", "charger", "gps", "stream", "starlink", "weather", "warnings", "mesh"])
        return tasks

    from .collectors.gps import run_gps
    from .collectors.stream import run_stream

    devices = settings.victron_devices()
    if devices:
        from .collectors.victron import run_victron

        start("victron", lambda: run_victron(store, devices), sorted(s for s, _ in devices.values()))
    else:
        log.warning("no Victron devices configured (VD_SHUNT_MAC/KEY, VD_MPPT_MAC/KEY, VD_CHARGER_MAC/KEY)")
    start("gps", lambda: run_gps(store, settings.gps_url, settings.gps_poll_s, track), ["gps"])
    start("stream", lambda: run_stream(store, settings.camera_url, settings.tunnel_ready_url, settings.stream_poll_s), ["stream"])
    if settings.starlink_target:
        from .collectors.starlink import run_starlink

        start("starlink", lambda: run_starlink(store, settings.starlink_target, settings.starlink_poll_s), ["starlink"])
    if settings.mesh_target:
        tasks.append(mesh_task(store, settings))
    if settings.warnings_enabled:
        from .collectors.warnings import run_warnings

        warnings_cache = var / "warnings.json"
        start("warnings", lambda: run_warnings(store, warnings_cache, settings.warnings_poll_s), ["warnings"])
    if settings.weather_enabled:
        from .collectors.weather import run_weather

        weather_cache = var / "weather.json"

        def warning_active() -> bool:
            alerts = store.extras.get("alerts")
            return bool(alerts and alerts()["severe_weather"]["active"])

        start("weather", lambda: run_weather(
            store, weather_cache, settings.weather_poll_s, settings.solar_tilt, settings.solar_azimuth,
            urgent=warning_active, urgent_poll_s=settings.weather_warning_poll_s), ["weather"])
    return tasks


def mesh_task(store: StateStore, settings: Settings) -> asyncio.Task:
    from .collectors.mesh import run_mesh

    cache = Path(settings.output_dir).parent / "mesh.json"
    target = settings.mesh_target
    return asyncio.create_task(supervise("mesh", lambda: run_mesh(store, target, cache), store, ["mesh"]), name="mesh")


# Settings the page changes that aren't Settings fields: they live in ScheduleConfig only.
SCHEDULE_ONLY = {"screen_order", "rotation_off", "alert_follow"}
# Settings field -> ScheduleConfig field
SCHEDULE_FIELDS = {
    "refresh_alert_s": "alert_s", "refresh_driving_s": "driving_s", "refresh_day_s": "day_s",
    "refresh_night_s": "night_s", "refresh_night_from_hour": "night_from_hour", "low_battery_soc": "low_battery_soc",
}


def _same_site(request: Request, json_body: bool = True) -> None:
    """Changes come from the settings page only: JSON (a plain cross-site form can't send
    it without a CORS preflight, which is never allowed) from this host."""
    if json_body and not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(415, "send JSON")
    origin = request.headers.get("origin")
    if origin and origin.split("://", 1)[-1] != request.headers.get("host"):
        raise HTTPException(403, "changes must come from the settings page")


def create_app(settings: Optional[Settings] = None, *, start_background: bool = True) -> FastAPI:
    settings = settings or Settings()
    settings_path = Path(settings.output_dir).parent / "settings.json"
    base = settings.model_copy()  # the .env values, for "reset"
    overrides = runtime.load(settings_path)
    for key, value in overrides.items():
        if key not in SCHEDULE_ONLY:
            setattr(settings, key, value)
    store = build_store(settings)
    track = build_track(settings)
    tz = ZoneInfo(settings.timezone) if settings.timezone else None
    store.extras["trip"] = lambda: track.today(tz)
    alerts = Alerts(settings.low_battery_soc)
    store.extras["alerts"] = lambda: alerts.evaluate(store.sources, store.clock())
    history = BatteryHistory()
    store.listeners.append(history.listener)
    store.extras["history"] = history.summary
    store.extras["outlook"] = lambda: outlook(
        store.sources, history.summary(), datetime.now(tz) if tz else datetime.now().astimezone(), settings)
    renderer = Renderer(store, settings)
    roads = RoadCache(Path(settings.output_dir).parent / "map")
    renderer.context["roads"] = roads
    radar = RadarCache(Path(settings.output_dir).parent / "radar")
    renderer.context["radar_image"] = radar

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tasks = background
        if start_background:
            tasks += collector_tasks(store, settings, track, roads, radar)
            if settings.render:
                tasks.append(asyncio.create_task(renderer.run(), name="renderer"))
            else:
                renderer.load_previous()
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    background: list[asyncio.Task] = []
    display_state = DisplayState()
    schedule_config = ScheduleConfig(
        alert_s=settings.refresh_alert_s, driving_s=settings.refresh_driving_s,
        day_s=settings.refresh_day_s, night_s=settings.refresh_night_s,
        engine_running_v=settings.engine_running_v, low_battery_soc=settings.low_battery_soc,
        night_from_hour=settings.refresh_night_from_hour,
    )

    def apply(values: dict) -> None:
        """Make settings take effect now, without a restart."""
        mesh_before = settings.mesh_target
        for key, value in values.items():
            if key == "screen_order":
                schedule_config.order = tuple(value)
            elif key == "rotation_off":
                schedule_config.rotation_off = frozenset(value)
            elif key == "alert_follow":
                schedule_config.alert_follow = value
            else:
                setattr(settings, key, value)
                if key in SCHEDULE_FIELDS:
                    setattr(schedule_config, SCHEDULE_FIELDS[key], value)
        alerts.low_soc_pct = settings.low_battery_soc
        if settings.mesh_target != mesh_before and settings.mode == "live":
            for task in [t for t in background if t.get_name() == "mesh"]:
                task.cancel()
                background.remove(task)
            store.sources["mesh"].enabled = bool(settings.mesh_target)
            if settings.mesh_target and start_background:
                background.append(mesh_task(store, settings))
            log.info("Meshtastic target changed to %r", settings.mesh_target or "(off)")

    apply({k: v for k, v in overrides.items() if k in SCHEDULE_ONLY})

    def ordered_screens() -> list[str]:
        names = list(renderer.screens)
        rank = {n: i for i, n in enumerate(schedule_config.order)}
        return sorted(names, key=lambda n: (rank.get(n, len(rank)), names.index(n)))

    def current_values() -> dict:
        values = {key: getattr(settings, key) for key in runtime.FIELDS if key not in SCHEDULE_ONLY}
        values["screen_order"] = ordered_screens()
        values["rotation_off"] = sorted(schedule_config.rotation_off)
        values["alert_follow"] = schedule_config.alert_follow
        return values

    app = FastAPI(title="van-display", lifespan=lifespan)
    app.state.store, app.state.renderer, app.state.settings = store, renderer, settings

    def known(name: str) -> None:
        if name not in renderer.screens:
            raise HTTPException(404, f"no screen called {name!r}")

    @app.get("/api/state")
    def state() -> dict:
        return store.snapshot()

    @app.get("/api/screens")
    def screens() -> dict:
        return {"screens": list(renderer.screens)}

    @app.get("/api/view/{name}")
    def view(name: str) -> dict:
        known(name)
        return renderer.fields(name)

    @app.get("/screen/{name}.html", response_class=HTMLResponse)
    def screen_html(name: str) -> str:
        known(name)
        return render_html(name, renderer.fields(name), renderer.env)

    @app.get("/screen/{name}.png")
    def screen_png(request: Request, name: str, depth: int = 2, battery: Optional[float] = None,
                   preview: bool = False) -> Response:
        known(name)
        frame = renderer.frames.get(name)
        # One line per fetch, so we can see the display checking in (and its battery).
        # The settings page's thumbnails (preview=1) aren't logged.
        if not preview:
            log.info(
                "screen %s (depth %d) fetched by %s%s",
                name, depth, request.client.host if request.client else "?",
                f", display battery {battery:.2f} V" if battery is not None else "",
            )
        if frame is None:
            raise HTTPException(503, "first render not finished yet", headers={"Retry-After": "15"})
        return Response(
            frame.mono if depth == 1 else frame.grey4,
            media_type="image/png",
            headers={"Last-Modified": formatdate(frame.rendered_at, usegmt=True), "Cache-Control": "no-cache"},
        )

    @app.get("/api/display")
    def display(action: str = "timer", battery: Optional[float] = None) -> dict:
        """Called by the display on every wake: which screen to show, how long to sleep."""
        if action not in ("timer", "boot", "next", "prev", "refresh"):
            raise HTTPException(400, "action must be timer, boot, next, prev or refresh")
        now = datetime.now(ZoneInfo(settings.timezone)) if settings.timezone else datetime.now().astimezone()
        decision = decide(
            store.snapshot(), renderer.showable(), display_state,
            action=action, now=now, battery_v=battery, config=schedule_config,
        )
        log.info(
            "display %s -> %s, sleep %ds (%s)%s", action, decision["screen"], decision["sleep_s"], decision["reason"],
            f", display battery {battery:.2f} V" if battery is not None else "",
        )
        return decision

    def settings_payload() -> dict:
        snapshot = store.snapshot()
        values = current_values()
        screens_info = []
        for name in values["screen_order"]:
            screen = renderer.screens[name]
            frame = renderer.frames.get(name)
            screens_info.append({
                "name": name, "title": screen.title or name.replace("_", " ").capitalize(),
                "alert": screen.alert, "available": bool(screen.available(snapshot)),
                "rotates": screen.rotate and name != "home" and not screen.alert,
                "rendered_at": frame.rendered_at if frame else None,
            })
        seen = display_state.last_seen
        next_wake = seen.timestamp() + display_state.last_sleep_s if seen and display_state.last_sleep_s else None
        return {
            "values": values,
            "limits": {k: {"min": f.low, "max": f.high} for k, f in runtime.FIELDS.items() if f.kind is int},
            "screens": screens_info,
            "display": {
                "current": display_state.current if seen else None,
                "last_seen": seen.timestamp() if seen else None,
                "next_wake": next_wake,
                "battery_v": display_state.last_battery_v,
                "pinned": display_state.pinned,
            },
            "sources": {name: {"status": src["status"], "age_s": src.get("age_s")}
                        for name, src in snapshot["sources"].items()},
            "mode": settings.mode,
        }

    @app.get("/", include_in_schema=False)
    @app.get("/settings", include_in_schema=False)
    def settings_page() -> FileResponse:
        return FileResponse(Path(__file__).parent / "web" / "settings.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/settings")
    def get_settings() -> dict:
        return settings_payload()

    @app.post("/api/settings")
    async def post_settings(request: Request) -> dict:
        _same_site(request)
        try:
            changes = await request.json()
        except ValueError:
            raise HTTPException(400, "not JSON") from None
        if not isinstance(changes, dict):
            raise HTTPException(400, "send an object of settings")
        from .collectors.mesh import parse_target

        try:
            clean = runtime.validate(changes, list(renderer.screens), parse_target)
        except runtime.SettingsError as error:
            raise HTTPException(400, str(error)) from None
        runtime.save(settings_path, {**runtime.load(settings_path), **clean})
        apply(clean)
        log.info("settings changed: %s", ", ".join(f"{k}={v!r}" for k, v in clean.items()))
        return settings_payload()

    @app.delete("/api/settings")
    def reset_settings(request: Request) -> dict:
        _same_site(request, json_body=False)
        settings_path.unlink(missing_ok=True)
        apply({**{k: getattr(base, k) for k in runtime.FIELDS if k not in SCHEDULE_ONLY},
               "screen_order": [], "rotation_off": [], "alert_follow": True})
        log.info("settings reset to the .env values")
        return settings_payload()

    @app.post("/api/display/next")
    async def show_next(request: Request) -> dict:
        _same_site(request)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "not JSON") from None
        name = body.get("screen") if isinstance(body, dict) else None
        if name is not None:
            known(name)
        display_state.pinned = name
        return settings_payload()

    @app.get("/healthz")
    def healthz() -> dict:
        return {
            "ok": True,
            "mode": settings.mode,
            "rendered": {name: frame.rendered_at for name, frame in renderer.frames.items()},
            "render_error": renderer.last_error,
            "display": {
                "current": display_state.current,
                "battery_v": display_state.last_battery_v,
                "last_seen": display_state.last_seen.isoformat(timespec="seconds") if display_state.last_seen else None,
            },
        }

    return app
