"""Journey and fill-up tracking engine."""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.components.zone import async_active_zone
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import core
from .const import (
    CONF_AWAY_END_DELAY,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_END_DELAY,
    CONF_FALLBACK_PRICE,
    CONF_FILLUP_THRESHOLD,
    CONF_FUEL,
    CONF_FUEL_TYPE,
    CONF_IGNITION,
    CONF_IGNITION_ON_ABOVE,
    CONF_ODOMETER,
    CONF_LEASE,
    CONF_RADIUS,
    CONF_TANK,
    CONF_TRACKER,
    DEFAULT_AWAY_END_DELAY,
    DEFAULT_END_DELAY,
    DEFAULT_FALLBACK_PRICE,
    DEFAULT_FILLUP_THRESHOLD,
    DEFAULT_FUEL_TYPE,
    DEFAULT_IGNITION_ON_ABOVE,
    DEFAULT_RADIUS,
    DEFAULT_TANK,
    EVENT_FILLUP,
    EVENT_JOURNEY,
    FILLUP_WINDOW_SECONDS,
    LEASE_DEFAULTS,
    LEASE_YEARS,
    MIN_JOURNEY_MILES,
    NEARBY_COUNT,
    NEARBY_MIN_MOVE_M,
    NEARBY_REFRESH_SECONDS,
    ODOMETER_SETTLE_SECONDS,
    RELABEL_DELAY_SECONDS,
    SIGNAL_UPDATED,
    STORAGE_VERSION,
)
from .fuel_finder import FuelFinderClient, FuelFinderError

_LOGGER = logging.getLogger(__name__)
PLACES_FILE = Path(__file__).parent / "data" / "places_gb.tsv.gz"


_ZONE_KEYS = ("latitude", "longitude", "radius", "friendly_name", "passive")


@callback
def _zone_changed_filter(event_data: dict[str, Any]) -> bool:
    """A zone was added, moved, resized or renamed (not just its occupancy count)."""
    if not event_data["entity_id"].startswith("zone.") or event_data["new_state"] is None:
        return False
    old, new = event_data["old_state"], event_data["new_state"]
    return old is None or any(old.attributes.get(k) != new.attributes.get(k) for k in _ZONE_KEYS)


def _float(state: Any) -> float | None:
    try:
        return float(state.state)
    except (AttributeError, TypeError, ValueError):
        return None


class CarLogbook:
    """Detects journeys from ignition and records them, plus fill-ups."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = {**entry.data, **entry.options}
        self.ignition = cfg[CONF_IGNITION]
        self.odometer = cfg[CONF_ODOMETER]
        self.fuel = cfg[CONF_FUEL]
        self.tracker = cfg[CONF_TRACKER]
        self.tank = float(cfg.get(CONF_TANK, DEFAULT_TANK))
        self.fallback_price = float(cfg.get(CONF_FALLBACK_PRICE, DEFAULT_FALLBACK_PRICE))
        self.on_above = float(cfg.get(CONF_IGNITION_ON_ABOVE, DEFAULT_IGNITION_ON_ABOVE))
        self.end_delay = int(cfg.get(CONF_END_DELAY, DEFAULT_END_DELAY))
        self.away_end_delay = int(cfg.get(CONF_AWAY_END_DELAY, DEFAULT_AWAY_END_DELAY))
        self.fillup_threshold = float(cfg.get(CONF_FILLUP_THRESHOLD, DEFAULT_FILLUP_THRESHOLD))
        self.fuel_type = cfg.get(CONF_FUEL_TYPE, DEFAULT_FUEL_TYPE)
        self.radius = int(cfg.get(CONF_RADIUS, DEFAULT_RADIUS))
        self.lease_enabled = bool(cfg.get(CONF_LEASE, False))
        self.platforms: list[str] = []
        self.client: FuelFinderClient | None = None
        if cfg.get(CONF_CLIENT_ID) and cfg.get(CONF_CLIENT_SECRET):
            self.client = FuelFinderClient(hass, cfg[CONF_CLIENT_ID], cfg[CONF_CLIENT_SECRET])
        self._store: Store = Store(hass, STORAGE_VERSION, f"car_logbook_{entry.entry_id}")
        self.data: dict[str, Any] = {
            "journeys": [], "fillups": [], "last_fuel_pct": None, "active": None,
            "events": [], "purposes": {}, "deleted": [],
        }
        self._unsubs: list[Callable[[], None]] = []
        self._timers: list[Callable[[], None]] = []
        self._relabel_timer: Callable[[], None] | None = None
        self._tasks: set = set()
        self.nearby: list[dict[str, Any]] = []
        self._places: dict | None = None
        self._nearby_at: datetime | None = None
        self._nearby_pos: tuple[float, float] | None = None

    @property
    def signal(self) -> str:
        return SIGNAL_UPDATED.format(self.entry.entry_id)

    @property
    def journeys(self) -> list[dict[str, Any]]:
        return self.data["journeys"]

    @property
    def fillups(self) -> list[dict[str, Any]]:
        return self.data["fillups"]

    # ----- lifecycle -----------------------------------------------------

    async def async_start(self) -> None:
        try:
            self._places = await self.hass.async_add_executor_job(core.load_places, str(PLACES_FILE))
        except OSError:
            _LOGGER.warning("Town list missing; places outside zones stay as coordinates")
        saved = await self._store.async_load()
        if saved:
            self.data.update(saved)
        if saved and "events" not in saved:
            self.data["events"] = core.events_from_journeys(self.data["journeys"], self.data.get("active"))
            self.data["purposes"] = {j["id"]: j.get("purpose", "private") for j in self.data["journeys"]}
            self.data["deleted"] = []
        fuel_now = _float(self.hass.states.get(self.fuel))
        if self.data["active"] is None and fuel_now is not None and self.data["last_fuel_pct"] is None:
            self.data["last_fuel_pct"] = fuel_now
        if self.lease_enabled and not self.data.get("lease"):
            self.data["lease"] = self._default_lease()
            await self._store.async_save(self.data)
        self._unsubs.append(
            async_track_state_change_event(self.hass, [self.ignition], self._ignition_changed)
        )
        self._unsubs.append(
            async_track_state_change_event(self.hass, [self.fuel], self._fuel_changed)
        )
        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_STATE_CHANGED, self._zone_changed, event_filter=_zone_changed_filter
            )
        )
        self._unsubs.append(async_at_started(self.hass, self._started))
        self._unsubs.append(
            async_track_state_change_event(self.hass, [self.odometer], self._odometer_changed)
        )
        self._unsubs.append(
            async_track_state_change_event(self.hass, [self.tracker], self._parked_moved)
        )
        if self.client:
            self._unsubs.append(
                async_track_state_change_event(self.hass, [self.tracker], self._tracker_moved)
            )
            self._unsubs.append(
                async_track_time_interval(
                    self.hass, self._nearby_tick, timedelta(seconds=NEARBY_REFRESH_SECONDS)
                )
            )
            self._spawn(self.async_refresh_nearby())
        ign = _float(self.hass.states.get(self.ignition))
        last = self._last_event
        if ign is not None and last is not None and last["on"] != self._ignition_on(ign):
            self._record_event(self._ignition_on(ign))
        elif last is not None and not last["on"]:
            self._schedule_close(last)
        self._rebuild(announce=False)
        await self._save()

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._relabel_timer:
            self._relabel_timer()
            self._relabel_timer = None
        for unsub in self._timers:
            unsub()
        self._timers.clear()
        for task in self._tasks:
            task.cancel()

    async def _save(self) -> None:
        await self._store.async_save(self.data)
        async_dispatcher_send(self.hass, self.signal)

    def _spawn(self, coro) -> None:
        task = self.hass.async_create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ----- snapshots -----------------------------------------------------

    def _ignition_on(self, value: float | None) -> bool:
        return value is not None and value > self.on_above

    @property
    def _stations(self) -> list[dict[str, Any]]:
        return self.client.cached_stations if self.client else []

    def _describe(self, lat: float | None, lon: float | None, state: str | None) -> tuple[str, str, bool]:
        """Place label, how it was named, and whether the car is in a zone."""
        if core.in_zone(state):
            return core.place_label(state, lat, lon), "zone", True
        place, kind = core.describe_place(lat, lon, stations=self._stations, places=self._places)
        return place, kind, False

    def _here(self) -> tuple[float | None, float | None, str, str, bool]:
        st = self.hass.states.get(self.tracker)
        if st is None:
            return None, None, "Unknown", "coords", False
        lat, lon = st.attributes.get("latitude"), st.attributes.get("longitude")
        return (lat, lon, *self._describe(lat, lon, st.state))

    def _location(self) -> tuple[float | None, float | None, str]:
        return self._here()[:3]

    def _odometer_mi(self) -> float | None:
        st = self.hass.states.get(self.odometer)
        value = _float(st)
        if value is None:
            return None
        return core.to_miles(value, st.attributes.get("unit_of_measurement"))

    def _snapshot(self) -> dict[str, Any]:
        lat, lon, place, kind, zone = self._here()
        return {
            "place_kind": kind,
            "in_zone": zone,
            "time": dt_util.utcnow(),
            "odometer_mi": self._odometer_mi(),
            "fuel_pct": _float(self.hass.states.get(self.fuel)),
            "lat": lat,
            "lon": lon,
            "place": place,
        }

    def _price_at(self, when: datetime) -> float:
        """Pump price of the last fill-up before a time, else the fallback."""
        price = self.fallback_price
        for f in self.fillups:
            if f.get("price_ppl") and datetime.fromisoformat(f["time"]) <= when:
                price = float(f["price_ppl"])
        return price

    @property
    def current_price_ppl(self) -> float:
        return self._price_at(dt_util.utcnow())

    # ----- ignition events -----------------------------------------------

    @property
    def _last_event(self) -> dict[str, Any] | None:
        events = self.data["events"]
        return events[-1] if events else None

    def _record_event(self, on: bool) -> dict[str, Any]:
        snap = self._snapshot()
        event = {**snap, "id": uuid.uuid4().hex[:12], "time": snap["time"].isoformat(), "on": on}
        self.data["events"].append(event)
        if not on:
            self._schedule_close(event)
        return event

    def _schedule_close(self, off: dict[str, Any]) -> None:
        """Re-check after each possible delay: where the car parked may still update."""
        elapsed = (dt_util.utcnow() - datetime.fromisoformat(off["time"])).total_seconds()
        for delay in {self.end_delay, self.away_end_delay}:
            remaining = delay - elapsed
            if remaining >= 0:
                self._timers.append(
                    async_call_later(self.hass, timedelta(seconds=remaining + 1), self._close_check)
                )

    @callback
    def _close_check(self, _now: datetime) -> None:
        self._rebuild()
        self._spawn(self._save())

    @callback
    def _ignition_changed(self, event: Event) -> None:
        value = _float(event.data.get("new_state"))
        if value is None:
            return
        on = self._ignition_on(value)
        last = self._last_event
        if (last is None and not on) or (last is not None and last["on"] == on):
            return
        recorded = self._record_event(on)
        if on and (recorded["odometer_mi"] is None or recorded["fuel_pct"] is None):
            _LOGGER.warning("Ignition on but odometer or fuel is unavailable; journey not tracked")
        self._rebuild()
        self._spawn(self._save())

    @callback
    def _odometer_changed(self, _event: Event) -> None:
        """Mercedes sends the odometer late: the parked reading settles after switch-off."""
        last = self._last_event
        value = self._odometer_mi()
        if last is None or last["on"] or value is None:
            return
        parked = (dt_util.utcnow() - datetime.fromisoformat(last["time"])).total_seconds()
        if parked > ODOMETER_SETTLE_SECONDS:
            return  # later miles were driven unseen: they show as a gap instead
        if last["odometer_mi"] is None or value > last["odometer_mi"]:
            last["odometer_mi"] = value
            self._rebuild()
            self._spawn(self._save())

    @callback
    def _parked_moved(self, _event: Event) -> None:
        last = self._last_event
        if last is None or last["on"]:
            return
        lat, lon, place, kind, zone = self._here()
        last.update(lat=lat, lon=lon, place=place, place_kind=kind, in_zone=zone)
        self._rebuild()
        self._spawn(self._save())

    def _rebuild(self, announce: bool = True) -> None:
        """Rebuild journeys from the ignition events with the current delays."""
        built, open_start = core.build_journeys(
            self.data["events"],
            zone_delay_s=self.end_delay,
            away_delay_s=self.away_end_delay,
            now=dt_util.utcnow(),
            tank_litres=self.tank,
            price_at=self._price_at,
            min_miles=MIN_JOURNEY_MILES,
        )
        deleted = set(self.data["deleted"])
        purposes = self.data["purposes"]
        known = {j["id"] for j in self.data["journeys"]}
        journeys = []
        for j in built:
            if j["id"] in deleted:
                continue
            j["purpose"] = purposes.get(j["id"], "private")
            journeys.append(j)
            if announce and j["id"] not in known:
                self.hass.bus.async_fire(EVENT_JOURNEY, {"entry_id": self.entry.entry_id, **j})
                self._spawn(self._log_to_logbook(j))
        self.data["journeys"] = journeys
        self.data["active"] = open_start

    async def _log_to_logbook(self, j: dict[str, Any]) -> None:
        when = dt_util.as_local(datetime.fromisoformat(j["start"])).strftime("%d %b %H:%M")
        message = (
            f"{when}: {j['distance_mi']} mi (odo {round(j['end_odometer'])}) in {j['duration_min']} min, "
            f"{j['start_place']} to {j['end_place']}, {j['litres']} L (£{j['cost']})"
        )
        try:
            await self.hass.services.async_call(
                "logbook", "log", {"name": self.entry.title, "message": message}, blocking=False
            )
        except Exception:  # noqa: BLE001 - logbook is optional
            _LOGGER.debug("logbook.log failed", exc_info=True)

    # ----- fuel / fill-ups -----------------------------------------------

    @callback
    def _fuel_changed(self, event: Event) -> None:
        value = _float(event.data.get("new_state"))
        if value is None:
            return
        rise = core.detect_fillup(self.data["last_fuel_pct"], value, self.fillup_threshold)
        self.data["last_fuel_pct"] = value
        last = self._last_event
        if last is not None and not last["on"] and (last["fuel_pct"] is None or value < last["fuel_pct"]):
            last["fuel_pct"] = value
        if rise is None:
            self._spawn(self._save())
            return
        if last is not None and last["on"]:
            # The first reading after ignition often shows a fill-up at the pump.
            started = datetime.fromisoformat(last["time"])
            if (dt_util.utcnow() - started).total_seconds() > FILLUP_WINDOW_SECONDS:
                self._spawn(self._save())
                return
            last["fuel_pct"] = value
            self._spawn(self._record_fillup(
                rise, last.get("lat"), last.get("lon"), last.get("place", "Unknown"), last["odometer_mi"],
                last.get("place_kind"),
            ))
            return
        lat, lon, place, kind, _ = self._here()
        self._spawn(self._record_fillup(rise, lat, lon, place, self._odometer_mi(), kind))

    async def _record_fillup(
        self, rise_pct: float, lat: float | None, lon: float | None, place: str, odometer: float | None,
        place_kind: str | None = None,
    ) -> None:
        litres = round(rise_pct / 100 * self.tank, 2)
        record: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "time": dt_util.utcnow().isoformat(),
            "odometer": round(odometer, 1) if odometer is not None else None,
            "rise_pct": round(rise_pct, 1),
            "litres": litres,
            "lat": lat,
            "lon": lon,
            "place": place,
            "place_kind": place_kind,
            "station": None,
            "brand": None,
            "postcode": None,
            "distance_m": None,
            "price_ppl": self.fallback_price,
            "price_source": "fallback",
            "price_updated": None,
        }
        if self.client and lat is not None and lon is not None:
            try:
                found = await self.client.async_nearest(lat, lon, radius_m=self.radius, fuel_type=self.fuel_type)
            except FuelFinderError as err:
                _LOGGER.warning("Fuel Finder lookup failed, using fallback price: %s", err)
                found = None
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected Fuel Finder error, using fallback price")
                found = None
            if found:
                record.update(
                    station=found["station"], brand=found["brand"], postcode=found["postcode"],
                    distance_m=found["distance_m"], price_ppl=found["price_ppl"],
                    price_source="fuel_finder", price_updated=found["price_updated"],
                )
        record["cost"] = round(litres * record["price_ppl"] / 100, 2)
        self.fillups.append(record)
        self.hass.bus.async_fire(EVENT_FILLUP, {"entry_id": self.entry.entry_id, **record})
        await self._save()

    # ----- nearby prices -------------------------------------------------

    @callback
    def _nearby_tick(self, _now: datetime) -> None:
        self._spawn(self.async_refresh_nearby())

    @callback
    def _tracker_moved(self, _event: Event) -> None:
        lat, lon, _ = self._location()
        if lat is None or lon is None:
            return
        if self._nearby_pos is not None and self._nearby_at is not None:
            moved = core.haversine_km(lat, lon, *self._nearby_pos) * 1000
            recent = (dt_util.utcnow() - self._nearby_at).total_seconds() < 120
            if moved < NEARBY_MIN_MOVE_M or recent:
                return
        self._spawn(self.async_refresh_nearby())

    async def async_refresh_nearby(self) -> None:
        if not self.client:
            return
        lat, lon, _ = self._location()
        if lat is None or lon is None:
            return
        try:
            self.nearby = await self.client.async_nearby(
                lat, lon, fuel_type=self.fuel_type, limit=NEARBY_COUNT
            )
        except FuelFinderError as err:
            _LOGGER.warning("Nearby fuel price lookup failed: %s", err)
            return
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error looking up nearby fuel prices")
            return
        self._nearby_at = dt_util.utcnow()
        self._nearby_pos = (lat, lon)
        async_dispatcher_send(self.hass, self.signal)

    # ----- queries and edits (used by sensors and services) --------------

    # ----- lease ---------------------------------------------------------

    def _default_lease(self) -> dict[str, Any]:
        today = dt_util.now().date()
        try:
            end = today.replace(year=today.year + LEASE_YEARS)
        except ValueError:  # 29 Feb
            end = today.replace(year=today.year + LEASE_YEARS, day=28)
        odometer = self._odometer_mi()
        return {
            **LEASE_DEFAULTS,
            "start": today.isoformat(),
            "end": end.isoformat(),
            "start_odometer": round(odometer) if odometer is not None else LEASE_DEFAULTS["start_odometer"],
        }

    @property
    def lease(self) -> dict[str, Any]:
        return {**LEASE_DEFAULTS, **(self.data.get("lease") or {})}

    def lease_date(self, key: str) -> date | None:
        value = self.lease.get(key)
        return date.fromisoformat(value) if value else None

    async def async_set_lease(self, key: str, value: Any) -> None:
        if isinstance(value, date):
            value = value.isoformat()
        self.data["lease"] = {**self.lease, key: value}
        await self._save()

    def lease_summary(self) -> dict[str, float] | None:
        lease = self.lease
        start, end = self.lease_date("start"), self.lease_date("end")
        if not (self.lease_enabled and start and end):
            return None
        odometer = self._odometer_mi()
        return core.lease_summary(
            start=start,
            end=end,
            start_odometer=float(lease["start_odometer"]),
            odometer=odometer,
            daily_miles=core.recent_daily_miles(
                self.journeys,
                odometer,
                now=dt_util.now(),
                days=float(lease["projection_days"]),
                since=dt_util.start_of_local_day(start),
            ),
            annual_allowance=float(lease["annual_allowance"]),
            tier1_limit=float(lease["tier1_limit"]),
            tier1_ppm=float(lease["tier1_rate"]),
            tier2_ppm=float(lease["tier2_rate"]),
            today=dt_util.now().date(),
        )

    def report(self, period: str) -> list[dict[str, Any]]:
        return core.aggregate(self.journeys, self.fillups, period, dt_util.get_default_time_zone())

    # ----- zone labels -----------------------------------------------------

    async def _started(self, _hass: HomeAssistant) -> None:
        if self.client:
            try:
                await self.client.async_stations()
            except Exception:  # noqa: BLE001 - labels fall back to towns
                _LOGGER.debug("Station list unavailable for place names", exc_info=True)
        # Catches zones added while HA was down or before this version.
        await self.async_relabel_places()

    @callback
    def _zone_changed(self, _event: Event) -> None:
        # Debounced: zone edits and startup arrive in bursts.
        if self._relabel_timer:
            self._relabel_timer()
        self._relabel_timer = async_call_later(
            self.hass, timedelta(seconds=RELABEL_DELAY_SECONDS), self._relabel_timer_fired
        )

    @callback
    def _relabel_timer_fired(self, _now: datetime) -> None:
        self._relabel_timer = None
        self._spawn(self.async_relabel_places())

    def _place_for(self, record: dict[str, Any], relabel_all: bool, key: str = "place") -> tuple[str, str] | None:
        """New label and kind for a stored point, or None to leave it alone.

        Zone names are kept unless relabel_all; names typed by hand are always kept.
        """
        lat, lon = record.get("lat"), record.get("lon")
        kind = core.place_kind(record, key)
        if lat is None or lon is None or kind == "manual" or (kind == "zone" and not relabel_all):
            return None
        zone = async_active_zone(self.hass, lat, lon)
        if zone is not None:
            new = (core.zone_label(zone.entity_id, zone.name), "zone")
        else:
            new = core.describe_place(lat, lon, stations=self._stations, places=self._places)
        return None if new == (record.get(key), kind) else new

    async def async_relabel_places(self, relabel_all: bool = False) -> dict[str, int]:
        """Name stored places from zones, nearby petrol stations and towns.

        Zone names are kept unless relabel_all, so renamed or removed zones are only
        picked up then. Other places are always worked out again.
        """
        before = {j["id"]: (j["start_place"], j["end_place"]) for j in self.journeys}
        events_changed = False
        for e in self.data["events"]:
            new = self._place_for(e, relabel_all)
            if new is not None:
                e["place"], e["place_kind"] = new
                e["in_zone"] = new[1] == "zone"
                events_changed = True
        if events_changed:
            self._rebuild(announce=False)
        journeys = sum(
            1 for j in self.journeys if j["id"] in before and before[j["id"]] != (j["start_place"], j["end_place"])
        )
        fillups = 0
        for f in self.fillups:
            new = self._place_for(f, relabel_all)
            if new is not None:
                f["place"], f["place_kind"] = new
                fillups += 1
        if events_changed or fillups:
            _LOGGER.info("Relabelled places on %s journeys and %s fill-ups", journeys, fillups)
            await self._save()
        return {"journeys_updated": journeys, "fillups_updated": fillups}

    def recent_journeys(self, limit: int) -> list[dict[str, Any]]:
        return list(reversed(self.journeys[-limit:]))

    async def async_set_purpose(self, journey_id: str, purpose: str) -> bool:
        for j in self.journeys:
            if j["id"] == journey_id:
                j["purpose"] = purpose
                self.data["purposes"][journey_id] = purpose
                await self._save()
                return True
        return False

    async def async_add_journey(
        self,
        start: datetime,
        end: datetime,
        start_odometer: float,
        end_odometer: float,
        *,
        start_fuel_pct: float | None = None,
        end_fuel_pct: float | None = None,
        start_place: str | None = None,
        end_place: str | None = None,
        purpose: str = "private",
    ) -> str:
        """Add a missed journey by hand, as an ignition on and off."""
        start, end = dt_util.as_utc(start), dt_util.as_utc(end)
        if end <= start:
            raise ValueError("The end must be after the start")
        if end_odometer < start_odometer:
            raise ValueError("The end odometer must not be below the start odometer")
        events = self.data["events"]
        before = [e for e in events if datetime.fromisoformat(e["time"]) <= start and e.get("fuel_pct") is not None]
        after = [e for e in events if datetime.fromisoformat(e["time"]) >= end and e.get("fuel_pct") is not None]
        current = _float(self.hass.states.get(self.fuel))
        if start_fuel_pct is None:
            start_fuel_pct = before[-1]["fuel_pct"] if before else (after[0]["fuel_pct"] if after else current)
        if end_fuel_pct is None:
            end_fuel_pct = after[0]["fuel_pct"] if after else start_fuel_pct
        jid = uuid.uuid4().hex[:12]

        def event(eid: str, when: datetime, on: bool, odo: float, fuel: float | None, place: str | None) -> dict[str, Any]:
            return {
                "id": eid, "time": when.isoformat(), "on": on, "odometer_mi": float(odo), "fuel_pct": fuel,
                "lat": None, "lon": None, "place": place or "Unknown",
                "place_kind": "manual" if place else "coords", "in_zone": False,
            }

        events.append(event(jid, start, True, start_odometer, start_fuel_pct, start_place))
        events.append(event(f"{jid}-off", end, False, end_odometer, end_fuel_pct, end_place))
        events.sort(key=lambda e: datetime.fromisoformat(e["time"]))
        self.data["purposes"][jid] = purpose
        self._rebuild(announce=False)
        await self._save()
        return jid

    async def async_delete_journey(self, journey_id: str) -> bool:
        if not any(j["id"] == journey_id for j in self.journeys):
            return False
        self.data["deleted"].append(journey_id)
        self._rebuild(announce=False)
        await self._save()
        return True

    async def async_correct_fillup_price(self, fillup_id: str, price_ppl: float) -> bool:
        for f in self.fillups:
            if f["id"] == fillup_id:
                f["price_ppl"] = price_ppl
                f["price_source"] = "manual"
                f["cost"] = round(f["litres"] * price_ppl / 100, 2)
                self._rebuild(announce=False)
                await self._save()
                return True
        return False
