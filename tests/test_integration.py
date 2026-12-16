"""Home Assistant integration tests (need pytest-homeassistant-custom-component)."""
import asyncio
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.car_logbook.const import DOMAIN

IGN, ODO, FUEL, TRK = "sensor.ign", "sensor.odo", "sensor.fuel", "device_tracker.car"


def _set(hass, odo=572.0, fuel=55, ign=0, state="home", lat=52.1001, lon=-1.2001):
    hass.states.async_set(IGN, ign)
    hass.states.async_set(ODO, odo, {"unit_of_measurement": "mi"})
    hass.states.async_set(FUEL, fuel)
    hass.states.async_set(TRK, state, {"latitude": lat, "longitude": lon})


async def _setup(hass: HomeAssistant, **extra):
    _set(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Car",
        data={
            "name": "Car", "ignition_entity": IGN, "odometer_entity": ODO, "fuel_entity": FUEL,
            "tracker_entity": TRK, "tank_litres": 50.0, "fallback_price_ppl": 150.0,
            "ignition_on_above": 1, "end_delay_seconds": 60, "fillup_threshold_pct": 5,
            **extra,
        },
        unique_id=ODO,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, entry.runtime_data


async def _finish(hass):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()


async def test_journey_recorded(hass: HomeAssistant):
    entry, lb = await _setup(hass)
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    assert lb.data["active"] is not None

    hass.states.async_set(ODO, 584.3, {"unit_of_measurement": "mi"})
    hass.states.async_set(FUEL, 54)
    hass.states.async_set(TRK, "not_home", {"latitude": 51.7, "longitude": -0.3})
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    await _finish(hass)

    assert lb.data["active"] is None
    assert len(lb.journeys) == 1
    j = lb.journeys[0]
    assert j["distance_mi"] == 12.3
    assert j["start_place"] == "Home"
    assert j["end_place"] == "51.7000, -0.3000"
    assert j["litres"] == 0.5
    assert j["cost"] == 0.75

    assert hass.states.get("sensor.car_distance_this_month").state == "12.3"
    assert hass.states.get("sensor.car_journeys_this_month").state == "1"
    report = hass.states.get("sensor.car_report")
    assert report.attributes["months"][0]["journeys"] == 1


async def test_short_blip_not_logged(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    hass.states.async_set(ODO, 572.0, {"unit_of_measurement": "mi"})
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    # Odometer never moves: the end task waits for it. Fire the end timer, let the
    # task start waiting (block_till_done would wait on it), then fire the 5 min timeout.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await asyncio.sleep(0.05)
    assert lb.data["active"] is not None
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=400))
    await hass.async_block_till_done()
    assert lb.journeys == []
    assert lb.data["active"] is None


async def test_ignition_back_on_cancels_end(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert lb.data["active"] is not None
    assert lb.journeys == []


async def test_fillup_detected_while_parked(hass: HomeAssistant):
    _, lb = await _setup(hass)
    # Fuel jumps while parked, with no ignition: recorded straight away at the parked location.
    hass.states.async_set(FUEL, 95)
    await hass.async_block_till_done()
    assert len(lb.fillups) == 1
    f = lb.fillups[0]
    assert f["litres"] == 20.0  # 40 points of 50 L
    assert f["price_ppl"] == 150.0
    assert f["price_source"] == "fallback"
    assert f["cost"] == 30.0
    assert hass.states.get("sensor.car_last_fill_up_price").state == "150.0"


async def test_small_fuel_changes_ignored(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(FUEL, 57)
    await hass.async_block_till_done()
    assert lb.fillups == []


async def test_fillup_during_first_minutes_of_journey(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    hass.states.async_set(FUEL, 100)  # first real reading arrives after ignition
    await hass.async_block_till_done()
    assert len(lb.fillups) == 1
    assert lb.data["active"]["fuel_pct"] == 100

    hass.states.async_set(ODO, 580.0, {"unit_of_measurement": "mi"})
    hass.states.async_set(FUEL, 99)
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    await _finish(hass)
    assert lb.journeys[0]["litres"] == 0.5  # not -45 points


async def test_services_and_edits(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    hass.states.async_set(ODO, 580.0, {"unit_of_measurement": "mi"})
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    await _finish(hass)
    jid = lb.journeys[0]["id"]

    await hass.services.async_call(DOMAIN, "set_purpose", {"journey_id": jid, "purpose": "business"}, blocking=True)
    assert lb.journeys[0]["purpose"] == "business"
    assert hass.states.get("sensor.car_business_distance_this_month").state == "8.0"

    res = await hass.services.async_call(DOMAIN, "get_report", {"period": "month"}, blocking=True, return_response=True)
    assert res["report"][0]["business_mi"] == 8.0
    res = await hass.services.async_call(DOMAIN, "get_journeys", {}, blocking=True, return_response=True)
    assert res["journeys"][0]["id"] == jid

    await hass.services.async_call(DOMAIN, "delete_journey", {"journey_id": jid}, blocking=True)
    assert lb.journeys == []

    with pytest.raises(Exception):
        await hass.services.async_call(DOMAIN, "delete_journey", {"journey_id": "nope"}, blocking=True)


async def test_correct_fillup_price(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(FUEL, 95)
    await hass.async_block_till_done()
    fid = lb.fillups[0]["id"]
    await hass.services.async_call(
        DOMAIN, "correct_fillup_price", {"fillup_id": fid, "price_ppl": 139.9}, blocking=True
    )
    assert lb.fillups[0]["price_ppl"] == 139.9
    assert lb.fillups[0]["cost"] == 27.98
    assert lb.fillups[0]["price_source"] == "manual"


async def test_persistence_across_reload(hass: HomeAssistant):
    entry, lb = await _setup(hass)
    hass.states.async_set(FUEL, 95)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(entry.runtime_data.fillups) == 1


async def test_fillup_uses_fuel_finder_price(hass: HomeAssistant):
    from unittest.mock import AsyncMock, patch

    found = {
        "station": "Shell Test", "brand": "Shell", "postcode": "AL1 1AA", "distance_m": 40,
        "price_ppl": 139.9, "price_updated": "2026-11-24T08:00:00Z",
    }
    with patch(
        "custom_components.car_logbook.tracker.FuelFinderClient.async_nearest",
        new=AsyncMock(return_value=found),
    ):
        _, lb = await _setup(hass, fuel_finder_client_id="id", fuel_finder_client_secret="secret")
        hass.states.async_set(FUEL, 95)
        await hass.async_block_till_done()
    f = lb.fillups[0]
    assert f["station"] == "Shell Test"
    assert f["price_ppl"] == 139.9
    assert f["price_source"] == "fuel_finder"
    assert f["cost"] == 27.98


async def test_fuel_finder_failure_falls_back(hass: HomeAssistant):
    from unittest.mock import AsyncMock, patch

    from custom_components.car_logbook.fuel_finder import FuelFinderError

    with patch(
        "custom_components.car_logbook.tracker.FuelFinderClient.async_nearest",
        new=AsyncMock(side_effect=FuelFinderError("boom")),
    ):
        _, lb = await _setup(hass, fuel_finder_client_id="id", fuel_finder_client_secret="secret")
        hass.states.async_set(FUEL, 95)
        await hass.async_block_till_done()
    assert lb.fillups[0]["price_source"] == "fallback"
    assert lb.fillups[0]["price_ppl"] == 150.0


async def test_config_flow_creates_entry(hass: HomeAssistant):
    from homeassistant import config_entries

    _set(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "Car", "ignition_entity": IGN, "odometer_entity": ODO, "fuel_entity": FUEL,
            "tracker_entity": TRK, "tank_litres": 51, "fallback_price_ppl": 145, "fuel_type": "E10",
            "ignition_on_above": 1, "end_delay_seconds": 60, "fillup_threshold_pct": 5, "station_radius_m": 400,
        },
    )
    assert result["type"] == "create_entry"
    assert result["title"] == "Car"
    await hass.async_block_till_done()
    assert hass.states.get("sensor.car_report") is not None


async def test_config_flow_rejects_half_credentials(hass: HomeAssistant):
    from homeassistant import config_entries

    _set(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "Car", "ignition_entity": IGN, "odometer_entity": ODO, "fuel_entity": FUEL,
            "tracker_entity": TRK, "tank_litres": 51, "fallback_price_ppl": 145, "fuel_type": "E10",
            "ignition_on_above": 1, "end_delay_seconds": 60, "fillup_threshold_pct": 5, "station_radius_m": 400,
            "fuel_finder_client_id": "only-id",
        },
    )
    assert result["type"] == "form"
    assert result["errors"] == {"base": "credentials_incomplete"}


async def test_nearby_stations_become_geo_locations(hass: HomeAssistant):
    from unittest.mock import AsyncMock, patch

    stations = [
        {"station": f"S{i}", "brand": "B", "postcode": "P", "latitude": 52.10 + i / 1000, "longitude": -1.2,
         "distance_m": 100 * (i + 1), "price_ppl": 140.0 + i, "price_updated": None}
        for i in range(3)
    ]
    with patch(
        "custom_components.car_logbook.tracker.FuelFinderClient.async_nearby",
        new=AsyncMock(return_value=stations),
    ):
        _, lb = await _setup(hass, fuel_finder_client_id="id", fuel_finder_client_secret="secret")
        await hass.async_block_till_done()
    first = hass.states.get("geo_location.car_fuel_station_1")
    assert first.state == "100"
    assert first.attributes["price_ppl"] == 140.0
    assert first.attributes["latitude"] == 52.10
    assert hass.states.get("geo_location.car_fuel_station_4").state == "unavailable"
    assert hass.states.get("sensor.car_cheapest_nearby_fuel").state == "140.0"


async def test_no_geo_locations_without_credentials(hass: HomeAssistant):
    await _setup(hass)
    assert hass.states.get("geo_location.car_fuel_station_1") is None


async def test_total_sensors_accumulate(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    hass.states.async_set(ODO, 584.3, {"unit_of_measurement": "mi"})
    hass.states.async_set(FUEL, 54)
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    await _finish(hass)
    assert float(hass.states.get("sensor.car_total_distance").state) == 12.3
    assert hass.states.get("sensor.car_total_journeys").state == "1"
    assert hass.states.get("sensor.car_total_distance").attributes["state_class"] == "total_increasing"


async def test_restart_while_closing_continues_trip(hass: HomeAssistant):
    # 6 Dec: short hop, off, end timer fires, restarted before the late odometer arrived.
    _, lb = await _setup(hass)
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await asyncio.sleep(0.05)
    assert lb._awaiting_odometer
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    assert lb.data["active"] is not None and lb.journeys == []

    hass.states.async_set(ODO, 593.0, {"unit_of_measurement": "mi"})
    await hass.async_block_till_done()
    assert lb.journeys == []
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=400))
    await hass.async_block_till_done()
    assert len(lb.journeys) == 1
    assert lb.journeys[0]["distance_mi"] == 21.0
    assert lb.data["active"] is None


async def test_running_after_close_starts_new_trip(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    hass.states.async_set(ODO, 580.0, {"unit_of_measurement": "mi"})
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    # Ignition is on again by the time the close runs, but no state change reached us.
    hass.states.async_set(IGN, 4, force_update=False)
    lb._unsubs[0]()
    await _finish(hass)
    assert len(lb.journeys) == 1
    assert lb.data["active"] is not None
    assert lb.data["active"]["odometer_mi"] == 580.0

ZONE = "zone.supermarket"
ZONE_ATTRS = {"latitude": 51.7, "longitude": -0.3, "radius": 200, "friendly_name": "Supermarket", "passive": False}


async def _journey_to(hass, lat=51.7, lon=-0.3):
    hass.states.async_set(IGN, 4)
    await hass.async_block_till_done()
    hass.states.async_set(ODO, 584.3, {"unit_of_measurement": "mi"})
    hass.states.async_set(TRK, "not_home", {"latitude": lat, "longitude": lon})
    hass.states.async_set(IGN, 0)
    await hass.async_block_till_done()
    await _finish(hass)


async def test_relabel_service(hass: HomeAssistant):
    _, lb = await _setup(hass)
    await _journey_to(hass)
    assert lb.journeys[0]["end_place"] == "51.7000, -0.3000"

    hass.states.async_set(ZONE, "0", ZONE_ATTRS)
    resp = await hass.services.async_call(DOMAIN, "relabel_places", {}, blocking=True, return_response=True)
    assert resp == {"journeys_updated": 1, "fillups_updated": 0}
    assert lb.journeys[0]["end_place"] == "Supermarket"
    assert lb.journeys[0]["start_place"] == "Home"  # named places are left alone


async def test_relabel_when_zone_added(hass: HomeAssistant):
    _, lb = await _setup(hass)
    await _journey_to(hass)
    hass.states.async_set(ZONE, "0", ZONE_ATTRS)
    await hass.async_block_till_done()
    assert lb.journeys[0]["end_place"] == "51.7000, -0.3000"  # debounced
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=120))
    await hass.async_block_till_done()
    assert lb.journeys[0]["end_place"] == "Supermarket"


async def test_occupancy_change_does_not_relabel(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(ZONE, "0", ZONE_ATTRS)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=120))
    await hass.async_block_till_done()
    assert lb._relabel_timer is None
    hass.states.async_set(ZONE, "1", ZONE_ATTRS)
    await hass.async_block_till_done()
    assert lb._relabel_timer is None


async def test_relabel_all_after_rename(hass: HomeAssistant):
    _, lb = await _setup(hass)
    hass.states.async_set(ZONE, "0", ZONE_ATTRS)
    await _journey_to(hass)
    await hass.services.async_call(DOMAIN, "relabel_places", {}, blocking=True, return_response=True)
    assert lb.journeys[0]["end_place"] == "Supermarket"

    hass.states.async_set(ZONE, "0", {**ZONE_ATTRS, "friendly_name": "Tesco"})
    await hass.services.async_call(DOMAIN, "relabel_places", {}, blocking=True, return_response=True)
    assert lb.journeys[0]["end_place"] == "Supermarket"  # default leaves named places
    await hass.services.async_call(
        DOMAIN, "relabel_places", {"relabel_all": True}, blocking=True, return_response=True
    )
    assert lb.journeys[0]["end_place"] == "Tesco"

    hass.states.async_remove(ZONE)
    await hass.services.async_call(
        DOMAIN, "relabel_places", {"relabel_all": True}, blocking=True, return_response=True
    )
    assert lb.journeys[0]["end_place"] == "51.7000, -0.3000"
