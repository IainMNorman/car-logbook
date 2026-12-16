"""Unit tests for the pure-Python core (run: python -m unittest discover tests)."""
import importlib.util
import pathlib
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

_spec = importlib.util.spec_from_file_location(
    "core", pathlib.Path(__file__).parents[1] / "custom_components" / "car_logbook" / "core.py"
)
core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(core)

UTC = timezone.utc
LONDON = ZoneInfo("Europe/London")


def snap(h, m, odo, fuel, place="Home"):
    return {"time": datetime(2026, 11, 24, h, m, tzinfo=UTC), "odometer_mi": odo, "fuel_pct": fuel, "place": place}


class TestUnits(unittest.TestCase):
    def test_km_to_miles(self):
        self.assertAlmostEqual(core.to_miles(160.9344, "km"), 100.0, places=3)

    def test_miles_unchanged(self):
        self.assertEqual(core.to_miles(12.3, "mi"), 12.3)
        self.assertEqual(core.to_miles(12.3, None), 12.3)

    def test_mpg(self):
        self.assertAlmostEqual(core.mpg(100, 4.54609 * 2), 50.0, places=1)
        self.assertIsNone(core.mpg(0, 5))
        self.assertIsNone(core.mpg(5, 0))


class TestFuel(unittest.TestCase):
    def test_fuel_used(self):
        self.assertEqual(core.fuel_used_litres(55, 50, 51), 2.55)

    def test_fuel_used_never_negative_on_refuel(self):
        self.assertEqual(core.fuel_used_litres(20, 90, 51), 0.0)

    def test_detect_fillup(self):
        self.assertEqual(core.detect_fillup(20, 90, 5), 70)
        self.assertIsNone(core.detect_fillup(50, 52, 5))
        self.assertIsNone(core.detect_fillup(None, 90, 5))
        self.assertIsNone(core.detect_fillup(50, 40, 5))


class TestPlace(unittest.TestCase):
    def test_zone(self):
        self.assertEqual(core.place_label("home", 52.1, -1.2), "Home")

    def test_coordinates(self):
        self.assertEqual(core.place_label("not_home", 52.10234, -1.20246), "52.1023, -1.2025")

    def test_unknown(self):
        self.assertEqual(core.place_label("unknown", None, None), "Unknown")

    def test_unnamed(self):
        self.assertTrue(core.is_unnamed_place("52.1023, -1.2025"))
        self.assertTrue(core.is_unnamed_place("-0.1000, 51.0000"))
        self.assertTrue(core.is_unnamed_place("Unknown"))
        self.assertTrue(core.is_unnamed_place(None))
        self.assertFalse(core.is_unnamed_place("Home"))
        self.assertFalse(core.is_unnamed_place("Tesco, Hatfield"))

    def test_zone_label(self):
        self.assertEqual(core.zone_label("zone.home", "Norman House"), "Home")
        self.assertEqual(core.zone_label("zone.work", "Williams"), "Williams")


class TestJourney(unittest.TestCase):
    def test_build(self):
        j = core.build_journey(snap(8, 0, 572.0, 55), snap(8, 25, 584.3, 54), tank_litres=51, price_ppl=145.0)
        self.assertEqual(j["distance_mi"], 12.3)
        self.assertEqual(j["duration_min"], 25)
        self.assertEqual(j["litres"], 0.51)
        self.assertEqual(j["cost"], 0.74)
        self.assertEqual(j["purpose"], "private")

    def test_odometer_going_backwards_clamped(self):
        j = core.build_journey(snap(8, 0, 600.0, 55), snap(8, 5, 590.0, 55), tank_litres=51, price_ppl=145.0)
        self.assertEqual(j["distance_mi"], 0.0)


def journey(day, miles, litres=1.0, cost=1.5, purpose="private", month=11, year=2026, hour=12):
    start = datetime(year, month, day, hour, 0, tzinfo=UTC)
    return {
        "start": start.isoformat(), "distance_mi": miles, "duration_min": 20, "litres": litres,
        "cost": cost, "purpose": purpose,
    }


class TestAggregate(unittest.TestCase):
    def test_monthly(self):
        js = [journey(1, 10), journey(2, 5, purpose="business"), journey(3, 7, month=10)]
        rows = core.aggregate(js, [], "month", LONDON)
        self.assertEqual([r["period"] for r in rows], ["2026-11", "2026-10"])
        nov = rows[0]
        self.assertEqual(nov["journeys"], 2)
        self.assertEqual(nov["distance_mi"], 15.0)
        self.assertEqual(nov["business_mi"], 5.0)
        self.assertEqual(nov["longest_mi"], 10.0)
        self.assertEqual(nov["cost"], 3.0)
        self.assertEqual(nov["pence_per_mile"], 20.0)

    def test_month_boundary_uses_local_time(self):
        # 23:30 UTC on 31 Oct is 23:30 GMT (still Oct); 00:30 UTC on 1 Nov GMT is Nov.
        # In summer, 23:30 UTC on 30 Jun is 00:30 BST on 1 Jul.
        j = journey(30, 5, month=6, hour=23)
        j["start"] = datetime(2026, 6, 30, 23, 30, tzinfo=UTC).isoformat()
        rows = core.aggregate([j], [], "month", LONDON)
        self.assertEqual(rows[0]["period"], "2026-07")

    def test_yearly_and_weekly_and_daily(self):
        js = [journey(1, 10), journey(2, 5, year=2025)]
        self.assertEqual([r["period"] for r in core.aggregate(js, [], "year", LONDON)], ["2026", "2025"])
        self.assertTrue(core.aggregate(js, [], "week", LONDON)[0]["period"].startswith("2026-W"))
        self.assertEqual(core.aggregate(js, [], "day", LONDON)[0]["period"], "2026-11-01")

    def test_fillups_counted(self):
        f = {"time": datetime(2026, 11, 5, 9, 0, tzinfo=UTC).isoformat(), "litres": 30.0, "cost": 43.5}
        rows = core.aggregate([], [f], "month", LONDON)
        self.assertEqual(rows[0]["fillups"], 1)
        self.assertEqual(rows[0]["fillup_cost"], 43.5)
        self.assertIsNone(rows[0]["mpg"])

    def test_empty(self):
        self.assertEqual(core.aggregate([], [], "month", LONDON), [])


STATIONS = [
    {"node_id": "a", "trading_name": "Near No E10", "brand_name": "X",
     "location": {"latitude": 52.1001, "longitude": -1.2001, "postcode": "AL1 1AA"}},
    {"node_id": "b", "trading_name": "Near With E10", "brand_name": "Y",
     "location": {"latitude": 52.1005, "longitude": -1.2001, "postcode": "AL1 1AB"}},
    {"node_id": "c", "trading_name": "Closed", "brand_name": "Z", "permanent_closure": True,
     "location": {"latitude": 52.1001, "longitude": -1.2001, "postcode": "AL1 1AC"}},
    {"node_id": "d", "trading_name": "Far", "brand_name": "W",
     "location": {"latitude": 52.5, "longitude": -1.0, "postcode": "LE1 1AA"}},
]
PRICES = [
    {"node_id": "a", "fuel_prices": [{"fuel_type": "B7_STANDARD", "price": "190.9"}]},
    {"node_id": "b", "fuel_prices": [{"fuel_type": "E10", "price": "139.9", "price_last_updated": "2026-11-24T08:00:00Z"}]},
    {"node_id": "c", "fuel_prices": [{"fuel_type": "E10", "price": "100.0"}]},
    {"node_id": "d", "fuel_prices": [{"fuel_type": "E10", "price": "99.9"}]},
]


class TestNearest(unittest.TestCase):
    def test_skips_no_price_closed_and_far(self):
        r = core.nearest_station(STATIONS, PRICES, 52.1001, -1.2001)
        self.assertEqual(r["station"], "Near With E10")
        self.assertEqual(r["price_ppl"], 139.9)
        self.assertLess(r["distance_m"], 100)

    def test_none_outside_radius(self):
        self.assertIsNone(core.nearest_station(STATIONS, PRICES, 55.0, -3.0))

    def test_bad_price_skipped(self):
        prices = [{"node_id": "b", "fuel_prices": [{"fuel_type": "E10", "price": "n/a"}]}]
        self.assertIsNone(core.nearest_station(STATIONS, prices, 52.1001, -1.2001))

    def test_haversine_known(self):
        self.assertAlmostEqual(core.haversine_km(51.5, 0.0, 51.5, 0.0), 0.0)
        self.assertAlmostEqual(core.haversine_km(0, 0, 0, 1), 111.19, delta=0.2)


if __name__ == "__main__":
    unittest.main()


def test_nearby_stations_sorted_priced_and_limited():
    from custom_components.car_logbook.core import nearby_stations

    def st(n, lat, **kw):
        return {"node_id": n, "trading_name": n, "location": {"latitude": lat, "longitude": 0.0, "postcode": "X"}, **kw}

    stations = [st("far", 0.02), st("near", 0.001), st("closed", 0.002, permanent_closure=True), st("noprice", 0.003), st("mid", 0.01)]
    prices = [
        {"node_id": n, "fuel_prices": [{"fuel_type": "E10", "price": p}]}
        for n, p in (("far", "150.9"), ("near", "139.9"), ("closed", "100"), ("mid", "142.9"))
    ]
    out = nearby_stations(stations, prices, 0.0, 0.0, fuel_type="E10", limit=2)
    assert [r["station"] for r in out] == ["near", "mid"]
    assert out[0]["price_ppl"] == 139.9
