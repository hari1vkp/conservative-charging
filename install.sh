#!/bin/sh
set -eu
cd "$(dirname "$0")"
[ "$(id -u)" != 0 ] || { echo 'Install the launcher as your desktop user.' >&2; exit 1; }
app_dir="$HOME/.local/share/victus-charge"
icons="$HOME/.local/share/icons/hicolor/scalable/apps"
desktop="$HOME/.local/share/applications/io.local.VictusCharge.desktop"
install -d "$app_dir" "$icons" "$(dirname "$desktop")"
install -m644 app.py controller.py power_flow.py "$app_dir/"
install -Dm644 assets/power-flow.svg.in "$app_dir/assets/power-flow.svg.in"
install -m644 assets/icon.svg "$icons/io.local.VictusCharge.svg"
cat > "$desktop" <<ENTRY
[Desktop Entry]
Name=Victus Charge
Comment=Pause battery charging or limit it to 80%
Exec=/usr/bin/python3 "$app_dir/app.py"
Icon=io.local.VictusCharge
Terminal=false
Type=Application
Categories=Utility;GTK;
Keywords=HP;Battery;Charge;Conservation;Power;
StartupNotify=true
ENTRY
update-desktop-database "$HOME/.local/share/applications"
