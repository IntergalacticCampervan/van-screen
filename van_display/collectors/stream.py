"""Livestream status, read without touching Mount Zoom.

- camera_up: mjpg-streamer answers a snapshot request with an image.
- tunnel_connected: cloudflared's local metrics server says the tunnel is ready
  (that's what makes the stream reachable from the internet). None if unknown.
"""
from __future__ import annotations

import asyncio
from typing import Optional

import httpx

from ..state import StateStore


async def check_camera(client: httpx.AsyncClient, url: str) -> bool:
    try:
        async with client.stream("GET", url) as response:
            # Don't download the image; the status and type are enough.
            return response.status_code == 200 and response.headers.get("content-type", "").startswith("image/")
    except httpx.HTTPError:
        return False


async def check_tunnel(client: httpx.AsyncClient, url: str) -> Optional[bool]:
    if not url:
        return None
    try:
        response = await client.get(url)
    except httpx.HTTPError:
        return None  # metrics server unreachable: we don't know
    return response.status_code == 200


async def run_stream(store: StateStore, camera_url: str, tunnel_url: str, poll_s: float) -> None:
    async with httpx.AsyncClient(timeout=5.0) as client:
        while True:
            camera, tunnel = await asyncio.gather(check_camera(client, camera_url), check_tunnel(client, tunnel_url))
            store.update("stream", {"camera_up": camera, "tunnel_connected": tunnel})
            await asyncio.sleep(poll_s)
