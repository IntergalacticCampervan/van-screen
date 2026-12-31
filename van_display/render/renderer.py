"""Background rendering: templates -> HTML -> Chromium screenshot -> e-ink PNGs.

Requests never wait for a render. The renderer loop re-renders a screen only when its
view fields change, at most once per ``render_min_interval_s``, and publishes the
finished PNGs atomically. If Chromium fails, the last finished images keep being served
and the browser is restarted on the next attempt.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from PIL import Image

from ..config import Settings
from ..state import StateStore
from ..screens import SCREENS
from .greyscale import HEIGHT, WIDTH, png_bytes, to_grey4, to_mono

log = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"


def template_env() -> Environment:
    # StrictUndefined: a template that names a field that doesn't exist fails loudly
    # instead of printing nothing.
    return Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=True, undefined=StrictUndefined)


FONT_DIR = TEMPLATE_DIR / "fonts"
# Bundled fonts: file -> (CSS family, weight). Templates just name the family.
FONTS = {"JetBrainsMono-Bold.ttf": ("JetBrains Mono", 700)}


@lru_cache(maxsize=1)
def font_css() -> str:
    """@font-face rules with the font files inlined, so rendering never needs a file path
    or the network (pages are loaded with set_content, which has no base URL)."""
    rules = []
    for filename, (family, weight) in FONTS.items():
        path = FONT_DIR / filename
        if path.exists():
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            rules.append(
                f'@font-face{{font-family:"{family}";font-weight:{weight};font-style:normal;'
                f'src:url(data:font/ttf;base64,{data}) format("truetype");}}'
            )
    return "<style>" + "".join(rules) + "</style>" if rules else ""


def render_html(name: str, fields: dict[str, Any], env: Optional[Environment] = None) -> str:
    env = env or template_env()
    html = env.get_template(f"{name}.html").render(**fields)
    head_end = html.lower().find("</head>")
    if head_end != -1:
        html = html[:head_end] + font_css() + html[head_end:]
    return html


@dataclass
class Frame:
    grey4: bytes
    mono: bytes
    rendered_at: float


CHROMIUM_ARGS = [
    "--disable-gpu",
    "--disable-dev-shm-usage",
    "--hide-scrollbars",
    "--font-render-hinting=none",
    # Fewer helper processes and no background traffic: less memory on the Pi.
    "--renderer-process-limit=1",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-default-apps",
    "--disable-sync",
    "--no-first-run",
    "--mute-audio",
    "--disable-features=Translate,MediaRouter,OptimizationHints,site-per-process",
]


class PlaywrightBackend:
    """Headless Chromium driven by Playwright.

    By default the browser is closed after each round of renders (VD_KEEP_BROWSER_OPEN=false):
    on the Pi it starts in ~2.5 s, and holding it open costs ~300 MB.
    """

    def __init__(self, executable: Optional[str]):
        self.executable = executable
        self._pw = None
        self._browser = None
        self._page = None

    async def _ensure(self):
        if self._page is not None:
            return self._page
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(
            executable_path=self.executable,
            args=CHROMIUM_ARGS,
        )
        self._page = await self._browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        return self._page

    async def screenshot(self, html: str) -> bytes:
        page = await self._ensure()
        await page.set_content(html, wait_until="load")
        await page.evaluate("document.fonts.ready.then(() => true)")  # embedded font decoded
        return await page.screenshot(clip={"x": 0, "y": 0, "width": WIDTH, "height": HEIGHT})

    async def close(self) -> None:
        for closer in (self._browser, self._pw):
            if closer is None:
                continue
            try:
                await (closer.close() if closer is self._browser else closer.stop())
            except Exception:  # noqa: BLE001
                pass
        self._pw = self._browser = self._page = None


class CliBackend:
    """Starts Chromium for each render. Slower (~8 s on the Pi) but holds no memory between renders."""

    def __init__(self, executable: Optional[str]):
        self.executable = executable or "chromium"

    async def screenshot(self, html: str) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            page, out = Path(tmp) / "page.html", Path(tmp) / "shot.png"
            page.write_text(html, encoding="utf-8")
            cmd = [
                self.executable, "--headless=new", *CHROMIUM_ARGS,
                f"--user-data-dir={tmp}/profile", f"--window-size={WIDTH},{HEIGHT}",
                "--virtual-time-budget=3000",  # let the embedded font load first
                f"--screenshot={out}", page.as_uri(),
            ]
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                await asyncio.wait_for(proc.wait(), 60)
            except asyncio.TimeoutError:
                proc.kill()
                raise RuntimeError("chromium timed out")
            if not out.exists():
                raise RuntimeError(f"chromium exited {proc.returncode} without a screenshot")
            return out.read_bytes()

    async def close(self) -> None:
        pass


class Renderer:
    def __init__(self, store: StateStore, settings: Settings, screens: Optional[dict[str, Callable]] = None):
        self.store = store
        self.settings = settings
        self.screens = screens or SCREENS
        self.context: dict[str, Any] = {}  # extra inputs some screens need, e.g. "roads"
        self.env = template_env()
        self.frames: dict[str, Frame] = {}
        self._last_fields: dict[str, Any] = {}
        self._last_render = 0.0
        self.backend = (PlaywrightBackend if settings.renderer == "playwright" else CliBackend)(
            settings.chromium_executable()
        )
        self.out_dir = Path(settings.output_dir)
        self.last_error: Optional[str] = None

    def fields(self, name: str) -> dict[str, Any]:
        screen = self.screens[name]
        extra = {key: self.context[key] for key in screen.needs if key in self.context}
        return screen.fields(self.store.snapshot(), timezone_name=self.settings.timezone, **extra)

    def load_previous(self) -> None:
        """Serve images from the last run straight away, until the first new render."""
        for name, screen in self.screens.items():
            if screen.alert:
                continue  # an old alert image may no longer be true
            grey, mono = self.out_dir / f"{name}.png", self.out_dir / f"{name}-mono.png"
            if grey.exists() and mono.exists():
                self.frames[name] = Frame(grey.read_bytes(), mono.read_bytes(), grey.stat().st_mtime)

    async def render(self, name: str, fields: dict[str, Any]) -> Frame:
        html = render_html(name, fields, self.env)
        shot = await self.backend.screenshot(html)
        screenshot = Image.open(io.BytesIO(shot))
        grey = to_grey4(screenshot)
        mono = to_mono(screenshot, self.settings.mono_threshold)
        frame = Frame(png_bytes(grey), png_bytes(mono), time.time())
        self._publish(name, frame)
        return frame

    def _publish(self, name: str, frame: Frame) -> None:
        self.frames[name] = frame
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for suffix, data in (("", frame.grey4), ("-mono", frame.mono)):
            target = self.out_dir / f"{name}{suffix}.png"
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)  # atomic: readers never see half a file

    def showable(self) -> dict[str, Any]:
        """The screens the display may be sent to: an alert only once its image exists."""
        return {name: s if not s.alert or name in self.frames else replace(s, available=lambda snapshot: False)
                for name, s in self.screens.items()}

    def alert_pending(self) -> bool:
        """An alert screen is active but has no image yet: render without waiting."""
        snapshot = self.store.snapshot()
        return any(s.alert and name not in self.frames and s.available(snapshot) for name, s in self.screens.items())

    async def render_changed(self) -> None:
        snapshot = self.store.snapshot()
        for name, screen in self.screens.items():
            if not screen.available(snapshot):
                if screen.alert:  # an alert that's over: never serve its old image again
                    self.frames.pop(name, None)
                    self._last_fields.pop(name, None)
                continue
            fields = self.fields(name)
            if fields == self._last_fields.get(name) and name in self.frames:
                continue
            try:
                await self.render(name, fields)
                self._last_fields[name] = fields
                self.last_error = None
            except Exception as error:  # noqa: BLE001 - keep serving the last image
                self.last_error = f"{type(error).__name__}: {error}"
                log.exception("render of %s failed; keeping the previous image", name)
                await self.backend.close()
        if not self.settings.keep_browser_open:
            await self.backend.close()

    async def run(self) -> None:
        self.load_previous()
        # Give collectors a moment, so the first image has data rather than "No data yet".
        await asyncio.sleep(self.settings.render_startup_delay_s)
        try:
            while True:
                # Wait out the minimum interval, unless an alert needs its image now.
                while not self.alert_pending():
                    wait = self.settings.render_min_interval_s - (time.monotonic() - self._last_render)
                    if wait <= 0:
                        break
                    await asyncio.sleep(min(wait, 5))
                await self.render_changed()
                self._last_render = time.monotonic()
                # Re-check when data changes, and at least every 30 s for the clock.
                await self.store.wait_changed(timeout=30)
        finally:
            await self.backend.close()
