"""Nearest fuel stations as map-ready geo_location entities."""
from __future__ import annotations

from typing import Any

from homeassistant.components.geo_location import GeolocationEvent
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, NEARBY_COUNT
from .tracker import CarLogbook


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    logbook: CarLogbook = entry.runtime_data
    if logbook.client:
        async_add_entities(FuelStation(logbook, entry, i) for i in range(NEARBY_COUNT))


class FuelStation(GeolocationEvent):
    """Slot N holds the Nth-nearest priced station (unavailable when none)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_source = DOMAIN
    _attr_icon = "mdi:gas-station"

    def __init__(self, logbook: CarLogbook, entry, index: int) -> None:
        self._logbook = logbook
        self._index = index
        self._attr_translation_key = f"station_{index + 1}"
        self._attr_unique_id = f"{entry.entry_id}_station_{index + 1}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Car Logbook"
        )

    @property
    def _station(self) -> dict[str, Any] | None:
        nearby = self._logbook.nearby
        return nearby[self._index] if self._index < len(nearby) else None

    @property
    def available(self) -> bool:
        return self._station is not None

    @property
    def latitude(self) -> float | None:
        return (self._station or {}).get("latitude")

    @property
    def longitude(self) -> float | None:
        return (self._station or {}).get("longitude")

    @property
    def distance(self) -> float | None:
        return (self._station or {}).get("distance_m")

    @property
    def unit_of_measurement(self) -> str:
        return "m"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self._station or {}
        return {k: s.get(k) for k in ("station", "brand", "postcode", "price_ppl", "price_updated")}

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, self._logbook.signal, self._refresh))

    @callback
    def _refresh(self) -> None:
        self.async_write_ha_state()
