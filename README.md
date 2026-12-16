# Car Logbook

A Home Assistant custom integration that logs every journey automatically and reports on them by day, week, month and year. It also tracks fuel use and cost, detects fill-ups, and can show the five nearest petrol stations with live UK prices on a map.

It is built for Mercedes-Benz cars connected through [MercedesME 2020 (`mbapi2020`)](https://github.com/ReneNulschDE/mbapi2020): pick your car during setup and everything, dashboard included, is wired up for you. Other cars work too if Home Assistant has four things for them: an **ignition sensor**, an **odometer**, a **fuel level (%)** and a **device tracker**. You choose those by hand, and the dashboard leaves out the Mercedes-only cards.

> **Status:** early, unofficial and tested on one car. Check the [assumptions](#assumptions-to-check) before trusting the numbers.

## What it does

- **Journeys:** every ignition on and off is stored, and journeys are built from them. A trip ends once the car has been parked for a delay: 5 minutes at home or in any zone, 45 minutes anywhere else, so stops at services stay part of one trip and are listed with the journey. Both delays are settings, and changing them rebuilds past journeys too. Miles the odometer gained with no ignition events in between show as an estimated journey. Each journey records start and end time, distance, duration, fuel used, estimated cost, start and end place, stops on the way and a purpose tag (private, business or commute).
- **Fill-ups:** a rise in fuel level of 5 points or more counts as a fill-up, whether the car is parked or it happens in the first minutes after you start it. The place is the car's position at that moment.
- **Real pump prices (optional):** with free UK Government **Fuel Finder** credentials, a fill-up is priced at the nearest station's published price instead of your fallback price.
- **Nearest five stations (optional):** five map points and a cheapest-price sensor, refreshed as the car moves.
- **Reports:** sensors for week, month and year distance, journeys, fuel, cost, economy (UK mpg) and cost per mile, plus a report sensor that feeds dashboard tables.
- **Lease mileage (optional):** progress against a lease allowance, a projection to the end date and the projected excess-mileage charge, with two charge rates.
- **Storage:** everything is kept in Home Assistant's own storage. There is no cloud service and no account other than the optional Fuel Finder one.

## Requirements

- Home Assistant 2025.1 or newer.
- [MercedesME 2020](https://github.com/ReneNulschDE/mbapi2020) with your car added. For another make: any integration that gives the four entities above. Distances in km are fine; they are converted to miles.
- Optional: a free Fuel Finder account (UK only).

## Install

All of these install from **HACS** (called the **Marketplace** in Home Assistant 2026.11 and later). If you don't have it yet, follow the [HACS install guide](https://hacs.xyz/docs/use/).

### 1. MercedesME 2020

1. HACS > search **MercedesME 2020** ([ReneNulschDE/mbapi2020](https://github.com/ReneNulschDE/mbapi2020)) > Download.
2. Restart Home Assistant.
3. Settings > Devices & services > Add integration > **MercedesME 2020**, and sign in with your Mercedes me account.

Other makes: set up your car's own integration instead. You need an ignition (or "engine on") sensor, an odometer, a fuel level in % and a device tracker.

### 2. Car Logbook

1. HACS > three dots > **Custom repositories** > add `https://github.com/IainMNorman/car-logbook` as type **Integration**.
2. Search **Car Logbook** > Download.
3. Restart Home Assistant.
4. Settings > Devices & services > Add integration > **Car Logbook**. Pick your Mercedes from the list (or **Not a Mercedes** to choose entities by hand), check the form (below) and submit.
5. To track a lease allowance, open Car Logbook > **Configure** and switch on **Track a lease mileage allowance**. Then set the lease dates, starting odometer, allowance and charge rates on the car's device page.

Manual install also works: copy `custom_components/car_logbook` into `config/custom_components/` and restart.

### 3. Dashboard cards

HACS > search and download **button-card**, **apexcharts-card** and **config-template-card**, then hard-refresh the browser.

### 4. Optional: let an AI assistant set it up (HA-MCP)

[HA-MCP](https://github.com/homeassistant-ai/ha-mcp) lets Claude, ChatGPT and other assistants manage Home Assistant through the Model Context Protocol.

1. HACS > search **HA-MCP** ([homeassistant-ai/ha-mcp](https://github.com/homeassistant-ai/ha-mcp)) > Download, restart, then add the **HA-MCP** integration and connect your assistant as its README describes.
2. Ask the assistant to set up the Car Logbook dashboard. Car Logbook has a `car_logbook.describe` action written for this: it returns what every entity means and a complete dashboard with your install's entity ids already filled in, so the assistant can create the dashboard in one step.

### The setup form

| Field | What to enter |
|---|---|
| Car name | Becomes the entity prefix: `Car` gives `sensor.car_distance_this_month`. |
| Ignition sensor | A sensor that reads `0` when the car is off and above `1` when on. |
| Odometer sensor | Total distance. Miles or km. |
| Fuel level sensor | Fuel as a percentage (0 to 100). |
| Device tracker | The car's GPS tracker. Used for start and end places, fill-up locations and the map. |
| Tank size | Litres. Fuel used is worked out as the fuel-level drop times this, so it must be right. |
| Fallback fuel price | Pence per litre, used when no real price is available. |
| Fuel type | E10, E5, B7_STANDARD, B7_PREMIUM, B10 or HVO. Used for price lookups. |
| Ignition counts as on above | Default `1`. See below. |
| Trip ends after parking at home or a zone for | Seconds, default 300. |
| Trip ends after parking anywhere else for | Seconds, default 2700 (45 minutes). |
| Fill-up detected at fuel rise of | Percentage points, default 5. |
| Station search radius | Metres for pricing a fill-up, default 400. |
| Track a lease mileage allowance | Optional. Adds the lease entities below. |
| Fuel Finder client ID / secret | Optional. See the next section. |

You can change everything except the four entities later under **Configure**.

### What picking a Mercedes fills in

| Car Logbook field | Mercedes entity (car with plate `AB12CDE`) |
|---|---|
| Car name | `AB12CDE` |
| Ignition sensor | `sensor.ab12cde_ignition_state` |
| Odometer sensor | `sensor.ab12cde_odometer` |
| Fuel level sensor | `sensor.ab12cde_fuel_level` |
| Device tracker | `device_tracker.ab12cde_device_tracker` |

MercedesME 2020 is unofficial and community-made, so decide for yourself whether you trust it. Car Logbook only reads from it and never sends commands to the car; the dashboard's lock and preclimate buttons are MercedesME 2020's own.

## Fuel Finder: getting real prices

Fuel Finder is the UK Government's open fuel price service. It is free but needs a developer account.

1. Go to the Fuel Finder developer portal at <https://www.developer.fuel-finder.service.gov.uk/> and sign in with GOV.UK One Login.
2. Create an **application**. Any name works (for example "Home Assistant"). It is for personal use.
3. Copy the **client ID** and **client secret** it gives you.
4. In Home Assistant, open **Settings > Devices & services > Car Logbook > Configure**, paste both in, and submit. They are checked against the service when you save: wrong credentials show an error.
5. Wait a few minutes. The first lookup downloads the national station and price lists, so the nearest-station entities appear empty at first.

What you get:

- Fill-ups priced at the nearest open station within your search radius.
- Five `geo_location.<car>_fuel_station_1` to `_5` entities (nearest first, with price, brand and postcode as attributes) and `sensor.<car>_cheapest_nearby_fuel`.

Notes:

- Stations are cached for 24 hours and prices for 15 minutes, and requests stay inside the service's limit of 100 per minute.
- Fuel Finder only publishes the **current** price, so a fill-up uses the latest published price, which can lag the pump a little. Fix a wrong one with `car_logbook.correct_fillup_price`.
- Treat the secret like a password. It is stored in Home Assistant's config, not in this repository.
- Without credentials everything else still works, using your fallback price, and the map entities are not created.

## Dashboard

The quickest way is through an assistant with HA-MCP (above): it calls `car_logbook.describe` and creates the dashboard with your entity ids filled in, including your Mercedes's lock, preclimate, tyre, warning and eco score cards. For other makes those cards are left out. You can also call that action yourself under Developer tools > Actions and copy the `dashboard` part of the response.

To paste it by hand instead, use [`custom_components/car_logbook/dashboard.yaml`](custom_components/car_logbook/dashboard.yaml):

1. Settings > Dashboards > Add dashboard > New dashboard from scratch.
2. Open it, then three dots > Edit dashboard > three dots > Raw configuration editor.
3. Paste the file.
4. Find and replace the entity ids as described in the header comment of the file:
   - `sensor.car_*` should match your car's name. If another sensor already used a name, HA adds a `_2` suffix to the new one.
   - The `my_car` entities stand for your Mercedes's own entities (lock, preclimate, range, tyres, warnings, eco score). Replace them with yours, or delete those cards for another make.

It has Overview (status, controls, this month, last journey, nearest-five fuel map), Logbook, All journeys (open it from the Recent journeys heading), Car health and Lease pages.

The journey, fill-up and month lists need [button-card](https://github.com/custom-cards/button-card) from HACS.

The Lease page needs lease tracking switched on and two cards from HACS: [apexcharts-card](https://github.com/RomRider/apexcharts-card) and [config-template-card](https://github.com/iantrich/config-template-card). Its charts span the lease start to end dates. Miles driven before Home Assistant started recording the odometer are counted in the first month.

## Entities

Sensors, named after your car (for example `Car`): last journey distance, distance this week, month and year, business distance this month, journeys this month and year, fuel used this month, fuel cost this month and year, economy (mpg) this month, cost per mile this month, last fill-up price, a report sensor and cheapest nearby fuel. The last journey, last fill-up and report sensors carry the full details as attributes.

### Lease

With lease tracking on, the car also gets:

| Entity | What it is |
|---|---|
| `date.car_lease_start`, `date.car_lease_end` | Lease dates. Default: the day lease tracking was switched on, and three years later. |
| `number.car_lease_start_odometer` | Odometer at the start of the lease. Default: the reading when lease tracking was switched on. |
| `number.car_lease_annual_allowance` | Miles per year. Default 15,000. |
| `number.car_lease_excess_tier_1_rate` | Pence per excess mile up to the tier 1 limit. Default 12. |
| `number.car_lease_excess_tier_1_limit` | Miles per year up to which the tier 1 rate applies. Default 18,000. |
| `number.car_lease_excess_tier_2_rate` | Pence per excess mile above the tier 1 limit. Default 24. |
| `number.car_lease_projection_days` | How many recent days the projection averages over. Default 30; 0 uses the whole lease. If the logbook holds less than that it uses what there is, and with under a week it uses the whole-lease average. |
| `sensor.car_lease_total_allowance` | Allowance per year × lease months ÷ 12. |
| `sensor.car_lease_miles_driven` | Odometer minus the start odometer. |
| `sensor.car_lease_allowance_to_date` | The allowance spread evenly by day across the lease. |
| `sensor.car_lease_vs_target` | Miles driven minus allowance to date. Positive means over. |
| `sensor.car_lease_projected_miles` | Miles driven so far plus the recent average miles per day, continued to the end date. |
| `sensor.car_lease_projected_over_allowance` | Projected miles minus total allowance. |
| `sensor.car_lease_projected_excess_cost` | Excess miles up to (tier 1 limit − allowance) × years at the tier 1 rate, the rest at the tier 2 rate. |
| `sensor.car_lease_monthly_budget_remaining` | Miles per month left to stay within the allowance. |

Distances are shown in miles on purpose (no device class, so HA does not convert them to km).

## Services

| Service | Purpose |
|---|---|
| `car_logbook.describe` | A guide to the integration, this install's entity ids and a ready-made dashboard config (response data). |
| `car_logbook.get_journeys` | Return recent journeys, or all of them with a large `limit` (response data). |
| `car_logbook.get_fillups` | Return recent fill-ups (response data). |
| `car_logbook.get_report` | Day, week, month or year totals (response data). |
| `car_logbook.set_purpose` | Tag a journey private, business or commute. |
| `car_logbook.delete_journey` | Remove a journey. |
| `car_logbook.add_journey` | Add a journey the logbook missed (see below). |
| `car_logbook.correct_fillup_price` | Set a fill-up's price and recalculate its cost. |
| `car_logbook.relabel_places` | Name stored places again from zones, petrol stations and towns (see below). |

All take an optional `entry_id` if you track more than one car. The get services are a simple way to export your data as JSON.

### Place names

Each journey end and fill-up is named, in this order:

1. **A zone,** if the car was in one.
2. **A petrol station** within 250 m (needs Fuel Finder credentials).
3. **The nearest town or village** within 15 km, from a UK place list bundled with the integration. The lookup happens on your Home Assistant; nothing is sent anywhere.
4. Otherwise, **coordinates**.

When you add, move or resize a zone, stored places are worked out again about 10 seconds later, and at each start-up. Zone names are left alone then: after renaming or removing a zone, call `car_logbook.relabel_places` with `relabel_all: true`. Places you typed with `add_journey` are never changed.

### Backfilling a missed journey

Miles the odometer gained while no journey was recorded show up as a journey marked `estimated: true`. To replace it with the real trip, call `car_logbook.add_journey` from **Developer tools → Actions**:

```yaml
action: car_logbook.add_journey
data:
  start: "2026-11-02 15:10"
  end: "2026-11-02 16:45"
  start_odometer: 1000
  end_odometer: 1078
  end_place: Didcot
  purpose: business
```

Times are local. Fuel levels are optional: they default to the readings before and after. Stops shorter than the end delays merge it with the journeys either side, as for any trip. Remove one with `car_logbook.delete_journey`.

## Events

`car_logbook_journey_recorded` and `car_logbook_fillup_recorded` fire with the full record, for notifications or other automations.

## Where your data lives

In Home Assistant's `.storage` folder:

- `car_logbook_<entry_id>`: your journeys, fill-ups and state. This is your logbook.
- `car_logbook_stations`: a disposable cache of the Fuel Finder station list.

Both are included in Home Assistant backups. There is no other copy, so make sure automatic backups are on. Nothing is sent anywhere except requests to Fuel Finder, and only if you add credentials.

## Assumptions to check

- **Ignition:** the sensor reads 0 when off and above 1 when on (configurable). This was not confirmed against a real drive on the author's car. Take a short test drive and check that a journey appears.
- **Late data:** some cloud-based car integrations push data late, so the odometer reading at the end of a trip keeps updating while the car is parked. If a trip is missing, check that the ignition entity actually changed.
- **Fuel used:** worked out from the fuel-level percentage and tank size, so resolution is about 0.5 L on short trips.
- **Cost:** a journey is costed at your last fill-up price, or the fallback price if there is none.

## Development

```bash
python -m unittest discover tests          # pure logic tests, no Home Assistant needed
pip install pytest-homeassistant-custom-component
pytest                                     # includes the Home Assistant integration tests
```

## Licence

The bundled UK place list (`data/places_gb.tsv.gz`) is from [GeoNames](https://www.geonames.org/), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), trimmed to populated places.

The rest: none chosen yet.
