"""Find a car's entities in the MercedesME 2020 integration (mbapi2020)."""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import CONF_FUEL, CONF_IGNITION, CONF_ODOMETER, CONF_TRACKER

MB_DOMAIN = "mbapi2020"

# Placeholder entity id used in dashboard.yaml -> (domain, mbapi2020 unique_id key).
DASHBOARD = {
    "sensor.my_car_odometer": ("sensor", "odometer"),
    "sensor.my_car_fuel_level": ("sensor", "tanklevelpercent"),
    "device_tracker.my_car": ("device_tracker", "tracker"),
    "sensor.my_car_range_liquid": ("sensor", "rangeliquid"),
    "sensor.my_car_oil_level": ("sensor", "oillevel"),
    "lock.my_car_lock": ("lock", "lock"),
    "button.my_car_preclimate_start": ("button", "btn_preheat_start_now"),
    "button.my_car_preclimate_stop": ("button", "btn_preheat_stop_now"),
    "button.my_car_signal_position": ("button", "btn_sigpos_start_now"),
    "binary_sensor.my_car_preclimate_status": ("binary_sensor", "preclimatestatus"),
    "binary_sensor.my_car_park_brake_status": ("binary_sensor", "parkbrakestatus"),
    "binary_sensor.my_car_tire_warning": ("binary_sensor", "tirewarninglamp"),
    "binary_sensor.my_car_low_brake_fluid_warning": ("binary_sensor", "warningbrakefluid"),
    "binary_sensor.my_car_low_coolant_level_warning": ("binary_sensor", "warningcoolantlevellow"),
    "binary_sensor.my_car_low_wash_water_warning": ("binary_sensor", "warningwashwater"),
    "sensor.my_car_eco_score_acceleration": ("sensor", "ecoscoreaccel"),
    "sensor.my_car_eco_score_constant": ("sensor", "ecoscoreconst"),
    "sensor.my_car_eco_score_free_wheel": ("sensor", "ecoscorefreewhl"),
    "sensor.my_car_eco_score_bonus_range": ("sensor", "ecoscorebonusrange"),
    "sensor.my_car_tire_pressure_front_left": ("sensor", "tirepressurefrontleft"),
    "sensor.my_car_tire_pressure_front_right": ("sensor", "tirepressurefrontright"),
    "sensor.my_car_tire_pressure_rear_left": ("sensor", "tirepressurerearleft"),
    "sensor.my_car_tire_pressure_rear_right": ("sensor", "tirepressurerearright"),
}

SOURCES = {
    CONF_IGNITION: ("sensor", "ignitionstate"),
    CONF_ODOMETER: ("sensor", "odometer"),
    CONF_FUEL: ("sensor", "tanklevelpercent"),
    CONF_TRACKER: ("device_tracker", "tracker"),
}


def cars(hass: HomeAssistant) -> dict[str, str]:
    """Device id -> label for every Mercedes car."""
    out = {}
    for device in dr.async_get(hass).devices.values():
        if any(i[0] == MB_DOMAIN for i in device.identifiers):
            name = device.name_by_user or device.name or "Mercedes"
            out[device.id] = f"{name} ({device.model})" if device.model else name
    return out


def _entities(hass: HomeAssistant, device_id: str) -> dict[tuple[str, str], str]:
    out = {}
    for reg in er.async_entries_for_device(er.async_get(hass), device_id):
        if reg.platform == MB_DOMAIN and "_" in reg.unique_id and not reg.disabled_by:
            out[(reg.domain, reg.unique_id.split("_", 1)[1])] = reg.entity_id
    return out


def sources(hass: HomeAssistant, device_id: str) -> dict[str, str]:
    """Car Logbook source fields found on a Mercedes car."""
    ents = _entities(hass, device_id)
    return {conf: ents[key] for conf, key in SOURCES.items() if key in ents}


def device_for(hass: HomeAssistant, entity_id: str) -> str | None:
    """The Mercedes car an entity belongs to, if any."""
    reg = er.async_get(hass).async_get(entity_id)
    if reg and reg.platform == MB_DOMAIN and reg.device_id:
        return reg.device_id
    return None


def dashboard_ids(hass: HomeAssistant, device_id: str | None) -> dict[str, str]:
    """Dashboard placeholder -> this car's entity id."""
    if not device_id:
        return {}
    ents = _entities(hass, device_id)
    return {ph: ents[key] for ph, key in DASHBOARD.items() if key in ents}
