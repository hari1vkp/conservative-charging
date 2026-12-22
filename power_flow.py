"""Visualize Linux power-supply reports without changing the charging policy."""
from collections import deque
from pathlib import Path
import time

import cairo
import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Rsvg', '2.0')
from gi.repository import GLib, Gtk, Rsvg

from controller import POWER


def battery_power():
    try:
        return abs(int((POWER / 'BAT0/power_now').read_text())) / 1e6
    except (ValueError, OSError):
        return None


def direction(ac, status):
    """Positive flows left to right. Do not infer a pause from the switch."""
    if status == 'Discharging':
        return -1
    if ac and status == 'Charging':
        return 1
    if ac and status in ('Not charging', 'Full'):
        return 0
    return None


class EnergyHistory:
    def __init__(self):
        self.samples = deque()
        self.source = None

    def update(self, now, energy, source):
        samples = self.samples
        if source != self.source or (samples and now - samples[-1][0] > 5):
            samples.clear()
        self.source = source
        samples.append((now, energy))
        while len(samples) > 1 and samples[1][0] <= now - 60:
            samples.popleft()
        start, initial = samples[0]
        seconds = int(now - start)
        if seconds < 5:
            return 'Measuring change…'
        delta = (energy - initial) / 1000
        return f'{delta:+.1f} mWh in {seconds} s' if delta else f'No net change in {seconds} s'


class PowerFlow(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.template = (Path(__file__).parent / 'assets/power-flow.svg.in').read_text()
        self.art = self.art_key = None
        self.ac = self.direction = None
        self.percent, self.limit = 0, False
        self.history = EnergyHistory()
        self.diagram = Gtk.DrawingArea(content_height=82)
        self.diagram.set_draw_func(self.draw)
        self.append(self.diagram)
        titles = Gtk.Box(homogeneous=True)
        values = Gtk.Box(homogeneous=True)
        self.values = []
        for name in ('Power brick', 'HP Victus', 'Battery'):
            title = Gtk.Label(label=name)
            title.add_css_class('flow-title')
            titles.append(title)
            value = Gtk.Label(label='—', wrap=True, justify=Gtk.Justification.CENTER)
            value.add_css_class('flow-value')
            values.append(value)
            self.values.append(value)
        self.append(titles)
        self.append(values)
        self.timer = None
        self.connect('unmap', self.stop_animation)

    def stop_animation(self, *_):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None

    def update(self, percent, energy, ac, status, paused, limit=False):
        self.ac = ac
        self.direction = direction(ac, status)
        self.percent, self.limit = percent, limit
        animate = self.get_settings().get_property('gtk-enable-animations')
        if self.get_mapped() and animate and (ac or self.direction):
            if self.timer is None:
                self.timer = GLib.timeout_add(100, self.animate)
        else:
            self.stop_animation()
        self.diagram.queue_draw()
        if ac is None:
            captions = ('Unknown', 'Unknown', 'Unknown')
            self.history = EnergyHistory()
            detail = 'Power readings unavailable'
        else:
            laptop = 'On AC' if ac else 'On battery'
            if self.direction == -1 and ac:
                laptop = 'AC + battery'
            elif self.direction is None:
                laptop = 'Unconfirmed'
            battery = 'Paused' if paused and status == 'Not charging' and ac else status
            if self.direction is None:
                battery = 'Unknown'
            captions = ('Connected' if ac else 'Unplugged', laptop, battery or 'Unknown')
            change = self.history.update(time.monotonic(), energy, (ac, status))
            watts = battery_power()
            if watts is not None:
                change = f'{watts:.1f} W ' + {1: 'in', -1: 'out'}.get(self.direction, 'reported')
            detail = f'Battery   ·   {energy / 1e6:.3f} Wh   ·   {change}'
        for label, caption in zip(self.values, captions):
            label.set_label(caption)
        return detail

    def animate(self):
        self.diagram.queue_draw()
        return True

    def artwork(self, density):
        # Keep the three illustrated devices cached while only the arrows move.
        key = (self.percent, self.ac, self.limit, density)
        if key != self.art_key:
            svg = self.template.replace('CELL_WIDTH', str(.96 * self.percent))
            svg = svg.replace('AC_LED', '#80f0c6' if self.ac else '#50837e')
            svg = svg.replace('LIMIT_OPACITY', '1' if self.limit else '0')
            art = cairo.ImageSurface(cairo.FORMAT_ARGB32, 660 * density, 132 * density)
            art.set_device_scale(density, density)
            viewport = Rsvg.Rectangle()
            viewport.width, viewport.height = 660, 132
            Rsvg.Handle.new_from_data(svg.encode()).render_document(cairo.Context(art), viewport)
            self.art, self.art_key = art, key
        return self.art

    def draw(self, area, ctx, width, height):
        scale = min(width / 660, height / 132)
        ctx.translate((width - 660 * scale) / 2, (height - 132 * scale) / 2)
        ctx.scale(scale, scale)
        ctx.set_source_surface(self.artwork(area.get_scale_factor()), 0, 0)
        ctx.paint()
        ctx.translate(0, 64)
        ctx.set_line_width(2 / scale)
        phase = time.monotonic() * 24 if self.timer else 0
        self.link(ctx, 202, 256, 1 if self.ac else None, (.53, .91, 1), phase)
        self.link(ctx, 414, 466, self.direction, (.50, .94, .78), phase)

    @staticmethod
    def link(ctx, start, end, flow, color, phase):
        ctx.save()
        if flow == -1:
            start, end = end, start
        ctx.translate(start, 0)
        if flow == -1:
            ctx.scale(-1, 1)
        length = abs(end - start)
        ctx.set_source_rgb(.30, .50, .49)
        ctx.move_to(0, 0)
        ctx.line_to(length, 0)
        ctx.stroke()
        if flow:
            ctx.set_source_rgb(*color)
            ctx.set_dash([8, 8], -phase)
            ctx.move_to(0, 0)
            ctx.line_to(length, 0)
            ctx.stroke()
            ctx.set_dash([])
            ctx.move_to(length - 10, -9)
            ctx.line_to(length, 0)
            ctx.line_to(length - 10, 9)
            ctx.stroke()
        else:
            ctx.translate(length / 2, 0)
            ctx.set_source_rgb(.06, .24, .25)
            ctx.rectangle(-13, -12, 26, 24)
            ctx.fill()
            ctx.set_source_rgb(.74, .86, .83)
            if flow == 0:
                for x in (-5, 5):
                    ctx.move_to(x, -9)
                    ctx.line_to(x, 9)
            else:
                ctx.move_to(-7, -7)
                ctx.line_to(7, 7)
                ctx.move_to(7, -7)
                ctx.line_to(-7, 7)
            ctx.stroke()
        ctx.restore()
