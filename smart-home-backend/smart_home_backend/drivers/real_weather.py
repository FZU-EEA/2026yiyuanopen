"""Real-weather driver — replaces the simulated outdoor weather with
live data for the board's actual location.

Location: resolved once from the board's public IP via ip-api.com
(lang=zh-CN → Chinese city names). Override with WEATHER_LAT /
WEATHER_LON / WEATHER_CITY env vars; disable with WEATHER_DISABLE=1.

Data (no API key needed):
  - Open-Meteo forecast API: current temp / humidity / weather code
    + 3-day daily forecast
  - Open-Meteo air-quality API: us_aqi

Each poll calls `store.set_real_weather(...)`, which swaps the weather
block inside the telemetry snapshot, broadcasts a telemetry_update
frame (Slint UI + WebUI update instantly over the existing channel)
and arms a freshness window during which the simulator's weather
drift is suppressed. If polling fails for >30 min the simulator takes
over again, so the UI never goes stale.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

import httpx

log = logging.getLogger(__name__)

POLL_SECS = 600.0
GEO_URL = "http://ip-api.com/json/?lang=zh-CN&fields=status,city,regionName,lat,lon"

# WMO weather code -> the backend's Chinese condition vocabulary.
WMO = {
    0: "晴", 1: "晴", 2: "多云", 3: "阴", 45: "雾", 48: "雾",
    51: "小雨", 53: "小雨", 55: "小雨", 56: "冻雨", 57: "冻雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "小雪",
    80: "阵雨", 81: "阵雨", 82: "暴雨", 85: "阵雪", 86: "阵雪",
    95: "雷阵雨", 96: "雷阵雨", 99: "雷阵雨",
}


def _cond(code) -> str:
    try:
        return WMO.get(int(code), "多云")
    except Exception:  # noqa: BLE001
        return "多云"


class RealWeatherDriver:
    def __init__(self, lat=None, lon=None, city: str = "", disabled: bool = False):
        self._lat = lat
        self._lon = lon
        self._city = city
        self._disabled = disabled
        self._task: Optional[asyncio.Task] = None
        self._store = None

    # -- lifecycle -------------------------------------------------------

    async def start(self, store) -> None:
        if self._disabled:
            log.info("real_weather: disabled via WEATHER_DISABLE=1")
            return
        self._store = store
        self._task = asyncio.create_task(self._loop())
        log.info("real_weather: started")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001
                pass
            self._task = None

    # -- internals -------------------------------------------------------

    async def _loop(self) -> None:
        async with httpx.AsyncClient(timeout=12.0) as client:
            while True:
                try:
                    if self._lat is None:
                        await self._geolocate(client)
                    if self._lat is not None:
                        await self._poll(client)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001
                    log.warning("real_weather: poll failed: %s", e)
                await asyncio.sleep(POLL_SECS)

    async def _geolocate(self, client: httpx.AsyncClient) -> None:
        r = await client.get(GEO_URL)
        j = r.json()
        if j.get("status") == "success":
            self._lat = float(j["lat"])
            self._lon = float(j["lon"])
            if not self._city:
                self._city = j.get("city", "") or j.get("regionName", "")
            log.info("real_weather: located %s (%.4f, %.4f)",
                     self._city, self._lat, self._lon)

    async def _poll(self, client: httpx.AsyncClient) -> None:
        fc = (await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": self._lat, "longitude": self._lon,
                "current": "temperature_2m,relative_humidity_2m,weather_code",
                "daily": ("weather_code,temperature_2m_max,"
                          "temperature_2m_min,precipitation_probability_max"),
                "forecast_days": 3, "timezone": "auto",
            })).json()
        cur = fc.get("current") or {}
        daily = fc.get("daily") or {}

        aqi = None
        try:
            aq = (await client.get(
                "https://air-quality-api.open-meteo.com/v1/air-quality",
                params={"latitude": self._lat, "longitude": self._lon,
                        "current": "us_aqi"})).json()
            aqi = (aq.get("current") or {}).get("us_aqi")
        except Exception:  # noqa: BLE001
            pass  # AQI is best-effort; simulator value kept if missing

        labels = ["今天", "明天", "后天"]
        codes = daily.get("weather_code") or []
        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
        pops = daily.get("precipitation_probability_max") or []
        forecast = []
        for i in range(min(3, len(codes))):
            forecast.append({
                "label": labels[i],
                "condition": _cond(codes[i]),
                "high": float(highs[i]) if i < len(highs) else 0.0,
                "low": float(lows[i]) if i < len(lows) else 0.0,
                "pop": int(pops[i] or 0) if i < len(pops) else 0,
            })

        await self._store.set_real_weather(
            temperature=float(cur.get("temperature_2m", 0.0)),
            humidity=float(cur.get("relative_humidity_2m", 0.0)),
            condition=_cond(cur.get("weather_code", 2)),
            forecast=forecast,
            city=self._city,
            aqi=aqi,
        )
        log.info("real_weather: %s %s°C %s aqi=%s", self._city,
                 cur.get("temperature_2m"), _cond(cur.get("weather_code", 2)), aqi)


def driver_from_env() -> RealWeatherDriver:
    lat = os.environ.get("WEATHER_LAT", "")
    lon = os.environ.get("WEATHER_LON", "")
    return RealWeatherDriver(
        lat=float(lat) if lat else None,
        lon=float(lon) if lon else None,
        city=os.environ.get("WEATHER_CITY", ""),
        disabled=os.environ.get("WEATHER_DISABLE", "") == "1",
    )
