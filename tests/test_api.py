"""HTTP API, with collectors and renderer not started."""
import pytest
from conftest import fill
from fastapi.testclient import TestClient

from van_display.app import create_app
from van_display.config import Settings
from van_display.render.renderer import Frame


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(_env_file=None, mode="mock", output_dir=tmp_path), start_background=False)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def test_state_endpoint(app, client):
    fill(app.state.store)
    body = client.get("/api/state").json()
    assert body["sources"]["shunt"]["stale"] is False
    assert body["estimates"]["alternator"]["label"] == "at least"


def test_state_marks_everything_stale_before_any_data(client):
    body = client.get("/api/state").json()
    assert all(s["stale"] for s in body["sources"].values())


def test_png_before_first_render_is_503_not_a_wait(client):
    r = client.get("/screen/home.png")
    assert r.status_code == 503 and r.headers["retry-after"]


def test_png_serves_latest_frame_and_mono_variant(app, client):
    app.state.renderer.frames["home"] = Frame(b"grey4", b"mono", 1_800_000_000.0)
    r = client.get("/screen/home.png")
    assert r.status_code == 200 and r.content == b"grey4"
    assert r.headers["content-type"] == "image/png"
    assert client.get("/screen/home.png?depth=1").content == b"mono"


def test_unknown_screen_is_404(client):
    assert client.get("/screen/nope.png").status_code == 404
    assert client.get("/api/view/nope").status_code == 404


def test_view_and_html_preview(app, client):
    fill(app.state.store)
    assert client.get("/api/view/home").json()["alternator"]["power_text"].startswith("at least")
    html = client.get("/screen/home.html").text
    assert "<html" in html and "@font-face" in html


def test_screens_list(client):
    assert client.get("/api/screens").json() == {"screens": ["home"]}


def test_previous_run_images_are_served_on_startup(tmp_path):
    (tmp_path / "home.png").write_bytes(b"old-grey")
    (tmp_path / "home-mono.png").write_bytes(b"old-mono")
    app = create_app(Settings(_env_file=None, mode="mock", output_dir=tmp_path, render=False))
    with TestClient(app) as c:
        assert c.get("/screen/home.png").content == b"old-grey"
