# van-display

A service for the campervan's Raspberry Pi that collects van data (Victron, GPS, later
Starlink, Meshtastic, weather) and renders it as 800x480, 4-grey PNGs for a Seeed
reTerminal E1001 e-ink display running ESPHome.

## Architecture
- Independent collectors, one per source, write into a shared state.
- `GET /api/state` returns all data as JSON, with a timestamp and a `stale` flag per source.
- HTML/CSS templates are rendered to 800x480, 4-grey PNGs in the background.
- `GET /screen/<name>.png` serves the latest finished image immediately; it never waits for a render.
- The display fetches the PNG; its three buttons switch screens.
- ESPHome config lives in `firmware/`.
- Mock mode produces realistic data, so everything runs on a laptop with no van hardware.

## Rules
- **Mount Zoom** (`IntergalacticCampervan/mount-zoom-web`, which also runs on the Pi) is
  reference only. Do not edit it, or the Pi's Mount Zoom services, without asking.
  Get its data over local HTTP only. Never import its code or read its database or files
  (e.g. `/var/lib/mz-logger/points.db`) directly.
- Run as a separate systemd service with CPU and memory limits. Never affect GPS logging
  (`gpsd`, `mz-logger`, `mz-snapper`, `gps-api`) or the livestream (`mjpg-streamer`, `cloudflared`).
- Core screens must work without internet.
- If a source fails, still render, and clearly mark its data as stale.
- Never show an estimate as a measurement. Estimated values are labelled as such
  (e.g. alternator charging is "at least" X W).
- Secrets, including Victron keys and Wi-Fi credentials, go in `.env` / `firmware/secrets.yaml`.
  Both are gitignored; commit `.env.example` / `firmware/secrets.example.yaml`.
- Templates are logic-free: they only display pre-formatted fields. Every field a template
  can use is documented. An outside designer supplies the final UI.

## The Pi (checked 2026-12-31)
- Raspberry Pi 4 Model B, 2 GB RAM (~1.3 GB available), 2 GB swap, Debian 12 bookworm aarch64,
  Python 3.11, Chromium 137 at `/usr/bin/chromium`, BlueZ on `hci0`.
- SSH `van@192.168.1.87`, only on the van's LAN.
- The cgroup memory controller is OFF (no `cgroup_enable=memory` in cmdline.txt), so systemd
  `MemoryMax`/`MemoryHigh` are not enforced; `CPUQuota` and `OOMScoreAdjust` are. Keep memory
  low in code: Chromium is closed between renders (~47 MB idle, ~540 MB PSS for ~3 s per render).
- Ports already in use: 22, 631, 2947 (gpsd), 5000 (gps-api), 5900 (VNC), 8002 (Valhalla),
  8080 (mjpg-streamer), 20241 (cloudflared metrics).

## Working here
- Laptop: `.venv/bin/python -m van_display` (mock mode), `.venv/bin/python -m pytest`,
  `.venv/bin/python scripts/render_once.py` for preview PNGs in `var/preview/`.
- Every template field is in `docs/FIELDS.md`; `tests/test_view.py` fails if they drift.
- ESPHome can't drive the E1001 in 4-grey mode yet: the display fetches the 1-bit
  `?depth=1` image (threshold 192 on the raw screenshot, not dithered). Design in pure
  black and white.
- The Home design (JetBrains Mono, van diagram) came from an outside designer: sources and
  proofs in `docs/design/canter/`. The font is embedded by the renderer (`FONTS`).
- Check firmware with `.venv/bin/esphome config firmware/van-display.yaml`.
