"""Hardware-free policy tests. No ACPI requests or system state writes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import controller as c


class ControlTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(c, 'DATA', Path(tmp.name)))
        self.firmware = self.enterContext(patch.object(c, 'call'))
        self.commands = []
        self.firmware.side_effect = self.respond
        self.ctrl = c.Controller()

    def respond(self, method):
        if method == b'GBCO':
            mode = 4 if self.commands and self.commands[-1] else 1
            return f'[0x0, 0x4, {{0x{mode:02x}, 0xff, 0x00, 0x00}}]'
        self.commands.append({b'SBCO 0 5 0 0': True, b'SBCO 0 0 0 0': False}[method])
        return '[0x0, 0x0, {0x00, 0x00, 0x00, 0x00}]'

    def tick(self, cmd='', level=65, status='Charging', ac=True, now=0, energy=30000000):
        self.ctrl.tick(cmd, (level, energy, ac, status), now)

    def test_locked(self):
        for cmd in ('limit', 'pause', 'test'):
            self.tick(cmd, 100, 'Full')
        self.assertFalse(self.commands)
        self.assertEqual(self.ctrl.mode, 'normal')

    def test_pass_then_limit(self):
        self.tick('test')
        for now in range(3, 76, 3):
            self.tick(status='Not charging', now=now)
            self.assertFalse(self.ctrl.verified)
        self.assertEqual(self.commands, [True, False])
        self.tick(now=78)
        self.assertTrue(self.ctrl.verified)
        self.tick('limit', 79, now=79)
        self.assertEqual(self.commands, [True, False])
        self.tick(level=80, now=80)
        self.tick(level=76, status='Not charging', now=120)
        self.assertTrue(self.ctrl.paused)
        self.tick(level=75, now=125)
        self.assertEqual(self.commands, [True, False, True, False])
        self.assertEqual(c.Controller().mode, 'limit')
        self.tick('normal')
        self.assertEqual(c.Controller().mode, 'normal')

    def test_cancel(self):
        self.tick('test')
        self.tick('normal', now=6)
        self.assertFalse(self.ctrl.verified)
        self.assertEqual(self.commands, [True, False])

    def test_detect_energy_change(self):
        self.tick('test')
        self.tick(status='Not charging', now=15)
        with self.assertRaisesRegex(ValueError, 'energy changed'):
            self.tick(status='Not charging', now=21, energy=30011500)
        self.ctrl.normal(21)
        self.assertEqual(self.commands, [True, False])
        self.assertFalse(self.ctrl.verified)

    def test_no_resume(self):
        self.tick('test')
        self.tick(status='Not charging', now=15)
        self.tick(status='Not charging', now=75)
        with self.assertRaisesRegex(ValueError, 'resumed'):
            self.tick(status='Not charging', now=108)
        self.assertFalse(self.ctrl.verified)

    def test_pause_and_unplug(self):
        self.ctrl.verified = True
        self.tick('pause', level=35)
        self.tick(level=35, status='Discharging', ac=False, now=5)
        self.assertEqual(self.ctrl.mode, 'normal')
        self.assertEqual(self.commands, [True, False])

    def test_switch_modes(self):
        self.ctrl.verified = True
        self.tick('pause', 78)
        self.tick('limit', 78)
        self.tick(level=83)
        self.tick('pause', 83)
        self.tick('normal', 83)
        self.assertEqual(self.commands, [True, False, True, False])

    def test_limit_on_reconnect(self):
        self.ctrl.verified = True
        self.tick('limit', 90, 'Discharging', False)
        self.assertEqual(self.commands, [])
        self.tick(level=88)
        self.assertEqual(self.commands, [True])

    def test_unsupported_responses(self):
        for value in ('Error: AE_NOT_FOUND', '', '[0x37, 0x4, {0x00, 0x00, 0x00, 0x00}]'):
            with self.assertRaises(ValueError):
                c.reply(value, 4)

    def test_recovery_marker(self):
        self.ctrl.verified = True
        self.tick('pause')
        self.assertTrue(c.Controller().paused)
        self.tick('normal')
        self.assertFalse(c.Controller().paused)

    def test_adaptive_setting(self):
        self.firmware.side_effect = ['["Adaptive Battery Extender", " Disable, *Enable",', '0x1']
        self.assertEqual(c.adaptive(), ('Enabled', 'Active'))
        self.firmware.side_effect = ['["Adaptive Battery Extender", " *Disable, Enable",', '0x0']
        self.assertEqual(c.adaptive(), ('Disabled', 'Inactive'))
