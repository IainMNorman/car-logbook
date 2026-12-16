"""Config and options flow for Car Logbook."""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_AWAY_END_DELAY,
    CONF_END_DELAY,
    CONF_FALLBACK_PRICE,
    CONF_FILLUP_THRESHOLD,
    CONF_FUEL,
    CONF_FUEL_TYPE,
    CONF_IGNITION,
    CONF_IGNITION_ON_ABOVE,
    CONF_LEASE,
    CONF_NAME,
    CONF_ODOMETER,
    CONF_RADIUS,
    CONF_TANK,
    CONF_TRACKER,
    DEFAULT_AWAY_END_DELAY,
    DEFAULT_END_DELAY,
    DEFAULT_FALLBACK_PRICE,
    DEFAULT_FILLUP_THRESHOLD,
    DEFAULT_FUEL_TYPE,
    DEFAULT_IGNITION_ON_ABOVE,
    DEFAULT_NAME,
    DEFAULT_RADIUS,
    DEFAULT_TANK,
    DOMAIN,
    FUEL_TYPES,
)
from . import mercedes
from .fuel_finder import FuelFinderAuthError, FuelFinderClient, FuelFinderError


def _num(minimum: float, maximum: float, step: float, unit: str | None = None) -> selector.NumberSelector:
    config: dict[str, Any] = {
        "min": minimum, "max": maximum, "step": step, "mode": selector.NumberSelectorMode.BOX,
    }
    if unit:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(selector.NumberSelectorConfig(**config))


def _settings_schema(defaults: dict[str, Any]) -> dict[Any, Any]:
    def d(key: str, fallback: Any) -> dict[str, Any]:
        return {"default": defaults.get(key, fallback)}

    secret = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
    return {
        vol.Required(CONF_TANK, **d(CONF_TANK, DEFAULT_TANK)): _num(10, 200, 1, "L"),
        vol.Required(CONF_FALLBACK_PRICE, **d(CONF_FALLBACK_PRICE, DEFAULT_FALLBACK_PRICE)): _num(50, 500, 0.1, "p/L"),
        vol.Required(CONF_FUEL_TYPE, **d(CONF_FUEL_TYPE, DEFAULT_FUEL_TYPE)): selector.SelectSelector(
            selector.SelectSelectorConfig(options=FUEL_TYPES, mode=selector.SelectSelectorMode.DROPDOWN)
        ),
        vol.Required(CONF_IGNITION_ON_ABOVE, **d(CONF_IGNITION_ON_ABOVE, DEFAULT_IGNITION_ON_ABOVE)): _num(0, 10, 1),
        vol.Required(CONF_END_DELAY, **d(CONF_END_DELAY, DEFAULT_END_DELAY)): _num(0, 3600, 10, "s"),
        vol.Required(CONF_AWAY_END_DELAY, **d(CONF_AWAY_END_DELAY, DEFAULT_AWAY_END_DELAY)): _num(0, 14400, 60, "s"),
        vol.Required(CONF_FILLUP_THRESHOLD, **d(CONF_FILLUP_THRESHOLD, DEFAULT_FILLUP_THRESHOLD)): _num(1, 50, 1, "%"),
        vol.Required(CONF_RADIUS, **d(CONF_RADIUS, DEFAULT_RADIUS)): _num(50, 2000, 50, "m"),
        vol.Required(CONF_LEASE, **d(CONF_LEASE, False)): selector.BooleanSelector(),
        vol.Optional(CONF_CLIENT_ID, description={"suggested_value": defaults.get(CONF_CLIENT_ID)}): str,
        vol.Optional(CONF_CLIENT_SECRET, description={"suggested_value": defaults.get(CONF_CLIENT_SECRET)}): secret,
    }


async def _check_credentials(hass, user_input: dict[str, Any]) -> dict[str, str]:
    cid, secret = user_input.get(CONF_CLIENT_ID), user_input.get(CONF_CLIENT_SECRET)
    if not cid and not secret:
        return {}
    if not (cid and secret):
        return {"base": "credentials_incomplete"}
    try:
        await FuelFinderClient(hass, cid, secret).async_test_credentials()
    except FuelFinderAuthError:
        return {"base": "invalid_auth"}
    except FuelFinderError:
        return {"base": "cannot_connect"}
    return {}


MANUAL = "manual"


class CarLogbookConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._prefill: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        found = mercedes.cars(self.hass)
        if not found:
            return await self.async_step_details()
        if user_input is not None:
            if user_input["car"] != MANUAL:
                self._prefill = {
                    **mercedes.sources(self.hass, user_input["car"]),
                    CONF_NAME: found[user_input["car"]].split(" (")[0],
                }
            return await self.async_step_details()
        options = [selector.SelectOptionDict(value=k, label=v) for k, v in found.items()]
        options.append(selector.SelectOptionDict(value=MANUAL, label="Not a Mercedes: pick entities by hand"))
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required("car", default=next(iter(found))): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.LIST)
                ),
            }),
        )

    async def async_step_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_ODOMETER])
            self._abort_if_unique_id_configured()
            errors = await _check_credentials(self.hass, user_input)
            if not errors:
                return self.async_create_entry(title=user_input[CONF_NAME], data=user_input)
        defaults = user_input or self._prefill

        def required(key: str) -> vol.Required:
            return vol.Required(key, default=defaults[key]) if defaults.get(key) else vol.Required(key)

        sensor = selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))
        schema = {
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, DEFAULT_NAME)): str,
            required(CONF_IGNITION): sensor,
            required(CONF_ODOMETER): sensor,
            required(CONF_FUEL): sensor,
            required(CONF_TRACKER): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="device_tracker")
            ),
            **_settings_schema(defaults),
        }
        return self.async_show_form(step_id="details", data_schema=vol.Schema(schema), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return CarLogbookOptionsFlow()


class CarLogbookOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        current = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            errors = await _check_credentials(self.hass, user_input)
            if not errors:
                return self.async_create_entry(data=user_input)
            current = {**current, **user_input}
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(_settings_schema(current)), errors=errors
        )
