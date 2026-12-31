"""Meshtastic: recent text messages and the nodes heard, from the van's own node.

VD_MESH_TARGET says how to reach it:
- ``tcp:192.168.1.50`` - a node on the network (Wi-Fi or Ethernet), port 4403
- ``serial:/dev/serial/by-id/usb-…`` - a node on USB. Always an explicit path: the GPS
  that gpsd reads is a serial device too, and van-display must never open it, so serial
  ports are never auto-detected.
Empty: Meshtastic is off and its screen is hidden.

Read-only: nothing is ever sent to the mesh. The latest messages and nodes are kept in
var/mesh.json, so a restart or an unplugged node doesn't lose them.
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional

from ..state import StateStore

log = logging.getLogger(__name__)

KEEP_MESSAGES = 20
SNAPSHOT_EVERY_S = 30
TEXT_MAX = 240  # longest message kept (Meshtastic's own limit is ~200 bytes)


def parse_target(target: str) -> tuple[str, str]:
    kind, _, where = target.partition(":")
    if kind not in ("tcp", "serial") or not where:
        raise ValueError(f"VD_MESH_TARGET must be tcp:<host> or serial:<device path>, not {target!r}")
    if kind == "serial" and not where.startswith("/dev/"):
        raise ValueError("a serial target must be a full /dev/ path")
    return kind, where


def node_name(nodes: dict[str, Any], node_id: Optional[str], num: Optional[int] = None) -> str:
    for node in nodes.values():
        user = node.get("user") or {}
        if (node_id and user.get("id") == node_id) or (num is not None and node.get("num") == num):
            return user.get("longName") or user.get("shortName") or node_id or "?"
    return node_id or (f"!{num:08x}" if num is not None else "?")


def text_message(packet: dict[str, Any], nodes: dict[str, Any], my_num: Optional[int]) -> Optional[dict[str, Any]]:
    """A received text packet -> the message we keep, or None (not text, or our own)."""
    decoded = packet.get("decoded") or {}
    text = decoded.get("text")
    if decoded.get("portnum") != "TEXT_MESSAGE_APP" or not isinstance(text, str) or not text.strip():
        return None
    if my_num is not None and packet.get("from") == my_num:
        return None
    return {
        "from_id": packet.get("fromId"),
        "sender": node_name(nodes, packet.get("fromId"), packet.get("from")),
        "text": " ".join(text.split())[:TEXT_MAX],
        "ts": float(packet.get("rxTime") or time.time()),
        "direct": packet.get("toId") not in (None, "^all"),
        "channel": packet.get("channel", 0),
    }


def node_rows(nodes: dict[str, Any], my_num: Optional[int]) -> list[dict[str, Any]]:
    """Every other node with when it was last heard and its reported position, if any."""
    rows = []
    for node in nodes.values():
        if node.get("num") == my_num or not node.get("lastHeard"):
            continue
        user, pos = node.get("user") or {}, node.get("position") or {}
        lat, lon = pos.get("latitude"), pos.get("longitude")
        rows.append({
            "id": user.get("id"),
            "name": user.get("longName") or user.get("shortName") or user.get("id") or "?",
            "last_heard": float(node["lastHeard"]),
            "lat": lat if isinstance(lat, (int, float)) and lat else None,
            "lon": lon if isinstance(lon, (int, float)) and lon else None,
            "hops": node.get("hopsAway"),
        })
    rows.sort(key=lambda r: -r["last_heard"])
    return rows


def _connect(kind: str, where: str):
    if kind == "tcp":
        from meshtastic.tcp_interface import TCPInterface

        return TCPInterface(hostname=where, timeout=60)
    from meshtastic.serial_interface import SerialInterface

    return SerialInterface(devPath=where, timeout=60)


def load_cache(cache_path: Path) -> Optional[dict[str, Any]]:
    """The last snapshot saved: {"data": {...}, "saved_at": epoch}, or None."""
    try:
        saved = json.loads(cache_path.read_text())
        saved["data"]["messages"] = list(saved["data"]["messages"])[:KEEP_MESSAGES]
        float(saved["saved_at"])
        return saved
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _save(cache_path: Path, data: dict[str, Any]) -> None:
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"data": data, "saved_at": time.time()}))
    tmp.replace(cache_path)


async def run_mesh(store: StateStore, target: str, cache_path: Path) -> None:
    from pubsub import pub

    kind, where = parse_target(target)
    saved = load_cache(cache_path)
    if saved and store.sources["mesh"].data is None:
        # Shown (marked stale) even if the node can't be reached.
        store.restore("mesh", saved["data"], saved["saved_at"])
    messages: collections.deque = collections.deque(saved["data"]["messages"] if saved else [],
                                                    maxlen=KEEP_MESSAGES)
    lock = threading.Lock()
    loop = asyncio.get_running_loop()
    changed = asyncio.Event()
    lost = threading.Event()
    iface = await asyncio.to_thread(_connect, kind, where)
    my_num = (iface.myInfo.my_node_num if getattr(iface, "myInfo", None) else None)

    def on_text(packet, interface):  # the library's reader thread
        msg = text_message(packet, getattr(interface, "nodes", None) or {}, my_num)
        if msg is not None:
            with lock:
                messages.appendleft(msg)
            loop.call_soon_threadsafe(changed.set)

    def on_lost(interface, topic=pub.AUTO_TOPIC):
        lost.set()
        loop.call_soon_threadsafe(changed.set)

    pub.subscribe(on_text, "meshtastic.receive.text")
    pub.subscribe(on_lost, "meshtastic.connection.lost")
    try:
        while True:
            if lost.is_set():
                raise ConnectionError("Meshtastic node disconnected")
            with lock:
                kept = list(messages)
            nodes = dict(getattr(iface, "nodes", None) or {})  # the reader thread adds to it
            me = node_name(nodes, None, my_num) if my_num is not None else None
            data = {"messages": kept, "nodes": node_rows(nodes, my_num), "my_name": me}
            store.update("mesh", data)
            await asyncio.to_thread(_save, cache_path, data)
            changed.clear()
            try:
                await asyncio.wait_for(changed.wait(), SNAPSHOT_EVERY_S)
            except asyncio.TimeoutError:
                pass
    finally:
        pub.unsubscribe(on_text, "meshtastic.receive.text")
        pub.unsubscribe(on_lost, "meshtastic.connection.lost")
        await asyncio.to_thread(iface.close)


def mock_mesh(now: float, center: tuple[float, float]) -> dict[str, Any]:
    """Messages and nodes for mock mode (fictional)."""
    lat, lon = center
    return {
        "my_name": "Canter",
        "messages": [
            {"from_id": "!a1b2c3d4", "sender": "Ridge", "text": "Track clear to the gate. Meet by the river when you're through.",
             "ts": now - 120, "direct": False, "channel": 0},
            {"from_id": "!b2c3d4e5", "sender": "Pine", "text": "Parked by the bridge.", "ts": now - 15 * 60,
             "direct": True, "channel": 0},
            {"from_id": "!c3d4e5f6", "sender": "Base", "text": "See you at eight.", "ts": now - 33 * 60,
             "direct": False, "channel": 0},
        ],
        "nodes": [
            {"id": "!a1b2c3d4", "name": "Ridge", "last_heard": now - 120, "lat": lat + 0.008, "lon": lon + 0.009, "hops": 0},
            {"id": "!b2c3d4e5", "name": "Pine", "last_heard": now - 15 * 60, "lat": lat - 0.03, "lon": lon + 0.02, "hops": 1},
            {"id": "!c3d4e5f6", "name": "Base", "last_heard": now - 33 * 60, "lat": None, "lon": None, "hops": 2},
            {"id": "!d4e5f6a7", "name": "Kepler Hut", "last_heard": now - 48 * 60, "lat": lat + 0.06, "lon": lon - 0.05, "hops": 1},
            {"id": "!e5f6a7b8", "name": "Old", "last_heard": now - 3 * 3600, "lat": None, "lon": None, "hops": 3},
        ],
    }
