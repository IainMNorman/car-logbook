"""Async client for the UK Government Fuel Finder public API."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from aiohttp import ClientError, ClientResponseError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from . import core
from .const import STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)

BASE = "https://www.fuel-finder.service.gov.uk"
STATION_TTL = 24 * 3600
PRICE_TTL = 15 * 60
MAX_BATCHES = 80
BATCH_PAUSE = 0.7  # API allows 100 requests/min, one at a time


class FuelFinderAuthError(Exception):
    """Credentials rejected."""


class FuelFinderError(Exception):
    """Any other API failure."""


class FuelFinderClient:
    """Nearest-station price lookups with caching."""

    def __init__(self, hass: HomeAssistant, client_id: str, client_secret: str) -> None:
        self._hass = hass
        self._id = client_id
        self._secret = client_secret
        self._session = async_get_clientsession(hass)
        self._token: str | None = None
        self._token_expiry = 0.0
        self._lock = asyncio.Lock()  # API allows one concurrent request
        self._store: Store = Store(hass, STORAGE_VERSION, "car_logbook_stations")
        self._stations: list[dict[str, Any]] | None = None
        self._stations_at = 0.0
        self._prices: list[dict[str, Any]] | None = None
        self._prices_at = 0.0

    async def _request(self, path: str, body: dict | None = None) -> Any:
        headers = {"Accept": "application/json"}
        if body is None:
            headers["Authorization"] = f"Bearer {await self._get_token()}"
        try:
            async with asyncio.timeout(30):
                if body is not None:
                    resp = await self._session.post(BASE + path, json=body, headers=headers)
                else:
                    resp = await self._session.get(BASE + path, headers=headers)
                async with resp:
                    if resp.status in (401, 403):
                        raise FuelFinderAuthError(f"HTTP {resp.status}")
                    resp.raise_for_status()
                    return await resp.json(content_type=None)
        except FuelFinderAuthError:
            raise
        except (ClientError, TimeoutError) as err:
            raise FuelFinderError(str(err) or "request timed out") from err

    async def _get_token(self) -> str:
        if self._token and time.time() < self._token_expiry - 60:
            return self._token
        data = await self._request(
            "/api/v1/oauth/generate_access_token",
            {"client_id": self._id, "client_secret": self._secret},
        )
        info = data.get("data") or {}
        if not info.get("access_token"):
            raise FuelFinderAuthError("no access token in response")
        self._token = info["access_token"]
        self._token_expiry = time.time() + int(info.get("expires_in", 3600))
        return self._token

    async def async_test_credentials(self) -> None:
        """Raise FuelFinderAuthError / FuelFinderError if credentials do not work."""
        self._token = None
        await self._get_token()

    async def _fetch_all(self, path: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for batch in range(1, MAX_BATCHES + 1):
            try:
                payload = await self._request(f"{path}?batch-number={batch}")
            except FuelFinderError as err:
                if isinstance(err.__cause__, ClientResponseError) and err.__cause__.status in (400, 404):
                    break
                raise
            rows = payload if isinstance(payload, list) else (payload.get("data") or [])
            if not rows:
                break
            out.extend(rows)
            await asyncio.sleep(BATCH_PAUSE)
        return out

    @staticmethod
    def _slim_station(s: dict[str, Any]) -> dict[str, Any]:
        loc = s.get("location") or {}
        return {
            "node_id": s.get("node_id"),
            "trading_name": s.get("trading_name"),
            "brand_name": s.get("brand_name"),
            "permanent_closure": s.get("permanent_closure"),
            "location": {
                "latitude": loc.get("latitude"),
                "longitude": loc.get("longitude"),
                "postcode": loc.get("postcode"),
            },
        }

    @property
    def cached_stations(self) -> list[dict[str, Any]]:
        return self._stations or []

    async def async_stations(self) -> list[dict[str, Any]]:
        return await self._load_stations()

    async def _load_stations(self) -> list[dict[str, Any]]:
        now = time.time()
        if self._stations is None:
            cached = await self._store.async_load()
            if cached:
                self._stations, self._stations_at = cached["stations"], cached["fetched"]
        if self._stations is None or now - self._stations_at > STATION_TTL:
            fresh = [self._slim_station(s) for s in await self._fetch_all("/api/v1/pfs")]
            if fresh:
                self._stations, self._stations_at = fresh, now
                await self._store.async_save({"stations": fresh, "fetched": now})
        return self._stations or []

    async def _load_prices(self) -> list[dict[str, Any]]:
        if self._prices is None or time.time() - self._prices_at > PRICE_TTL:
            self._prices = await self._fetch_all("/api/v1/pfs/fuel-prices")
            self._prices_at = time.time()
        return self._prices

    async def async_nearest(
        self, lat: float, lon: float, *, radius_m: int, fuel_type: str
    ) -> dict[str, Any] | None:
        """Nearest open station with a price for fuel_type, or None."""
        async with self._lock:
            stations = await self._load_stations()
            prices = await self._load_prices()
        return core.nearest_station(
            stations, prices, lat, lon, radius_km=radius_m / 1000, fuel_type=fuel_type
        )

    async def async_nearby(
        self, lat: float, lon: float, *, fuel_type: str, limit: int = 5
    ) -> list[dict[str, Any]]:
        """The `limit` nearest open stations with a price for fuel_type."""
        async with self._lock:
            stations = await self._load_stations()
            prices = await self._load_prices()
        return core.nearby_stations(stations, prices, lat, lon, fuel_type=fuel_type, limit=limit)
