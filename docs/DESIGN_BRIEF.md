# Design brief: van e-ink display

You're designing the screens for a small e-ink display mounted inside a campervan. It
shows the van's power system (battery, solar, alternator charging) and status (GPS,
livestream). This brief covers everything you need; you won't have access to the code.

**What to deliver now:** the **Home** screen, as one HTML/CSS template (format in §4).
**Also:** a short design-system note and layout proposals for the planned screens (§8),
so everything feels like one product.

---

## 1. Where and how it's seen

- It's a 7.5" e-paper panel (Seeed reTerminal E1001) on the wall of a campervan. People
  glance at it from about 1–2 m away, often in passing, sometimes in dim light.
- It runs on its own battery, so it refreshes **about every 15 minutes**, or when someone
  presses a button. Nothing moves or animates. The image just sits there until the next
  refresh, so the screen must make clear **how old** its data is.
- It has three physical buttons: next screen, previous screen, and refresh. You don't
  need to draw button labels.
- The main questions it answers, in order:
  1. How full is the battery, and is it going up or down?
  2. Is solar and/or the engine charging it, and how much?
  3. Is anything wrong or out of date?
  4. Is the van's GPS and livestream working?

## 2. The canvas

- **800 × 480 px**, landscape, white background. That's about 124 px per inch, so 16 px
  is roughly 3 mm tall.
- **Colours:** four greys: `#000`, `#555`, `#aaa`, `#fff`. Any other colour is rounded to
  the nearest of these.
- **Today the panel shows pure black and white.** The greys are turned into a dot
  pattern (dithering). So:
  - **all text and lines must be pure black** (`#000`) on white, or white on black;
  - use `#555` and `#aaa` **only for larger filled areas** such as bar fills, tinted panels
    and backgrounds behind black text. Grey text turns into fuzzy dots;
  - no lines thinner than 2 px.
- **Type sizes:** at least **16 px**, and bold below 20 px. Key numbers (battery %) should
  be big: 60 px or more. Add `-webkit-font-smoothing: none;` to `body`: smoothed
  edges turn grey and then into dots.
- **Fonts:** DejaVu Sans is available. To use something else, pick an open-licence font
  (e.g. from Google Fonts), name it, and we'll bundle it. Don't link to anything online:
  the van often has no internet, and the screen must still render.
- **No JavaScript, no images loaded from URLs, no web fonts from URLs.** Inline SVG
  shapes (icons, simple bars or arcs) are fine.

## 3. Rules that aren't negotiable

1. **Never present an estimate as a measurement.** The alternator figure and the
   battery's time remaining are estimates. Their text already includes the qualifier
   ("at least 254 W", "est. 20 h 10 m left"). Always show the whole string, with the
   qualifier right next to the number, never cut off, moved away, or made fainter. The
   alternator section must also keep its "Estimate: van loads hide some charging" note
   and its "(estimate)" heading, or something equally explicit.
2. **Out-of-date data must be obvious at a glance**, not hidden. When a section is stale,
   its last values are still shown, flagged, together with a note saying how old they
   are (see §5).
3. **Missing values show as `—`.** The design must still look intentional when a whole
   section is `—`.
4. **The template contains no logic** (§4). Every value arrives already formatted.

## 4. Deliverable format

A single file, `home.html`: plain HTML with CSS in a `<style>` block. Values are inserted
with `{{ field.name }}` placeholders (Jinja syntax). **Use only these placeholders**:
no `{% if %}`, no `{% for %}`, and no filters. All conditions are handled before the
template sees the data. You may use placeholders inside attributes, which is how state
styling works:

```html
<section class="battery {{ battery.class }}">
  <div class="soc">{{ battery.soc_text }}</div>
  <div class="bar"><div style="width: {{ battery.soc_pct }}%"></div></div>
  <div class="opt">{{ battery.time_remaining_text }}</div>
  <div class="stale-note opt">{{ battery.stale_text }}</div>
</section>
```

Two mechanisms replace logic:

- **Optional fields** are an empty string when there's nothing to show. Hide them with
  CSS: `.opt:empty { display: none; }`.
- **`class` fields** carry the state as a CSS class name (see §5). Style `.stale`,
  `.disabled` and `.inactive` however you like.

Set `html, body { width: 800px; height: 480px; overflow: hidden; margin: 0; }`.
Everything must fit, with no scrolling and no text overflowing its box. Design for the
**longest** example values in §6.

## 5. States to style

These are the values of the `*.class` fields:

| Class | Meaning | How it should look |
|---|---|---|
| `""` (empty) | Fresh data | Normal |
| `stale` | Data is old, or none has arrived yet. The last values are still shown | Clearly flagged: e.g. italic values, a black badge with the `stale_text` ("Data from 19:53 (12 min old)"), a hatched border. Must be readable in pure black and white |
| `disabled` | Source isn't set up | Calm and obviously "off". `stale_text` says "Not set up" |
| `inactive` | Alternator only: no estimate right now (engine off, not charging…) | De-emphasised. The `reason_text` says why |

## 6. Home screen fields

Every value is a ready-to-print string, except `battery.soc_pct`.

### Header

| Field | Example | Notes |
|---|---|---|
| `date_text` | `Thu 31 Dec` | When the data was read for this image |
| `time_text` | `19:53` | |
| `updated_text` | `Updated 19:53` | Important: the screen can sit unchanged for a while |
| `mock_text` | `MOCK DATA` | Usually empty. Optional; show it as a small badge |

### Battery: `battery.*` (measured by a SmartShunt)

| Field | Example | Notes |
|---|---|---|
| `battery.soc_text` | `82%` / `—` | State of charge. The hero number |
| `battery.soc_pct` | `82` | Whole number 0–100 for bar or arc sizes. It's 0 when unknown |
| `battery.voltage_text` | `13.39 V` | |
| `battery.current_text` | `+38.9 A` / `−5.3 A` | `+` charging, `−` discharging |
| `battery.power_text` | `+520 W` / `−70 W` | |
| `battery.flow_text` | `Charging` / `Discharging` / `Idle` | |
| `battery.consumed_text` | `36.0 Ah used` | |
| `battery.time_remaining_text` | `est. 1 d 6 h left` / `est. 20 h 10 m left` | **Estimate.** Optional: empty while charging |
| `battery.starter_text` | `Starter 28.10 V` | Engine battery. Optional |
| `battery.alarm_text` | `Low soc` / `Low voltage` | Optional. Rare, but must stand out |
| `battery.class` | see §5 | |
| `battery.stale_text` | `Data from 19:53 (12 min old)` / `No data yet` / `Not set up` | Optional |
| `battery.status_text` | `OK` / `stale` / `waiting` / `off` | Short status, e.g. for a summary strip |

### Solar: `solar.*` (measured by the solar charger)

| Field | Example | Notes |
|---|---|---|
| `solar.power_text` | `274 W` | From the panels |
| `solar.current_text` | `19.9 A` | Into the battery |
| `solar.yield_today_text` | `0.42 kWh today` | |
| `solar.charge_state_text` | `Bulk` / `Absorption` / `Float` / `Off` | |
| `solar.error_text` | `Battery voltage too high` | Optional. Rare, must stand out |
| `solar.class` | see §5 | |
| `solar.stale_text` | as for battery | Optional |
| `solar.status_text` | as for battery | |

### Alternator: `alternator.*` (**estimate**: worked out, not measured)

| Field | Example | Notes |
|---|---|---|
| `alternator.power_text` | `at least 254 W` / `—` | Only while driving |
| `alternator.current_text` | `at least 19.0 A` / `—` | |
| `alternator.reason_text` | `Engine off` / `Not charging` / `Solar data stale` / `No battery data` / `Waiting for readings` | Why there's no figure. Optional |
| `alternator.note_text` | `Estimate: van loads hide some charging` | Keep it near the figure |
| `alternator.class` | `""` / `inactive` | |

### Van status: `van.*`

| Field | Example | Notes |
|---|---|---|
| `van.position_text` | `-44.0037, 170.4774` / `—` | Lat, lon |
| `van.altitude_text` | `712 m` / `—` | |
| `van.fix_text` | `GPS fix` / `No GPS fix` / `GPS unavailable` | |
| `van.gps_class` | see §5 | |
| `van.gps_stale_text` | `Data from 19:53 (12 min old)` | Optional |
| `van.gps_status_text` | `OK` / `stale` / `waiting` | |
| `van.camera_text` | `Camera on` / `Camera off` / `—` | Livestream camera |
| `van.tunnel_text` | `Stream online` / `Stream offline` / `Stream unknown` / `—` | Whether people can watch it |
| `van.stream_class` | see §5 | |
| `van.stream_stale_text` | as above | Optional |
| `van.stream_status_text` | `OK` / `stale` / `waiting` | |

## 7. Example states to check your design against

These are realistic values. Your design should work for all of them. Fields not listed
in a state are empty strings (`""`), except the `*_status_text` fields: those are `OK`
unless the state says otherwise.

**A. Parked, sunny afternoon**
soc 91% (`soc_pct` 91), 13.42 V, +6.8 A, +91 W, Charging, 18.0 Ah used, Starter 24.62 V ·
solar 182 W, 13.1 A, 0.84 kWh today, Absorption · alternator `—`, reason "Engine off",
class `inactive` · GPS fix, -44.0040, 170.4770, 712 m · Camera on, Stream online.

**B. Driving**
82%, 13.39 V, +38.9 A, +520 W, Charging, 36.0 Ah used, Starter 28.10 V · solar 274 W,
19.9 A, 0.42 kWh today, Bulk · alternator "at least 254 W" / "at least 19.0 A", class
`""` · GPS fix, -44.0037, 170.4774 · Camera on, Stream online.

**C. Night, discharging**
64%, 13.18 V, −5.3 A, −70 W, Discharging, 72.0 Ah used, "est. 1 d 6 h left",
Starter 24.62 V · solar 0 W, 0.0 A, 1.12 kWh today, Off · alternator `—`, "Engine off",
`inactive` · GPS fix · Camera on, Stream offline.

**D. Something's wrong**
Battery fresh: 82%, −45.3 A, −591 W, Discharging, "est. 3 h 37 m left" · solar class
`stale`, last values 286 W / Bulk, stale_text "Data from 16:51 (10 min old)", status
`stale` · alternator `—`, "Solar data stale" · GPS class `stale`, "Data from 16:51
(10 min old)" · stream class `stale`, same note.

**E. Low battery**
9%, 12.71 V, −4.1 A, −52 W, Discharging, 182.0 Ah used, "est. 4 h 25 m left",
alarm "Low soc" · solar 0 W, Off · alternator `—`, "Engine off".

**F. Not set up yet / just started**
battery and solar class `disabled`, every value `—`, stale_text "Not set up", status
`off` · alternator `—`, "No battery data", `inactive` · GPS class `stale`,
"GPS unavailable", "No data yet", status `waiting`.

## 8. Planned screens: design system and proposals

These screens come later. For now, please give us:

1. **A short design-system note.** Grid, type scale, section headers, how stale and
   estimate states look, and any icons. Every screen should reuse it.
2. **For each screen below:** a rough layout (an ASCII sketch or a static HTML mock with
   made-up values is fine) and the **list of fields you'd want**, in the same style as §6:
   `name`, an example, notes. We'll build the data to match. Mark anything that would be
   an estimate.

The planned screens:
- **Trip:** today's track drawn as a line, distance, current speed, altitude, moving
  time, and livestream status.
- **Radar:** rain radar centred on the van, shown as 2–3 grey bands over a very simple
  map outline, with a timestamp. It must look sensible offline ("Radar unavailable —
  no internet").
- **Weather:** forecast for the next hours and days, sunrise and sunset, "Will we last
  the night?" (estimated battery at sunrise), and solar "Full by 14:30" (estimated).
- **Starlink:** online or offline, signal or obstructions, download and upload speeds,
  latency.
- **Meshtastic:** recent text messages, and nearby nodes with distance and last heard.
- **Alerts:** low battery and severe weather screens that take over automatically. They
  must be readable across the van: very large type, an unmistakable black/white
  treatment, and what to do next.

## 9. Checklist before you hand it over

- [ ] One `home.html`, CSS inline, 800 × 480, no scrolling or overflow with the longest
      examples
- [ ] Only `{{ … }}` placeholders from §6: no `{% %}`, no filters, no JavaScript, nothing
      loaded from the internet
- [ ] All text and lines pure black (or white on black); greys only in large fills
- [ ] Smallest text 16 px, and bold below 20 px
- [ ] Every estimate shown with its qualifier attached; the alternator is labelled as an
      estimate
- [ ] Each of states A–F checked, especially D (stale) and F (nothing set up)
- [ ] Design-system note and the §8 proposals
