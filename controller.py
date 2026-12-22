"""Local HP Victus 8A3F control service. Run via the installed systemd unit."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import sys
import time

RUN = Path('/run/victus-charge')
DATA = Path('/var/lib/victus-charge')
DMI = Path('/sys/class/dmi/id')
POWER = Path('/sys/class/power_supply')
ACPI = Path('/proc/acpi/call')
DSDT = Path('/sys/firmware/acpi/tables/DSDT')
# AML MethodOp, package length, name, flags and whole body from 8A3F F.21.
# Check method bytes instead of hashing boot-dependent addresses in the table.
METHODS = {
    'GBCO': (0x9b3d, 485, '46ea4a6c05a92ff7bbf88ab2fa1a9a5e9408b7951582542f3bebad9b3e89119d'),
    'SBCO': (0x9d22, 736, 'eb287e7a2f5c1eeeb6f38f5a3d7a415e6db046bf525455b4b71fc3f89020b28a'),
    'ABES': (0x7afc, 34, '23430203f2ec2ec76d37ec14fe5d71d44d2f6343d16f63cf574382eacf1c3a58'),
    'WQBC': (0x1365a, 30, '6b58c958b10c5684de88f7713a437d5b103e741a77b313dd6a72c4853cbfcba8'),
    'WQBX': (0x13678, 972, '3f4b3e6afad5d3b1e666652e18db9c7650cc17f2b42a9cfbbb7cca886073540e'),
}


def validate(table):
    if tuple((DMI / key).read_text().strip() for key in
             ('sys_vendor', 'board_name', 'bios_version')) != ('HP', '8A3F', 'F.21'):
        raise ValueError('Unsupported board or BIOS. Controls locked.')
    if table[:4] != b'DSDT' or sum(table) % 256:
        raise ValueError('Invalid ACPI table.')
    for name, (offset, size, digest) in METHODS.items():
        if hashlib.sha256(table[offset:offset+size]).hexdigest() != digest:
            raise ValueError(f'Firmware method {name} changed. Controls locked.')


def sample():
    bat = POWER / 'BAT0'
    level = int((bat / 'capacity').read_text())
    energy = int((bat / 'energy_now').read_text())
    ac = int((POWER / 'ACAD/online').read_text())
    if not 0 <= level <= 100 or energy < 0 or ac not in (0, 1):
        raise ValueError('Invalid power reading.')
    return level, energy, bool(ac), (bat / 'status').read_text().strip()


def call(method):
    # acpi_call has one shared response buffer. Use the same lock as hp-charge-limit-rs.
    with open('/run/hp-charge-limit-rs.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ACPI.write_bytes(b'\\_SB.WMID.' + method)
        with ACPI.open('rb', buffering=0) as stream:
            return stream.read(4096).rstrip(b'\0\n').decode('ascii')


def reply(raw, size):
    match = re.fullmatch(r'\[0x0, 0x([04]), \{(0x[\da-f]{2}(?:, 0x[\da-f]{2}){3})\}\]', raw)
    if not match or int(match[1]) != size:
        raise ValueError('Unexpected HP response. Check the ACPI driver.')
    return int(match[2].split(',')[0], 16)


def read_mode():
    mode = reply(call(b'GBCO'), 4)
    if mode not in range(5):
        raise ValueError('HP reports an unsupported battery mode.')
    return mode


def adaptive():
    # WMI enumeration BC, instance 49 on this firmware. Never invoke the setter.
    config = call(b'WQBC 49')
    enabled = re.match(r'^\["Adaptive Battery Extender", "[^"]*\*(Enable|Disable)', config)
    active = call(b'ABES')
    return (enabled[1] + 'd' if enabled else 'Unknown',
            {'0x0': 'Inactive', '0x1': 'Active'}.get(active, 'Unknown'))


def write_mode(pause):
    command = b'SBCO 0 5 0 0' if pause else b'SBCO 0 0 0 0'
    if reply(call(command), 0):
        raise ValueError('HP refused the charge request.')


def save(path, text):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(text)
    tmp.replace(path)


class Controller:
    def __init__(self):
        self.verified = (DATA / 'verified').exists()
        self.mode = 'limit' if self.verified and (DATA / 'limit').exists() else 'normal'
        self.paused = (DATA / 'restore').exists()
        self.message = ''
        self.start = self.baseline = self.resuming = None
        self.last_check = self.changed = 0
        self.was_ac = False

    def apply(self, pause, now, force=False):
        if pause == self.paused and not force:
            return
        # Leave a recovery marker even if a write times out or the process dies.
        if pause:
            save(DATA / 'restore', '1')
            self.paused = True
        write_mode(pause)
        if not pause:
            (DATA / 'restore').unlink(missing_ok=True)
        self.paused = pause
        self.changed = self.last_check = now

    def normal(self, now, message=''):
        self.mode = 'normal'
        self.start = self.baseline = self.resuming = None
        self.message = message
        (DATA / 'limit').unlink(missing_ok=True)
        self.apply(False, now)

    def tick(self, command, reading, now):
        level, energy, ac, status = reading
        if command == 'normal':
            self.normal(now)
        elif command == 'test' and self.mode == 'normal':
            if not ac or not 1 <= level <= 94 or energy == 0 or status != 'Charging':
                self.message = 'Connect the adapter while charging at 1–94% to test.'
                return
            if read_mode() not in (0, 1, 3):
                raise ValueError('Start the test with normal charging active.')
            self.mode, self.start, self.message = 'test', now, ''
            self.apply(True, now)
        elif command in ('limit', 'pause') and self.verified and self.mode != 'test':
            if command == 'pause' and not ac:
                self.message = 'Connect AC power to pause charging.'
                return
            if command == 'limit':
                save(DATA / 'limit', '1')
            else:
                (DATA / 'limit').unlink(missing_ok=True)
            self.mode, self.message = command, ''
        reconnect = ac and not self.was_ac
        self.was_ac = ac
        if self.mode == 'test':
            self.test(reading, now)
            return
        if self.mode == 'pause':
            if ac:
                self.apply(True, now)
            else:
                self.normal(now, 'Pause ended when the adapter was unplugged.')
        if self.mode == 'limit':
            # Entering limit mode below 80% starts a fresh charging cycle.
            hold = level >= 80 or (level > 75 and self.paused and command != 'limit')
            self.apply(ac and hold, now, force=reconnect and hold)
        if self.paused and now - self.changed >= 15:
            if status in ('Charging', 'Discharging') or now - self.last_check >= 60:
                self.last_check = now
                if read_mode() != 4 or status in ('Charging', 'Discharging'):
                    raise ValueError('Pause could not be confirmed. Check adapter power.')

    def test(self, reading, now):
        level, energy, ac, status = reading
        elapsed = int(now - self.start)
        if not ac or level >= 100 or elapsed > 120 or not energy:
            raise ValueError('Test interrupted. Retry while charging below 95%.')
        if self.resuming is not None:
            if status == 'Charging' and read_mode() in (0, 1, 3):
                save(DATA / 'verified', '8A3F F.21')
                self.verified = True
                self.normal(now, 'Test passed. Charging paused and resumed.')
            elif now - self.resuming > 30:
                raise ValueError('Could not confirm that charging resumed.')
            return
        self.message = f'Testing pause · {max(0, 75 - elapsed)} seconds remaining'
        if elapsed < 15:
            return
        if status != 'Not charging' or read_mode() != 4:
            raise ValueError('HP did not confirm the pause.')
        if self.baseline is None:
            self.baseline = energy
            self.stable_since = now
        if energy != self.baseline:
            raise ValueError('Battery energy changed during the pause.')
        if now - self.stable_since >= 60:
            self.apply(False, now)
            self.resuming = now
            self.message = 'Checking that charging resumes…'


def serve(uid):
    validate(DSDT.read_bytes())
    owner = open('/run/hp-charge-limit-rs-daemon.lock', 'a')
    fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
    ctrl = Controller()
    if ctrl.paused:
        ctrl.apply(False, time.monotonic())
    initial = read_mode()
    if initial == 4:
        raise ValueError('Another controller has already paused charging.')
    setting, active = adaptive()
    channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    endpoint = RUN / 'control'
    endpoint.unlink(missing_ok=True)
    channel.bind(str(endpoint))
    os.chmod(endpoint, 0o600)
    os.chown(endpoint, uid, -1)
    channel.settimeout(3)
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    command = ''
    last = 0
    try:
        while not stopping:
            now = time.monotonic()
            try:
                ctrl.tick(command, sample(), now)
                if now - last > 60:
                    active = {'0x0': 'Inactive', '0x1': 'Active'}.get(call(b'ABES'), 'Unknown')
                    last = now
            except (ValueError, OSError) as exc:
                ctrl.normal(now, str(exc))
            save(RUN / 'status', json.dumps(dict(mode=ctrl.mode, paused=ctrl.paused,
                 verified=ctrl.verified, message=ctrl.message, adaptive=setting, active=active)))
            try:
                command = channel.recv(32).decode('ascii', 'replace')
            except TimeoutError:
                command = ''
    finally:
        ctrl.apply(False, time.monotonic())
        channel.close()


if __name__ == '__main__':
    try:
        serve(int(sys.argv[1]))
    except (ValueError, OSError) as exc:
        save(RUN / 'status', json.dumps({'error': str(exc)}))
        raise
