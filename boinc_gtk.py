#!/usr/bin/env python3
import os
import sys
import tempfile


def _configure_windows_runtime():
    """Configure bundled GTK 4 paths and safe default renderer on Windows."""
    if sys.platform != "win32":
        return

    # Use Cairo renderer by default on Windows for universal GPU compatibility
    # (incl. older Intel HD Graphics) and zero VRAM/GPU overhead on crunching rigs.
    override = (os.environ.get("BOINC_MON_RENDERER") or "").strip()
    if override:
        os.environ["GSK_RENDERER"] = override
    else:
        os.environ.setdefault("GSK_RENDERER", "cairo")

    base_dir = getattr(sys, "_MEIPASS", None)
    if base_dir and os.path.isdir(base_dir):
        typelibs = os.path.join(base_dir, "lib", "girepository-1.0")
        if os.path.isdir(typelibs):
            existing_gi = os.environ.get("GI_TYPELIB_PATH", "")
            os.environ["GI_TYPELIB_PATH"] = f"{typelibs};{existing_gi}" if existing_gi else typelibs

        schemas = os.path.join(base_dir, "share", "glib-2.0", "schemas")
        if os.path.isdir(schemas):
            os.environ.setdefault("GSETTINGS_SCHEMA_DIR", schemas)

        share_dir = os.path.join(base_dir, "share")
        if os.path.isdir(share_dir):
            os.environ.setdefault("GTK_DATA_PREFIX", base_dir)
            existing_xdg = os.environ.get("XDG_DATA_DIRS", "")
            os.environ["XDG_DATA_DIRS"] = f"{share_dir};{existing_xdg}" if existing_xdg else share_dir

        loaders_dir = os.path.join(base_dir, "lib", "gdk-pixbuf-2.0", "2.10.0", "loaders")
        if os.path.isdir(loaders_dir):
            os.environ.setdefault("GDK_PIXBUF_MODULEDIR", loaders_dir)
            add_dll = getattr(os, "add_dll_directory", None)
            if callable(add_dll):
                try:
                    add_dll(loaders_dir)
                except OSError:
                    pass

        loaders_cache = os.path.join(base_dir, "lib", "gdk-pixbuf-2.0", "2.10.0", "loaders.cache")
        if os.path.isfile(loaders_cache):
            try:
                with open(loaders_cache, "r", encoding="utf-8", errors="ignore") as f:
                    raw = f.read()
                prefix_fwd = base_dir.replace("\\", "/").rstrip("/")
                resolved = raw.replace(
                    '"lib/gdk-pixbuf-2.0/2.10.0/loaders/',
                    f'"{prefix_fwd}/lib/gdk-pixbuf-2.0/2.10.0/loaders/',
                )
                rt_cache = os.path.join(tempfile.gettempdir(), "boinc_mon_loaders.cache")
                with open(rt_cache, "w", encoding="utf-8", newline="\n") as f:
                    f.write(resolved)
                os.environ["GDK_PIXBUF_MODULE_FILE"] = rt_cache
            except OSError:
                os.environ.setdefault("GDK_PIXBUF_MODULE_FILE", loaders_cache)

        font_cfg = os.path.join(base_dir, "etc", "fonts")
        if os.path.isdir(font_cfg):
            os.environ.setdefault("FONTCONFIG_PATH", font_cfg)


_configure_windows_runtime()

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
from gui.gtk_window import BoincMonitorWindow

class BoincMonitorApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.boinc.terminal.monitor")

    def do_activate(self):
        wins = self.get_windows()
        win = wins[0] if wins else BoincMonitorWindow(self)
        win.set_visible(True)
        win.present()

def main():
    app = BoincMonitorApp()
    return app.run(None)

if __name__ == "__main__":
    main()

