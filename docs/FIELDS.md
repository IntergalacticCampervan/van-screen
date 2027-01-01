# Template fields

This is the reference for designing van-display screens. Templates live in
`van_display/templates/<screen>.html` and are plain HTML and CSS with
[Jinja](https://jinja.palletsprojects.com/) placeholders: write `{{ battery.soc_text }}`
where a value should appear. No logic is needed, so please don't add any. Every value
below is already formatted, including its units, signs and labels.

## The canvas

- Exactly **800 × 480 px**, white background.
- **Four greys:** `#000`, `#555`, `#aaa`, `#fff`. Other colours are rounded to the nearest of these.
- **Today the display shows black and white only.** ESPHome can't yet drive this panel in
  grey, so the image it shows is cut to 1-bit: anything darker than 75% grey becomes
  black, so `#555` and `#aaa` both turn black. Design in pure black and white, as the
  current Home does.
- **Fonts:** the current design uses **JetBrains Mono Bold**, bundled in
  `van_display/templates/fonts/` (Open Font License). The renderer embeds each bundled
  font into every page, so templates just name the family
  (`font-family: "JetBrains Mono"`). To add a font, put the `.ttf` in that folder and
  register it in `FONTS` in `van_display/render/renderer.py`. Never load fonts from the
  internet: the screens must work offline.
- **Design source:** the approved Home design (proofs, the Trip mock, and planned-screen
  references) is in `docs/design/canter/`.

## Conventions

- **Missing value:** prints as `—`.
- **Optional fields** are an empty string when there's nothing to show. Give the element
  `class="opt"` and it disappears (`.opt:empty { display: none }`).
- **`*class` fields** are CSS class names to put on an element:
  - `""`: fresh data
  - `"stale"`: the data is old, or none has arrived yet. Still show it, but visibly flagged
    (the placeholder uses italics and a black note).
  - `"disabled"`: that source isn't set up
  - `"inactive"`: used on the alternator only, when there's no estimate to show
- **`*stale_text` fields** say how old the data is, e.g. `Data from 16:02 (12 min old)`
  `No data yet` or `Not set up`. They're empty when the data is fresh.
- **Estimates always carry their qualifier inside the text** (`at least 180 W`,
  `est. 20 h 10 m left`). Show the whole string: never cut the qualifier off or move it
  away from the number.

## Live previews while designing

Run the service in mock mode (see the README), then open:

- `http://localhost:8090/screen/home.html`: the live page, in a browser at 800 × 480
- `http://localhost:8090/api/view/home`: every field and its current value
- `http://localhost:8090/screen/home.png`: the 4-grey image
- `http://localhost:8090/screen/home.png?depth=1`: what the display actually shows

`python scripts/render_once.py` saves every mock scenario (day, night, driving, low,
failing) to `var/preview/`.

## Home screen (`home.html`)

### Header

| Field | Example | Notes |
|---|---|---|
| `date_text` | `Thu 31 Dec` | When the data was read for this image |
| `time_text` | `16:20` | |
| `updated_text` | `Updated 16:20` | |
| `mock_text` | `MOCK DATA` | Empty with real data. Use `class="opt"` |

### Battery (SmartShunt): `battery.*`

| Field | Example | Notes |
|---|---|---|
| `battery.soc_text` | `82%` | State of charge |
| `battery.soc_pct` | `82` | A whole number from 0 to 100, for bar widths: `style="width: {{ battery.soc_pct }}%"`. It's 0 when unknown, so check `soc_text` |
| `battery.voltage_text` | `13.21 V` | |
| `battery.current_text` | `−4.2 A` / `+25.0 A` | `+` means charging, `−` means discharging |
| `battery.power_text` | `−55 W` | Same sign rule |
| `battery.flow_text` | `Charging` / `Discharging` / `Idle` | |
| `battery.consumed_text` | `12.6 Ah used` | |
| `battery.time_remaining_text` | `est. 20 h 10 m left` | This is the shunt's **estimate**. It's empty while charging or when unknown. Optional |
| `battery.starter_text` | `Starter 24.62 V` | Starter battery voltage, from the shunt's aux input. Optional |
| `battery.alarm_text` | `Low soc` | The shunt's alarm, if one is active. Optional |
| `battery.class` | `""` / `stale` | |
| `battery.stale_text` | `Data from 16:02 (12 min old)` | Optional |
| `battery.status_text` | `OK` / `stale` / `waiting` / `off` | For a small status line |

### Solar (SmartSolar MPPT): `solar.*`

| Field | Example | Notes |
|---|---|---|
| `solar.power_text` | `142 W` | Power coming from the panels |
| `solar.current_text` | `10.6 A` | Current the charger sends to the battery |
| `solar.yield_today_text` | `0.42 kWh today` | |
| `solar.charge_state_text` | `Bulk` / `Absorption` / `Float` / `Off` | |
| `solar.error_text` | `Battery voltage too high` | Charger error, if any. Optional |
| `solar.class` | `""` / `stale` | |
| `solar.stale_text` | `Data from 16:02 (12 min old)` | Optional |
| `solar.status_text` | `OK` / `stale` / `waiting` / `off` | |

### Alternator (estimate): `alternator.*`

The Orion DC-DC charger reports nothing, so this is worked out as battery current
minus solar current. Van loads hide part of the charging, so the true figure is higher.
It's only shown while the starter battery voltage says the engine is charging.

| Field | Example | Notes |
|---|---|---|
| `alternator.power_text` | `at least 180 W` | `—` when there's no estimate. Not used by the current Home design |
| `alternator.current_text` | `at least 13.6 A` | `—` when there's no estimate |
| `alternator.reason_text` | `Engine off` / `Not charging` / `Solar data stale` | Why there's no estimate. Empty when there is one. Optional. Home's CSS draws the pipe as idle for exactly `Engine off` and `Not charging` |
| `alternator.note_text` | `Estimate: van loads hide some charging` | Not used by the current Home design, which relies on "at least" in the figure |
| `alternator.class` | `""` / `inactive` | |

### Van load: `load.*`

Shown as **DRAW** on the van diagram: what the van itself is using. Every measured input
(solar from the MPPT, the shore charger when it's charging) goes either into the house
battery or into the van, so

    van load = solar + shore − current into the battery (SmartShunt, + = charging)

With no input (e.g. at night) that is simply the shunt's discharge current: a measurement,
shown plainly. With an input it is worked out from several devices, so it is prefixed
`est.`. Nothing measures the alternator (the Orion DC-DC), so DRAW falls back to the
shunt's measured discharge unless the engine is known to be off (starter battery below
`VD_ENGINE_RUNNING_V`) and the shunt and solar readings are fresh and taken within 10 s
of each other. The fallback shows only what the battery adds, not the whole van load.

| Field | Example | Notes |
|---|---|---|
| `load.current_text` | `2.9 A` / `est. 5.3 A` / `0.0 A` / `—` | Plain when measured, `est. …` when worked out (see above); `0.0 A` when measured while charging or idle, e.g. with the engine running; `—` when the shunt's data is stale or missing. Home's CSS keys on `0.0 A` / `est. 0.0 A` (hollow pipe) and `—` (dashed pipe) |

### Shore charger: `shore.*`

The Victron Blue Smart charger, drawn as an inlet at the back of the van with its reading
underneath. The charger runs on mains power, so it only broadcasts while plugged in: not
hearing from it means **off** (unplugged). A charger out of Bluetooth range looks the
same, and that can't be told apart.

| Field | Example | Notes |
|---|---|---|
| `shore.class` | `""` / `idle` / `off` / `fault` / `disabled` | `""`: charging (solid run into the battery). `idle`: plugged in, not charging (e.g. float at 0 A). `off`: not heard (unplugged). `fault`: the charger reports an error. `disabled`: no charger set up; hide it all |
| `shore.current_text` | `12.4 A` / `0.0 A` / `off` | Measured output current into the battery; `off` when not heard |
| `shore.state_text` | `Absorption` / `since 14:32` / `Charger hot` | Charge state; when off, when it was last heard (if since the service started); with a fault, the fault in ≤ 12 characters |
| `shore.error_text` | `Shore charger: temperature charger` | The full fault, for layouts with room. Empty without a fault |

### Starlink: `starlink.*`

Read from the dish's local API every 30 s. **The rates are the traffic passing through
the dish right now, not the connection's capacity.** Capacity needs a speed test, which
uses data, so none is run. The same fields are used on Home and on the Starlink screen.

| Field | Example | Notes |
|---|---|---|
| `starlink.state_text` | `Online` / `Offline` / `Unknown` / `Not set up` | `Offline` only when the dish confirms it. Home's CSS keys on `Offline` |
| `starlink.big_state_text` | `ONLINE` / `OFFLINE` | Upper-case copy for the Starlink screen's headline |
| `starlink.detail_text` | `Searching` / `Obstructed` / `Stowed` | Why the dish says it's offline. Optional |
| `starlink.class` | `""` / `stale` / `disabled` | |
| `starlink.download_text` | `3.8 Mb/s` / `87 Mb/s` / `0 Mb/s` / `—` | Download traffic now. Eight characters at most |
| `starlink.upload_text` | `0.2 Mb/s` / `—` | Upload traffic now |
| `starlink.download_value_text` | `3.8` | The number alone, for layouts that print the unit separately |
| `starlink.upload_value_text` | `0.2` | |
| `starlink.latency_value_text` | `18` | Ping to the Starlink point of presence, in ms |
| `starlink.obstruction_text` | `11.6%` / `—` | Share of the sky view that's obstructed |
| `starlink.alerts_text` | `Is heating, Thermal throttle` | The dish's active alerts. Optional |
| `starlink.contact_text` | `Last contact 20:31` / `No contact yet` | When the dish last answered |
| `starlink.age_text` | `10m old` | Only when stale. Seven characters at most |
| `starlink.stale_text` | `Data from 20:21 (10 min old)` / `Not set up` | Optional |

### Van status: `van.*`

| Field | Example | Notes |
|---|---|---|
| `van.position_text` | `-44.0040, 170.4770` | Latitude, longitude. `—` without a fix |
| `van.altitude_text` | `712 m` | |
| `van.place_text` | `Lake Tekapo` / `8 km NE of Fairlie` / `—` | Where the van is, in words, from the last GPS fix. Worked out offline from a list of New Zealand places (GeoNames). At most 25 characters |
| `van.fix_text` | `GPS fix` / `No GPS fix` / `GPS unavailable` | |
| `van.gps_class` | `""` / `stale` | |
| `van.gps_stale_text` | `Data from 16:02 (12 min old)` | Optional |
| `van.gps_status_text` | `OK` / `stale` / `waiting` | |
| `van.camera_text` | `Camera on` / `Camera off` | The livestream camera |
| `van.tunnel_text` | `Stream online` / `Stream offline` / `Stream unknown` | Whether the stream can be reached from the internet |
| `van.stream_class` | `""` / `stale` | |
| `van.stream_stale_text` | `Data from 16:02 (12 min old)` | Optional |
| `van.stream_status_text` | `OK` / `stale` / `waiting` | |

## Starlink screen (`starlink.html`)

Uses the header fields (`date_text`, `time_text`, `updated_text`, `mock_text`) and the
`starlink.*` fields above.

## Trip screen (`trip.html`)

Header fields, the `van.*` fields from Home, and `trip.*`. Roads come from OpenStreetMap:
fetched in the background when there's internet and kept on the Pi, so once an area has
been seen its roads show offline too. Detail follows the scale: every street in town,
main roads only across a region. van-display keeps its own
track from the GPS fixes it polls. gps-api reports no speed, so speed, distance and
moving time are worked out from successive fixes, and they always carry `est.`.

| Field | Example | Notes |
|---|---|---|
| `trip.track_path` | `M90 292L130 282 …` | SVG path of today's track (since local midnight), already projected into the plot (x 50–480, y 95–340, north up). A gap of over 10 min starts a new line. Empty with no track |
| `trip.start_x`, `trip.start_y` | `90`, `292` | First point of the day, in canvas pixels |
| `trip.end_x`, `trip.end_y` | `417`, `133` | Latest point |
| `trip.start_label_x`, `trip.start_label_y` | `106`, `325` | Where to put `start_text`: beside the marker, kept inside the frame |
| `trip.end_label_x`, `trip.end_label_y` | `433`, `117` | Where to put `fix_time_text` |
| `trip.start_text` | `08:12` | Time of the first point |
| `trip.fix_time_text` | `11:40` | Time of the latest point |
| `trip.scale_text` | `20 km` / `500 m` | Length of the scale bar |
| `trip.scale_path` | `M31 364V374H131V364` | The scale bar, drawn at that length |
| `trip.class` | `""` / `empty` | `empty` when there's no track today: hide the markers and scale |
| `trip.empty_text` | `No driving logged today` | Optional |
| `trip.main_roads_path` | `M20 300L41 296…` | Main roads (motorway, trunk, primary) in the frame, as one SVG path. Clip it to the frame (x 16–504, y 67–398). Empty until roads are cached |
| `trip.roads_path` | | Secondary and tertiary roads, the same way |
| `trip.streets_path` | | Local streets, only when the map shows under ~8 km across |
| `trip.map_credit_text` | `© OpenStreetMap contributors` | Required whenever roads are drawn (ODbL). Empty when there are none |
| `trip.distance_text` | `est. 102.2 km` | Distance today |
| `trip.speed_text` | `est. 72 km/h` / `Parked` / `—` | From the last two fixes; `—` when they're too old |
| `trip.moving_text` | `est. 3 h 07 m` | Time spent moving today |

## Weather screen (`weather.html`)

The designer's Canter Weather layout (`docs/design/canter-weather/`, proofs included).
Uses `date_text`, `updated_text`, `mock_text` and `weather.*`. Numbers the layout needs
(chart positions, sizes, opacities) are worked out here, so the template stays logic-free.

Data: Open-Meteo (needs internet; CC BY 4.0, so keep the "Open-Meteo" credit). The
"current" conditions are Open-Meteo's model for the van's position, not a weather
station. Open-Meteo has no cloud base, so the design's BASE AGL row is left out. Sunrise and sunset are
worked out on the Pi from GPS, so they work offline. "At sunrise" and "full by" are
estimates and carry `est.`.

Over an hour old, the forecast is marked stale: a banner covers the header, the last
readings stay, and the estimates that need the forecast are withheld. The night-time
"at sunrise" estimate needs only the battery, so it stays.

| Field | Example | Notes |
|---|---|---|
| `weather.place_text` | `LAKE TEKAPO` | Nearest town to the van (or to the forecast, without GPS). At most 16 characters |
| `weather.mock_opacity` | `1` / `0` | Show the MOCK DATA box |
| `weather.icon` | `broken` | Sky symbol: `sun`, `clear-night`, `broken`, `cloud`, `fog`, `rain`, `snow` or `none` |
| `weather.temp_text` | `15°` / `−12°` | Air temperature now, °C |
| `weather.temp_size` | `64` / `49` | Font size: smaller for 4+ characters |
| `weather.condition_text` | `Partly cloudy` | At most 16 characters |
| `weather.from_text` | `NW 310°` / `CALM` / `—` | Where the wind comes from, from true north |
| `weather.wind_deg` | `310` | Pointer rotation (it points into the wind, from its source) |
| `weather.wind_opacity` | `1` / `0` | `0` hides the pointer: calm or unknown direction |
| `weather.speed_text` | `14 kt` | Sustained wind, knots |
| `weather.wind_size` | `39` / `33` | Font size: smaller for long speeds |
| `weather.gust_text` | `GUST 23 kt` / `GUST —` | |
| `weather.visibility_text` | `10+ km` / `2.5 km` / `800 m` | |
| `weather.dew_text` | `9°C` | Dew point |
| `weather.pressure_text` | `1016 hPa` | Mean sea level pressure |
| `weather.hour_1.time_text`, `weather.hour_2.time_text`, `weather.hour_3.time_text`, `weather.hour_4.time_text`, `weather.hour_5.time_text`, `weather.hour_6.time_text` | `20:00` | The next six whole hours, local time. Each keeps its slot even with no data |
| `weather.hour_1.temp_text`, `weather.hour_2.temp_text`, `weather.hour_3.temp_text`, `weather.hour_4.temp_text`, `weather.hour_5.temp_text`, `weather.hour_6.temp_text` | `14°` / `—` | Forecast temperature |
| `weather.hour_1.dot_y`, `weather.hour_2.dot_y`, `weather.hour_3.dot_y`, `weather.hour_4.dot_y`, `weather.hour_5.dot_y`, `weather.hour_6.dot_y`, `weather.hour_1.dot_r`, `weather.hour_2.dot_r`, `weather.hour_3.dot_r`, `weather.hour_4.dot_r`, `weather.hour_5.dot_r`, `weather.hour_6.dot_r`, `weather.hour_1.label_y`, `weather.hour_2.label_y`, `weather.hour_3.label_y`, `weather.hour_4.label_y`, `weather.hour_5.label_y`, `weather.hour_6.label_y` | `230`, `5`, `220` | The temperature dot and its label. `dot_r` 0 when there's no value |
| `weather.hour_1.rain_text`, `weather.hour_2.rain_text`, `weather.hour_3.rain_text`, `weather.hour_4.rain_text`, `weather.hour_5.rain_text`, `weather.hour_6.rain_text` | `30%` / `0%` / `—` | Chance of rain |
| `weather.hour_1.rain_y`, `weather.hour_2.rain_y`, `weather.hour_3.rain_y`, `weather.hour_4.rain_y`, `weather.hour_5.rain_y`, `weather.hour_6.rain_y`, `weather.hour_1.rain_height`, `weather.hour_2.rain_height`, `weather.hour_3.rain_height`, `weather.hour_4.rain_height`, `weather.hour_5.rain_height`, `weather.hour_6.rain_height`, `weather.hour_1.rain_label_y`, `weather.hour_2.rain_label_y`, `weather.hour_3.rain_label_y`, `weather.hour_4.rain_label_y`, `weather.hour_5.rain_label_y`, `weather.hour_6.rain_label_y` | `319`, `13`, `312` | The rain bar (height 0 for 0%) and its label |
| `weather.trend_path` | `M164 230L277 236…` | The temperature line; a missing hour breaks it. `M0 0` with no data |
| `weather.day_1.name_text`, `weather.day_2.name_text`, `weather.day_3.name_text` | `FRI` | The next three days, starting tomorrow |
| `weather.day_1.icon`, `weather.day_2.icon`, `weather.day_3.icon` | `rain` | Same symbols as `weather.icon` |
| `weather.day_1.range_text`, `weather.day_2.range_text`, `weather.day_3.range_text` | `9 / 15°` | Low / high, °C |
| `weather.sunrise_text` | `05:57` | The next sunrise at the van |
| `weather.sunset_text` | `21:23` | The next sunset at the van |
| `weather.soc_at_sunrise_text` | `est. 46%` / `—` | Battery charge at the next sunrise. At night: the last 30 min's average current carried on. In daylight: forecast solar until sunset, then the van's load overnight |
| `weather.full_by_text` | `est. full by 14:30` / `est. not full today` / `Full now` / `Weather stale` / `Panel size unset` / `Learning load` | When solar should have the battery full, up to the next sunset; otherwise why there's no estimate. At most 19 characters |
| `weather.status_opacity` | `1` / `0` | Show the status banner over the header |
| `weather.status_text` | `WEATHER   STALE 18:40 (73 min old)` / `WEATHER   No data yet` | Empty while the forecast is fresh |

## Radar screen (`radar.html`)

Header fields, `van.place_text` and `van.fix_text` from Home, and `radar.*`. Rain radar
from RainViewer (needs internet; credit it on screen), refreshed every 5 minutes, at the
best detail the free API gives: about 215 km across. The display is 1-bit, so the three
rain bands are black-and-white patterns already drawn into the overlay image: dots =
light (15–29 dBZ, about 0.5–2.5 mm/h), hatching = moderate (30–39 dBZ), solid = heavy
(40 dBZ and up). Use the same patterns in the legend (`radar.html` defines them).
Drizzle under 15 dBZ isn't drawn.

`radar.class` picks the layout: `""` or `stale` show the map; `unavailable` shows the
message instead (no frame yet, or the last one is over 3 hours old).

| Field | Example | Notes |
|---|---|---|
| `radar.class` | `""` / `stale` / `unavailable` | `stale` when the picture is over 90 min old (it normally changes hourly) |
| `radar.image_url` | `data:image/png;base64,…` | The rain overlay, 488×331 px, for `x=16 y=67` with `image-rendering:pixelated`. White under the patterns where it rains, transparent elsewhere. Empty when unavailable |
| `radar.frame_time_text` | `19:20` | When the radar picture last changed. For New Zealand that's about hourly: RainViewer repeats the picture in its 10-minute frames between updates |
| `radar.age_text` | `8 min old` | |
| `radar.stale_text` | `Radar from 17:20 (2 h old)` | Optional |
| `radar.unavailable_text` | `Radar unavailable` | Empty while there's a frame |
| `radar.reason_text` | `No internet` / `Waiting for GPS` / `Waiting for the first frame` / `Last radar 5 h old` | Empty while there's a frame |
| `radar.coast_path` | `M16 120L40 118…` | Coastline in the frame, as one SVG path (Natural Earth, simplified). Clip to the frame |
| `radar.lakes_path` | | Large lakes, the same way |
| `radar.van_x`, `radar.van_y` | `260`, `232` | The van's position: the frame is centred on where it was when the radar was fetched |
| `radar.town_1.name_text`, `radar.town_2.name_text`, `radar.town_3.name_text`, `radar.town_4.name_text` | `Twizel` | Up to four towns (over 1,000 people) for orientation, spaced apart and clear of the corners |
| `radar.town_1.class`, `radar.town_2.class`, `radar.town_3.class`, `radar.town_4.class` | `""` / `none` | `none` when there's no town for that slot: hide it |
| `radar.town_1.x`, `radar.town_2.x`, `radar.town_3.x`, `radar.town_4.x`, `radar.town_1.y`, `radar.town_2.y`, `radar.town_3.y`, `radar.town_4.y` | `191`, `295` | Town marker position |
| `radar.town_1.label_x`, `radar.town_2.label_x`, `radar.town_3.label_x`, `radar.town_4.label_x`, `radar.town_1.label_y`, `radar.town_2.label_y`, `radar.town_3.label_y`, `radar.town_4.label_y` | `201`, `300` | Where its name goes (left-aligned text), beside the marker |
| `radar.scale_text` | `50 km` | |
| `radar.scale_path` | `M31 364V374H145V364` | Scale bar at that length |
| `radar.credit_text` | `Weather data by RainViewer` | Required while the radar is shown |
| `radar.motion_class` | `""` / `still` | `still`: no arrow (barely moving, too little rain, or no clear match); show `motion_text` alone |
| `radar.motion_rotate` | `90` | Degrees clockwise from north that the rain is heading. Rotate an up-pointing arrow by it |
| `radar.motion_text` | `E · est. 26 km/h` / `Too little rain` / `No clear movement` / `Barely moving` | An estimate: found by lining up this picture's rain with the one before it (about an hour earlier for New Zealand) |

## Meshtastic screen (`mesh.html`)

Header fields and `mesh.*`: the three newest text messages the van's node has received,
beside the nodes heard in the last hour (newest first). Messages are kept on the Pi, so
they survive a restart or an unplugged node. Nothing is ever sent to the mesh. Shown only
when `VD_MESH_TARGET` is set. Messages are newest first (`message_1`), nodes most recently
heard first (`node_1`).

Distances are straight lines from the van's GPS to the position each node last reported.
Nodes often round their position on purpose (privacy), so this is an estimate: the column
header says `EST. KM`.

| Field | Example | Notes |
|---|---|---|
| `mesh.class` | `""` / `stale` / `disabled` | `stale` when the node isn't connected: show `stale_text` |
| `mesh.stale_text` | `Not connected since 19:53` / `Connecting to the node…` | Empty when connected |
| `mesh.empty_text` | `No messages yet` | Empty when there are messages |
| `mesh.message_1.class`, `mesh.message_2.class`, `mesh.message_3.class` | `""` / `none` | `none`: no message in this slot, hide it |
| `mesh.message_1.sender_text`, `mesh.message_2.sender_text`, `mesh.message_3.sender_text` | `Ridge` / `Pine · DM` | The sender's long name (≤ 24 characters); `· DM` for a direct message |
| `mesh.message_1.time_text`, `mesh.message_2.time_text`, `mesh.message_3.time_text` | `19:51` / `Wed` | When it arrived: the time today, otherwise the weekday |
| `mesh.message_1.line1_text`, `mesh.message_2.line1_text`, `mesh.message_3.line1_text` | `Track clear to the gate. Meet by the` | The message, wrapped at words to 36 characters a line |
| `mesh.message_1.line2_text`, `mesh.message_2.line2_text`, `mesh.message_3.line2_text` | `river when you're through.` | The rest; ends with `…` if it didn't fit. Often empty |
| `mesh.node_1.class`, `mesh.node_2.class`, `mesh.node_3.class`, `mesh.node_4.class`, `mesh.node_5.class` | `""` / `none` | `none`: no node in this slot |
| `mesh.node_1.name_text`, `mesh.node_2.name_text`, `mesh.node_3.name_text`, `mesh.node_4.name_text`, `mesh.node_5.name_text` | `Kepler Hut` | Long name, ≤ 11 characters (cut with `…`) |
| `mesh.node_1.distance_text`, `mesh.node_2.distance_text`, `mesh.node_3.distance_text`, `mesh.node_4.distance_text`, `mesh.node_5.distance_text` | `1.2 km` / `14 km` / `—` | Estimate (see above); `—` with no position from the node or no GPS fix |
| `mesh.node_1.age_text`, `mesh.node_2.age_text`, `mesh.node_3.age_text`, `mesh.node_4.age_text`, `mesh.node_5.age_text` | `2m` / `1h` | Since it was last heard |
| `mesh.nodes_text` | `Heard in last hour` / `None heard in last hour` | |

## Alert screens (`low_battery.html`, `severe_weather.html`)

These take over the display while their alert is active (the display then wakes every
5 minutes). Otherwise they're never shown and the buttons skip them. If both are active
they take turns. Both use `mock_text` from the header fields, and `alert.*`.

**Low battery** is active when the house battery is at or under 50% (`VD_LOW_BATTERY_SOC`)
and not charging, or the SmartShunt raises a low-voltage or low-SoC alarm. It stays on
until the battery is 3% above the threshold.

**Severe weather** is active while an orange or red MetService warning covers the van's
position (its area polygon), from when it's issued until it expires. Yellow watches don't
take over. Data: MetService, CC BY 4.0 (`footer_text` carries the credit).

| Field | Example | Notes |
|---|---|---|
| `alert.soc_text` | `9%` | Low battery: state of charge, measured by the SmartShunt |
| `alert.event_text` | `WIND` / `RAIN` / `SNOW` / `STORMS` | Severe weather: what the warning is for |
| `alert.detail_text` | `Discharging −52 W` / `Low voltage alarm · 11.62 V` / `Mackenzie Basin   Until 23:00` / `Tararua Range   From 02:00 until 16:00` | At most 44 characters. Severe weather: the warning's area, and when (a day name when it isn't today) |
| `alert.action_text` | `Switch off non-essential loads` / `Check the latest warning` / `Red warning: act now` | |
| `alert.footer_text` | `Updated 04:21` / `Data from 04:10 (12 min old)` / `MetService orange warning · Issued 19:40 · +1 more · offline` | Low battery: when, or how old the battery data is. Severe weather: source, level, issue time; `+N more` when other warnings also cover the van; `offline` when the feed can't be reached (saved warnings still count until they expire) |

## Adding a screen (for developers)

1. Write a function (in `van_display/view.py` or its own `*_view.py`) that turns a state
   snapshot into fields, and register it in `SCREENS` in `van_display/screens.py`. The
   order of `SCREENS` is the button order. `alert=True` makes it take over while available.
2. Add `templates/<name>.html`.
3. Document its fields here. `tests/test_view.py` checks that the docs and the code agree.
