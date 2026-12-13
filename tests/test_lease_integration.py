"""Lease tracking inside Home Assistant (needs pytest-homeassistant-custom-component)."""
from datetime import date

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.car_logbook.const import DOMAIN

IGN, ODO, FUEL, TRK = "sensor.ign", "sensor.odo", "sensor.fuel", "device_tracker.car"


async def _setup(hass: HomeAssistant, lease=True, odo=1576.0, entry=None):
    hass.states.async_set(IGN, 0)
    hass.states.async_set(ODO, odo, {"unit_of_measurement": "mi"})
    hass.states.async_set(FUEL, 55)
    hass.states.async_set(TRK, "home", {"latitude": 52.1, "longitude": -1.2})
    if entry is None:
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
    return entry, entry.runtime_data


def _state(hass, entity_id):
    return hass.states.get(entity_id).state


async def _configure(hass, start="2026-09-01", end="2029-09-01", start_odometer=0):
    await hass.services.async_call("date", "set_value", {"entity_id": "date.car_lease_start", "date": start}, blocking=True)
    await hass.services.async_call("date", "set_value", {"entity_id": "date.car_lease_end", "date": end}, blocking=True)
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.car_lease_start_odometer", "value": start_odometer}, blocking=True
    )
    await hass.async_block_till_done()


async def test_no_lease_entities_when_disabled(hass: HomeAssistant):
    await _setup(hass, lease=False)
    assert hass.states.get("sensor.car_lease_miles_driven") is None
    assert hass.states.get("date.car_lease_start") is None
    assert hass.states.get("number.car_lease_annual_allowance") is None


async def test_defaults_on_first_enable(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-10 12:00:00+00:00")
    _, lb = await _setup(hass)
    assert _state(hass, "date.car_lease_start") == "2026-12-10"
    assert _state(hass, "date.car_lease_end") == "2029-12-10"
    assert float(_state(hass, "number.car_lease_start_odometer")) == 1576
    assert float(_state(hass, "number.car_lease_annual_allowance")) == 15000
    assert float(_state(hass, "number.car_lease_excess_tier_1_rate")) == 12
    assert float(_state(hass, "number.car_lease_excess_tier_1_limit")) == 18000
    assert float(_state(hass, "number.car_lease_excess_tier_2_rate")) == 24
    assert _state(hass, "sensor.car_lease_miles_driven") == "0"
    assert _state(hass, "sensor.car_lease_total_allowance") == "45000"


async def test_sensors_follow_settings(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-10 12:00:00+00:00")
    await _setup(hass)
    await _configure(hass)
    assert _state(hass, "sensor.car_lease_total_allowance") == "45000"
    assert _state(hass, "sensor.car_lease_miles_driven") == "1576"
    assert _state(hass, "sensor.car_lease_allowance_to_date") == "4106"
    assert _state(hass, "sensor.car_lease_vs_target") == "-2530"
    assert _state(hass, "sensor.car_lease_projected_miles") == "17273"
    assert _state(hass, "sensor.car_lease_projected_over_allowance") == "-27727"
    assert float(_state(hass, "sensor.car_lease_projected_excess_cost")) == 0
    assert _state(hass, "sensor.car_lease_monthly_budget_remaining") == "1327"

    attrs = hass.states.get("sensor.car_lease_miles_driven").attributes
    assert attrs["odometer_entity"] == ODO
    assert attrs["start"] == "2026-09-01"
    assert attrs["end"] == "2029-09-01"
    assert attrs["start_odometer"] == 0


async def test_odometer_change_updates_sensors(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-10 12:00:00+00:00")
    await _setup(hass)
    await _configure(hass)
    hass.states.async_set(ODO, 20000, {"unit_of_measurement": "mi"})
    await hass.async_block_till_done()
    assert _state(hass, "sensor.car_lease_miles_driven") == "20000"
    assert int(_state(hass, "sensor.car_lease_vs_target")) > 0
    assert float(_state(hass, "sensor.car_lease_projected_excess_cost")) > 0


async def test_km_odometer_converted(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-10 12:00:00+00:00")
    await _setup(hass)
    await _configure(hass)
    hass.states.async_set(ODO, 1609.344, {"unit_of_measurement": "km"})
    await hass.async_block_till_done()
    assert _state(hass, "sensor.car_lease_miles_driven") == "1000"


async def test_allowance_change_updates_sensors(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-10 12:00:00+00:00")
    await _setup(hass)
    await _configure(hass)
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.car_lease_annual_allowance", "value": 10000}, blocking=True
    )
    await hass.async_block_till_done()
    assert _state(hass, "sensor.car_lease_total_allowance") == "30000"


async def test_settings_persist_across_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-10 12:00:00+00:00")
    entry, _ = await _setup(hass)
    await _configure(hass, start="2026-01-15", start_odometer=12)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, "date.car_lease_start") == "2026-01-15"
    assert float(_state(hass, "number.car_lease_start_odometer")) == 12
    assert entry.runtime_data.lease_date("start") == date(2026, 1, 15)


async def test_end_before_start_gives_unknown(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-10 12:00:00+00:00")
    await _setup(hass)
    await _configure(hass, start="2027-01-01", end="2026-01-01")
    assert _state(hass, "sensor.car_lease_miles_driven") == "unknown"


async def test_enable_lease_via_options(hass: HomeAssistant):
    entry, _ = await _setup(hass, lease=False)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "tank_litres": 50.0, "fallback_price_ppl": 150.0, "fuel_type": "E10", "ignition_on_above": 1,
            "end_delay_seconds": 60, "fillup_threshold_pct": 5, "station_radius_m": 400, "lease_enabled": True,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert hass.states.get("sensor.car_lease_miles_driven") is not None
    assert hass.states.get("date.car_lease_start") is not None

    # And back off again: unload must cope with the lease platforms going away.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {**entry.options, "lease_enabled": False}
    )
    await hass.async_block_till_done()
    gone = hass.states.get("date.car_lease_start")
    assert gone is None or gone.state == "unavailable"


async def test_projection_days_setting(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    freezer.move_to("2026-12-10 12:00:00+00:00")
    _, lb = await _setup(hass)
    await _configure(hass)
    assert float(_state(hass, "number.car_lease_projection_days")) == 30
    whole_lease = _state(hass, "sensor.car_lease_projected_miles")
    lb.journeys.append({
        "id": "a", "start": "2026-11-20T11:00:00+00:00", "end": "2026-11-20T12:00:00+00:00",
        "start_odometer": 576.0, "end_odometer": 600.0, "distance_mi": 24.0, "duration_min": 60,
        "litres": 2.0, "cost": 3.0, "purpose": "private",
    })

    async def set_days(value):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": "number.car_lease_projection_days", "value": value}, blocking=True
        )
        await hass.async_block_till_done()
        return _state(hass, "sensor.car_lease_projected_miles")

    # 976 mi in the 10 days since the window opened, 996 days left
    assert float(await set_days(10)) == round(1576 + 97.6 * 996)
    assert await set_days(0) == whole_lease
