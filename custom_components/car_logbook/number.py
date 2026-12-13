"""Lease mileage allowance and excess-charge settings."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import LogbookEntity


@dataclass(frozen=True, kw_only=True)
class LeaseNumberDescription(NumberEntityDescription):
    mode: NumberMode = NumberMode.BOX


DESCRIPTIONS = (
    LeaseNumberDescription(
        key="start_odometer", translation_key="lease_start_odometer", icon="mdi:counter",
        native_min_value=0, native_max_value=500000, native_step=1, native_unit_of_measurement="mi",
    ),
    LeaseNumberDescription(
        key="annual_allowance", translation_key="lease_annual_allowance", icon="mdi:road-variant",
        native_min_value=0, native_max_value=100000, native_step=500, native_unit_of_measurement="mi",
    ),
    LeaseNumberDescription(
        key="tier1_rate", translation_key="lease_tier1_rate", icon="mdi:cash",
        native_min_value=0, native_max_value=200, native_step=0.1, native_unit_of_measurement="p/mi",
    ),
    LeaseNumberDescription(
        key="tier1_limit", translation_key="lease_tier1_limit", icon="mdi:speedometer",
        native_min_value=0, native_max_value=100000, native_step=500, native_unit_of_measurement="mi",
    ),
    LeaseNumberDescription(
        key="tier2_rate", translation_key="lease_tier2_rate", icon="mdi:cash-multiple",
        native_min_value=0, native_max_value=200, native_step=0.1, native_unit_of_measurement="p/mi",
    ),
    LeaseNumberDescription(
        key="projection_days", translation_key="lease_projection_days", icon="mdi:calendar-range",
        native_min_value=0, native_max_value=365, native_step=1, native_unit_of_measurement="d",
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    lb = entry.runtime_data
    async_add_entities(LeaseNumber(lb, entry, d) for d in DESCRIPTIONS)


class LeaseNumber(LogbookEntity, NumberEntity):
    entity_description: LeaseNumberDescription

    def __init__(self, logbook, entry, description: LeaseNumberDescription) -> None:
        super().__init__(logbook, entry, f"lease_{description.key}")
        self.entity_description = description
        self._attr_mode = description.mode

    @property
    def native_value(self) -> float:
        return float(self._logbook.lease[self.entity_description.key])

    async def async_set_native_value(self, value: float) -> None:
        await self._logbook.async_set_lease(self.entity_description.key, value)
