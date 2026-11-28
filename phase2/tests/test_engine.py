import unittest
from greenops_scheduler.engine import Slot, Workload, schedule, summarize, reduction_percent


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.slots = [Slot(i, v) for i, v in enumerate([500, 450, 300, 250, 400, 200])]

    def test_greenops_selects_lower_carbon_feasible_window(self):
        w = Workload("flex", 0, 1, 6, 100, True)
        baseline = schedule([w], self.slots, strategy="baseline")
        green = schedule([w], self.slots, strategy="greenops")
        self.assertEqual(baseline[0]["start_slot"], 0)
        self.assertEqual(green[0]["start_slot"], 5)
        self.assertLess(green[0]["carbon_g"], baseline[0]["carbon_g"])

    def test_inflexible_workload_runs_at_earliest_slot(self):
        w = Workload("critical", 0, 1, 6, 100, False)
        row = schedule([w], self.slots, strategy="greenops")[0]
        self.assertEqual(row["start_slot"], 0)

    def test_deadline_miss_is_reported(self):
        w = Workload("late", 0, 2, 2, 100, True)
        rows = schedule([w], [Slot(0, 100)], strategy="greenops")
        self.assertEqual(rows[0]["status"], "SLA_MISS")
        self.assertEqual(summarize(rows)["sla_misses"], 1)

    def test_energy_and_emissions_units(self):
        w = Workload("unit", 0, 1, 1, 100, True)
        row = schedule([w], [Slot(0, 500)], slot_hours=1)[0]
        self.assertAlmostEqual(row["energy_kwh"], 0.1)
        self.assertAlmostEqual(row["carbon_g"], 50.0)

    def test_reduction_handles_zero_baseline(self):
        self.assertIsNone(reduction_percent(0, 2))


if __name__ == "__main__":
    unittest.main()
