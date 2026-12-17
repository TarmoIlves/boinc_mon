#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"

chmod +x "$REPO_DIR/boinc_watch.py" "$REPO_DIR/boinc_gtk.py" "$REPO_DIR/core/ssh_askpass.py"

mkdir -p "$BIN_DIR" "$APP_DIR"
ln -sf "$REPO_DIR/boinc_watch.py" "$BIN_DIR/boinc-watch"
ln -sf "$REPO_DIR/boinc_gtk.py" "$BIN_DIR/boinc-gtk"

cat > "$APP_DIR/boinc-mon.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=BOINC Monitor
Comment=Monitor and control local and remote BOINC clients
Exec=python3 $REPO_DIR/boinc_gtk.py
Icon=utilities-system-monitor
Terminal=false
Categories=System;Monitor;Utility;
Keywords=BOINC;Distributed Computing;Monitor;GPU;CPU;
EOF

echo "✅ Installed CLI symlink: $BIN_DIR/boinc-watch"
echo "✅ Installed GUI symlink: $BIN_DIR/boinc-gtk"
echo "✅ Installed desktop entry: $APP_DIR/boinc-mon.desktop"
echo "ℹ Make sure $BIN_DIR is in your PATH."
