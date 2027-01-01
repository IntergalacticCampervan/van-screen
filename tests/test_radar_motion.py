"""Which way the rain is moving, from two radar frames."""
import pytest
from PIL import Image, ImageDraw

from van_display.radar_motion import compass, data_times, track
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


def frames_with(pictures):
    """13 frames 10 min apart, oldest first, with the given picture per frame."""
    frames = [{"time": 1000 + 600 * i, "path": f"/{i}"} for i in range(len(pictures))]
    return frames, {f["path"]: p for f, p in zip(frames, pictures)}


def test_data_times_find_when_the_picture_really_changed():
    # As seen live: a new picture at frame 1 and at frame 7, repeated in between.
    frames, hashes = frames_with(["a"] + ["b"] * 6 + ["c"] * 6)
    when = data_times(frames, hashes)
    assert when["data_time"] == frames[7]["time"] and when["previous"] == frames[1]


def test_data_times_when_the_previous_picture_started_before_the_window():
    frames, hashes = frames_with(["b"] * 7 + ["c"] * 6)
    when = data_times(frames, hashes)
    assert when["data_time"] == frames[7]["time"] and when["previous"] is None


def test_data_times_with_no_change_in_the_window():
    frames, hashes = frames_with(["c"] * 13)
    assert data_times(frames, hashes) == {"data_time": frames[0]["time"], "previous": None}


def test_every_frame_different():
    frames, hashes = frames_with(list("abcdefghijklm"))
    when = data_times(frames, hashes)
    assert when["data_time"] == frames[12]["time"] and when["previous"] == frames[11]


def test_view_fields():
    assert _motion({"status": "ok", "bearing_deg": 45, "speed_kmh": 31}) == {
        "motion_class": "", "motion_rotate": 45, "motion_text": "NE · est. 31 km/h"}
    still = _motion({"status": "little_rain"})
    assert still["motion_class"] == "still" and still["motion_text"] == "Too little rain"
    assert _motion(None)["motion_text"] == ""
