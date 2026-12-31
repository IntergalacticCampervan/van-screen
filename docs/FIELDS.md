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
  grey, so the image it shows is dithered to 1-bit. Keep **text and thin lines pure
  black**; use the greys only for larger fills such as bars and backgrounds.
- **Fonts:** DejaVu Sans is installed on the Pi. To use another font, put the file in
  `van_display/templates/` and load it with `@font-face`. Never load fonts from the
  internet: the screens must work offline.
- `base.css` holds shared styles. A template pulls it in with `{% include "base.css" %}`
  inside its `<style>`.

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
| `battery.starter_text` | `Starter 12.62 V` | Starter battery voltage, from the shunt's aux input. Optional |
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
| `alternator.power_text` | `at least 180 W` | `—` when there's no estimate |
| `alternator.current_text` | `at least 13.6 A` | `—` when there's no estimate |
| `alternator.reason_text` | `Engine off` / `Not charging` / `Solar data stale` | Why there's no estimate. Empty when there is one. Optional |
| `alternator.note_text` | `Estimate: van loads hide some charging` | Keep this somewhere near the number |
| `alternator.class` | `""` / `inactive` | |

### Van status: `van.*`

| Field | Example | Notes |
|---|---|---|
| `van.position_text` | `-44.0040, 170.4770` | Latitude, longitude. `—` without a fix |
| `van.altitude_text` | `712 m` | |
| `van.fix_text` | `GPS fix` / `No GPS fix` / `GPS unavailable` | |
| `van.gps_class` | `""` / `stale` | |
| `van.gps_stale_text` | `Data from 16:02 (12 min old)` | Optional |
| `van.gps_status_text` | `OK` / `stale` / `waiting` | |
| `van.camera_text` | `Camera on` / `Camera off` | The livestream camera |
| `van.tunnel_text` | `Stream online` / `Stream offline` / `Stream unknown` | Whether the stream can be reached from the internet |
| `van.stream_class` | `""` / `stale` | |
| `van.stream_stale_text` | `Data from 16:02 (12 min old)` | Optional |
| `van.stream_status_text` | `OK` / `stale` / `waiting` | |

## Adding a screen (for developers)

1. Write a function in `van_display/view.py` that turns a state snapshot into fields, and
   register it in `SCREENS`. The order of `SCREENS` is the button order.
2. Add `templates/<name>.html`.
3. Document its fields here. `tests/test_view.py` checks that the docs and the code agree.
