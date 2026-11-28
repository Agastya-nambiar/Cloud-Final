import unittest
from carbon_model.intensity import CarbonPoint, validate_profile, average_intensity
from energy_model.estimate import estimate_energy_kwh, estimate_emissions_g
from workload_model.model import WorkloadSpec


class ModelTests(unittest.TestCase):
    def test_workload_validation(self):
        WorkloadSpec("job-1", 0, 2, 4, 120, True).validate()
        with self.assertRaises(ValueError):
            WorkloadSpec("bad", 0, 3, 2, 100).validate()

    def test_carbon_profile_sorted_and_validated(self):
        points = validate_profile([CarbonPoint(1, 300), CarbonPoint(0, 500)])
        self.assertEqual([p.slot for p in points], [0, 1])
        self.assertEqual(average_intensity(points), 400)
        with self.assertRaises(ValueError):
            validate_profile([CarbonPoint(0, -1)])

    def test_energy_and_emissions_units(self):
        energy = estimate_energy_kwh(100, 2)
        self.assertAlmostEqual(energy, 0.2)
        self.assertAlmostEqual(estimate_emissions_g(energy, 400), 80)


if __name__ == "__main__":
    unittest.main()
