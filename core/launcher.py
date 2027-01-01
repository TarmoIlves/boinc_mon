"""Unified `boinc-mon` launcher: opens GTK 4 on desktop sessions or TUI in headless/TTY."""

import importlib.util
import os
import sys

from core.version import APP_NAME, APP_VERSION


def _has_gtk4():
    if importlib.util.find_spec("gi") is None:
        return False
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        return True
    except Exception:
        return False


def select_frontend(argv=None, env=None, platform_name=None, gtk_available=None):
    """Decide whether `boinc-mon` should launch 'gtk' or 'tui'."""
    args = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if env is None else env
    plat = platform_name or sys.platform

    for flag in args:
        if flag in ("--tui", "--cli", "-t"):
            return "tui"
        if flag in ("--gtk", "--gui", "--smoke-test"):
            return "gtk"

    if plat == "win32":
        return "gtk"

    has_display = bool((environ.get("WAYLAND_DISPLAY") or environ.get("DISPLAY") or "").strip())
    if not has_display:
        return "tui"

    gtk_ok = _has_gtk4() if gtk_available is None else bool(gtk_available)
    return "gtk" if gtk_ok else "tui"


def _print_help():
    sys.stdout.write(
        f"{APP_NAME} v{APP_VERSION}\n\n"
        "Usage: boinc-mon [OPTIONS]\n\n"
        "Options:\n"
        "  --gtk, --gui       Launch GTK 4 desktop GUI (same as `boinc-gtk`)\n"
        "  --tui, --cli       Launch interactive Terminal UI (same as `boinc-watch`)\n"
        "  --demo             Run offline with synthetic demo fleet data (no network/RPC)\n"
        "  -V, --version      Show version and exit\n"
        "  -h, --help         Show this help message and exit\n\n"
        "Without flags, launches GTK 4 when a graphical display is available and\n"
        "falls back to the Terminal UI automatically on SSH / headless consoles.\n"
    )


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a in ("-h", "--help") for a in args):
        _print_help()
        return 0
    if any(a in ("-V", "--version") for a in args):
        sys.stdout.write(f"{APP_NAME} {APP_VERSION}\n")
        return 0

    if any(a == "--demo" for a in args):
        from core import demo_data
        demo_data.enable_demo_mode()

    mode = select_frontend(argv=args)
    if mode == "tui":
        import boinc_watch
        return boinc_watch.main() or 0
    import boinc_gtk
    return boinc_gtk.main() or 0


if __name__ == "__main__":
    sys.exit(main())
