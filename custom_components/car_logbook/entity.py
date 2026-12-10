"""Shared base for Car Logbook entities."""
from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .tracker import CarLogbook


class LogbookEntity(Entity):
    """Belongs to the car's device and refreshes when the logbook saves."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, logbook: CarLogbook, entry, key: str) -> None:
        self._logbook = logbook
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Car Logbook"
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, self._logbook.signal, self._refresh))

    @callback
    def _refresh(self, *_args) -> None:
        self.async_write_ha_state()
