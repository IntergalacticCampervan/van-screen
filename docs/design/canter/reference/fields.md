# Canter display reference

## Planned screens

The layouts use fictional data. Radar and the alert screens each have two examples. The tables below propose preformatted values for each screen.

## Common fields

| Field | Example | Use |
| --- | --- | --- |
| `date_text` | Thu 31 Dec | Snapshot date in van local time. |
| `time_text` | 19:53 | Snapshot time in the document title. |
| `updated_text` | Updated 19:53 | Visible timestamp. |
| `mock_text` | MOCK DATA | Empty on real data. |
| `source.class` | stale | Replace source with the relevant feed name. Use an empty string for fresh data, stale for old or waiting, disabled when unconfigured. |
| `source.stale_text` | Data from 19:43 (10 min old) | Show beside the affected readings. Use “No data yet” for first contact. |
| `source.status_text` | waiting | Short channel status where needed. |

## Trip

North up. Draw sparse 2 px dotted elevation contours beneath the 5 px track. Leave a white gap around the route and text. The sketch uses illustrative contours. In production project cached terrain into the same coordinates as GPS, simplify for the current zoom and omit the layer if unavailable. Keep the last valid track and flag its age if GPS drops out.

| Field | Example | Use |
| --- | --- | --- |
| `trip.track_path` | M90 292L130 282 … | Projected GPS fixes from local midnight. Start a new subpath after a gap. |
| `trip.contour_path` | M20 219C74 216 … | Optional projected contour segments. Leave empty without local terrain data. |
| `trip.scale_text` | 5 km | Scale bar length on this plot. |
| `trip.start_text` | 08:12 | First valid fix today. |
| `trip.fix_time_text` | 19:53 | Last valid fix. Marker at the last track point. |
| `trip.distance_text` | est. 86.4 km | GPS distance estimate, summed over valid segments. |
| `trip.speed_text` | 52 km/h | GPS ground speed at the fix time. |
| `van.altitude_text` | 712 m | Last GPS altitude. |
| `trip.moving_text` | est. 1 h 48 m | Estimate from timestamped movement. |
| `van.fix_text` | GPS fix | Use GPS status and age from Home. |
| `van.camera_text` | Camera on | Local device. |
| `van.tunnel_text` | Stream online | Remote viewer access and stream age. |

## Radar

The map is schematic. Use a white halo around the van marker. Show the frame time separately from the display update. With a cached frame show its age in reverse. With no usable frame remove the returns and legend.

| Field | Example | Use |
| --- | --- | --- |
| `radar.outline_path` | M49 65L56 101 … | Simple local outline projected around the fix. |
| `radar.light_path` | M73 209L102 163 … | Light rain polygons, #aaa. |
| `radar.moderate_path` | M129 185L223 123 … | Moderate rain, #555. |
| `radar.heavy_path` | M183 169L224 141 … | Heavy rain, #000. Use the provider’s bands. |
| `radar.scale_text` | 5 km | Distance across the scale bar. |
| `radar.frame_text` | 19:45 | Radar observation time in van local time. |
| `radar.age_text` | 8 min old | Frame age when rendered. |
| `radar.unavailable_text` | Radar unavailable — no internet | Show in place of radar imagery when no usable frame exists. |
| `van.position_text` | -44.0037, 170.4774 | Plot centre. Require a valid fix. |

An empty map can look like clear skies. Use this explicit offline state instead.

## Weather

Keep the projected morning charge beside the forecast. If inputs are stale or insufficient, withhold the projection and show a short reason. Do not infer a safe overnight reserve from a percentage alone.

| Field | Example | Use |
| --- | --- | --- |
| `weather.hour_1.time_text` | 20:00 | Six consecutive local hours. Repeat through hour_6. |
| `weather.hour_1.temp_text` | 14° | Forecast air temperature in °C. |
| `weather.hour_1.rain_text` | 5% | Forecast chance of rain. |
| `weather.day_1.name_text` | Fri | Next three days, through day_3. |
| `weather.day_1.summary_text` | Rain | Short forecast. |
| `weather.day_1.range_text` | 9 / 15° | Forecast min / max in °C. |
| `weather.sunrise_text` | Sunrise 05:57 | Next sunrise at the van. |
| `weather.sunset_text` | Sunset 21:27 | Next sunset at the van. |
| `weather.soc_at_sunrise_text` | est. 46% | Estimate from usable energy and overnight load. |
| `weather.full_by_text` | est. full by 14:30 | Estimate from forecast yield and demand. |

## Starlink

Show offline only on a confirmed result. When the terminal cannot be queried, identify the last observation as stale. Use available tests and avoid starting a speed test on every refresh.

| Field | Example | Use |
| --- | --- | --- |
| `starlink.state_text` | Online | Internet reachability, independent of dish contact. |
| `starlink.obstruction_text` | 1.4% | Reported obstruction fraction. Use — if absent. |
| `starlink.download_text` | 87 Mb/s | Latest measured download test. |
| `starlink.upload_text` | 12 Mb/s | Latest measured upload test. |
| `starlink.latency_text` | 42 ms | Measured round trip. |
| `starlink.test_text` | Speed test 19:45 | Time of these measurements. |
| `starlink.contact_text` | Last contact 19:53 | Last successful device query. |

## Meshtastic

Messages sit beside the most recently heard nodes. A relayed message does not prove a direct radio path. Use a dash for unknown distance.

| Field | Example | Use |
| --- | --- | --- |
| `mesh.message_1.sender_text` | Ridge | Three newest messages, through message_3. |
| `mesh.message_1.time_text` | 19:51 | Local receipt time. |
| `mesh.message_1.line1_text` | Track clear to the gate. | First of two pre-wrapped lines. Escape text. |
| `mesh.message_1.line2_text` | Meet by the river. | Optional continuation. End longer previews with … |
| `mesh.node_1.name_text` | Ridge | Up to five short names, sorted by last heard. |
| `mesh.node_1.distance_text` | 1.2 km | Estimated straight-line range from known coordinates. |
| `mesh.node_1.age_text` | 2m | Age at refresh. |

## Alerts

Take over on the next available refresh when an alarm is confirmed. Keep the warning visible until a valid clear or expiry. Mark unverified data as stale. Do not present a 15-minute snapshot as a continuous alarm.

| Field | Example | Use |
| --- | --- | --- |
| `alert.type_text` | LOW BATTERY | Also SEVERE WEATHER. |
| `alert.value_text` | 9% | Measured SOC or a short hazard heading. |
| `alert.detail_text` | Discharging   −52 W | Observed flow or affected location and validity. |
| `alert.action_text` | Switch off non-essential loads | One approved action. For weather use the issuing authority’s guidance. |
| `alert.source_text` | Updated 04:21 | Source and observation or warning issue time. |
| `alert.expires_text` | Until 23:00 | Weather validity in local time. |
| `alert.class` | active | Use active, stale or cleared upstream. |

Use an active warning for the van’s location. Give its validity and source. A missed refresh must not imply an all-clear. These examples use fictional data.
