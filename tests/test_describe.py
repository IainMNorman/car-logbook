"""The describe action an agent calls to learn the integration and get a dashboard."""
import json

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.car_logbook.const import DOMAIN

IGN, ODO, FUEL, TRK = "sensor.ign", "sensor.odo", "sensor.fuel", "device_tracker.car"


async def _setup(hass: HomeAssistant, lease=True):
    hass.states.async_set(IGN, 0)
    hass.states.async_set(ODO, 1576.0, {"unit_of_measurement": "mi"})
    hass.states.async_set(FUEL, 55)
    hass.states.async_set(TRK, "home", {"latitude": 52.1, "longitude": -1.2})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car",
        data={
            "name": "Car", "ignition_entity": IGN, "odometer_entity": ODO, "fuel_entity": FUEL,
            "tracker_entity": TRK, "tank_litres": 50.0, "fallback_price_ppl": 150.0,
            "ignition_on_above": 1, "end_delay_seconds": 60, "fillup_threshold_pct": 5,
            "lease_enabled": lease,
        },
        unique_id=ODO,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _describe(hass):
    return await hass.services.async_call(DOMAIN, "describe", {}, blocking=True, return_response=True)


def _ids(dashboard) -> set[str]:
    text = json.dumps(dashboard)
    import re
    return set(re.findall(r"\b(?:sensor|date|number|geo_location|device_tracker)\.[a-z0-9_]+", text))


async def test_describe_lists_entities_and_guide(hass: HomeAssistant):
    await _setup(hass)
    r = await _describe(hass)
    assert "Car Logbook" in r["guide"]
    assert r["car"] == "Car"
    assert r["lease_enabled"] is True
    assert r["entities"]["distance_month"] == "sensor.car_distance_this_month"
    assert r["entities"]["lease_miles_driven"] == "sensor.car_lease_miles_driven"
    assert r["entities"]["lease_start"] == "date.car_lease_start"
    assert r["entities"]["lease_tier1_rate"] == "number.car_lease_excess_tier_1_rate"
    assert r["source_entities"]["odometer"] == ODO
    assert r["dashboard_requirements"] == ["button-card", "apexcharts-card", "config-template-card"]


async def test_dashboard_uses_real_ids(hass: HomeAssistant):
    await _setup(hass)
    r = await _describe(hass)
    d = r["dashboard"]
    ids = _ids(d)
    # Every Car Logbook id the dashboard uses exists, except Fuel Finder stations (no credentials here).
    states = {s.entity_id for s in hass.states.async_all()}
    ours = {i for i in ids if i.split(".")[1].startswith("car_")}
    missing = {i for i in ours - states if not i.startswith("geo_location.") and i != "sensor.car_cheapest_nearby_fuel"}
    assert missing == set()
    # The car's own source entities replace the Mercedes examples.
    assert ODO in ids and FUEL in ids and TRK in ids
    assert "sensor.my_car_odometer" not in ids
    assert "device_tracker.my_car" not in ids


async def test_dashboard_follows_renamed_entities(hass: HomeAssistant):
    entry = await _setup(hass)
    reg = er.async_get(hass)
    reg.async_update_entity("sensor.car_journeys_this_month", new_entity_id="sensor.car_journeys_this_month_2")
    await hass.async_block_till_done()
    r = await _describe(hass)
    ids = _ids(r["dashboard"])
    assert "sensor.car_journeys_this_month_2" in ids
    assert "sensor.car_journeys_this_month" not in ids
    assert r["entities"]["journeys_month"] == "sensor.car_journeys_this_month_2"
    assert entry.entry_id == r["entry_id"]


async def test_no_lease_view_when_disabled(hass: HomeAssistant):
    await _setup(hass, lease=False)
    r = await _describe(hass)
    assert "lease" not in [v["path"] for v in r["dashboard"]["views"]]
    assert r["dashboard_requirements"] == ["button-card"]
    assert "lease_miles_driven" not in r["entities"]


VIN = "w1test0000000001"


def _mercedes(hass: HomeAssistant, keys=None):
    """Register a fake MercedesME 2020 car with its entities."""
    from homeassistant.helpers import device_registry as dr
    from custom_components.car_logbook.mercedes import DASHBOARD, SOURCES

    mb = MockConfigEntry(domain="mbapi2020", title="Mercedes")
    mb.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=mb.entry_id, identifiers={("mbapi2020", VIN.upper())}, name="AB12CDE", model="CLA 220",
    )
    reg = er.async_get(hass)
    wanted = set(DASHBOARD.values()) | set(SOURCES.values())
    if keys is not None:
        wanted = {k for k in wanted if k[1] in keys}
    for domain, key in wanted:
        e = reg.async_get_or_create(
            domain, "mbapi2020", f"{VIN}_{key}", device_id=dev.id, config_entry=mb,
            suggested_object_id=f"ab12cde_{key}",
        )
        hass.states.async_set(e.entity_id, 1, {"latitude": 52.1, "longitude": -1.2} if domain == "device_tracker" else {"unit_of_measurement": "mi"} if key == "odometer" else {})
    return dev


async def test_config_flow_picks_mercedes(hass: HomeAssistant):
    from homeassistant import config_entries
    dev = _mercedes(hass)
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["step_id"] == "user"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"car": dev.id})
    assert r["step_id"] == "details"
    defaults = {str(k): k.default() for k in r["data_schema"].schema if callable(getattr(k, "default", None))}
    assert defaults["name"] == "AB12CDE"
    assert defaults["odometer_entity"] == "sensor.ab12cde_odometer"
    assert defaults["ignition_entity"] == "sensor.ab12cde_ignitionstate"
    assert defaults["fuel_entity"] == "sensor.ab12cde_tanklevelpercent"
    assert defaults["tracker_entity"] == "device_tracker.ab12cde_tracker"


async def test_config_flow_manual_when_mercedes_present(hass: HomeAssistant):
    from homeassistant import config_entries
    _mercedes(hass)
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"car": "manual"})
    assert r["step_id"] == "details"
    defaults = {str(k): k.default() for k in r["data_schema"].schema if callable(getattr(k, "default", None))}
    assert "odometer_entity" not in defaults


async def _setup_mercedes(hass, keys=None):
    _mercedes(hass, keys)
    entry = MockConfigEntry(
        domain=DOMAIN, title="Car",
        data={
            "name": "Car", "ignition_entity": "sensor.ab12cde_ignitionstate",
            "odometer_entity": "sensor.ab12cde_odometer", "fuel_entity": "sensor.ab12cde_tanklevelpercent",
            "tracker_entity": "device_tracker.ab12cde_tracker", "tank_litres": 50.0, "fallback_price_ppl": 150.0,
            "ignition_on_above": 1, "end_delay_seconds": 60, "fillup_threshold_pct": 5, "lease_enabled": True,
        },
        unique_id="sensor.ab12cde_odometer",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_mercedes_dashboard_fully_filled(hass: HomeAssistant):
    await _setup_mercedes(hass)
    r = await _describe(hass)
    assert r["mercedes"] is True
    text = json.dumps(r["dashboard"])
    assert "my_car" not in text
    assert "lock.ab12cde_lock" in text
    assert "button.ab12cde_btn_preheat_start_now" in text
    assert "sensor.ab12cde_tirepressurerearright" in text
    assert [v["path"] for v in r["dashboard"]["views"]] == ["overview", "logbook", "journeys", "health", "lease"]


async def test_mercedes_missing_entities_drop_cards(hass: HomeAssistant):
    await _setup_mercedes(hass, keys={"ignitionstate", "odometer", "tanklevelpercent", "tracker", "lock"})
    r = await _describe(hass)
    text = json.dumps(r["dashboard"])
    assert "my_car" not in text
    assert "lock.ab12cde_lock" in text
    assert "health" not in [v["path"] for v in r["dashboard"]["views"]]


async def test_non_mercedes_drops_car_cards(hass: HomeAssistant):
    await _setup(hass)
    r = await _describe(hass)
    assert r["mercedes"] is False
    d = r["dashboard"]
    assert "my_car" not in json.dumps(d)
    assert [v["path"] for v in d["views"]] == ["overview", "logbook", "journeys", "lease"]
    for v in d["views"]:
        for s in v["sections"]:
            assert any(c["type"] != "heading" for c in s["cards"])
