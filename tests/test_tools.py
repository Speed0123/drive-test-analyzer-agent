"""Focused tests for deterministic e-drive engineering checks."""

import math
import unittest

from tools import calculate_mechanical_power, check_thermal_limits


class ThermalLimitTests(unittest.TestCase):
    def test_exact_limits_have_zero_margin_without_exceedance(self) -> None:
        result = check_thermal_limits(stator_temp=145.0, coolant_temp=85.0)

        self.assertFalse(result["any_limit_exceeded"])
        self.assertEqual(result["stator_margin_c"], 0.0)
        self.assertEqual(result["coolant_margin_c"], 0.0)

    def test_exceeded_limits_have_negative_safety_margin(self) -> None:
        result = check_thermal_limits(stator_temp=145.1, coolant_temp=85.1)

        self.assertTrue(result["stator_exceeded"])
        self.assertTrue(result["coolant_exceeded"])
        self.assertLess(result["stator_margin_c"], 0)
        self.assertLess(result["coolant_margin_c"], 0)


class MechanicalPowerTests(unittest.TestCase):
    def test_power_formula_and_regenerative_torque(self) -> None:
        drive = calculate_mechanical_power(rpm=5600, torque_nm=198)
        regen = calculate_mechanical_power(rpm=3000, torque_nm=-100)

        self.assertEqual(drive["mechanical_power_kw"], 116.11)
        self.assertTrue(drive["is_plausible"])
        self.assertLess(regen["mechanical_power_kw"], 0)
        self.assertTrue(regen["is_plausible"])

    def test_non_finite_values_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            calculate_mechanical_power(rpm=math.nan, torque_nm=1)


if __name__ == "__main__":
    unittest.main()
