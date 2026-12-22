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
