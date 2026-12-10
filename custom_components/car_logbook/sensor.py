"""Sensors derived from the stored journeys and fill-ups."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change

from homeassistant.util import dt as dt_util

from . import core
from .const import DOMAIN
from .tracker import CarLogbook


def _row(lb: CarLogbook, period: str) -> dict[str, Any]:
    current = core.period_key(dt_util.now(), period, dt_util.get_default_time_zone())
    return next((r for r in lb.report(period) if r["period"] == current), {})


@dataclass(frozen=True, kw_only=True)
class LogbookSensorDescription(SensorEntityDescription):
    value_fn: Callable[[CarLogbook], Any]
    attrs_fn: Callable[[CarLogbook], dict[str, Any]] | None = None


def _last_journey(lb: CarLogbook) -> dict[str, Any] | None:
    return lb.journeys[-1] if lb.journeys else None


def _last_fillup(lb: CarLogbook) -> dict[str, Any] | None:
    return lb.fillups[-1] if lb.fillups else None


DESCRIPTIONS: tuple[LogbookSensorDescription, ...] = (
    LogbookSensorDescription(
        key="last_journey_distance", translation_key="last_journey_distance",
        native_unit_of_measurement="mi",
        value_fn=lambda lb: (_last_journey(lb) or {}).get("distance_mi"),
        attrs_fn=lambda lb: dict(_last_journey(lb) or {}),
    ),
    LogbookSensorDescription(
        key="distance_week", translation_key="distance_week",
        native_unit_of_measurement="mi",
        value_fn=lambda lb: _row(lb, "week").get("distance_mi", 0),
    ),
    LogbookSensorDescription(
        key="distance_month", translation_key="distance_month",
        native_unit_of_measurement="mi",
        value_fn=lambda lb: _row(lb, "month").get("distance_mi", 0),
    ),
    LogbookSensorDescription(
        key="distance_year", translation_key="distance_year",
        native_unit_of_measurement="mi",
        value_fn=lambda lb: _row(lb, "year").get("distance_mi", 0),
    ),
    LogbookSensorDescription(
        key="business_distance_month", translation_key="business_distance_month",
        native_unit_of_measurement="mi",
        value_fn=lambda lb: _row(lb, "month").get("business_mi", 0),
    ),
    LogbookSensorDescription(
        key="journeys_month", translation_key="journeys_month",
        value_fn=lambda lb: _row(lb, "month").get("journeys", 0),
    ),
    LogbookSensorDescription(
        key="journeys_year", translation_key="journeys_year",
        value_fn=lambda lb: _row(lb, "year").get("journeys", 0),
    ),
    LogbookSensorDescription(
        key="fuel_month", translation_key="fuel_month",
        native_unit_of_measurement="L",
        value_fn=lambda lb: _row(lb, "month").get("litres", 0),
    ),
    LogbookSensorDescription(
        key="cost_month", translation_key="cost_month", native_unit_of_measurement="GBP",
        device_class=SensorDeviceClass.MONETARY, suggested_display_precision=2,
        value_fn=lambda lb: _row(lb, "month").get("cost", 0),
    ),
    LogbookSensorDescription(
        key="cost_year", translation_key="cost_year", native_unit_of_measurement="GBP",
        device_class=SensorDeviceClass.MONETARY, suggested_display_precision=2,
        value_fn=lambda lb: _row(lb, "year").get("cost", 0),
    ),
    LogbookSensorDescription(
        key="mpg_month", translation_key="mpg_month", native_unit_of_measurement="mpg",
        value_fn=lambda lb: _row(lb, "month").get("mpg"),
    ),
    LogbookSensorDescription(
        key="pence_per_mile_month", translation_key="pence_per_mile_month", native_unit_of_measurement="p/mi",
        value_fn=lambda lb: _row(lb, "month").get("pence_per_mile"),
    ),
    LogbookSensorDescription(
        key="last_fillup_price", translation_key="last_fillup_price", native_unit_of_measurement="p/L",
        value_fn=lambda lb: (_last_fillup(lb) or {}).get("price_ppl"),
        attrs_fn=lambda lb: dict(_last_fillup(lb) or {}),
    ),
    LogbookSensorDescription(
        key="nearby_cheapest", translation_key="nearby_cheapest", native_unit_of_measurement="p/L",
        value_fn=lambda lb: min((s["price_ppl"] for s in lb.nearby), default=None),
        attrs_fn=lambda lb: {"stations": lb.nearby},
    ),
    LogbookSensorDescription(
        key="total_distance", name="Total distance", native_unit_of_measurement="mi",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda lb: round(sum(j["distance_mi"] for j in lb.journeys), 1),
    ),
    LogbookSensorDescription(
        key="total_fuel_used", name="Total fuel used", native_unit_of_measurement="L",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda lb: round(sum(j["litres"] for j in lb.journeys), 2),
    ),
    LogbookSensorDescription(
        key="total_fuel_cost", name="Total fuel cost", native_unit_of_measurement="GBP",
        state_class=SensorStateClass.TOTAL_INCREASING, suggested_display_precision=2,
        value_fn=lambda lb: round(sum(j["cost"] for j in lb.journeys), 2),
    ),
    LogbookSensorDescription(
        key="total_journeys", name="Total journeys",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda lb: len(lb.journeys),
    ),
    LogbookSensorDescription(
        key="total_fillup_spend", name="Total fill-up spend", native_unit_of_measurement="GBP",
        state_class=SensorStateClass.TOTAL_INCREASING, suggested_display_precision=2,
        value_fn=lambda lb: round(sum(f.get("cost") or 0 for f in lb.fillups), 2),
    ),
    LogbookSensorDescription(
        key="report", translation_key="report",
        value_fn=lambda lb: len(lb.journeys),
        attrs_fn=lambda lb: {
            "months": lb.report("month")[:12],
            "weeks": lb.report("week")[:8],
            "journeys": lb.recent_journeys(25),
            "fillups": list(reversed(lb.fillups[-12:])),
        },
    ),
)


LEASE_SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(key="total_allowance", translation_key="lease_total_allowance",
                            native_unit_of_measurement="mi", icon="mdi:road-variant"),
    SensorEntityDescription(key="miles_driven", translation_key="lease_miles_driven",
                            native_unit_of_measurement="mi", icon="mdi:car-arrow-right"),
    SensorEntityDescription(key="allowance_to_date", translation_key="lease_allowance_to_date",
                            native_unit_of_measurement="mi", icon="mdi:flag-checkered"),
    SensorEntityDescription(key="vs_target", translation_key="lease_vs_target",
                            native_unit_of_measurement="mi", icon="mdi:scale-unbalanced"),
    SensorEntityDescription(key="projected_miles", translation_key="lease_projected_miles",
                            native_unit_of_measurement="mi", icon="mdi:chart-timeline-variant-shimmer"),
    SensorEntityDescription(key="projected_over", translation_key="lease_projected_over",
                            native_unit_of_measurement="mi", icon="mdi:alert-octagon-outline"),
    SensorEntityDescription(key="projected_excess_cost", translation_key="lease_projected_excess_cost",
                            native_unit_of_measurement="GBP", device_class=SensorDeviceClass.MONETARY,
                            suggested_display_precision=2),
    SensorEntityDescription(key="monthly_budget", translation_key="lease_monthly_budget",
                            native_unit_of_measurement="mi", icon="mdi:calendar-month-outline"),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    logbook: CarLogbook = entry.runtime_data
    entities: list[SensorEntity] = [LogbookSensor(logbook, entry, d) for d in DESCRIPTIONS]
    if logbook.lease_enabled:
        entities += [LeaseSensor(logbook, entry, d) for d in LEASE_SENSORS]
    async_add_entities(entities)


class LeaseSensor(SensorEntity):
    """Progress against the lease mileage allowance."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, logbook: CarLogbook, entry, description: SensorEntityDescription) -> None:
        self._logbook = logbook
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_lease_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Car Logbook"
        )

    @property
    def native_value(self) -> Any:
        summary = self._logbook.lease_summary()
        return summary[self.entity_description.key] if summary else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        # The dashboard charts read these to find the lease window and odometer history.
        if self.entity_description.key != "miles_driven":
            return None
        lease = self._logbook.lease
        return {
            "odometer_entity": self._logbook.odometer,
            "start": lease.get("start"),
            "end": lease.get("end"),
            "start_odometer": lease.get("start_odometer"),
        }

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, self._logbook.signal, self._refresh))
        self.async_on_remove(
            async_track_state_change_event(self.hass, [self._logbook.odometer], self._refresh)
        )
        self.async_on_remove(
            async_track_time_change(self.hass, self._refresh, hour=0, minute=0, second=5)
        )

    @callback
    def _refresh(self, *_args) -> None:
        self.async_write_ha_state()


class LogbookSensor(SensorEntity):
    """One sensor computed from the logbook store."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    entity_description: LogbookSensorDescription
    _unrecorded_attributes = frozenset({"months", "weeks", "journeys", "fillups", "stations"})

    def __init__(self, logbook: CarLogbook, entry, description: LogbookSensorDescription) -> None:
        self._logbook = logbook
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Car Logbook"
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self._logbook)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self._logbook) if fn else None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self._logbook.signal, self._refresh)
        )
        # Week/month/year totals roll over at local midnight.
        self.async_on_remove(
            async_track_time_change(self.hass, self._refresh_time, hour=0, minute=0, second=5)
        )

    @callback
    def _refresh(self) -> None:
        self.async_write_ha_state()

    @callback
    def _refresh_time(self, _now) -> None:
        self.async_write_ha_state()
