"""EC200U cloud sensor poller.

Replaces the inline reqwest poll loop that lived in
smart-home-slint/src/main.rs around line 3026.  The UI used to hit
two cloud endpoints every 2 s itself:

  GET <SENSOR_URL>/data/latest  →  EC200U metrics (temperature, ...)
  GET <SENSOR_URL>/latest       →  ASR transcription text

Phase 8 moves the poll into the backend.  Latest values are kept in
memory and pushed to UI clients as `ec_metrics_update` / `asr_update`
frames so the UI stays a pure renderer.

The default SENSOR_URL (`http://106.126.2.127:5000`) is unchanged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Optional

import httpx

from . import Broadcast

log = logging.getLogger(__name__)

DEFAULT_SENSOR_URL = "http://106.126.2.127:5000"
POLL_INTERVAL_SECS = 2.0


class Ec200uDriver:
    def __init__(self, base_url: str = DEFAULT_SENSOR_URL):
        self._base = base_url.rstrip("/")
        self._broadcast: Optional[Broadcast] = None
        self._task: Optional[asyncio.Task] = None
        self._latest: dict[str, Any] = {}    # raw /data/latest payload
        self._has_data: bool = False
        self._asr_text: str = ""
        self._last_asr: str = ""

    # -- lifecycle -------------------------------------------------------

    async def start(self, broadcast: Broadcast) -> None:
        self._broadcast = broadcast
        if self._task is None:
            self._task = asyncio.create_task(
                self._run_loop(), name="ec200u-poller",
            )

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    # -- read surface ----------------------------------------------------

    @property
    def base_url(self) -> str:
        return self._base

    def latest_metrics(self) -> dict:
        return dict(self._latest)

    def has_data(self) -> bool:
        return self._has_data

    def asr_text(self) -> str:
        return self._asr_text

    # -- internals -------------------------------------------------------

    async def _run_loop(self) -> None:
        timeout = httpx.Timeout(connect=3.0, read=3.0, write=3.0, pool=3.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            while True:
                try:
                    await self._poll_once(client)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001
                    log.debug("ec200u poll error: %s", e)
                await asyncio.sleep(POLL_INTERVAL_SECS)

    async def _poll_once(self, client: httpx.AsyncClient) -> None:
        # /data/latest
        try:
            r = await client.get(f"{self._base}/data/latest")
            if r.status_code == 200:
                v = r.json()
                ts = v.get("ts")
                has_data = bool(ts) and float(ts) > 0.0
                if has_data != self._has_data or v != self._latest:
                    self._latest = v
                    self._has_data = has_data
                    await self._push_metrics()
        except (httpx.HTTPError, ValueError) as e:
            log.debug("ec200u /data/latest: %s", e)

        # /latest  (ASR)
        try:
            r = await client.get(f"{self._base}/latest")
            if r.status_code == 200:
                v = r.json()
                text = str(v.get("text") or "")
                if text and text != self._last_asr:
                    self._last_asr = text
                    self._asr_text = text
                    await self._push_asr()
        except (httpx.HTTPError, ValueError) as e:
            log.debug("ec200u /latest: %s", e)

    async def _push_metrics(self) -> None:
        if self._broadcast is None:
            return
        payload = {
            "type": "ec_metrics_update",
            "has_data": self._has_data,
            "latest": self._latest,
        }
        try:
            await self._broadcast(json.dumps(payload))
        except Exception as e:  # noqa: BLE001
            log.warning("ec200u metrics broadcast failed: %s", e)

    async def _push_asr(self) -> None:
        if self._broadcast is None:
            return
        payload = {"type": "asr_update", "text": self._asr_text}
        try:
            await self._broadcast(json.dumps(payload))
        except Exception as e:  # noqa: BLE001
            log.warning("ec200u asr broadcast failed: %s", e)


def driver_from_env() -> Ec200uDriver:
    url = os.environ.get("SENSOR_URL", DEFAULT_SENSOR_URL)
    log.info("EC200U sensor URL: %s", url)
    return Ec200uDriver(url)
