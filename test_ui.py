"""Run on an isolated display with DISPLAY set. The real controller isn't contacted."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.environ.get('DISPLAY'), 'requires a GTK display')
class WindowTests(unittest.TestCase):
    def test_switches_and_test_gate(self):
        import app
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory)
        self.enterContext(patch.object(app, 'RUN', path))
        send = self.enterContext(patch.object(app.Window, 'send'))
        reading = self.enterContext(patch.object(app, 'sample'))
        reading.return_value = (100, 43000000, True, 'Full')
        application = app.Adw.Application(application_id='io.local.VictusTest')
        application.register()
        state = dict(mode='normal', verified=False, message='')
        (path / 'status').write_text(json.dumps(state))
        w = app.Window(application)
        self.assertFalse(w.button.get_sensitive())
        self.assertFalse(w.switches['limit'].get_sensitive())
        reading.return_value = (72, 31000000, True, 'Charging')
        w.refresh()
        self.assertTrue(w.button.get_sensitive())
        state['mode'] = 'test'
        (path / 'status').write_text(json.dumps(state))
        w.refresh()
        w.action()
        send.assert_called_once_with('normal')
        send.reset_mock()
        state.update(mode='pause', verified=True, paused=True)
        (path / 'status').write_text(json.dumps(state))
        w.refresh()
        self.assertTrue(w.switches['pause'].get_active())
        self.assertTrue(w.switches['limit'].get_sensitive())
        send.assert_not_called()
        w.switches['limit'].set_active(True)
        send.assert_called_once_with('limit')
        state.update(mode='limit', paused=False)
        (path / 'status').write_text(json.dumps(state))
        w.refresh()
        self.assertFalse(w.switches['pause'].get_active())
        self.assertEqual(send.call_count, 1)
        w.switches['limit'].set_active(False)
        send.assert_called_with('normal')
        w.close()

    def test_live_flow(self):
        import cairo
        import app
        import power_flow
        watts = self.enterContext(patch.object(power_flow, 'battery_power', return_value=None))
        app.Adw.init()
        flow = power_flow.PowerFlow()
        for ac, status, direction, label in [
                (True, 'Charging', 1, 'Charging'),
                (True, 'Not charging', 0, 'Paused'),
                (True, 'Full', 0, 'Full'),
                (False, 'Discharging', -1, 'Discharging'),
                (True, 'Discharging', -1, 'Discharging'),
                (None, '', None, 'Unknown')]:
            # Even a pending pause request must reflect actual charge flow.
            detail = flow.update(92, 40505000, ac, status, True, True)
            self.assertEqual(flow.direction, direction)
            self.assertEqual(flow.values[2].get_label(), label)
            self.assertNotIn('0.0 W', detail)
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 350, 82)
            flow.draw(flow.diagram, cairo.Context(surface), 350, 82)
            self.assertTrue(any(surface.get_data()))
        watts.return_value = 29.823
        self.assertIn('29.8 W out', flow.update(60, 25000000, False, 'Discharging', False))
        self.assertIn('29.8 W in', flow.update(60, 25000000, True, 'Charging', False))
