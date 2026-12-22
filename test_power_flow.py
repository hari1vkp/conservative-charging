"""Checks for the read-only power view. No hardware access."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import power_flow as flow


class FlowTests(unittest.TestCase):
    def test_battery_direction(self):
        self.assertEqual(flow.direction(True, 'Charging'), 1)
        for ac in (True, False):
            self.assertEqual(flow.direction(ac, 'Discharging'), -1)
        for state in ('Not charging', 'Full'):
            self.assertEqual(flow.direction(True, state), 0)
        self.assertIsNone(flow.direction(False, 'Charging'))
        self.assertIsNone(flow.direction(True, 'Unknown'))

    def test_wattage_unavailable_is_distinct_from_zero(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(flow, 'POWER', root))
        file = root / 'BAT0/power_now'
        file.parent.mkdir()
        self.assertIsNone(flow.battery_power())
        for value, expected in [('0', 0), ('-5312000', 5.312), ('invalid', None)]:
            file.write_text(value)
            self.assertEqual(flow.battery_power(), expected)

    def test_energy_window(self):
        history = flow.EnergyHistory()
        for second in range(80):
            result = history.update(second, 40000000 - 1000 * second, 'battery')
        self.assertEqual(result, '-60.0 mWh in 60 s')
        self.assertEqual(history.update(80, 39921000, 'ac'), 'Measuring change…')
        self.assertEqual(history.update(85, 39921000, 'ac'), 'No net change in 5 s')
        self.assertEqual(history.update(120, 40121000, 'ac'), 'Measuring change…')
