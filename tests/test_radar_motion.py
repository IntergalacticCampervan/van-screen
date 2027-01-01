"""Which way the rain is moving, from two radar frames."""
import pytest
from PIL import Image, ImageDraw

from van_display.radar_motion import compass, pick_earlier, track
from van_display.radar_view import _motion

M_PER_PX = 880.0  # a zoom-7 pixel near 44°S
SIZE = (244, 166)


def rain(x, y):
    """A band image with two rain cells, offset by (x, y) pixels."""
    img = Image.new("L", SIZE, 0)
    d = ImageDraw.Draw(img)
    d.ellipse((60 + x, 40 + y, 120 + x, 80 + y), fill=1)
    d.ellipse((75 + x, 50 + y, 100 + x, 68 + y), fill=3)
    d.ellipse((150 + x, 100 + y, 190 + x, 125 + y), fill=2)
    return img


@pytest.mark.parametrize("dx, dy, bearing, point", [
    (12, 0, 90, "E"), (-12, 0, 270, "W"), (0, -12, 0, "N"), (9, 9, 135, "SE"),
])
def test_direction_and_speed(dx, dy, bearing, point):
    r = track(rain(0, 0), rain(dx, dy), 1800, M_PER_PX)
    assert r["status"] == "ok" and r["bearing_deg"] == bearing and compass(r["bearing_deg"]) == point
    expected = (dx * dx + dy * dy) ** 0.5 * M_PER_PX / 1800 * 3.6
    assert r["speed_kmh"] == pytest.approx(expected, abs=1)


def test_rain_that_stays_put_is_still():
    assert track(rain(0, 0), rain(1, 0), 1800, M_PER_PX)["status"] == "still"


def test_too_little_rain_is_not_tracked():
    tiny = Image.new("L", SIZE, 0)
    ImageDraw.Draw(tiny).ellipse((10, 10, 14, 14), fill=1)
    assert track(tiny, tiny, 1800, M_PER_PX)["status"] == "little_rain"


def test_unrelated_frames_are_unclear():
    a, b = Image.new("L", SIZE, 0), Image.new("L", SIZE, 0)
    ImageDraw.Draw(a).rectangle((0, 0, 60, 165), fill=1)  # a band down the west side
    ImageDraw.Draw(b).ellipse((160, 20, 240, 60), fill=3)  # a cell in the north-east
    assert track(a, b, 1800, M_PER_PX)["status"] in ("unclear", "little_rain")


def test_pick_earlier_prefers_thirty_minutes_back():
    frames = [{"time": t, "path": f"/{t}"} for t in range(0, 7200 + 1, 600)]
    assert pick_earlier(frames, 7200)["time"] == 5400
    assert pick_earlier(frames[-2:], 7200) is None  # only 10 min back: too short


def test_view_fields():
    assert _motion({"status": "ok", "bearing_deg": 45, "speed_kmh": 31}) == {
        "motion_class": "", "motion_rotate": 45, "motion_text": "NE · est. 31 km/h"}
    still = _motion({"status": "little_rain"})
    assert still["motion_class"] == "still" and still["motion_text"] == "Too little rain"
    assert _motion(None)["motion_text"] == ""
