"""Starlink dish status over its local gRPC API (192.168.100.1:9200), read-only.

Uses ``starlink-grpc-core`` (sparky8512/starlink-grpc-tools), which fetches the protocol
over gRPC server reflection, so no .proto files are needed.

The throughput figures are the traffic **currently** passing through the dish, not the
connection's capacity: capacity needs a speed test, which costs data, so none is run.
"""
from __future__ import annotations

import asyncio
from typing import Any

from ..state import StateStore


def parse_status(status: dict[str, Any], alerts: dict[str, Any]) -> dict[str, Any]:
    def mbps(bps):
        return round(bps / 1e6, 2) if bps is not None else None

    state = status.get("state")
    obstructed = status.get("fraction_obstructed")
    return {
        "state": state,  # CONNECTED, or an outage cause: SEARCHING, OBSTRUCTED, STOWED…
        "online": state == "CONNECTED" if state else None,
        "download_mbps": mbps(status.get("downlink_throughput_bps")),
        "upload_mbps": mbps(status.get("uplink_throughput_bps")),
        "latency_ms": round(status["pop_ping_latency_ms"], 1) if status.get("pop_ping_latency_ms") is not None else None,
        "obstructed_pct": round(obstructed * 100, 1) if obstructed is not None else None,
        "signal_quality": status.get("signal_quality"),
        "alerts": sorted(name.removeprefix("alert_") for name, on in (alerts or {}).items() if on),
    }


def _read(target: str) -> dict[str, Any]:
    import starlink_grpc

    context = starlink_grpc.ChannelContext(target=target)
    try:
        result = starlink_grpc.status_data(context)  # tuple; more items may be added later
        return parse_status(result[0], result[2])
    finally:
        context.close()


async def run_starlink(store: StateStore, target: str, poll_s: float) -> None:
    while True:
        try:
            store.update("starlink", await asyncio.wait_for(asyncio.to_thread(_read, target), 15))
        except Exception as error:  # noqa: BLE001 - GrpcError, timeouts, network
            store.fail("starlink", f"{type(error).__name__}: {error}")
        await asyncio.sleep(poll_s)
