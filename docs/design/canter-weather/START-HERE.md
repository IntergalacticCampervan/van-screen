# Canter e-paper display · Claude handover

Integrate the approved Weather and Home screens in the van's existing Seeed Studio reTerminal E1001 renderer. Weather is the latest change. Start with weather.html and proofs/Weather.png. If Home or Trip is already integrated, preserve that work and check for regressions. Preserve the existing data collection, refresh schedule, device transport and page controls. Find the live template path and its context builder before making changes.

## Weather first

Read the Weather section in README.md and reference/fields.md. Map the available weather feed to weather-examples.json. Use bind_weather.prepare before rendering weather.html. Check the five Weather examples and document any data the existing feed cannot supply. Keep the wind dial, six-hour chart and sunrise battery estimates in their approved positions. Use the missing and stale states whenever needed. The examples contain fictional readings.

## Home design decisions

- Render a single 800 × 480 monochrome frame at scale 1. Use the bundled local JetBrains Mono Bold font. Keep the inline SVG, fixed geometry and uniform van scale. The wheel circles, cab, roof and rear locker are alignment references.
- Above the cab, show download first and upload second with the two arrows. Keep the small physical roof plate. No satellite picture, sky line or brand label on Home. When confirmed offline or disabled, show the status instead of speeds. For stale readings show the last pair with an age.
- Keep the alternator symbol and the qualified current on its pipe. Omit the separate estimate section. Retain the three bottom groups and the segmented charge bar.
- Use static filled, hollow and dashed paths for flowing, idle and unknown. No animation, scripts, remote assets or additional refreshes.

## Integration

1. Use README.md for display states and examples.json for payload shapes. Supply all five starlink fields on every render, including when unconfigured. Reuse available measured speeds. Do not start a speed test on each refresh. Never ship the fixture readings.
2. Keep the existing preformatted strings and escape them in the renderer. Supply battery.soc_pct as a number from 0 to 100. For missing charge show a dash and an empty bar. Preserve stale ages and alarms. The status strings used by CSS are case sensitive.
3. Wire LOAD using bind_load.py or equivalent producer logic. Prefer a fresh direct meter. Estimate only under the conditions in README.md. The demo's 2.5 A assumes a separate meter. Without a reliable input retain the dash and dashed route.
4. For Trip, add the fine contours behind the route when local terrain is available. Use trip.html and proofs/Trip.png for placement only. Leave the other pages unchanged. reference/screens.html and reference/fields.md document their planned layouts and fields for context.

## Acceptance

Run `python3 check_weather.py` and `python3 check_home.py` here. These standalone checks create five Weather and nine Home HTML previews in preview/. Also exercise the project's real renderer and run its tests.

Compare each frame with its matching PNG at native resolution. Check north and variable winds, midnight rollover, stale forecasts, missing hours, 0% rain and withheld energy estimates. On Home check 0 Mb/s, missing speeds, offline, stale ages, 100% charge, the long fault messages and the three pipe states. Confirm the arrows fit without reducing the van. Verify the final panel output if the device is available. Report changed files, tests, any missing feeds and any unverified device behaviour.
