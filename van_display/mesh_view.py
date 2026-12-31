"""Meshtastic screen fields: the three newest messages beside the nodes heard in the last
hour. Distances are straight lines from the van's GPS to each node's reported position,
which Meshtastic often rounds on purpose, so the column header says EST. KM."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from .track import haversine_m
from .view import DASH, _local, _source_flags, _tz, common

MESSAGES, NODES = 3, 5
LINE_CHARS = 36  # 20px JetBrains Mono across the messages column
SENDER_CHARS = 24
NAME_CHARS = 11
HEARD_WITHIN_S = 3600


def _fit(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def wrap(text: str, width: int = LINE_CHARS) -> tuple[str, str]:
    """Two lines at word boundaries; the second ends with … if there's more."""
    lines, current = [], ""
    for word in text.split():
        while len(word) > width:  # a very long word: break it
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:width])
            word = word[width:]
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= width:
            current += " " + word
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    first = lines[0] if lines else ""
    second = lines[1] if len(lines) > 1 else ""
    if len(lines) > 2:
        second = second[:width - 1].rstrip() + "…"
    return first, second


def _age(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    return f"{minutes}m" if minutes < 60 else f"{minutes // 60}h"


def _when(ts: float, now: datetime) -> str:
    """HH:MM today, otherwise the weekday."""
    t = datetime.fromtimestamp(ts, now.tzinfo)
    return t.strftime("%H:%M") if t.date() == now.date() else t.strftime("%a")


def _distance(van: Optional[tuple[float, float]], node: dict[str, Any]) -> str:
    if van is None or node.get("lat") is None or node.get("lon") is None:
        return DASH
    km = haversine_m(van[0], van[1], node["lat"], node["lon"]) / 1000
    return f"{km:.1f} km" if km < 10 else f"{km:.0f} km"


def mesh_screen(snapshot: dict[str, Any], *, timezone_name: str = "") -> dict[str, Any]:
    tz = _tz(timezone_name)
    head = common(snapshot, tz)
    source = snapshot["sources"].get("mesh") or {"status": "disabled", "data": None}
    data = source.get("data") or {}
    now = _local(snapshot["generated_at"], tz) or datetime.now().astimezone()
    gps = snapshot["sources"]["gps"]["data"] or {}
    van = (gps["lat"], gps["lon"]) if gps.get("fix") else None

    css, stale_text, _ = _source_flags(source, tz) if source["status"] != "disabled" else ("disabled", "Not set up", "")
    if source["status"] == "waiting":
        stale_text = "Connecting to the node…"
    elif source["status"] == "stale":
        seen = _local(source.get("updated_at"), tz)
        stale_text = f"Not connected since {seen.strftime('%H:%M')}" if seen else "Node not connected"

    fields: dict[str, Any] = {"class": css, "stale_text": stale_text}
    messages = data.get("messages") or []
    for i in range(MESSAGES):
        if i < len(messages):
            m = messages[i]
            line1, line2 = wrap(m.get("text") or "")
            sender = _fit(m.get("sender") or "?", SENDER_CHARS - (5 if m.get("direct") else 0))
            fields[f"message_{i + 1}"] = {
                "class": "",
                "sender_text": sender + (" · DM" if m.get("direct") else ""),
                "time_text": _when(m["ts"], now),
                "line1_text": line1, "line2_text": line2,
            }
        else:
            fields[f"message_{i + 1}"] = {"class": "none", "sender_text": "", "time_text": "",
                                          "line1_text": "", "line2_text": ""}
    fields["empty_text"] = "" if messages else ("No messages yet" if source["status"] != "disabled" else "")

    now_ts = now.timestamp()
    heard = [n for n in data.get("nodes") or [] if now_ts - n["last_heard"] <= HEARD_WITHIN_S][:NODES]
    for i in range(NODES):
        if i < len(heard):
            n = heard[i]
            fields[f"node_{i + 1}"] = {
                "class": "",
                "name_text": _fit(n.get("name") or "?", NAME_CHARS),
                "distance_text": _distance(van, n),
                "age_text": _age(now_ts - n["last_heard"]),
            }
        else:
            fields[f"node_{i + 1}"] = {"class": "none", "name_text": "", "distance_text": "", "age_text": ""}
    fields["nodes_text"] = "Heard in last hour" if heard else "None heard in last hour"
    return {**head, "mesh": fields}
