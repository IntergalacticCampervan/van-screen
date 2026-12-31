"""Weather collector cache, forecast fields, and the battery outlook estimates."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest

from van_display.collectors.weather import fetch, load_cache, mock_forecast
from van_display.outlook import forecast_hours, outlook
from van_display.state import StateStore
from van_display.weather_view import weather_screen, weather_words

TZ = ZoneInfo("Pacific/Auckland")
LAT, LON = -44.004, 170.477  # Lake Tekapo stand-in: sunrise ~05:57, sunset ~21:23 on 31 Dec
OFFSET = 13 * 3600  # NZDT
MIDNIGHT = datetime(2026, 12, 31, 0, 0, tzinfo=TZ)


def settings(**kw):
    base = dict(battery_ah=0, solar_wp=0, solar_derate=0.75, solar_max_a=20, engine_running_v=26.5)
    return SimpleNamespace(**{**base, **kw})


def forecast(gti=500.0, days=4):
    """Hourly in the place's local time, as Open-Meteo returns it. Sunlight 07:00-20:00."""
    times = [(MIDNIGHT + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(24 * days)]
    return {
        "lat": LAT, "lon": LON, "utc_offset_s": OFFSET,
        "hourly": {
            "time": times,
            "temperature_2m": [10.0 + (h % 24) / 4 for h in range(24 * days)],
            "precipitation_probability": [h % 100 for h in range(24 * days)],
            "weather_code": [3] * (24 * days),
            "global_tilted_irradiance": [gti if 8 <= h % 24 <= 20 else 0.0 for h in range(24 * days)],
            "wind_gusts_10m": [20.0] * (24 * days),
        },
        "daily": {
            "time": [(MIDNIGHT + timedelta(days=d)).strftime("%Y-%m-%d") for d in range(days)],
            "temperature_2m_max": [15.0, 18.4, 20.0, -0.4][:days],
            "temperature_2m_min": [9.0, 7.0, 8.0, -3.0][:days],
            "weather_code": [61, 3, 0, 95][:days],
        },
    }


def make_store(now: datetime, *, shunt=None, mppt=None, weather=None, weather_age_s=0):
    ts = now.timestamp()
    store = StateStore({"shunt": 60, "mppt": 60, "gps": 120, "weather": 10800}, clock=lambda: ts)
    store.update("gps", {"fix": True, "lat": LAT, "lon": LON, "alt_m": 712.0})
    if shunt is not None:
        store.update("shunt", {"voltage_v": 13.2, "current_a": -5.0, "soc_pct": 80.0, "consumed_ah": 40.0, **shunt})
    if mppt is not None:
        store.update("mppt", {"battery_current_a": 0.0, **mppt})
    if weather is not None:
        store.restore("weather", weather, ts - weather_age_s)
    return store


def look(store, now, history=None, **kw):
    return outlook(store.sources, history or {"avg_current_a": -5.0, "avg_span_s": 1800}, now, settings(**kw))


# -- forecast parsing and the screen -------------------------------------------

def test_forecast_times_are_converted_from_the_places_local_time():
    first, _ = forecast_hours(forecast())[0]
    assert first == datetime(2026, 12, 30, 11, 0, tzinfo=timezone.utc)


def test_hours_start_after_now_and_days_start_tomorrow():
    now = datetime(2026, 12, 31, 19, 53, tzinfo=TZ)
    store = make_store(now, weather=forecast())
    snap = store.snapshot()
    snap["generated_at"] = now.isoformat()
    w = weather_screen(snap, timezone_name="Pacific/Auckland")["weather"]
    assert [w[f"hour_{i}"]["time_text"] for i in range(1, 7)] == ["20:00", "21:00", "22:00", "23:00", "00:00", "01:00"]
    assert w["hour_1"]["temp_text"] == "15°" and w["hour_1"]["rain_text"] == "20%"
    assert (w["day_1"]["name_text"], w["day_1"]["summary_text"], w["day_1"]["range_text"]) == ("FRI", "Cloud", "7 / 18°")
    assert w["day_3"]["range_text"] == "\u22123 / 0°"  # no "-0"
    assert w["day_3"]["summary_text"] == "Thunder"
    assert w["class"] == "" and w["stale_text"] == ""


def test_old_forecast_is_marked_stale_and_past_hours_dropped():
    now = datetime(2026, 12, 31, 19, 53, tzinfo=TZ)
    store = make_store(now, weather=forecast(), weather_age_s=5 * 3600)
    snap = store.snapshot()
    w = weather_screen(snap, timezone_name="Pacific/Auckland")["weather"]
    assert w["class"] == "stale"
    assert w["stale_text"].startswith("Data from 14:53 (5 h old)")
    assert w["hour_1"]["time_text"] == "20:00"


def test_no_forecast_yet_says_it_needs_internet_and_shows_dashes():
    now = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
    w = weather_screen(make_store(now).snapshot(), timezone_name="Pacific/Auckland")["weather"]
    assert w["class"] == "stale" and "internet" in w["stale_text"]
    assert w["hour_1"]["temp_text"] == "—" and w["day_1"]["name_text"] == "—"


def test_weather_words_cover_unknown_codes():
    assert weather_words(63) == "Rain" and weather_words(None) == "—" and weather_words(1234) == "—"


# -- battery outlook ---------------------------------------------------------

def test_sunrise_and_sunset_are_computed_locally():
    now = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
    out = look(make_store(now), now)
    assert datetime.fromisoformat(out["sunrise"]).strftime("%d %H:%M") == "01 05:58"
    assert datetime.fromisoformat(out["sunset"]).strftime("%d %H:%M") == "31 21:23"


def test_soc_at_sunrise_at_night_carries_on_the_average_current():
    now = datetime(2026, 12, 31, 23, 0, tzinfo=TZ)
    store = make_store(now, shunt={})
    out = look(store, now)
    hours = (datetime.fromisoformat(out["sunrise"]) - now).total_seconds() / 3600
    capacity = 40 / 0.2  # 40 Ah used at 80% -> 200 Ah
    assert out["soc_at_sunrise_pct"] == pytest.approx(80 - 5 * hours / capacity * 100, abs=0.1)
    assert out["soc_at_sunrise_reason"] is None


def test_soc_at_sunrise_waits_for_enough_history():
    now = datetime(2026, 12, 31, 23, 0, tzinfo=TZ)
    out = look(make_store(now, shunt={}), now, history={"avg_current_a": -5.0, "avg_span_s": 120})
    assert out["soc_at_sunrise_pct"] is None and out["soc_at_sunrise_reason"] == "learning"


def test_capacity_setting_beats_the_derived_one_and_near_full_needs_it():
    now = datetime(2026, 12, 31, 23, 0, tzinfo=TZ)
    near_full = make_store(now, shunt={"soc_pct": 99.0, "consumed_ah": 1.0})
    assert look(near_full, now)["soc_at_sunrise_reason"] == "no_capacity"
    assert look(near_full, now, battery_ah=100)["soc_at_sunrise_pct"] is not None


def test_soc_at_sunrise_in_daylight_uses_the_forecast():
    now = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
    store = make_store(now, shunt={"current_a": 5.0}, mppt={"battery_current_a": 7.0}, weather=forecast(gti=500))
    assert look(store, now)["soc_at_sunrise_reason"] == "no_panel_size"
    out = look(store, now, solar_wp=400, battery_ah=200)
    # Load 2 A. Solar 500 W/m² x 400 Wp x 0.75 / 13.2 V = 11.36 A from 12:00 to 20:00 (the
    # forecast's last sunny hour): +75 Ah, so full by then. After that, 2 A until sunrise.
    sunrise = datetime.fromisoformat(out["sunrise"])
    night_h = (sunrise - datetime(2026, 12, 31, 20, 0, tzinfo=TZ)).total_seconds() / 3600
    assert out["soc_at_sunrise_pct"] == pytest.approx(100 - 2 * night_h / 200 * 100, abs=0.2)


def test_full_by_from_forecast_solar_minus_load():
    now = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
    store = make_store(now, shunt={"current_a": 5.0, "consumed_ah": 20.0}, mppt={"battery_current_a": 7.0},
                       weather=forecast(gti=500))
    out = look(store, now, solar_wp=400)
    net = 500 / 1000 * 400 * 0.75 / 13.2 - 2.0
    expected = now + timedelta(hours=20 / net)
    assert datetime.fromisoformat(out["full_by"]) == pytest.approx(expected, abs=timedelta(minutes=1))


def test_full_by_reasons():
    noon = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
    full = make_store(noon, shunt={"soc_pct": 100.0, "consumed_ah": 0.0}, weather=forecast())
    assert look(full, noon, solar_wp=400)["full_by_reason"] == "full_now"
    dull = make_store(noon, shunt={"consumed_ah": 150.0}, mppt={"battery_current_a": 7.0}, weather=forecast(gti=50))
    assert look(dull, noon, solar_wp=400)["full_by_reason"] == "not_today"
    no_forecast = make_store(noon, shunt={})
    assert look(no_forecast, noon, solar_wp=400)["full_by_reason"] == "no_forecast"


def test_full_by_at_night_looks_at_tomorrow_and_says_so():
    now = datetime(2026, 12, 31, 23, 0, tzinfo=TZ)
    store = make_store(now, shunt={"current_a": -2.0, "consumed_ah": 20.0}, weather=forecast(gti=800))
    snap = store.snapshot()
    snap["outlook"] = look(store, now, solar_wp=400)
    snap["generated_at"] = now.isoformat()
    text = weather_screen(snap, timezone_name="Pacific/Auckland")["weather"]["full_by_text"]
    assert text.startswith("est. full Fri ")


def test_every_outlook_number_is_labelled_est():
    now = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
    store = make_store(now, shunt={"current_a": 5.0, "consumed_ah": 20.0}, mppt={"battery_current_a": 7.0},
                       weather=forecast())
    snap = store.snapshot()
    snap["outlook"] = look(store, now, solar_wp=400, battery_ah=200)
    snap["generated_at"] = now.isoformat()
    w = weather_screen(snap, timezone_name="Pacific/Auckland")["weather"]
    assert w["soc_at_sunrise_text"].startswith("est. ")
    assert w["full_by_text"].startswith("est. full by ")


# -- collector -------------------------------------------------------------

def test_cached_forecast_is_restored_with_its_original_time(tmp_path):
    now = datetime(2026, 12, 31, 12, 0, tzinfo=TZ).timestamp()
    path = tmp_path / "weather.json"
    path.write_text(json.dumps({"fetched_at": now - 4 * 3600, "data": forecast(days=1)}))
    store = StateStore({"weather": 10800}, clock=lambda: now)
    load_cache(store, path)
    source = store.snapshot()["sources"]["weather"]
    assert source["status"] == "stale" and source["age_s"] == 4 * 3600


def test_missing_or_broken_cache_is_ignored(tmp_path):
    store = StateStore({"weather": 10800})
    load_cache(store, tmp_path / "nope.json")
    (tmp_path / "bad.json").write_text("{")
    load_cache(store, tmp_path / "bad.json")
    assert store.snapshot()["sources"]["weather"]["status"] == "waiting"


async def test_fetch_asks_for_the_rounded_position_and_tilt():
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json={"latitude": LAT, "longitude": LON, "utc_offset_seconds": OFFSET,
                                         "hourly": {"time": []}, "daily": {"time": []}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        data = await fetch(client, -44.00412, 170.47718, 0, 180)
    assert seen["latitude"] == "-44.004" and seen["longitude"] == "170.477"
    assert seen["tilt"] == "0" and seen["azimuth"] == "180" and seen["timezone"] == "auto"
    assert data["utc_offset_s"] == OFFSET


def test_mock_forecast_has_open_meteos_shape():
    data = mock_forecast(datetime(2026, 12, 31, 12, 0, tzinfo=TZ).timestamp(), LAT, LON)
    assert len(data["hourly"]["time"]) == 96 and len(data["daily"]["time"]) == 4
    assert max(data["hourly"]["global_tilted_irradiance"]) > 0


def test_battery_history_averages_the_shunt_current_and_resets_after_a_gap():
    from van_display.history import BatteryHistory

    h = BatteryHistory(tau_s=1800)
    for i in range(361):  # 30 minutes at -4 A, then a step to -10 A
        h.listener("shunt", {"current_a": -4.0}, 1000 + i * 5)
    assert h.summary() == {"avg_current_a": -4.0, "avg_span_s": 1800}
    h.listener("mppt", {"current_a": 50.0}, 2805)  # other sources are ignored
    h.listener("shunt", {"current_a": -10.0}, 2805 + 1800)
    assert -10.0 < h.summary()["avg_current_a"] < -4.0
    h.listener("shunt", {"current_a": -1.0}, 2805 + 1800 + 4 * 3600)  # long gap: start again
    assert h.summary() == {"avg_current_a": -1.0, "avg_span_s": 0}
