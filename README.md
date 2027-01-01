# van-display

Collects data from the campervan (Victron battery and solar, GPS, livestream status)
and renders it for a Seeed reTerminal E1001 e-ink screen.

```
SmartShunt ─┐ Bluetooth
SmartSolar ─┤                        ┌─ GET /api/state         all data as JSON
Mount Zoom ─┼─> collectors ─> state ─┤
 (local HTTP)                        └─ renderer ─> GET /screen/home.png ─> e-ink display
```

- **Collectors.** Each source has its own collector. They write into a shared state, and
  each source carries a timestamp and a `stale` flag.
- **Rendering.** HTML/CSS templates are rendered to 800×480 PNGs in the background.
  `/screen/<name>.png` always returns the latest finished image immediately.
- **Mock mode.** It produces realistic data, so everything runs on a laptop with no van
  hardware.
- **Failures.** When a source fails, the screen still renders and marks that data as stale.
- **Estimates.** Estimates are never shown as measurements. Alternator charging is shown
  as "at least" a figure, and the shunt's time remaining is labelled "est.".

For the template fields designers can use, see [docs/FIELDS.md](docs/FIELDS.md). For a
self-contained brief to give an outside designer, see [docs/DESIGN_BRIEF.md](docs/DESIGN_BRIEF.md).

## Run it on a laptop (mock mode)

You need Python 3.11 or newer.

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m playwright install chromium   # a headless Chromium for rendering
cp .env.example .env                              # VD_MODE=mock by default
.venv/bin/python -m van_display
```

Then open:

| URL | What it shows |
|---|---|
| http://localhost:8090/api/state | All data, with `stale` per source |
| http://localhost:8090/screen/home.png | The 4-grey image |
| http://localhost:8090/screen/home.png?depth=1 | The 1-bit image the display shows |
| http://localhost:8090/screen/home.html | Live HTML, for working on templates |
| http://localhost:8090/api/view/home | The fields the template receives |

The first image appears a few seconds after startup. Until then `/screen/home.png`
returns 503 with a `Retry-After` header.

**Mock scenarios.** Set `VD_MOCK_SCENARIO` in `.env`:
- `auto` follows the clock, with drives at 09:00 and 15:00.
- `day`, `night`, `driving` and `low` are fixed situations.
- `failing` makes the MPPT go silent after 90 s and the GPS lose its fix, so you can see
  stale handling.

To render every scenario to `var/preview/` without running the server:

```sh
.venv/bin/python scripts/render_once.py
```

**Tests:**

```sh
.venv/bin/python -m pytest
```

## The settings page

Open `http://192.168.1.87:8090/` on a phone on the van's Wi-Fi (add it to the home screen
for an app-like icon). It shows:
- what the display is showing, when it last checked in, its battery, and when it next wakes;
- every screen as it looks now. **Show next** puts one on the display at its next wake
  (once; the Pi can't wake it sooner). Arrows set the button and rotation order, and the
  switch takes a screen out of timed rotation (buttons still reach it);
- wake intervals, when night starts, the low battery threshold, whether a severe weather
  warning takes turns with Radar and Weather, and the Meshtastic node;
- each data source's health.

Changes take effect at once, without a restart, and are saved in `var/settings.json`,
where they override the same settings in `.env`. **Reset** clears them. Keys and
passwords are never shown or changed here. There's no login: anyone on the van's Wi-Fi
can use it. It isn't reachable through the livestream tunnel, which only carries the camera.

## Settings

Everything goes in `.env` (copy it from `.env.example`). `.env` holds the Victron keys, so
it's gitignored: never commit it. The main settings:

| Setting | Meaning |
|---|---|
| `VD_MODE` | `mock` or `live` |
| `VD_SHUNT_MAC`, `VD_SHUNT_KEY` | SmartShunt Bluetooth address and Instant Readout key |
| `VD_MPPT_MAC`, `VD_MPPT_KEY` | SmartSolar MPPT, the same way |
| `VD_CHARGER_MAC`, `VD_CHARGER_KEY` | Shore charger (Victron Blue Smart IP22/IP65/IP67), the same way. It only broadcasts while plugged in |
| `VD_GPS_URL` | Mount Zoom's local GPS API (default `http://127.0.0.1:5000/gps/location`) |
| `VD_CAMERA_URL`, `VD_TUNNEL_READY_URL` | Livestream camera, and cloudflared's ready check |
| `VD_ENGINE_RUNNING_V` | Starter battery voltage at or above which the engine counts as charging. Default 26.5, because our chassis is 24 V (~24.6 V resting, ~28 V charging). Use 13.2 for a 12 V chassis |
| `VD_RENDERER` | `playwright` (default) starts Chromium for each round of renders, ~3 s on the Pi. `cli` uses Chromium's command line instead, ~8 s |
| `VD_KEEP_BROWSER_OPEN` | `true` holds Chromium open between renders. That makes renders faster, but holds ~300 MB on the Pi, so it's off by default |
| `VD_CHROMIUM_PATH` | Empty on a laptop. `/usr/bin/chromium` on the Pi |
| `VD_TIMEZONE` | Time zone for the times shown, e.g. `Pacific/Auckland`. Empty means the system's zone |
| `VD_STARLINK_TARGET` | The dish's local API (default `192.168.100.1:9200`). Empty turns Starlink off |
| `VD_LOW_BATTERY_SOC` | House battery SoC at or under which the Low battery alert takes over. Default 50 (AGM) |
| `VD_WARNINGS_ENABLED` | MetService severe weather warnings for the van's position (needs internet). Default `true` |
| `VD_RADAR_ENABLED` | Rain radar from RainViewer every 5 min (needs internet). Default `true` |
| `VD_MAP_ENABLED` | Fetch roads for the Trip map from OpenStreetMap (needs internet; areas seen are kept in `var/map/`). Default `true` |
| `VD_WEATHER_ENABLED` | Fetch a forecast from Open-Meteo every 30 min, every 10 while a severe weather warning is showing (needs internet). Default `true` |
| `VD_MESH_TARGET` | The van's Meshtastic node: `tcp:<ip>` (over Wi-Fi) or `serial:/dev/serial/by-id/<…>` (USB). Empty (default) turns the Meshtastic screen off |
| `VD_BATTERY_AH` | House battery capacity, for "at sunrise". `0` (default) works it out from the SmartShunt's Ah used and SoC |
| `VD_SOLAR_WP` | Total panel watts, for "full by" and the daytime "at sunrise". `0` (default) leaves them out |
| `VD_SOLAR_TILT`, `VD_SOLAR_AZIMUTH` | Panel tilt (0 = flat) and direction (0 = south, 180 = north) |

Data goes stale after 60 s without a Victron broadcast, 120 s for GPS, and 180 s for
stream status. Images are re-rendered at most every 5 minutes
(`VD_RENDER_MIN_INTERVAL_S`). Change the stale times with `VD_VICTRON_STALE_S`, `VD_GPS_STALE_S` and
`VD_STREAM_STALE_S`.

### Getting the Victron keys

1. In VictronConnect, open the device and go to **Settings** (the cog), then **⋮**, then
   **Product info**.
2. Set **Instant readout via Bluetooth** to **Enabled**.
3. Under **Instant readout details**, tap **Show** and copy the MAC address and the
   encryption key into `.env`.
4. Repeat for the other devices. The shore charger only shows up in VictronConnect (and
   only broadcasts) while it's plugged into mains power.
5. On the SmartShunt, set **Settings › Auxiliary input** to **Starter battery**. The
   alternator estimate relies on it.

## The shore charger

Drawn on Home as an inlet at the back of the van, with its output current and charge
state underneath: a solid run into the battery while charging, outlined when plugged in
but idle, dashed and "off" when it isn't heard. It runs on mains power, so when unplugged
it's silent; that reads as "off", not as a failed sensor (out of Bluetooth range would look
the same). A charger fault shows on Home and wakes the display every 5 minutes.

While it's charging, its current is left out of the alternator estimate, and the battery
outlook ("at sunrise", "full by") says "On shore power" rather than guessing from solar.
Shore counts as one more input in DRAW (see below).

## DRAW: the van's load

Everything coming in (solar, shore) goes either into the house battery or into the van, so
Home's DRAW is **solar + shore − current into the battery**. With nothing coming in that's
just the SmartShunt's discharge, a measurement. With an input it's worked out, so it's
marked "est.". Nothing measures the alternator, so while the engine might be running, or
the readings are stale or too far apart, DRAW shows only the shunt's measured discharge.
See `docs/FIELDS.md` (`load.*`).

## The alternator estimate

The Orion DC-DC charger isn't a smart model and reports nothing, so its charging is
worked out from the other two devices:

```
alternator current >= SmartShunt battery current − MPPT charge current
```

Van loads draw from the same battery and are hidden inside the shunt's figure, so the
real alternator current is higher. That's why the figure is always shown as
**"at least"**. It's only shown when:
- both readings are fresh, and taken within 10 s of each other;
- the starter battery (24 V) is at or above `VD_ENGINE_RUNNING_V` (26.5 V), meaning the
  engine is running;
- the result is above 0.5 A.

Otherwise the screen says why it's missing, e.g. "Engine off" or "Solar data stale".

## The battery outlook (Weather screen)

Both figures are estimates and always say `est.`:
- **At sunrise:** the battery's charge at the next sunrise. At night it carries on the
  last 30 minutes' average battery current. In daylight it adds the forecast's solar until
  sunset, less the van's current load, then takes that load off until sunrise.
- **Full by:** when solar should have put back the Ah used since full: the forecast's
  sunlight on the panels × `VD_SOLAR_WP` × 0.75, capped at the MPPT's 20 A, less the van's
  load. It looks no further than the next sunset.

Sunrise and sunset are worked out on the Pi from the GPS position, so they work offline.
Without internet, the last forecast is shown from `var/weather.json`, marked with its age.

## Maps and place names

The Trip map draws roads from **OpenStreetMap** (© OpenStreetMap contributors, ODbL),
fetched from the Overpass API in the background, one area at a time with 30 s between
requests, and kept in `var/map/`. Rendering only reads that cache, so it never waits, and
roads for places already visited show offline. Detail follows the scale: every street
when parked in town, main roads only for a long drive.

"LOCATION Lake Tekapo" / "8 km NE of Fairlie" comes from **GeoNames**' list of New Zealand
places (CC BY 4.0), shipped in `van_display/data/places.tsv`, so it works offline. Rebuild
it with `scripts/build_places.py` (instructions inside).

## The rain radar

From RainViewer's free API (personal use; credited on screen). Zoom 7 is the most it
serves, so the map is about 215 km across, centred on the van. The display is 1-bit, so
rain is drawn as patterns: dots for light (15–29 dBZ), hatching for moderate (30–39),
solid for heavy (40+), using RainViewer's published colour table. Drizzle under 15 dBZ
isn't drawn. The coastline and big lakes (Natural Earth, public domain, in
`van_display/data/coast.json`) and the nearest towns are drawn for orientation. Offline,
the last picture shows with its age (marked stale after 90 minutes, as it normally changes
hourly); after 3 hours the screen says "Radar unavailable".

RainViewer lists a new frame every 10 minutes, but New Zealand's picture only changes
about hourly; the frames in between repeat it. So the screen gives the time the picture
last changed, not the newest frame's, and never shows the rain as newer than it is.

An arrow shows which way the rain is heading, with an estimated speed. It comes from
lining up the latest picture's rain with the picture before it, about an hour earlier
(the shift that overlaps them best). With too little rain, or rain forming and dying in place rather than
moving, it says so instead of guessing.

## Alerts

Two screens take over the display while they're active, and it wakes every 5 minutes
until they clear:
- **Low battery:** the house battery at or under `VD_LOW_BATTERY_SOC` (50%) and not
  charging, or a SmartShunt low-voltage / low-SoC alarm. It clears 3% above the threshold.
- **Severe weather:** an orange or red MetService warning (public CAP feed, CC BY 4.0)
  whose area contains the van, from issue to expiry. Watches don't take over. Warnings
  are saved, so offline they still count until they expire. While it's up, each 5-minute
  wake shows the next of: the warning, the Radar, the Weather forecast, Home, and round again.
  The forecast is fetched every 10 minutes instead of 30, and the radar every 5 as always.

The display can't be woken from the Pi, so an alert appears at the display's next wake:
within 15 minutes by day, 45 at night (from 22:00).

## Meshtastic

The Meshtastic screen shows the three newest text messages the van's node has received
and the nodes heard in the last hour, with an estimated distance to each (nodes often
round their position on purpose). van-display only listens: it never sends to the mesh.
Messages are kept in `var/mesh.json`, so they survive a restart or an unplugged node.

Set `VD_MESH_TARGET` in `/opt/van-display/.env` and restart the service:
- **Node on Wi-Fi** (e.g. a Heltec or RAK with Wi-Fi turned on in the Meshtastic app,
  on the van's network): `VD_MESH_TARGET=tcp:192.168.1.x`.
- **Node on USB:** `VD_MESH_TARGET=serial:/dev/serial/by-id/usb-…` (`ls /dev/serial/by-id/`
  on the Pi to find it). Always name the node's own path: the GPS is a serial device
  too, so van-display never opens a port by guessing. The service runs in the
  `dialout` group for this.

Only one program can hold a node's USB port, and a node takes one TCP client at a
time; the phone app connects over Bluetooth, so it isn't affected.

## Install on the Pi

(The livestream tunnel, cloudflared, is Mount Zoom's. It once gave up at boot before the
network was ready; `deploy/mount-zoom/cloudflared-retry.conf` is a drop-in that makes it
retry every 15 s, installed by hand at `/etc/systemd/system/cloudflared.service.d/retry.conf`.
The install script doesn't touch it.)

The Pi is a Raspberry Pi 4 (2 GB) running Raspberry Pi OS bookworm, and it also runs
Mount Zoom. van-display only reads Mount Zoom's local HTTP endpoints. It runs as its own
user and systemd service, with CPU and memory limits, and touches nothing of Mount Zoom's.

From the laptop, on the van's Wi-Fi:

```sh
rsync -a --exclude .git --exclude .venv --exclude var --exclude .env \
  ./ van@192.168.1.87:~/van-display/
ssh van@192.168.1.87 'sudo bash ~/van-display/deploy/install.sh'
```

The install script:
- creates a `vandisplay` user (in the `bluetooth` group);
- copies the app to `/opt/van-display` and builds a virtualenv there;
- creates `/opt/van-display/.env` in live mode, using the Pi's own Chromium;
- installs and starts `van-display.service`.

Then add the Victron MACs and keys and restart:

```sh
ssh van@192.168.1.87
sudo nano /opt/van-display/.env
sudo systemctl restart van-display
curl -s localhost:8090/api/state | python3 -m json.tool
```

To update later, run the same `rsync` and `install.sh` again. Your `.env` is kept.

**Useful commands on the Pi:**

```sh
journalctl -u van-display -f                   # logs
systemctl status van-display                   # memory and CPU use against the limits
sudo systemctl stop van-display                # stop it; GPS and the stream are unaffected
```

**Limits.** These are set in `deploy/van-display.service`:
- `CPUQuota=50%` (half of one core), `Nice=10`, idle I/O priority
- `MemoryHigh=350M`, `MemoryMax=500M`
- `OOMScoreAdjust=500`, so if the Pi runs out of memory the kernel kills this service
  before GPS logging or the livestream.

The service listens on port 8090 on the LAN. The Cloudflare tunnel doesn't expose it.
Give the Pi a **DHCP reservation** (192.168.1.87) on the van's router so the display can
always find it.

## Flash the display

The firmware is [firmware/van-display.yaml](firmware/van-display.yaml), for ESPHome
2026.9.0 or newer.

**How it behaves.** The display runs on its own battery:
- Each time it wakes, it asks the Pi what to show and how long to sleep, downloads the
  screen, redraws, and sleeps again. The Pi decides by priority:

  | When | Wakes every |
  |---|---|
  | An alert showing, driving, the house battery within 5% of the low alert, a SmartShunt alarm, or a shore charger fault | 5 min |
  | Daytime | 15 min |
  | Night: 22:00 until sunrise (`VD_REFRESH_NIGHT_FROM_HOUR`) | 45 min |

  A low display battery doubles each interval (to at most an hour). The Pi can't wake the
  display, so a change shows at its next wake.
- The **right white button** wakes it at once. For the next ~20 s, **green** shows the
  next screen, **left white** the previous one, and **right white** refreshes.
- If the Pi can't be reached, the last image stays on screen, and its "Updated hh:mm" line
  shows how old it is.

**4 greys.** ESPHome can't yet drive the E1001 panel in 4-grey mode; its only 4-grey
model is for a different Seeed panel. So the display fetches `?depth=1`: the same image,
cut to pure black and white: anything darker than 75% grey becomes black
(`VD_MONO_THRESHOLD`, default 192). That keeps text crisp and at the weight the
designer intended. When ESPHome
adds 4-grey support for this panel, switch the URL to the plain PNG and the image `type`
to `GRAYSCALE`.

**Steps:**

1. Fill in the Wi-Fi details:
   ```sh
   cp firmware/secrets.example.yaml firmware/secrets.yaml   # gitignored
   ```
   Then edit `firmware/secrets.yaml` with the van's Wi-Fi name and password and an OTA
   password.
2. Check `server:` at the top of `firmware/van-display.yaml`. It should be the Pi's
   address, `http://192.168.1.87:8090`.
3. Connect the reTerminal by USB-C, press the right white button to wake it, then:
   ```sh
   .venv/bin/pip install esphome
   .venv/bin/esphome run firmware/van-display.yaml
   ```
   If the board isn't found, wake it with the right white button and try again: it
   can't be flashed while it's asleep.

**Later updates over Wi-Fi.** Wake the display, hold the **left white button for 3 s**
(the LED comes on and it stays awake), then run `esphome run firmware/van-display.yaml`
and choose the network option. Press reset afterwards to go back to sleeping.

## Project layout

```
van_display/
  app.py              HTTP API, and starts collectors and the renderer
  state.py            shared state, stale logic, /api/state schema
  estimates.py        alternator lower bound
  outlook.py          sunrise/sunset, "at sunrise" and "full by" estimates
  history.py          running average of the battery current
  track.py            van-display's own GPS track (Trip screen)
  mapdata.py          OpenStreetMap roads for the Trip map, cached on disk
  places.py           place names, offline (data/places.tsv from GeoNames)
  radar.py            RainViewer radar -> 1-bit overlay (+ radar_view.py; data/coast.json)
  alerts.py           when the alert screens are active (+ alert_view.py)
  mesh_view.py        Meshtastic screen fields
  runtime.py          settings changed from the settings page (web/settings.html)
  screens.py          every screen, in button order
  sun.py              sunrise and sunset, computed locally
  schedule.py         which screen the display shows next, and how long it sleeps
  view.py             state -> pre-formatted template fields (Home; shared helpers)
  collectors/         victron, gps, stream, starlink, weather, warnings, mesh, mock
  render/             Chromium rendering, 4-grey and 1-bit conversion
  templates/          one HTML file per screen (logic-free; see docs/FIELDS.md)
firmware/             ESPHome config for the reTerminal E1001
deploy/               systemd unit and the Pi install script
scripts/render_once.py
tests/
```

## Planned

Nothing at the moment.

To add a source, write a collector that calls `store.update(name, data)` and register
its stale threshold in `Settings.stale_after()`. To add a screen, add a view function to
`SCREENS` in `screens.py`, a template, and its fields in `docs/FIELDS.md`.
