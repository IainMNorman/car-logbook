"""Lease start and end dates."""
from __future__ import annotations

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import LogbookEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    lb = entry.runtime_data
    async_add_entities(LeaseDate(lb, entry, key) for key in ("start", "end"))


class LeaseDate(LogbookEntity, DateEntity):
    def __init__(self, logbook, entry, key: str) -> None:
        super().__init__(logbook, entry, f"lease_{key}")
        self._key = key
        self._attr_translation_key = f"lease_{key}"

    @property
    def native_value(self) -> date | None:
        return self._logbook.lease_date(self._key)

    async def async_set_value(self, value: date) -> None:
        await self._logbook.async_set_lease(self._key, value)
