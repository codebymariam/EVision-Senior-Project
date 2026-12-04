import unittest

from app.sustainability import (
    calculate_emissions,
    energy_increment,
    validate_grid_mix,
    weighted_emission_factor,
)


class SustainabilityMathTests(unittest.TestCase):
    def test_energy_emissions_are_kwh_times_factor(self):
        self.assertAlmostEqual(calculate_emissions(10, 0.4), 4.0)
        with self.assertRaises(ValueError):
            calculate_emissions(float("inf"), 0.4)

    def test_weighted_grid_mix(self):
        rows = validate_grid_mix([
            {
                "source_name": "Source A",
                "share_percent": 25,
                "emission_factor_kgco2e_per_kwh": 0.2,
            },
            {
                "source_name": "Source B",
                "share_percent": 75,
                "emission_factor_kgco2e_per_kwh": 0.6,
            },
        ])
        self.assertAlmostEqual(weighted_emission_factor(rows), 0.5)

    def test_grid_mix_requires_about_one_hundred_percent(self):
        with self.assertRaises(ValueError):
            validate_grid_mix([{
                "source_name": "Source A",
                "share_percent": 80,
                "emission_factor_kgco2e_per_kwh": 0.4,
            }])
        with self.assertRaises(ValueError):
            validate_grid_mix([{
                "source_name": "Source A",
                "share_percent": float("nan"),
                "emission_factor_kgco2e_per_kwh": 0.4,
            }])

    def test_cumulative_meter_uses_delta_and_never_negative_increment(self):
        self.assertEqual(energy_increment(20, None, "cumulative")[0], 20)
        self.assertEqual(energy_increment(25, 20, "cumulative")[0], 5)
        self.assertEqual(energy_increment(2, 25, "cumulative")[0], 0)
        self.assertEqual(energy_increment(0.7, 99, "incremental")[0], 0.7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
