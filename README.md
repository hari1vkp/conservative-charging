<img src="assets/icon.svg" width="64" height="64" alt="">

# Victus Charge

A local GTK 4 app for the HP Victus 15-fb0xxx, board **8A3F**, BIOS **F.21**, on Zorin OS 18.2. The app shows the battery level, adapter connection and HP's adaptive protection status. HP's built-in [Adaptive Battery Optimizer](https://support.hp.com/my-en/document/ish_9908083-9908127-16) adjusts protection based on usage. It can be active even when the laptop shows 100%.

## First use

Open **Victus Charge** from the application menu. The app starts with both controls locked. The service checks the board, BIOS, ACPI methods and HP charge status before offering the test.

1. Use the laptop unplugged until the battery reads 94% or less. Plug it in and wait for **Charging**.
2. Select **Test charging pause** and confirm. Keep the laptop awake and plugged in with a light workload. This is an unofficial firmware control. You can cancel in the app.
3. Allow about two minutes. The app requests a pause, waits 15 seconds, then checks for HP mode 4, the Linux “Not charging” status and stable battery energy for a minute. It requests normal charging and checks for charging to resume. If a check fails, the controls stay locked. Read the message before retrying.

The app cannot prove electrical isolation of the battery or guarantee adapter-only power under every load. A full battery cannot demonstrate that the command interrupted charging.

## Live power flow

The desktop app checks the AC connection, battery status and stored energy every second. The moving arrows show the reported direction of power flow. Their speed does not represent wattage. If the battery discharges while plugged in, both arrows point toward the laptop. The pause symbol means Linux reports a full or idle battery. The gold mark on the battery shows the 80% limit when selected.

The bottom line shows battery power in watts when available. Otherwise it shows the net change in stored energy over up to 60 seconds. The measurement restarts when the AC connection or charging status changes. The laptop does not report the brick's output wattage. Closing this view leaves the charging service running.

## Controls

- **Pause now** asks HP to pause immediately while AC stays connected. Unplugging, switching it off or stopping the service ends the request.
- **80% limit** asks HP to pause at or above 80% and resume at or below 75% during the same AC session. It charges normally below 80% when first selected or reconnected. Selecting it above 80% does not drain the battery. The preference survives reboot.
- **Both off** returns charging to HP. Selecting one mode replaces the other. Closing the window leaves the service running.

The service samples every three seconds. A small overshoot is possible. There is no enforcement during sleep, shutdown or while the service is stopped. The service requests normal charging on stop. Check the actual battery status after changing modes. If a pause fails, the service tries to restore normal charging and clears the limit.

## Implementation and scope

This build uses the four-argument GBCO/SBCO interface described by [hp-charge-limit-rs](https://github.com/kralonur/hp-charge-limit-rs/blob/4bed7659adcd8d512491b8e131529b7c00e8b0cb/docs/how-it-works.md). The installed service uses its own controller. It checks the exact AML bytes of five methods inspected on this laptop. WQBC instance 49 reports the configured adaptive setting and ABES reports activation. The only charge commands are normal and inhibit. There are no direct embedded controller writes or BIOS setting changes.

The root service uses the distribution's acpi_call kernel module. Only the installing account and root can send requests through its local socket. The GUI runs as your account. A firmware change can lock the controls until compatibility is reviewed again. Avoid running another charge controller alongside this one.

## Install or update

From this directory, on the matching machine with Python 3, PyGObject, GTK 4.14, libadwaita 1.5, Pycairo, librsvg (`gir1.2-rsvg-2.0`) and systemd installed, run

```sh
./install.sh
sudo ./setup.sh
```

The first command installs a per-user launcher. The second installs the driver and matching headers if necessary, then installs and enables the system service. A kernel that cannot load acpi_call will leave the controls unavailable.

## Checks and recovery

```sh
python3 -m unittest -v
systemctl status victus-charge
cat /run/victus-charge/status
journalctl -u victus-charge -b
```

Tests simulate the firmware and power readings. The GTK test needs a display. For recovery, switch both controls off or run `sudo systemctl stop victus-charge`. Check that the adapter is connected and the battery resumes charging when below full. If the service failed while paused, restarting it will retry restoration using its saved recovery marker.

## Remove

Close the app and turn both controls off before removal. Confirm normal charging before deleting service data. These commands leave the distribution's shared DKMS packages installed.

```sh
sudo systemctl disable --now victus-charge
sudo rm -f /etc/systemd/system/victus-charge.service /usr/local/lib/victus-charge/controller.py
sudo systemctl daemon-reload
sudo rm -f /var/lib/victus-charge/{verified,limit,restore}
rm -f ~/.local/share/applications/io.local.VictusCharge.desktop
rm -f ~/.local/share/icons/hicolor/scalable/apps/io.local.VictusCharge.svg
rm -f ~/.local/share/victus-charge/{app,controller,power_flow}.py
rm -f ~/.local/share/victus-charge/assets/power-flow.svg.in
update-desktop-database ~/.local/share/applications
```
