# Canter electrical display

Install JetBrains Mono Bold in the renderer's local font directory. Render home.html with escaped, preformatted fields including the satellite group below at 800 × 480, device scale 1. The file is a Jinja template. Open proofs/With-load-meter.png for the finished mock. The timestamps are snapshots.

## Home diagram

The side elevation uses one 0.8 scale factor on the reference outline. Component locations follow the markup. The black roof grid means PV production. Read the amps by the downlead as charger output, not panel current.

- A filled pipe and arrow show flow at the last refresh. Alternator flow is a lower-bound estimate.
- A hollow pipe means confirmed zero or a known idle source. The accepted idle reasons are Engine off and Not charging.
- A dashed pipe means unconfirmed, unavailable, stale or faulted. Keep the last figures and age where available.
- The paths along the ceiling and into the cab show the aggregate house load. Individual branches have no separate current measurements. Open circles indicate branch ends.
- The battery in the rear locker carries a small charge bar. The segmented bar beside the large readout repeats the same charge. The bottom strip groups GPS, camera and stream status, and battery details.

Keep the output static between refreshes. Supply zeros as 0 W and 0.0 A, missing values as —, and blank optional strings as empty strings. Include “at least” in each positive alternator.current_text estimate. The separate alternator section has been removed. The home screen no longer uses alternator.note_text or alternator.power_text.

## Download and upload

Provide a starlink object in every home render. For installations without the feed, add this before rendering the template.

    context.setdefault("starlink", {
        "state_text": "Not set up", "class": "disabled",
        "download_text": "—", "upload_text": "—", "age_text": ""
    })

- state_text is Online, Offline, Unknown or Not set up. The home screen uses two arrows and rates above the cab. An offline or disabled source replaces the speed pair with its status.
- download_text and upload_text are the latest measured rates, down first. Include units, e.g. 87 Mb/s or 12 Mb/s. Allow eight characters per rate. Use 0 Mb/s for measured zero, — for unknown. Do not infer connectivity from either speed.
- class is empty for fresh readings, stale for expired data or disabled for an unconfigured source. For stale readings, keep the last speeds and set age_text to a short age such as 10m old (seven characters maximum). Otherwise leave age_text empty. Discard old test speeds when supplying a fresh connection state without current measurements.
- The example data is simulated. The template makes no network requests.

## Optional LOAD reading

LOAD defaults to —. Before rendering, a Python producer may use bind_load.py on the original template string. Then pass the returned string to the normal renderer. Do not cache a bound value between refreshes.

    source = bind_load(template, measured_a=2.5, fresh=True)

When there is no load meter, only estimate if the readings are fresh and synchronised, the shunt covers the whole bank, and no other charger can be contributing. Positive shunt current means charging.

    source = bind_load(template, solar_a=13.1, battery_a=6.8,
                       only_solar=True, aligned=True, fresh=True)

This prints est. 6.3 A. Never subtract the alternator lower bound as an exact measurement. Use a dash when unsure. The 2.5 A demonstration assumes a separate meter. Its alternator reading is only a minimum. No new hardware or live feed has been connected.

## Trip

trip.html is a static mock. Use projected contour paths from local terrain, 2 px black with a 2/6 dash pattern, under the white track clearance and 5 px route. Do not ship the example paths as geography. Leave the background blank when terrain is missing.

## Checks

The PNG proofs are thresholded SVG renders. Use the physical display to confirm contrast and the renderer's font selection before deployment. The source example payloads are in examples.json. A, C and E assume confirmed isolation of other chargers in the optional adapter. B, D, F and G have no reliable LOAD input. H is the direct meter demonstration and I shows measured zero on all three runs.

