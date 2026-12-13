"""Unit tests for the pure lease calculations."""
import importlib.util
import pathlib
import unittest
from datetime import date, datetime, timedelta, timezone

_spec = importlib.util.spec_from_file_location(
    "core", pathlib.Path(__file__).parents[1] / "custom_components" / "car_logbook" / "core.py"
)
core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(core)

START, END = date(2026, 9, 1), date(2029, 9, 1)


def summary(odometer=1576.0, today=date(2026, 12, 10), **kw):
    args = dict(
        start=START, end=END, start_odometer=0.0, odometer=odometer, annual_allowance=15000,
        tier1_limit=18000, tier1_ppm=12, tier2_ppm=24, today=today,
    )
    args.update(kw)
    return core.lease_summary(**args)


class TestLeaseMonths(unittest.TestCase):
    def test_three_years(self):
        self.assertEqual(core.lease_months(START, END), 36)

    def test_partial_years(self):
        self.assertEqual(core.lease_months(date(2026, 11, 15), date(2028, 5, 15)), 18)

    def test_same_month(self):
        self.assertEqual(core.lease_months(date(2026, 1, 1), date(2026, 1, 31)), 0)


class TestExcessCost(unittest.TestCase):
    def test_no_excess(self):
        self.assertEqual(core.excess_cost(0, 36, 15000, 18000, 12, 24), 0.0)

    def test_negative_excess_is_free(self):
        self.assertEqual(core.excess_cost(-5000, 36, 15000, 18000, 12, 24), 0.0)

    def test_within_tier1(self):
        self.assertEqual(core.excess_cost(1000, 36, 15000, 18000, 12, 24), 120.0)

    def test_exactly_tier1_band(self):
        # band = 3000/yr * 3 yrs = 9000 mi at 12p
        self.assertEqual(core.excess_cost(9000, 36, 15000, 18000, 12, 24), 1080.0)

    def test_spills_into_tier2(self):
        self.assertEqual(core.excess_cost(12000, 36, 15000, 18000, 12, 24), 1800.0)

    def test_band_scales_with_lease_length(self):
        # 2-year lease: band 6000 mi
        self.assertEqual(core.excess_cost(7000, 24, 15000, 18000, 12, 24), 720.0 + 240.0)

    def test_limit_below_allowance_means_all_tier2(self):
        self.assertEqual(core.excess_cost(100, 36, 15000, 10000, 12, 24), 24.0)


class TestLeaseSummary(unittest.TestCase):
    def test_matches_dashboard_figures(self):
        s = summary()
        self.assertEqual(s["total_allowance"], 45000)
        self.assertEqual(s["miles_driven"], 1576)
        self.assertEqual(s["allowance_to_date"], 4106)
        self.assertEqual(s["vs_target"], -2530)
        self.assertEqual(s["projected_miles"], 17273)
        self.assertEqual(s["projected_over"], -27727)
        self.assertEqual(s["projected_excess_cost"], 0.0)
        self.assertEqual(s["monthly_budget"], 1327)

    def test_start_odometer_subtracted(self):
        self.assertEqual(summary(start_odometer=10)["miles_driven"], 1566)

    def test_odometer_below_start_clamps_to_zero(self):
        self.assertEqual(summary(odometer=5, start_odometer=10)["miles_driven"], 0)

    def test_over_target_and_costed(self):
        # 100 days in, 20,000 mi -> projects ~219k; well into tier 2
        s = summary(odometer=20000)
        self.assertGreater(s["vs_target"], 0)
        self.assertGreater(s["projected_over"], 9000)
        expected = core.excess_cost(s["projected_over"], 36, 15000, 18000, 12, 24)
        self.assertAlmostEqual(s["projected_excess_cost"], expected, delta=1)

    def test_before_start(self):
        s = summary(today=date(2026, 8, 1))
        self.assertEqual(s["allowance_to_date"], 0)
        self.assertEqual(s["projected_miles"], 0)

    def test_on_start_day(self):
        self.assertEqual(summary(today=START)["projected_miles"], 0)

    def test_after_end(self):
        s = summary(odometer=44000, today=date(2030, 1, 1))
        self.assertEqual(s["allowance_to_date"], 45000)
        self.assertEqual(s["projected_miles"], 44000)
        self.assertEqual(s["monthly_budget"], 0)

    def test_budget_zero_when_allowance_used(self):
        self.assertEqual(summary(odometer=50000)["monthly_budget"], 0)

    def test_unknown_odometer(self):
        self.assertIsNone(summary(odometer=None))

    def test_end_not_after_start(self):
        self.assertIsNone(summary(end=START))
        self.assertIsNone(summary(end=date(2026, 1, 1)))

    def test_recent_rate_drives_projection(self):
        # 1576 driven, 996 days left at 50 a day
        self.assertEqual(summary(daily_miles=50)["projected_miles"], 1576 + 996 * 50)
        self.assertEqual(summary(daily_miles=0)["projected_miles"], 1576)

    def test_recent_rate_ignored_outside_lease(self):
        self.assertEqual(summary(today=date(2026, 8, 1), daily_miles=50)["projected_miles"], 0)
        self.assertEqual(summary(odometer=44000, today=date(2030, 1, 1), daily_miles=50)["projected_miles"], 44000)


NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
LONG_AGO = datetime(2026, 1, 1, tzinfo=timezone.utc)


def trip(days_ago, start_odo, end_odo):
    t = NOW - timedelta(days=days_ago)
    return {"start": t.isoformat(), "end": (t + timedelta(hours=1)).isoformat(),
            "start_odometer": start_odo, "end_odometer": end_odo}


def rate(journeys, odometer=1000, days=30, since=LONG_AGO):
    return core.recent_daily_miles(journeys, odometer, now=NOW, days=days, since=since)


class TestRecentDailyMiles(unittest.TestCase):
    def test_window_uses_odometer_at_its_start(self):
        self.assertAlmostEqual(rate([trip(60, 0, 100), trip(40, 100, 400), trip(5, 400, 1000)]), 600 / 30)

    def test_unlogged_miles_count(self):
        self.assertAlmostEqual(rate([trip(40, 0, 400)]), 600 / 30)

    def test_short_history_uses_what_there_is(self):
        self.assertAlmostEqual(rate([trip(20, 600, 700), trip(5, 700, 1000)]), 400 / 20)

    def test_under_a_week_is_too_little(self):
        self.assertIsNone(rate([trip(3, 600, 1000)]))

    def test_short_window_allowed(self):
        self.assertAlmostEqual(rate([trip(10, 0, 700), trip(1, 700, 1000)], days=3), 100)

    def test_window_stops_at_lease_start(self):
        since = NOW - timedelta(days=10)
        self.assertAlmostEqual(rate([trip(20, 0, 500), trip(5, 500, 1000)], since=since), 50)

    def test_disabled_or_unknown(self):
        self.assertIsNone(rate([trip(40, 0, 400)], days=0))
        self.assertIsNone(rate([]))
        self.assertIsNone(rate([trip(40, 0, 400)], odometer=None))


if __name__ == "__main__":
    unittest.main()
