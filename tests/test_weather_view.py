"""Weather screen fields (the Canter Weather design): current conditions, wind dial,
six-hour chart, days, sun times, battery outlook, and the stale / missing states."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from test_weather import LAT, LON, forecast, look, make_store

from van_display.weather_view import weather_screen

TZ = ZoneInfo("Pacific/Auckland")


def screen(store, now, outlook=None, **current):
    snap = store.snapshot()
    snap["generated_at"] = now.isoformat()
    if outlook is not None:
        snap["outlook"] = outlook
    src = snap["sources"]["weather"]
    if current and src["data"]:
        src["data"] = {**src["data"], "current": {**src["data"].get("current", {}), **current}}
    return weather_screen(snap, timezone_name="Pacific/Auckland")["weather"]


CURRENT = {"temperature_2m": 15.2, "weather_code": 2, "is_day": 1, "wind_speed_10m": 14.0,
           "wind_direction_10m": 310, "wind_gusts_10m": 23.0, "dew_point_2m": 9.1,
           "pressure_msl": 1016.4, "visibility": 24000.0}


def with_current(**overrides):
    data = forecast()
    data["current"] = {**CURRENT, **overrides}
    return data


EVENING = datetime(2026, 12, 31, 19, 53, tzinfo=TZ)


def test_current_conditions_and_wind_dial():
    w = screen(make_store(EVENING, weather=with_current()), EVENING)
    assert (w["place_text"], w["temp_text"], w["temp_size"]) == ("LAKE TEKAPO", "15°", 64)
    assert (w["condition_text"], w["icon"]) == ("Partly cloudy", "broken")
    assert (w["from_text"], w["wind_deg"], w["wind_opacity"]) == ("NW 310°", 310, 1)
    assert (w["speed_text"], w["gust_text"]) == ("14 kt", "GUST 23 kt")
    assert (w["visibility_text"], w["dew_text"], w["pressure_text"]) == ("10+ km", "9°C", "1016 hPa")
    assert "base_text" not in w  # no cloud base source: the row is left out
    assert w["status_opacity"] == 0 and w["status_text"] == ""


@pytest.mark.parametrize("deg, text", [(0, "N 000°"), (360, "N 000°"), (22, "N 022°"), (23, "NE 023°"), (190, "S 190°")])
def test_north_and_compass_rounding(deg, text):
    w = screen(make_store(EVENING, weather=with_current(wind_direction_10m=deg)), EVENING)
    assert w["from_text"] == text and w["wind_opacity"] == 1


def test_calm_removes_the_pointer_and_missing_direction_shows_a_dash():
    calm = screen(make_store(EVENING, weather=with_current(wind_speed_10m=0.2)), EVENING)
    assert (calm["from_text"], calm["speed_text"], calm["wind_opacity"]) == ("CALM", "0 kt", 0)
    unknown = screen(make_store(EVENING, weather=with_current(wind_direction_10m=None)), EVENING)
    assert (unknown["from_text"], unknown["wind_opacity"]) == ("—", 0)


def test_night_sky_icons_and_negative_temperatures():
    w = screen(make_store(EVENING, weather=with_current(weather_code=0, is_day=0, temperature_2m=-12.4)), EVENING)
    assert w["icon"] == "clear-night" and w["temp_text"] == "\u221212°" and w["temp_size"] == 49


def test_six_hours_across_midnight_with_a_chart():
    w = screen(make_store(EVENING, weather=with_current()), EVENING)
    assert [w[f"hour_{i}"]["time_text"] for i in range(1, 7)] == ["20:00", "21:00", "22:00", "23:00", "00:00", "01:00"]
    h1 = w["hour_1"]
    assert (h1["temp_text"], h1["rain_text"], h1["dot_r"]) == ("15°", "20%", 5)
    assert h1["rain_height"] == round(0.43 * 20) and h1["rain_y"] == 332 - h1["rain_height"]
    assert w["trend_path"].startswith("M164 ") and w["trend_path"].count("L") == 5


def test_zero_rain_draws_no_bar_but_says_zero():
    data = with_current()
    data["hourly"]["precipitation_probability"] = [0] * len(data["hourly"]["time"])
    h1 = screen(make_store(EVENING, weather=data), EVENING)["hour_1"]
    assert h1["rain_text"] == "0%" and h1["rain_height"] == 0


def test_a_missing_hour_keeps_its_slot_and_breaks_the_line():
    data = with_current()
    i = data["hourly"]["time"].index("2026-12-31T22:00")
    data["hourly"]["temperature_2m"][i] = None
    w = screen(make_store(EVENING, weather=data), EVENING)
    assert w["hour_3"]["time_text"] == "22:00" and w["hour_3"]["temp_text"] == "—" and w["hour_3"]["dot_r"] == 0
    assert w["trend_path"].count("M") == 2  # two separate pieces of line


def test_days_have_icons_and_ranges():
    w = screen(make_store(EVENING, weather=with_current()), EVENING)
    assert (w["day_1"]["name_text"], w["day_1"]["icon"], w["day_1"]["range_text"]) == ("FRI", "cloud", "7 / 18°")
    assert w["day_2"]["icon"] == "sun" and w["day_3"]["icon"] == "rain"  # 95 thunderstorm: rain icon
    assert w["day_3"]["range_text"] == "\u22123 / 0°"


def test_stale_forecast_shows_the_banner_and_withholds_forecast_estimates():
    store = make_store(EVENING, shunt={}, weather=with_current(), weather_age_s=73 * 60)
    out = look(store, EVENING, solar_wp=400, battery_ah=200)
    w = screen(store, EVENING, outlook=out)
    assert w["status_opacity"] == 1 and w["status_text"].startswith("WEATHER   STALE 18:40 (73 min old)")
    assert w["soc_at_sunrise_text"] == "—"  # daylight: that estimate uses the forecast
    assert w["full_by_text"] == "Weather stale"
    assert w["temp_text"] == "15°"  # the last readings stay, under the banner


def test_stale_forecast_keeps_the_night_estimate_which_needs_only_the_battery():
    night = datetime(2026, 12, 31, 23, 30, tzinfo=TZ)
    store = make_store(night, shunt={}, weather=with_current(), weather_age_s=2 * 3600)
    w = screen(store, night, outlook=look(store, night, battery_ah=200))
    assert w["status_opacity"] == 1 and w["soc_at_sunrise_text"].startswith("est. ")


def test_no_data_yet_but_sun_times_still_work_offline():
    store = make_store(EVENING)
    w = screen(store, EVENING, outlook=look(store, EVENING))
    assert w["status_text"] == "WEATHER   No data yet   MOCK DATA"  # test stores run in mock mode
    assert w["temp_text"] == "—" and w["hour_1"]["time_text"] == "—" and w["day_1"]["name_text"] == "—"
    assert w["icon"] == "none" and w["wind_opacity"] == 0 and w["trend_path"] == "M0 0"
    assert w["sunrise_text"] == "05:58" and w["sunset_text"] == "21:23"
    assert w["soc_at_sunrise_text"] == "—" and w["full_by_text"] == "No battery data"


def test_estimates_are_labelled_and_fit():
    noon = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
    store = make_store(noon, shunt={"current_a": 5.0, "consumed_ah": 20.0}, mppt={"battery_current_a": 7.0},
                       weather=with_current())
    w = screen(store, noon, outlook=look(store, noon, solar_wp=400, battery_ah=200))
    assert w["soc_at_sunrise_text"].startswith("est. ") and len(w["soc_at_sunrise_text"]) <= 9
    assert w["full_by_text"].startswith("est. full by ") and len(w["full_by_text"]) <= 19


def test_withheld_estimates_say_why_briefly():
    noon = datetime(2026, 12, 31, 12, 0, tzinfo=TZ)
    store = make_store(noon, shunt={}, weather=with_current())
    w = screen(store, noon, outlook=look(store, noon))  # no panel size set
    assert w["soc_at_sunrise_text"] == "—" and w["full_by_text"] == "Panel size unset"
    dull = make_store(noon, shunt={"consumed_ah": 150.0}, mppt={"battery_current_a": 7.0}, weather=forecast(gti=50))
    assert screen(dull, noon, outlook=look(dull, noon, solar_wp=400))["full_by_text"] == "est. not full today"


def test_place_falls_back_to_the_forecast_position_without_gps():
    store = make_store(EVENING, weather=with_current())
    store.update("gps", {"fix": False, "lat": None, "lon": None, "alt_m": None})
    assert screen(store, EVENING)["place_text"] == "LAKE TEKAPO"
