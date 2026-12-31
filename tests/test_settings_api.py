"""The settings page's API: validation, saving, applying without a restart."""
import json

import pytest
from fastapi.testclient import TestClient

from van_display.app import create_app
from van_display.config import Settings
from van_display.runtime import FIELDS, SettingsError, validate


def make(tmp_path, **kw):
    settings = Settings(_env_file=None, mode="mock", output_dir=tmp_path / "screens", **kw)
    return create_app(settings, start_background=False)


@pytest.fixture
def client(tmp_path):
    with TestClient(make(tmp_path)) as c:
        yield c


def post(client, body, path="/api/settings", **headers):
    return client.post(path, content=json.dumps(body), headers={"Content-Type": "application/json", **headers})


def wake(client, action="timer"):
    return client.get(f"/api/display?action={action}&battery=4.0").json()


def test_the_page_is_served(client):
    page = client.get("/")
    assert page.status_code == 200 and "Van display" in page.text
    assert client.get("/settings").status_code == 200


def test_settings_lists_values_screens_and_limits(client):
    data = client.get("/api/settings").json()
    assert data["values"]["refresh_day_s"] == 900 and data["values"]["alert_follow"] is True
    assert data["values"]["screen_order"][0] == "home"
    assert data["limits"]["low_battery_soc"] == {"min": 20, "max": 90}
    mesh = next(s for s in data["screens"] if s["name"] == "mesh")
    assert mesh["title"] == "Meshtastic"
    assert data["display"]["last_seen"] is None


def test_a_change_takes_effect_now_and_is_saved(tmp_path, client):
    data = post(client, {"refresh_day_s": 600, "low_battery_soc": 40}).json()
    assert data["values"]["refresh_day_s"] == 600
    assert json.loads((tmp_path / "settings.json").read_text()) == {"low_battery_soc": 40, "refresh_day_s": 600}
    assert wake(client)["sleep_s"] in (600, 300, 2700)  # day now 10 min (night/driving depend on the clock)
    # and it's loaded again after a restart
    with TestClient(make(tmp_path)) as again:
        assert again.get("/api/settings").json()["values"]["low_battery_soc"] == 40


@pytest.mark.parametrize("body, message", [
    ({"refresh_day_s": 30}, "120–3600"),
    ({"refresh_day_s": "900"}, "whole number"),
    ({"low_battery_soc": True}, "whole number"),
    ({"shunt_key": "x"}, "can't be changed"),
    ({"screen_order": ["home", "nope"]}, "no screen"),
    ({"rotation_off": ["home"]}, "Home"),
    ({"alert_follow": "yes"}, "true or false"),
    ({"mesh_target": "/dev/ttyACM0"}, "tcp:"),
])
def test_bad_values_are_refused_and_nothing_is_saved(tmp_path, client, body, message):
    response = post(client, body)
    assert response.status_code == 400 and message in response.json()["detail"]
    assert not (tmp_path / "settings.json").exists()


def test_changes_must_be_json_from_this_host(client):
    form = client.post("/api/settings", data={"refresh_day_s": "600"})
    assert form.status_code == 415
    other = post(client, {"refresh_day_s": 600}, Origin="http://evil.example")
    assert other.status_code == 403
    same = post(client, {"refresh_day_s": 600}, Origin="http://testserver")
    assert same.status_code == 200
    assert client.delete("/api/settings", headers={"Origin": "http://evil.example"}).status_code == 403


def test_rotation_and_order_change_what_the_timer_shows(client):
    order = ["home", "starlink", "weather", "trip", "radar", "mesh", "low_battery", "severe_weather"]
    post(client, {"screen_order": order, "rotation_off": ["trip", "radar", "mesh"]})
    shown = [wake(client)["screen"] for _ in range(6)]
    assert shown == ["starlink", "home", "weather", "home", "starlink", "home"]
    # buttons still reach a screen left out of rotation, in the new order
    client.get("/api/display?action=next")  # home -> starlink
    assert [wake(client, "next")["screen"] for _ in range(2)] == ["weather", "trip"]


def test_show_next_once_then_back_to_normal(client):
    wake(client)
    post(client, {"screen": "mesh"}, path="/api/display/next")
    assert client.get("/api/settings").json()["display"]["pinned"] == "mesh"
    wake(client, "next")  # a button press doesn't use it up
    assert client.get("/api/settings").json()["display"]["pinned"] == "mesh"
    d = wake(client)
    assert d["screen"] == "mesh" and "settings" in d["reason"]
    assert wake(client)["screen"] == "home"
    assert post(client, {"screen": "nope"}, path="/api/display/next").status_code == 404


def test_the_page_reports_the_next_wake(client):
    d = wake(client)
    info = client.get("/api/settings").json()["display"]
    assert info["current"] == d["screen"]
    assert info["next_wake"] == pytest.approx(info["last_seen"] + d["sleep_s"])


def test_reset_goes_back_to_env_values(tmp_path, client):
    post(client, {"refresh_night_s": 3600, "alert_follow": False, "rotation_off": ["trip"]})
    data = client.delete("/api/settings").json()
    assert data["values"]["refresh_night_s"] == 2700 and data["values"]["alert_follow"] is True
    assert data["values"]["rotation_off"] == []
    assert not (tmp_path / "settings.json").exists()


def test_a_broken_settings_file_is_ignored(tmp_path):
    (tmp_path / "settings.json").write_text("{oops")
    with TestClient(make(tmp_path)) as c:
        assert c.get("/api/settings").json()["values"]["refresh_day_s"] == 900


def test_validate_normalises():
    assert validate({"refresh_day_s": 600.0, "mesh_target": " tcp:10.0.0.5 "}, ["home"],
                    lambda t: None) == {"refresh_day_s": 600, "mesh_target": "tcp:10.0.0.5"}
    with pytest.raises(SettingsError):
        validate({"screen_order": ["home", "home"]}, ["home"], lambda t: None)
    assert "shunt_key" not in FIELDS and "wifi_password" not in FIELDS
