"""Meshtastic: packet parsing, the cache, and the screen's fields."""
import asyncio
import json

import pytest
from conftest import GPS, Clock

from van_display.collectors.mesh import (
    load_cache, mock_mesh, node_rows, parse_target, run_mesh, text_message,
)
from van_display.mesh_view import mesh_screen, wrap
from van_display.state import StateStore

TZ = "Pacific/Auckland"
NODES = {
    "!a1b2c3d4": {"num": 0xA1B2C3D4, "user": {"id": "!a1b2c3d4", "longName": "Ridge", "shortName": "RDG"},
                  "lastHeard": 1_800_000_000 - 60, "position": {"latitude": -44.0, "longitude": 170.5}},
    "!0000beef": {"num": 0xBEEF, "user": {"id": "!0000beef", "longName": "Canter"}, "lastHeard": 1_800_000_000},
    "!00000001": {"num": 1, "user": {"id": "!00000001", "shortName": "X"}},  # never heard
}


def packet(**kw):
    p = {"from": 0xA1B2C3D4, "fromId": "!a1b2c3d4", "toId": "^all", "rxTime": 1_800_000_000,
         "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "Track  clear\nto the gate."}}
    p.update(kw)
    return p


def make_store(clock=None, mesh=None, gps=GPS):
    store = StateStore({"gps": 120, "mesh": 90}, clock=clock or Clock(), mode="live")
    store.update("gps", gps)
    if mesh is not None:
        store.update("mesh", mesh)
    return store


def test_targets_must_be_explicit():
    assert parse_target("tcp:192.168.1.50") == ("tcp", "192.168.1.50")
    assert parse_target("serial:/dev/serial/by-id/usb-RAK") == ("serial", "/dev/serial/by-id/usb-RAK")
    for bad in ("192.168.1.50", "serial:ttyACM0", "serial:", "ble:Canter"):
        with pytest.raises(ValueError):
            parse_target(bad)


def test_text_message_names_the_sender_and_tidies_whitespace():
    msg = text_message(packet(), NODES, my_num=0xBEEF)
    assert msg["sender"] == "Ridge" and msg["text"] == "Track clear to the gate."
    assert msg["ts"] == 1_800_000_000 and not msg["direct"]
    assert text_message(packet(toId="!0000beef"), NODES, 0xBEEF)["direct"]


def test_other_packets_and_our_own_messages_are_ignored():
    assert text_message(packet(decoded={"portnum": "POSITION_APP"}), NODES, 0xBEEF) is None
    assert text_message(packet(decoded={"portnum": "TEXT_MESSAGE_APP", "text": "  "}), NODES, 0xBEEF) is None
    assert text_message(packet(**{"from": 0xBEEF, "fromId": "!0000beef"}), NODES, 0xBEEF) is None


def test_unknown_senders_fall_back_to_their_id():
    assert text_message(packet(**{"from": 5, "fromId": "!00000005"}), NODES, None)["sender"] == "!00000005"


def test_node_rows_skip_us_and_nodes_never_heard():
    rows = node_rows(NODES, my_num=0xBEEF)
    assert [r["name"] for r in rows] == ["Ridge"]
    assert rows[0]["lat"] == -44.0


def test_wrap_breaks_at_words_and_marks_overflow():
    assert wrap("See you at eight.") == ("See you at eight.", "")
    one, two = wrap("Track clear to the gate. Meet by the river when you're through.")
    assert one == "Track clear to the gate. Meet by the" and two == "river when you're through."
    one, two = wrap("word " * 30)
    assert len(two) <= 36 and two.endswith("…")
    assert wrap("x" * 50) == ("x" * 36, "x" * 14)


def test_screen_shows_newest_messages_and_recent_nodes(clock):
    store = make_store(clock, mock_mesh(clock.now, (GPS["lat"], GPS["lon"])))
    m = mesh_screen(store.snapshot(), timezone_name=TZ)["mesh"]
    assert m["class"] == "" and m["stale_text"] == "" and m["empty_text"] == ""
    assert m["message_1"]["sender_text"] == "Ridge" and m["message_1"]["line2_text"]
    assert m["message_2"]["sender_text"] == "Pine · DM"
    names = [m[f"node_{i}"]["name_text"] for i in range(1, 6)]
    assert names == ["Ridge", "Pine", "Base", "Kepler Hut", ""]  # "Old" was 3 h ago
    assert m["node_5"]["class"] == "none"
    assert m["node_1"]["distance_text"] == "1.1 km" and m["node_1"]["age_text"] == "2m"
    assert m["node_3"]["distance_text"] == "—"  # no position
    assert m["nodes_text"] == "Heard in last hour"


def test_no_gps_fix_means_no_distances(clock):
    store = make_store(clock, mock_mesh(clock.now, (GPS["lat"], GPS["lon"])),
                       gps={"fix": False, "lat": None, "lon": None, "alt_m": None})
    m = mesh_screen(store.snapshot(), timezone_name=TZ)["mesh"]
    assert m["node_1"]["distance_text"] == "—"


def test_old_messages_show_the_weekday(clock):
    data = mock_mesh(clock.now, (GPS["lat"], GPS["lon"]))
    data["messages"][2]["ts"] = clock.now - 3 * 86400
    m = mesh_screen(make_store(clock, data).snapshot(), timezone_name=TZ)["mesh"]
    assert m["message_3"]["time_text"].isalpha()


def test_disconnected_node_keeps_its_messages_marked_stale(clock):
    store = make_store(clock, mock_mesh(clock.now, (GPS["lat"], GPS["lon"])))
    clock.advance(600)
    store.update("gps", GPS)
    m = mesh_screen(store.snapshot(), timezone_name=TZ)["mesh"]
    assert m["class"] == "stale" and m["stale_text"].startswith("Not connected since ")
    assert m["message_1"]["sender_text"] == "Ridge"


def test_waiting_and_empty(clock):
    store = make_store(clock)
    m = mesh_screen(store.snapshot(), timezone_name=TZ)["mesh"]
    assert m["stale_text"] == "Connecting to the node…"
    assert m["message_1"]["class"] == "none" and m["empty_text"] == "No messages yet"
    assert m["nodes_text"] == "None heard in last hour"


def test_cache_is_restored_with_its_own_time_when_the_node_is_unreachable(tmp_path, clock, monkeypatch):
    cache = tmp_path / "mesh.json"
    data = mock_mesh(clock.now - 3600, (GPS["lat"], GPS["lon"]))
    cache.write_text(json.dumps({"data": data, "saved_at": clock.now - 3600}))
    assert load_cache(cache)["data"]["messages"][0]["sender"] == "Ridge"
    store = make_store(clock)

    def refuse(kind, where):
        raise ConnectionRefusedError("no node")

    monkeypatch.setattr("van_display.collectors.mesh._connect", refuse)
    with pytest.raises(ConnectionRefusedError):
        asyncio.run(run_mesh(store, "tcp:192.0.2.1", cache))
    src = store.snapshot()["sources"]["mesh"]
    assert src["status"] == "stale" and src["data"]["messages"][0]["sender"] == "Ridge"


def test_a_broken_cache_is_ignored(tmp_path):
    cache = tmp_path / "mesh.json"
    cache.write_text("{not json")
    assert load_cache(cache) is None
    assert load_cache(tmp_path / "missing.json") is None
