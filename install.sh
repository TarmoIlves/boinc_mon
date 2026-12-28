#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"

chmod +x "$REPO_DIR/boinc_watch.py" "$REPO_DIR/boinc_gtk.py" "$REPO_DIR/core/ssh_askpass.py"

mkdir -p "$BIN_DIR" "$APP_DIR" "$ICON_DIR"
ln -sf "$REPO_DIR/boinc_watch.py" "$BIN_DIR/boinc-watch"
ln -sf "$REPO_DIR/boinc_gtk.py" "$BIN_DIR/boinc-gtk"
cat > "$BIN_DIR/boinc-mon" <<EOF
#!/bin/sh
PYTHONPATH="$REPO_DIR" exec python3 -m core.launcher "\$@"
EOF
chmod +x "$BIN_DIR/boinc-mon"
cp -f "$REPO_DIR/gui/icons/hicolor/scalable/apps/boinc-mon.svg" "$ICON_DIR/boinc-mon.svg"

cat > "$APP_DIR/org.boinc.terminal.monitor.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=BOINC Monitor
Comment=Monitor and control local and remote BOINC clients
Exec=python3 $REPO_DIR/boinc_gtk.py
Icon=boinc-mon
StartupWMClass=org.boinc.terminal.monitor
Terminal=false
Categories=System;Monitor;Utility;
Keywords=BOINC;Distributed Computing;Monitor;GPU;CPU;
EOF
rm -f "$APP_DIR/boinc-mon.desktop"
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "✅ Installed launcher: $BIN_DIR/boinc-mon"
echo "✅ Installed CLI symlink: $BIN_DIR/boinc-watch"
echo "✅ Installed GUI symlink: $BIN_DIR/boinc-gtk"
echo "✅ Installed icon: $ICON_DIR/boinc-mon.svg"
echo "✅ Installed desktop entry: $APP_DIR/org.boinc.terminal.monitor.desktop"
echo "ℹ Make sure $BIN_DIR is in your PATH."
