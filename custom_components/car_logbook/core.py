"""Pure-Python logic for Car Logbook (no Home Assistant imports, fully unit-testable)."""
from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, Callable, Iterable

KM_PER_MILE = 1.609344
LITRES_PER_UK_GALLON = 4.54609


def to_miles(value: float, unit: str | None) -> float:
    """Convert a distance in `unit` (km or mi, default mi) to miles."""
    if unit and unit.lower() in ("km", "kilometers", "kilometres"):
        return value / KM_PER_MILE
    return value


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p = math.pi / 180
    a = (
        math.sin((lat2 - lat1) * p / 2) ** 2
        + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(a))


def place_label(tracker_state: str | None, lat: float | None, lon: float | None) -> str:
    """Zone name if the tracker is in a zone, else rounded coordinates."""
    if tracker_state and tracker_state not in ("not_home", "unknown", "unavailable"):
        return tracker_state.replace("_", " ").title()
    if lat is None or lon is None:
        return "Unknown"
    return f"{lat:.4f}, {lon:.4f}"


_COORD_LABEL = re.compile(r"^-?\d+\.\d{4}, -?\d+\.\d{4}$")


def is_unnamed_place(label: str | None) -> bool:
    """True for a place stored as coordinates or Unknown, i.e. not in a zone."""
    return not label or label == "Unknown" or bool(_COORD_LABEL.match(label))


def zone_label(zone_entity_id: str, zone_name: str) -> str:
    """The label a tracker in this zone would have produced (home zone reports 'home')."""
    return place_label("home" if zone_entity_id == "zone.home" else zone_name, None, None)


def fuel_used_litres(start_pct: float, end_pct: float, tank_litres: float) -> float:
    """Litres burned between two fuel-level readings (never negative)."""
    return round(max(start_pct - end_pct, 0.0) / 100 * tank_litres, 2)


def detect_fillup(previous_pct: float | None, new_pct: float | None, threshold: float) -> float | None:
    """Return the rise in fuel level (percentage points) if it counts as a fill-up."""
    if previous_pct is None or new_pct is None:
        return None
    rise = new_pct - previous_pct
    return rise if rise >= threshold else None


def build_journey(start: dict[str, Any], end: dict[str, Any], *, tank_litres: float, price_ppl: float) -> dict[str, Any]:
    """Build a stored journey record from start and end snapshots.

    Snapshots hold: time (datetime), odometer_mi, fuel_pct, lat, lon, place.
    """
    distance = round(max(end["odometer_mi"] - start["odometer_mi"], 0.0), 1)
    minutes = round((end["time"] - start["time"]).total_seconds() / 60)
    litres = fuel_used_litres(start["fuel_pct"], end["fuel_pct"], tank_litres)
    cost = round(litres * price_ppl / 100, 2)
    return {
        "id": start.get("id", ""),
        "start": start["time"].isoformat(),
        "end": end["time"].isoformat(),
        "start_odometer": round(start["odometer_mi"], 1),
        "end_odometer": round(end["odometer_mi"], 1),
        "distance_mi": distance,
        "duration_min": minutes,
        "start_fuel_pct": start["fuel_pct"],
        "end_fuel_pct": end["fuel_pct"],
        "litres": litres,
        "cost": cost,
        "price_ppl": price_ppl,
        "start_lat": start.get("lat"),
        "start_lon": start.get("lon"),
        "end_lat": end.get("lat"),
        "end_lon": end.get("lon"),
        "start_place": start.get("place", "Unknown"),
        "end_place": end.get("place", "Unknown"),
        "purpose": "private",
    }


def period_key(dt: datetime, period: str, tz: tzinfo) -> str:
    local = dt.astimezone(tz)
    if period == "year":
        return f"{local.year}"
    if period == "week":
        iso = local.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    if period == "day":
        return local.strftime("%Y-%m-%d")
    return local.strftime("%Y-%m")


def aggregate(
    journeys: Iterable[dict[str, Any]],
    fillups: Iterable[dict[str, Any]],
    period: str,
    tz: tzinfo,
) -> list[dict[str, Any]]:
    """Group journeys and fill-ups by period; newest first."""
    rows: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "journeys": 0, "distance_mi": 0.0, "duration_min": 0, "litres": 0.0, "cost": 0.0,
            "business_mi": 0.0, "fillups": 0, "fillup_litres": 0.0, "fillup_cost": 0.0,
            "longest_mi": 0.0,
        }
    )
    for j in journeys:
        r = rows[period_key(datetime.fromisoformat(j["start"]), period, tz)]
        r["journeys"] += 1
        r["distance_mi"] += j["distance_mi"]
        r["duration_min"] += j["duration_min"]
        r["litres"] += j["litres"]
        r["cost"] += j["cost"]
        r["longest_mi"] = max(r["longest_mi"], j["distance_mi"])
        if j.get("purpose") == "business":
            r["business_mi"] += j["distance_mi"]
    for f in fillups:
        r = rows[period_key(datetime.fromisoformat(f["time"]), period, tz)]
        r["fillups"] += 1
        r["fillup_litres"] += f.get("litres", 0) or 0
        r["fillup_cost"] += f.get("cost", 0) or 0
    out = []
    for key in sorted(rows, reverse=True):
        r = rows[key]
        miles, litres = r["distance_mi"], r["litres"]
        out.append(
            {
                "period": key,
                "journeys": r["journeys"],
                "distance_mi": round(miles, 1),
                "duration_min": r["duration_min"],
                "litres": round(litres, 2),
                "cost": round(r["cost"], 2),
                "business_mi": round(r["business_mi"], 1),
                "longest_mi": round(r["longest_mi"], 1),
                "mpg": mpg(miles, litres),
                "pence_per_mile": round(r["cost"] / miles * 100, 1) if miles else None,
                "fillups": r["fillups"],
                "fillup_litres": round(r["fillup_litres"], 2),
                "fillup_cost": round(r["fillup_cost"], 2),
            }
        )
    return out


def mpg(miles: float, litres: float) -> float | None:
    """UK miles per imperial gallon, or None without data."""
    if miles <= 0 or litres <= 0:
        return None
    return round(miles / (litres / LITRES_PER_UK_GALLON), 1)


def nearest_station(
    stations: Iterable[dict[str, Any]],
    prices: Iterable[dict[str, Any]],
    lat: float,
    lon: float,
    *,
    radius_km: float = 0.4,
    fuel_type: str = "E10",
) -> dict[str, Any] | None:
    """Closest open station within radius that has a price for fuel_type."""
    by_node = {p["node_id"]: p for p in prices}
    candidates = []
    for s in stations:
        loc = s.get("location") or {}
        if loc.get("latitude") is None or loc.get("longitude") is None or s.get("permanent_closure"):
            continue
        d = haversine_km(lat, lon, loc["latitude"], loc["longitude"])
        if d <= radius_km:
            candidates.append((d, s))
    for d, s in sorted(candidates, key=lambda c: c[0]):
        p = by_node.get(s["node_id"])
        price = next(
            (x for x in (p or {}).get("fuel_prices", []) if x.get("fuel_type") == fuel_type),
            None,
        )
        if price:
            try:
                ppl = float(price["price"])
            except (TypeError, ValueError):
                continue
            return {
                "station": s.get("trading_name"),
                "brand": s.get("brand_name"),
                "postcode": (s.get("location") or {}).get("postcode"),
                "distance_m": round(d * 1000),
                "price_ppl": ppl,
                "price_updated": price.get("price_last_updated"),
            }
    return None


def nearby_stations(
    stations: Iterable[dict[str, Any]],
    prices: Iterable[dict[str, Any]],
    lat: float,
    lon: float,
    *,
    fuel_type: str = "E10",
    limit: int = 5,
    max_km: float = 30.0,
) -> list[dict[str, Any]]:
    """Nearest open stations (closest first) that have a price for fuel_type."""
    by_node = {p["node_id"]: p for p in prices}
    found: list[dict[str, Any]] = []
    for s in stations:
        loc = s.get("location") or {}
        if loc.get("latitude") is None or loc.get("longitude") is None or s.get("permanent_closure"):
            continue
        d = haversine_km(lat, lon, loc["latitude"], loc["longitude"])
        if d > max_km:
            continue
        price = next(
            (x for x in (by_node.get(s["node_id"]) or {}).get("fuel_prices", []) if x.get("fuel_type") == fuel_type),
            None,
        )
        if not price:
            continue
        try:
            ppl = float(price["price"])
        except (TypeError, ValueError):
            continue
        found.append(
            {
                "station": s.get("trading_name"),
                "brand": s.get("brand_name"),
                "postcode": loc.get("postcode"),
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "distance_m": round(d * 1000),
                "price_ppl": ppl,
                "price_updated": price.get("price_last_updated"),
            }
        )
    found.sort(key=lambda r: r["distance_m"])
    return found[:limit]


def lease_months(start: date, end: date) -> int:
    """Whole calendar months between two dates (the contract length)."""
    return (end.year - start.year) * 12 + end.month - start.month


def excess_cost(
    excess_mi: float, months: int, annual_allowance: float, tier1_limit: float, tier1_ppm: float, tier2_ppm: float
) -> float:
    """Pounds owed for miles over the allowance.

    Miles up to the tier 1 limit (a yearly figure, scaled to the lease length) cost the
    tier 1 rate; anything beyond costs the tier 2 rate.
    """
    excess = max(excess_mi, 0.0)
    band = max(tier1_limit - annual_allowance, 0.0) * months / 12
    pence = min(excess, band) * tier1_ppm + max(excess - band, 0.0) * tier2_ppm
    return round(pence / 100, 2)


def recent_daily_miles(
    journeys: list[dict[str, Any]], odometer: float | None, *, now: datetime, days: float, since: datetime
) -> float | None:
    """Average miles per day over the last `days`, from the odometer readings in the logbook.

    The window never reaches back before `since`, or before the first recorded journey.
    None means there is too little history (under a week, or under `days` if shorter).
    """
    if odometer is None or days <= 0 or not journeys:
        return None
    begin = max(now - timedelta(days=days), since)
    base = None
    for j in journeys:
        if datetime.fromisoformat(j["end"]) > begin:
            break
        base = j["end_odometer"]
    if base is None:
        begin = max(begin, datetime.fromisoformat(journeys[0]["start"]))
        base = journeys[0]["start_odometer"]
    span = (now - begin).total_seconds() / 86400
    if span < min(days, 7) - 0.01:
        return None
    return max(odometer - base, 0.0) / span


def lease_summary(
    *,
    start: date,
    end: date,
    start_odometer: float,
    odometer: float | None,
    annual_allowance: float,
    tier1_limit: float,
    tier1_ppm: float,
    tier2_ppm: float,
    today: date,
    daily_miles: float | None = None,
) -> dict[str, float] | None:
    """Progress against a lease mileage allowance, or None if it can't be worked out.

    The projection continues at `daily_miles`, or at the average since the lease began.
    """
    total_days = (end - start).days
    if odometer is None or total_days <= 0:
        return None
    months = lease_months(start, end)
    total = annual_allowance * months / 12
    elapsed = min(max((today - start).days, 0), total_days)
    driven = max(odometer - start_odometer, 0.0)
    to_date = total * elapsed / total_days
    rate = daily_miles if daily_miles is not None else driven / elapsed if elapsed > 0 else 0.0
    projected = driven + rate * (total_days - elapsed) if elapsed > 0 else 0.0
    days_left = (end - today).days
    remaining = max(total - driven, 0.0)
    return {
        "total_allowance": round(total),
        "miles_driven": round(driven),
        "allowance_to_date": round(to_date),
        "vs_target": round(driven - to_date),
        "projected_miles": round(projected),
        "projected_over": round(projected - total),
        "projected_excess_cost": excess_cost(
            projected - total, months, annual_allowance, tier1_limit, tier1_ppm, tier2_ppm
        ),
        "monthly_budget": round(remaining / days_left * 30.44) if days_left > 0 else 0,
    }


# ----- journeys from ignition events ----------------------------------------

GAP_MIN_MILES = 2.0


def in_zone(tracker_state: str | None) -> bool:
    return bool(tracker_state) and tracker_state not in ("not_home", "unknown", "unavailable")


def events_from_journeys(journeys: list[dict[str, Any]], active: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Recreate ignition events from journeys recorded before events were stored."""
    def ev(jid: str, on: bool, j: dict[str, Any], side: str) -> dict[str, Any]:
        place = j.get(f"{side}_place") or "Unknown"
        return {
            "id": jid,
            "time": j[side],
            "on": on,
            "odometer_mi": j[f"{side}_odometer"],
            "fuel_pct": j[f"{side}_fuel_pct"],
            "lat": j.get(f"{side}_lat"),
            "lon": j.get(f"{side}_lon"),
            "place": place,
            "in_zone": not is_unnamed_place(place),
        }

    events: list[dict[str, Any]] = []
    for j in journeys:
        if j.get("estimated"):
            continue
        events.append(ev(j["id"], True, j, "start"))
        events.append(ev(f"{j['id']}-off", False, j, "end"))
    if active:
        place = active.get("place") or "Unknown"
        events.append({
            "id": active.get("id") or "active",
            "time": active["time"],
            "on": True,
            "odometer_mi": active.get("odometer_mi"),
            "fuel_pct": active.get("fuel_pct"),
            "lat": active.get("lat"),
            "lon": active.get("lon"),
            "place": place,
            "in_zone": not is_unnamed_place(place),
        })
    events.sort(key=lambda e: e["time"])
    return events


def build_journeys(
    events: list[dict[str, Any]],
    *,
    zone_delay_s: float,
    away_delay_s: float,
    now: datetime,
    tank_litres: float,
    price_at: Callable[[datetime], float],
    min_miles: float,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Group ignition events into journeys.

    A stop shorter than the delay for where the car parked (a zone, or anywhere
    else) stays part of the trip. Miles the odometer gained between trips with
    no ignition events become an estimated journey.
    Returns closed journeys and the start event of the trip still open, if any.
    """
    def t(e: dict[str, Any]) -> datetime:
        return datetime.fromisoformat(e["time"])

    def delay(off: dict[str, Any]) -> float:
        return zone_delay_s if off.get("in_zone") else away_delay_s

    def usable(e: dict[str, Any]) -> bool:
        return e.get("odometer_mi") is not None and e.get("fuel_pct") is not None

    groups: list[tuple[dict[str, Any], dict[str, Any], float, list[dict[str, Any]]]] = []
    start: dict[str, Any] | None = None
    leg: dict[str, Any] | None = None
    off: dict[str, Any] | None = None
    burned = 0.0  # summed per leg, so a fill-up during a stop is not netted off
    stops: list[dict[str, Any]] = []
    for e in sorted((e for e in events if usable(e)), key=t):
        if e["on"]:
            if start is None:
                start, leg, off, burned, stops = e, e, None, 0.0, []
            elif off is not None:
                if (t(e) - t(off)).total_seconds() < delay(off):
                    # Fuel that dropped while "parked" was burned on driving we never saw.
                    burned += fuel_used_litres(off["fuel_pct"], e["fuel_pct"], tank_litres)
                    stops.append({
                        "place": off.get("place"),
                        "arrive": off["time"],
                        "leave": e["time"],
                        "minutes": round((t(e) - t(off)).total_seconds() / 60),
                    })
                    leg, off = e, None
                else:
                    groups.append((start, off, burned, stops))
                    start, leg, off, burned, stops = e, e, None, 0.0, []
        elif start is not None and off is None:
            off = e
            burned += fuel_used_litres(leg["fuel_pct"], e["fuel_pct"], tank_litres)
    open_start = None
    if start is not None:
        if off is None or (now - t(off)).total_seconds() < delay(off):
            open_start = start
        else:
            groups.append((start, off, burned, stops))

    def snap(e: dict[str, Any]) -> dict[str, Any]:
        return {**e, "time": t(e)}

    journeys: list[dict[str, Any]] = []
    prev_off: dict[str, Any] | None = None
    for s, o, litres, legs_stops in groups + ([(open_start, None, 0.0, [])] if open_start else []):
        if prev_off is not None and s["odometer_mi"] - prev_off["odometer_mi"] >= GAP_MIN_MILES:
            gap = build_journey(snap(prev_off), snap(s), tank_litres=tank_litres, price_ppl=price_at(t(prev_off)))
            gap.update(id=f"{s['id']}-gap", estimated=True)
            journeys.append(gap)
        if o is None:
            break
        j = build_journey(snap(s), snap(o), tank_litres=tank_litres, price_ppl=price_at(t(s)))
        j["litres"] = round(litres, 2)
        j["cost"] = round(litres * j["price_ppl"] / 100, 2)
        j["stops"] = legs_stops
        if j["distance_mi"] >= min_miles:
            journeys.append(j)
        prev_off = o
    return journeys, open_start


# ----- naming places outside zones -------------------------------------------

STATION_LABEL_KM = 0.25
TOWN_LABEL_KM = 15.0
_CELL = 0.1  # degrees


def load_places(path: str) -> dict[tuple[int, int], list[tuple[str, float, float]]]:
    """Read the bundled GeoNames list (name, lat, lon) into a grid for nearest lookups."""
    import gzip

    grid: dict[tuple[int, int], list[tuple[str, float, float]]] = defaultdict(list)
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            name, lat, lon = line.rstrip("\n").split("\t")
            la, lo = float(lat), float(lon)
            grid[(math.floor(la / _CELL), math.floor(lo / _CELL))].append((name, la, lo))
    return dict(grid)


def nearest_place(grid: dict, lat: float, lon: float, max_km: float = TOWN_LABEL_KM) -> str | None:
    cx, cy = math.floor(lat / _CELL), math.floor(lon / _CELL)
    best: tuple[float, str] | None = None
    reach = 2
    for dx in range(-reach, reach + 1):
        for dy in range(-reach, reach + 1):
            for name, la, lo in grid.get((cx + dx, cy + dy), ()):
                d = haversine_km(lat, lon, la, lo)
                if d <= max_km and (best is None or d < best[0]):
                    best = (d, name)
    return best[1] if best else None


def _tidy(name: str) -> str:
    return name.title() if name.isupper() else name


def station_label(stations: Iterable[dict[str, Any]], lat: float, lon: float, max_km: float = STATION_LABEL_KM) -> str | None:
    """Name of the closest open petrol station within max_km."""
    best: tuple[float, dict[str, Any]] | None = None
    for s in stations:
        loc = s.get("location") or {}
        if loc.get("latitude") is None or loc.get("longitude") is None or s.get("permanent_closure"):
            continue
        d = haversine_km(lat, lon, loc["latitude"], loc["longitude"])
        if d <= max_km and (best is None or d < best[0]):
            best = (d, s)
    if best is None:
        return None
    name = best[1].get("trading_name") or best[1].get("brand_name")
    return _tidy(name) if name else None


def describe_place(
    lat: float | None,
    lon: float | None,
    *,
    stations: Iterable[dict[str, Any]] = (),
    places: dict | None = None,
) -> tuple[str, str]:
    """Label and kind for a point outside any zone: a station, a town, else coordinates."""
    if lat is None or lon is None:
        return "Unknown", "coords"
    station = station_label(stations, lat, lon)
    if station:
        return station, "station"
    town = nearest_place(places, lat, lon) if places else None
    if town:
        return town, "town"
    return place_label(None, lat, lon), "coords"


def place_kind(record: dict[str, Any], key: str = "place") -> str:
    """How a stored place was named; older records only know zone or coordinates."""
    kind = record.get(f"{key}_kind")
    if kind:
        return kind
    return "coords" if is_unnamed_place(record.get(key)) else "zone"
