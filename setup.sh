#!/bin/sh
set -eu
cd "$(dirname "$0")"
uid=${SUDO_UID:-${PKEXEC_UID:-}}
case "$uid" in ''|*[!0-9]*|0) echo "Run via sudo or pkexec from your desktop account." >&2; exit 1;; esac
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[ "$(cat /sys/class/dmi/id/board_name)" = 8A3F ] && [ "$(cat /sys/class/dmi/id/bios_version)" = F.21 ] || exit 1
if ! modinfo acpi_call >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends --no-remove -y acpi-call-dkms "linux-headers-$(uname -r)"
fi
modprobe acpi_call
install -Dm644 controller.py /usr/local/lib/victus-charge/controller.py
sed "s/@UID@/$uid/g" victus-charge.service > /etc/systemd/system/victus-charge.service
systemctl daemon-reload
systemctl enable victus-charge.service
systemctl restart victus-charge.service
