#!/usr/bin/python3
"""Unprivileged GTK frontend for the local Victus charge service."""
import json
import socket
import sys
import time

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, GLib, Gtk

from controller import RUN, sample
from power_flow import PowerFlow

CSS = b"""
.hero { background: #103e40; color: #f5fffa; border-radius: 18px; padding: 15px 18px; }
.percent { font-size: 44px; font-weight: 800; letter-spacing: -2px; }
.power { color: #80f0c6; font-weight: 700; }
.minor { color: #c3dfd9; font-size: 10pt; }
.detail { font-size: 10pt; }
.flow-title { font-weight: 700; font-size: 10pt; }
.flow-value { color: #c3dfd9; font-size: 9pt; }
.flow-divider { background: #396363; }
"""


def label(text='', style='', **attrs):
    child = Gtk.Label(label=text, xalign=0, wrap=True, **attrs)
    if style:
        child.add_css_class(style)
    return child


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Victus Charge', default_width=492,
                         default_height=796, icon_name='io.local.VictusCharge')
        styles = Gtk.CssProvider()
        styles.load_from_string(CSS.decode())
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), styles, 600)
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.add_css_class('flat')
        view.add_top_bar(header)
        self.set_content(view)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                          margin_start=22, margin_end=22, margin_top=6, margin_bottom=20)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(Adw.Clamp(child=content, maximum_size=490))
        view.set_content(scroll)

        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        hero.add_css_class('hero')
        top = Gtk.Box(spacing=8)
        self.level = label('—', 'percent', hexpand=True)
        self.source = label('', 'power')
        self.source.set_wrap(False)
        top.append(self.level)
        top.append(self.source)
        hero.append(top)
        self.flow = PowerFlow()
        hero.append(self.flow)
        divider = Gtk.Separator(margin_top=5, margin_bottom=3)
        divider.add_css_class('flow-divider')
        hero.append(divider)
        self.battery = label('', 'minor')
        self.battery.set_xalign(.5)
        self.battery.set_justify(Gtk.Justification.CENTER)
        hero.append(self.battery)
        content.append(hero)

        modes = Adw.PreferencesGroup(title='Charging')
        self.switches = {}
        for mode, title, subtitle, icon in [
            ('pause', 'Pause now', 'Pause until unplugged or switched off.', 'media-playback-pause-symbolic'),
            ('limit', '80% limit', 'Pause at 80%. Resume at 75%.', 'battery-level-80-symbolic')]:
            row = Adw.SwitchRow(title=title, subtitle=subtitle)
            row.add_prefix(Gtk.Image(icon_name=icon))
            row.connect('notify::active', self.toggle, mode)
            self.switches[mode] = row
            modes.add(row)
        content.append(modes)
        self.info = Adw.PreferencesGroup(title='Compatibility')
        self.check = Adw.ActionRow()
        self.indicator = Gtk.Image()
        self.check.add_prefix(self.indicator)
        self.info.add(self.check)
        self.hp = Adw.ActionRow(title='HP adaptive protection')
        self.info.add(self.hp)
        content.append(self.info)
        self.button = Gtk.Button()
        self.button.add_css_class('pill')
        self.button.add_css_class('suggested-action')
        self.button.connect('clicked', self.action)
        content.append(self.button)
        self.note = label('', 'detail')
        self.note.add_css_class('dim-label')
        self.note.set_justify(Gtk.Justification.CENTER)
        self.note.set_xalign(0.5)
        content.append(self.note)
        self.refreshing = False
        self.error = ''
        self.state = {}
        self.refresh()
        timer = GLib.timeout_add_seconds(1, self.refresh)
        self.connect('close-request', lambda *_: GLib.source_remove(timer) and False)

    def send(self, command):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
                channel.settimeout(.3)
                channel.sendto(command.encode(), str(RUN / 'control'))
            self.error = ''
        except OSError:
            self.error = 'Could not reach the service. Check its status before continuing.'
        GLib.timeout_add(250, self.after_send)

    def after_send(self):
        self.refresh()
        return False

    def toggle(self, row, _, mode):
        if not self.refreshing:
            self.send(mode if row.get_active() else 'normal')

    def action(self, *_):
        if self.state.get('mode') == 'test':
            self.send('normal')
            return
        dialog = Adw.MessageDialog(transient_for=self, heading='Test charging pause?',
            body='This uses an unofficial HP firmware command. Keep the adapter connected. '
                 'The test pauses charging for 75 seconds, checks battery energy, then '
                 'requests normal charging and checks that it resumes. You can cancel at any time.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('start', 'Start test')
        dialog.set_response_appearance('start', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response('cancel')
        dialog.connect('response', lambda _, answer: self.send('test') if answer == 'start' else None)
        dialog.present()

    def refresh(self):
        self.refreshing = True
        try:
            path = RUN / 'status'
            state = json.loads(path.read_text())
            if time.time() - path.stat().st_mtime > 12:
                state = {'error': state.get('error', 'The service stopped responding.')}
        except (OSError, ValueError):
            state = {'error': 'Install or start the Victus Charge service to check this laptop.'}
        self.state = state
        try:
            percent, energy, plugged, status = sample()
            self.level.set_label(f'{percent}%')
            self.source.set_label('●  Live power flow')
        except (OSError, ValueError):
            percent, energy, plugged, status = 0, 0, None, ''
            self.level.set_label('—')
            self.source.set_label('No data')
        self.battery.set_label(self.flow.update(percent, energy, plugged, status, state.get('paused'),
                                                 state.get('mode') == 'limit'))
        mode = state.get('mode')
        ready = state.get('verified', False)
        testing = mode == 'test'
        for key, switch in self.switches.items():
            switch.set_active(mode == key)
            switch.set_sensitive(ready and not testing and (key == 'limit' or plugged or mode == key))
        self.hp.set_subtitle(f"{state.get('adaptive', 'Unknown')}  ·  {state.get('active', 'Unknown')}")
        self.button.set_visible(not state.get('error') and (testing or not ready))
        self.button.set_label('Cancel test' if testing else 'Test charging pause')
        self.button.set_sensitive(testing or (plugged is True and status == 'Charging' and 1 <= percent <= 94))
        self.indicator.set_from_icon_name('emblem-ok-symbolic' if ready else 'dialog-information-symbolic')
        if state.get('error'):
            title, body = 'Controls unavailable', state['error']
        elif testing:
            title, body = 'Hardware test in progress', state['message']
        elif ready:
            title, body = 'Hardware test passed', 'Normal charging' if mode == 'normal' else (
                '80% limit enabled' if mode == 'limit' else 'Pause requested')
        else:
            title = 'Firmware detected · Test required'
            body = 'Let the battery drop to 94% or less, then plug in and test while charging.'
            if self.button.get_sensitive():
                body = 'Start the test to unlock both controls. Keep AC connected.'
        self.check.set_title(title)
        self.check.set_subtitle(GLib.markup_escape_text(body))
        note = self.error or (state.get('message') if not testing else '') or (
            'Keep AC connected until the test finishes.' if testing else
            'Turn both off for normal charging. The limit runs while Linux is awake.'
            if ready else 'HP controls charging until you start the test.')
        self.note.set_label(note)
        self.refreshing = False
        return True


if __name__ == '__main__':
    app = Adw.Application(application_id='io.local.VictusCharge')
    app.connect('activate', lambda app: (app.get_active_window() or Window(app)).present())
    sys.exit(app.run(sys.argv))
