"""Car Logbook: automatic journey, fill-up and fuel-cost logging."""
from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.util import dt as dt_util
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, PURPOSES
from .describe import async_describe
from .tracker import CarLogbook

PLATFORMS = ["sensor", "geo_location"]
LEASE_PLATFORMS = ["date", "number"]

type CarLogbookConfigEntry = ConfigEntry[CarLogbook]

ENTRY_FIELD = {vol.Optional("entry_id"): cv.string}


def _logbook(hass: HomeAssistant, call: ServiceCall) -> CarLogbook:
    entries = [e for e in hass.config_entries.async_entries(DOMAIN) if hasattr(e, "runtime_data")]
    wanted = call.data.get("entry_id")
    for entry in entries:
        if wanted in (None, entry.entry_id):
            return entry.runtime_data
    raise ServiceValidationError("No matching Car Logbook entry")


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    async def get_journeys(call: ServiceCall) -> dict:
        return {"journeys": _logbook(hass, call).recent_journeys(call.data["limit"])}

    async def get_fillups(call: ServiceCall) -> dict:
        return {"fillups": list(reversed(_logbook(hass, call).fillups[-call.data["limit"]:]))}

    async def get_report(call: ServiceCall) -> dict:
        return {"report": _logbook(hass, call).report(call.data["period"])}

    async def set_purpose(call: ServiceCall) -> None:
        if not await _logbook(hass, call).async_set_purpose(call.data["journey_id"], call.data["purpose"]):
            raise ServiceValidationError("Journey not found")

    async def delete_journey(call: ServiceCall) -> None:
        if not await _logbook(hass, call).async_delete_journey(call.data["journey_id"]):
            raise ServiceValidationError("Journey not found")

    async def correct_fillup_price(call: ServiceCall) -> None:
        if not await _logbook(hass, call).async_correct_fillup_price(call.data["fillup_id"], call.data["price_ppl"]):
            raise ServiceValidationError("Fill-up not found")

    async def relabel_places(call: ServiceCall) -> dict:
        return await _logbook(hass, call).async_relabel_places(call.data["relabel_all"])

    async def add_journey(call: ServiceCall) -> dict:
        d = call.data
        tz = dt_util.get_default_time_zone()
        start, end = (v if v.tzinfo else v.replace(tzinfo=tz) for v in (d["start"], d["end"]))
        try:
            jid = await _logbook(hass, call).async_add_journey(
                start, end, d["start_odometer"], d["end_odometer"],
                start_fuel_pct=d.get("start_fuel_pct"), end_fuel_pct=d.get("end_fuel_pct"),
                start_place=d.get("start_place"), end_place=d.get("end_place"), purpose=d["purpose"],
            )
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        return {"journey_id": jid}

    async def describe(call: ServiceCall) -> dict:
        return await async_describe(hass, _logbook(hass, call))

    hass.services.async_register(
        DOMAIN, "describe", describe, vol.Schema(ENTRY_FIELD), supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "get_journeys", get_journeys,
        vol.Schema({**ENTRY_FIELD, vol.Optional("limit", default=25): vol.All(int, vol.Range(min=1, max=100000))}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "get_fillups", get_fillups,
        vol.Schema({**ENTRY_FIELD, vol.Optional("limit", default=25): vol.All(int, vol.Range(min=1, max=1000))}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "get_report", get_report,
        vol.Schema({**ENTRY_FIELD, vol.Optional("period", default="month"): vol.In(["day", "week", "month", "year"])}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "set_purpose", set_purpose,
        vol.Schema({**ENTRY_FIELD, vol.Required("journey_id"): cv.string, vol.Required("purpose"): vol.In(PURPOSES)}),
    )
    hass.services.async_register(
        DOMAIN, "delete_journey", delete_journey,
        vol.Schema({**ENTRY_FIELD, vol.Required("journey_id"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN, "correct_fillup_price", correct_fillup_price,
        vol.Schema({**ENTRY_FIELD, vol.Required("fillup_id"): cv.string, vol.Required("price_ppl"): vol.Coerce(float)}),
    )
    hass.services.async_register(
        DOMAIN, "relabel_places", relabel_places,
        vol.Schema({**ENTRY_FIELD, vol.Optional("relabel_all", default=False): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    pct = vol.All(vol.Coerce(float), vol.Range(min=0, max=100))
    hass.services.async_register(
        DOMAIN, "add_journey", add_journey,
        vol.Schema({
            **ENTRY_FIELD,
            vol.Required("start"): cv.datetime,
            vol.Required("end"): cv.datetime,
            vol.Required("start_odometer"): vol.Coerce(float),
            vol.Required("end_odometer"): vol.Coerce(float),
            vol.Optional("start_fuel_pct"): pct,
            vol.Optional("end_fuel_pct"): pct,
            vol.Optional("start_place"): cv.string,
            vol.Optional("end_place"): cv.string,
            vol.Optional("purpose", default="private"): vol.In(PURPOSES),
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: CarLogbookConfigEntry) -> bool:
    logbook = CarLogbook(hass, entry)
    await logbook.async_start()
    entry.runtime_data = logbook
    logbook.platforms = PLATFORMS + (LEASE_PLATFORMS if logbook.lease_enabled else [])
    await hass.config_entries.async_forward_entry_setups(entry, logbook.platforms)
    entry.async_on_unload(entry.add_update_listener(_reload))
    entry.async_on_unload(logbook.async_stop)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CarLogbookConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, entry.runtime_data.platforms)


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
