#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="${1:-}"
if [ -z "$VERSION" ]; then
    VERSION="$(sed -n 's/^version[[:space:]]*=[[:space:]]*"\([^"]*\)"/\1/p' "$ROOT_DIR/pyproject.toml" | head -n 1)"
fi
if [ -z "$VERSION" ]; then
    echo "Error: Could not determine package version from pyproject.toml" >&2
    exit 1
fi
# Convert PEP 440 pre-releases (e.g. 2.0.0rc1) to Debian tilde ordering (2.0.0~rc1 < 2.0.0)
DEB_VERSION="$(echo "$VERSION" | sed -E 's/([0-9])(a|b|rc|dev)([0-9]*)$/\1~\2\3/')"

OUT_DIR="$ROOT_DIR/dist"
PKG_NAME="boinc-mon"
DEB_FILE="$OUT_DIR/${PKG_NAME}_${DEB_VERSION}_all.deb"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

APP_DIR="$STAGE/usr/lib/$PKG_NAME"
BIN_DIR="$STAGE/usr/bin"
DESKTOP_DIR="$STAGE/usr/share/applications"
ICON_DIR="$STAGE/usr/share/icons/hicolor/scalable/apps"
DOC_DIR="$STAGE/usr/share/doc/$PKG_NAME"
DEBIAN_DIR="$STAGE/DEBIAN"

mkdir -p "$APP_DIR" "$BIN_DIR" "$DESKTOP_DIR" "$ICON_DIR" "$DOC_DIR" "$DEBIAN_DIR"

# Copy Python application code (excluding __pycache__ and bytecode)
cp -f "$ROOT_DIR/boinc_gtk.py" "$ROOT_DIR/boinc_watch.py" "$APP_DIR/"
for pkg in core gui cli; do
    mkdir -p "$APP_DIR/$pkg"
    (
        cd "$ROOT_DIR/$pkg"
        find . -type d ! -name "__pycache__" -exec mkdir -p "$APP_DIR/$pkg/{}" \;
        find . -type f ! -name "*.pyc" ! -name "*.pyo" ! -path "*/__pycache__/*" \
            -exec cp -f "{}" "$APP_DIR/$pkg/{}" \;
    )
done

chmod 0755 "$APP_DIR/boinc_gtk.py" "$APP_DIR/boinc_watch.py" "$APP_DIR/core/ssh_askpass.py"
find "$APP_DIR" -type f ! -name "boinc_gtk.py" ! -name "boinc_watch.py" ! -name "ssh_askpass.py" -exec chmod 0644 {} +
find "$APP_DIR" -type d -exec chmod 0755 {} +

# System launchers in /usr/bin
cat > "$BIN_DIR/boinc-mon" <<'EOF'
#!/bin/sh
PYTHONPATH=/usr/lib/boinc-mon exec python3 -m core.launcher "$@"
EOF

cat > "$BIN_DIR/boinc-gtk" <<'EOF'
#!/bin/sh
exec python3 /usr/lib/boinc-mon/boinc_gtk.py "$@"
EOF

cat > "$BIN_DIR/boinc-watch" <<'EOF'
#!/bin/sh
exec python3 /usr/lib/boinc-mon/boinc_watch.py "$@"
EOF
chmod 0755 "$BIN_DIR/boinc-mon" "$BIN_DIR/boinc-gtk" "$BIN_DIR/boinc-watch"

# Desktop entry (matches Gtk.Application application_id for crisp taskbar icon)
cat > "$DESKTOP_DIR/org.boinc.terminal.monitor.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=BOINC Monitor
Comment=Monitor and control local and remote BOINC clients
Exec=/usr/bin/boinc-gtk
Icon=boinc-mon
StartupWMClass=org.boinc.terminal.monitor
Terminal=false
Categories=System;Monitor;Utility;
Keywords=BOINC;Distributed Computing;Monitor;GPU;CPU;
EOF
chmod 0644 "$DESKTOP_DIR/org.boinc.terminal.monitor.desktop"

# Application icon
cp -f "$ROOT_DIR/gui/icons/hicolor/scalable/apps/boinc-mon.svg" "$ICON_DIR/boinc-mon.svg"
chmod 0644 "$ICON_DIR/boinc-mon.svg"

# License / copyright notice
if [ -f "$ROOT_DIR/LICENSE" ]; then
    cp -f "$ROOT_DIR/LICENSE" "$DOC_DIR/copyright"
    chmod 0644 "$DOC_DIR/copyright"
fi

INSTALLED_KB="$(du -sk "$STAGE/usr" | awk '{print $1}')"

cat > "$DEBIAN_DIR/control" <<EOF
Package: $PKG_NAME
Version: $DEB_VERSION
Section: utils
Priority: optional
Architecture: all
Maintainer: Tarmo Ilves <https://github.com/TarmoIlves/boinc_mon>
Homepage: https://github.com/TarmoIlves/boinc_mon
Depends: python3 (>= 3.9), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0
Recommends: openssh-client
Suggests: boinc-client
Installed-Size: $INSTALLED_KB
Description: GTK 4 desktop and terminal monitor for local and remote BOINC clients
 BOINC Monitor (boinc_mon) is a fast, zero-pip-dependency alternative to
 BOINC Manager featuring both a native GTK 4 desktop UI (boinc-gtk) and
 an interactive ANSI/mouse terminal UI (boinc-watch).
 .
 Supports local and multi-host remote BOINC control over direct GUI RPC
 (port 31416), Fleet Overview, SSH hardware & GPU telemetry, Computing
 Preferences, cc_config.xml, Proxy settings, Disk Usage, Project Notices,
 Credit Statistics charts, and native System Tray notifications.
EOF
chmod 0644 "$DEBIAN_DIR/control"

cat > "$DEBIAN_DIR/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v python3 >/dev/null 2>&1; then
    python3 -m compileall -q /usr/lib/boinc-mon || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
fi
exit 0
EOF

cat > "$DEBIAN_DIR/prerm" <<'EOF'
#!/bin/sh
set -e
case "$1" in
    remove|upgrade|deconfigure)
        if [ -d /usr/lib/boinc-mon ]; then
            find /usr/lib/boinc-mon -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
            find /usr/lib/boinc-mon -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete 2>/dev/null || true
        fi
        ;;
esac
exit 0
EOF

cat > "$DEBIAN_DIR/postrm" <<'EOF'
#!/bin/sh
set -e
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
fi
exit 0
EOF

chmod 0755 "$STAGE" "$DEBIAN_DIR" "$DEBIAN_DIR/postinst" "$DEBIAN_DIR/prerm" "$DEBIAN_DIR/postrm"
find "$STAGE/usr" -type d -exec chmod 0755 {} +

mkdir -p "$OUT_DIR"
dpkg-deb --root-owner-group --build "$STAGE" "$DEB_FILE"
echo "Built: $DEB_FILE ($(du -h "$DEB_FILE" | awk '{print $1}'))"
