"""Self-description for agents and tools: what the entities mean and a ready dashboard."""
from __future__ import annotations

import pathlib
import re
from typing import Any

import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

from .const import CONF_FUEL, CONF_ODOMETER, CONF_TRACKER, DOMAIN
from .tracker import CarLogbook

DASHBOARD_FILE = pathlib.Path(__file__).parent / "dashboard.yaml"
TEMPLATE_ID = re.compile(r"\b(?:sensor|date|number|geo_location)\.car_[a-z0-9_]+\b")

GUIDE = """\
# Car Logbook

Logs every journey from the car's ignition, odometer, fuel level and tracker, and reports
distance, journeys, fuel used, fuel cost, economy (UK mpg) and cost per mile by day, week,
month and year. Distances are miles, money is GBP, fuel prices are pence per litre.

## Entities
`entities` maps each feature to its entity_id in this install. Ids can carry a `_2` suffix
when another entity already had the name, so always use the ids from `entities`.

- distance_*, journeys_*, fuel_month, cost_*, mpg_month, pence_per_mile_month: current
  week/month/year figures. They reset at local midnight on period boundaries.
- total_*: running totals with long-term statistics. Chart these with statistics-graph
  (stat_types: change) for per-day/week/month bars.
- report: state is the journey count; attributes hold `months`, `weeks`, recent `journeys`
  and `fillups` lists for tables.
- last_journey_distance / last_fillup_price: attributes carry the full record.
- nearby_cheapest and station_1-5 (geo_location): only with Fuel Finder credentials.

## Lease (only when lease tracking is switched on in the integration options)
Settings are entities the user edits: date lease_start/lease_end, number
lease_start_odometer, lease_annual_allowance, lease_tier1_rate (p/mi), lease_tier1_limit
(mi/yr), lease_tier2_rate (p/mi).
- lease_total_allowance = annual allowance x lease months / 12
- lease_miles_driven = odometer - start odometer. Attributes: odometer_entity, start, end,
  start_odometer (charts read these).
- lease_allowance_to_date = total allowance spread evenly by day
- lease_vs_target = driven - allowance to date (positive = over)
- lease_projected_miles = average miles/day so far x lease days
- lease_projected_over = projected - total allowance
- lease_projected_excess_cost = excess up to (tier1 limit - allowance) x years at tier1
  rate, the rest at tier2 rate, in GBP
- lease_monthly_budget = miles per month left to stay within the allowance

## Dashboard
`dashboard` is a complete Lovelace config with this install's entity ids filled in. Create
a new storage dashboard and save it as its config. Then:
- Cards using entities named `*.my_car_*` are examples from the Mercedes integration
  (mbapi2020). Replace them with the user's own car entities or delete those cards.
- The Lease view (present only with lease tracking on) needs the HACS frontend cards
  apexcharts-card and config-template-card.
- Do not add explanatory text cards; the user knows what the dashboard shows.

## Actions
get_journeys, get_fillups, get_report return data. set_purpose tags a journey
(private/business/commute), delete_journey removes one, correct_fillup_price fixes a
fill-up's price. Each takes an optional entry_id when there is more than one car.
"""


def _entity_map(hass: HomeAssistant, logbook: CarLogbook) -> tuple[dict[str, str], dict[str, str]]:
    """Feature key -> entity_id, and default template id -> actual entity_id."""
    entry = logbook.entry
    prefix = f"{entry.entry_id}_"
    keys: dict[str, str] = {}
    template: dict[str, str] = {}
    for reg in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if reg.unique_id.startswith(prefix):
            keys[reg.unique_id.removeprefix(prefix)] = reg.entity_id
        name = reg.original_name or reg.name
        if name:
            template[f"{reg.domain}.car_{slugify(name)}"] = reg.entity_id
    return keys, template


def _load_dashboard() -> str:
    return DASHBOARD_FILE.read_text(encoding="utf-8")


async def async_describe(hass: HomeAssistant, logbook: CarLogbook) -> dict[str, Any]:
    keys, template = _entity_map(hass, logbook)
    cfg = {**logbook.entry.data, **logbook.entry.options}
    car = {
        "sensor.my_car_odometer": cfg[CONF_ODOMETER],
        "sensor.my_car_fuel_level": cfg[CONF_FUEL],
        "device_tracker.my_car": cfg[CONF_TRACKER],
    }
    raw = await hass.async_add_executor_job(_load_dashboard)
    raw = TEMPLATE_ID.sub(lambda m: template.get(m.group(0), m.group(0)), raw)
    for example, actual in car.items():
        raw = re.sub(rf"\b{re.escape(example)}\b(?!_)", actual, raw)
    dashboard = yaml.safe_load(raw)
    if not logbook.lease_enabled:
        dashboard["views"] = [v for v in dashboard["views"] if v.get("path") != "lease"]
    return {
        "guide": GUIDE,
        "car": logbook.entry.title,
        "entry_id": logbook.entry.entry_id,
        "source_entities": {
            "ignition": cfg.get("ignition_entity"),
            "odometer": cfg[CONF_ODOMETER],
            "fuel": cfg[CONF_FUEL],
            "tracker": cfg[CONF_TRACKER],
        },
        "lease_enabled": logbook.lease_enabled,
        "fuel_finder": logbook.client is not None,
        "entities": dict(sorted(keys.items())),
        "dashboard_requirements": ["apexcharts-card", "config-template-card"] if logbook.lease_enabled else [],
        "dashboard": dashboard,
        "integration": DOMAIN,
    }
