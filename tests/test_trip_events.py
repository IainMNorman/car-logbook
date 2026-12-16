"""Grouping ignition events into journeys."""
import importlib.util
import pathlib
import unittest
from datetime import datetime, timedelta, timezone

_spec = importlib.util.spec_from_file_location(
    "core", pathlib.Path(__file__).parents[1] / "custom_components" / "car_logbook" / "core.py"
)
core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(core)

T0 = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)


def ev(minute, on, odo, fuel=80, zone=False, eid=None, place=None):
    return {
        "id": eid or f"e{minute}{'on' if on else 'off'}",
        "time": (T0 + timedelta(minutes=minute)).isoformat(),
        "on": on, "odometer_mi": odo, "fuel_pct": fuel,
        "lat": 52.4, "lon": -1.6, "place": place or ("Home" if zone else "52.4000, -1.6000"), "in_zone": zone,
    }


def build(events, now_minute=600, zone=300, away=2700):
    return core.build_journeys(
        events, zone_delay_s=zone, away_delay_s=away, now=T0 + timedelta(minutes=now_minute),
        tank_litres=50, price_at=lambda _t: 150.0, min_miles=0.1,
    )


class BuildJourneys(unittest.TestCase):
    def test_services_stop_stays_one_trip(self):
        events = [ev(0, True, 100, zone=True), ev(60, False, 160), ev(80, True, 160), ev(140, False, 220, zone=True)]
        journeys, open_start = build(events)
        self.assertIsNone(open_start)
        self.assertEqual(len(journeys), 1)
        j = journeys[0]
        self.assertEqual((j["distance_mi"], j["duration_min"], j["id"]), (120, 140, "e0on"))
        self.assertEqual(j["end_place"], "Home")

    def test_stops_are_listed(self):
        events = [ev(0, True, 100, zone=True), ev(60, False, 160, place="Toddington Services"), ev(80, True, 160),
                  ev(140, False, 220, place="Leicester"), ev(150, True, 220), ev(200, False, 260, zone=True)]
        j = build(events)[0][0]
        self.assertEqual([(s["place"], s["minutes"]) for s in j["stops"]], [("Toddington Services", 20), ("Leicester", 10)])
        self.assertEqual(j["stops"][0]["arrive"], events[1]["time"])
        self.assertEqual(j["stops"][0]["leave"], events[2]["time"])

    def test_no_stops_on_a_direct_trip(self):
        events = [ev(0, True, 100), ev(30, False, 120)]
        self.assertEqual(build(events)[0][0]["stops"], [])

    def test_long_stop_away_splits(self):
        events = [ev(0, True, 100), ev(30, False, 120), ev(90, True, 120), ev(120, False, 140)]
        self.assertEqual(len(build(events)[0]), 2)

    def test_short_delay_in_a_zone(self):
        events = [ev(0, True, 100), ev(20, False, 110, zone=True), ev(30, True, 110, zone=True), ev(50, False, 120)]
        self.assertEqual([j["distance_mi"] for j in build(events)[0]], [10, 10])

    def test_trip_open_until_delay_passes(self):
        events = [ev(0, True, 100), ev(30, False, 120)]
        journeys, open_start = build(events, now_minute=60)
        self.assertEqual(journeys, [])
        self.assertEqual(open_start["id"], "e0on")
        self.assertEqual(len(build(events, now_minute=80)[0]), 1)

    def test_still_driving_is_open(self):
        journeys, open_start = build([ev(0, True, 100)])
        self.assertEqual((journeys, open_start["id"]), ([], "e0on"))

    def test_unlogged_miles_become_estimated_journey(self):
        events = [ev(0, True, 1005, zone=True), ev(10, False, 1007), ev(120, True, 1085), ev(200, False, 1132)]
        journeys, _ = build(events)
        self.assertEqual([j["distance_mi"] for j in journeys], [2, 78, 47])
        gap = journeys[1]
        self.assertTrue(gap["estimated"])
        self.assertEqual(gap["id"], "e120on-gap")
        self.assertNotIn("estimated", journeys[0])

    def test_one_mile_rounding_is_not_a_gap(self):
        events = [ev(0, True, 100), ev(10, False, 102, zone=True), ev(100, True, 103, zone=True), ev(110, False, 105)]
        self.assertEqual(len(build(events)[0]), 2)

    def test_events_without_readings_are_ignored(self):
        events = [ev(0, True, None), ev(10, False, 110)]
        self.assertEqual(build(events), ([], None))

    def test_tiny_trip_dropped(self):
        self.assertEqual(build([ev(0, True, 100), ev(5, False, 100)])[0], [])


class FromJourneys(unittest.TestCase):
    def journey(self, jid, start_min, end_min, s_odo, e_odo, s_place="Home", e_place="52.4139, -1.6932"):
        j = core.build_journey(
            {"time": T0 + timedelta(minutes=start_min), "odometer_mi": s_odo, "fuel_pct": 80, "place": s_place},
            {"time": T0 + timedelta(minutes=end_min), "odometer_mi": e_odo, "fuel_pct": 79, "place": e_place},
            tank_litres=50, price_ppl=150.0,
        )
        j["id"] = jid
        return j

    def test_round_trip_keeps_ids_and_distances(self):
        old = [self.journey("a", 0, 30, 100, 120, e_place="Grans"), self.journey("b", 300, 330, 120, 140, "Grans", "Home")]
        events = core.events_from_journeys(old, None)
        self.assertEqual([e["in_zone"] for e in events], [True, True, True, True])
        journeys, _ = build(events, now_minute=2000)
        self.assertEqual([(j["id"], j["distance_mi"]) for j in journeys], [("a", 20), ("b", 20)])

    def test_6_december_is_recovered(self):
        # Logged as 1 mile ending 08:56 away from a zone; next trip started 09:38 at 1340.
        old = [self.journey("a", 47, 56, 1319, 1320), self.journey("b", 98, 112, 1340, 1342, "52.3425, -1.7209", "52.3547, -1.7967")]
        journeys, _ = build(core.events_from_journeys(old, None), now_minute=2000)
        self.assertEqual([(j["id"], j["distance_mi"]) for j in journeys], [("a", 23)])

    def test_fuel_burned_between_legs_counts(self):
        events = [ev(0, True, 1319, fuel=83), ev(5, False, 1320, fuel=83), ev(40, True, 1340, fuel=77), ev(50, False, 1342, fuel=77)]
        self.assertEqual(build(events)[0][0]["litres"], 3.0)

    def test_open_trip_carried_over(self):
        active = {"id": "x", "time": T0.isoformat(), "odometer_mi": 100, "fuel_pct": 80, "place": "Home"}
        events = core.events_from_journeys([], active)
        self.assertEqual(build(events)[1]["id"], "x")

    def test_estimated_journeys_not_turned_into_events(self):
        j = self.journey("g", 0, 10, 1, 5)
        j["estimated"] = True
        self.assertEqual(core.events_from_journeys([j], None), [])


if __name__ == "__main__":
    unittest.main()


class PlaceNames(unittest.TestCase):
    GRID = None

    @classmethod
    def setUpClass(cls):
        import gzip, tempfile
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".tsv.gz", delete=False)
        with gzip.open(cls.tmp.name, "wt", encoding="utf-8") as f:
            f.write("Ashby\t52.4000\t-1.6000\nBrook End\t52.4300\t-1.6000\nFarley\t53.0000\t-1.0000\n")
        cls.GRID = core.load_places(cls.tmp.name)

    STATIONS = [
        {"trading_name": "SHELL ASHBY", "location": {"latitude": 52.4010, "longitude": -1.6000}},
        {"trading_name": "Closed Garage", "permanent_closure": True, "location": {"latitude": 52.4001, "longitude": -1.6000}},
    ]

    def test_nearest_town(self):
        self.assertEqual(core.nearest_place(self.GRID, 52.42, -1.6), "Brook End")
        self.assertEqual(core.nearest_place(self.GRID, 52.40, -1.59), "Ashby")
        self.assertIsNone(core.nearest_place(self.GRID, 55.0, -4.0))

    def test_station_wins_when_close(self):
        self.assertEqual(
            core.describe_place(52.4011, -1.6001, stations=self.STATIONS, places=self.GRID), ("Shell Ashby", "station")
        )
        self.assertEqual(
            core.describe_place(52.405, -1.6, stations=self.STATIONS, places=self.GRID), ("Ashby", "town")
        )

    def test_coordinates_when_nothing_near(self):
        self.assertEqual(core.describe_place(55.0, -4.0, places=self.GRID), ("55.0000, -4.0000", "coords"))
        self.assertEqual(core.describe_place(None, None), ("Unknown", "coords"))

    def test_kind_of_old_records(self):
        self.assertEqual(core.place_kind({"place": "Home"}), "zone")
        self.assertEqual(core.place_kind({"place": "52.4000, -1.6000"}), "coords")
        self.assertEqual(core.place_kind({"place": "Ashby", "place_kind": "town"}), "town")

    def test_bundled_list_loads(self):
        grid = core.load_places(str(pathlib.Path(__file__).parents[1] / "custom_components" / "car_logbook" / "data" / "places_gb.tsv.gz"))
        self.assertGreater(sum(len(v) for v in grid.values()), 30000)
        self.assertEqual(core.nearest_place(grid, 51.7522, -1.2560), "Oxford")
