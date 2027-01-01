#!/usr/bin/env python3
import os
import sys
import tempfile
import traceback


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
        add_dll = getattr(os, "add_dll_directory", None)
        if callable(add_dll):
            try:
                add_dll(base_dir)
            except OSError:
                pass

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

        ca_dir = os.path.join(base_dir, "etc", "ssl", "certs")
        for ca_name in ("ca-bundle.crt", "cert.pem"):
            ca_file = os.path.join(ca_dir, ca_name)
            if os.path.isfile(ca_file):
                os.environ.setdefault("SSL_CERT_FILE", ca_file)
                break


def _report_startup_error(err_text, out_file=None):
    """Write redacted startup crash log (0600 on POSIX) and show a native Windows alert."""
    safe_text = err_text
    log_path = out_file
    try:
        from core import config_manager
        safe_text = config_manager.redact_secrets(err_text)
        if not log_path:
            config_manager.ensure_private_dir(
                config_manager.CONFIG_DIR, secure=not config_manager.is_portable_mode()
            )
            log_path = os.path.join(config_manager.CONFIG_DIR, "crash.log")
    except Exception:
        if not log_path:
            log_path = os.path.join(tempfile.gettempdir(), "boinc_mon_crash.log")
    try:
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(safe_text)
        if sys.platform != "win32":
            try:
                os.chmod(log_path, 0o600)
            except OSError:
                pass
    except OSError:
        pass
    if sys.platform == "win32" and not out_file:
        try:
            import ctypes
            msg = f"BOINC Monitor failed to start.\n\nDetails saved to:\n{log_path}\n\n{safe_text[-900:]}"
            ctypes.windll.user32.MessageBoxW(0, msg, "BOINC Monitor Startup Error", 0x10)
        except Exception:
            pass
    elif sys.stderr is not None:
        sys.stderr.write(safe_text + "\n")


_configure_windows_runtime()


def _create_app():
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

    return BoincMonitorApp()


def _run_smoke_test(out_file=None):
    lines = []
    errors = []
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk, GLib, Gtk
        from core import sys_info
        from gui.gtk_props import StatisticsDialog
        from gui.gtk_theme import build_css, load_css_provider
        from gui.gtk_tray import ICON_ICO_PATH, ICON_SVG_PATH, ICONS_DIR, send_desktop_notification
        from gui.gtk_window import BoincMonitorWindow
        import cairo
        import gi._gi_cairo  # noqa: F401
        import gi.overrides.Gtk  # noqa: F401

        Gtk.init()
        lines.append(f"GTK={Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}")
        lines.append(f"CAIRO={cairo.cairo_version_string()}")
        lines.append(f"GSK_RENDERER={os.environ.get('GSK_RENDERER', '')}")
        lines.append(f"ICONS_DIR={ICONS_DIR} exists={os.path.isdir(ICONS_DIR)}")
        lines.append(f"ICON_SVG={ICON_SVG_PATH} exists={os.path.isfile(ICON_SVG_PATH)}")
        lines.append(f"ICON_ICO={ICON_ICO_PATH} exists={os.path.isfile(ICON_ICO_PATH)}")
        p = Gtk.CssProvider()
        load_css_provider(p, build_css())
        snap = sys_info.get_system_snapshot()
        lines.append(f"SNAPSHOT_OK cores={snap.get('cpu_cores')} threads={snap.get('cpu_threads')} mem={snap.get('mem_total_gb'):.1f}GB")
        from core.version import create_ssl_context
        ssl_ctx = create_ssl_context()
        ca_cnt = ssl_ctx.cert_store_stats().get("x509_ca", 0)
        lines.append(f"SSL_CA_COUNT={ca_cnt} SSL_CERT_FILE={os.environ.get('SSL_CERT_FILE', '')}")
        if ca_cnt <= 0:
            errors.append("SSL context loaded 0 CA certificates (HTTPS update checks would fail)")
        display = Gdk.Display.get_default()
        lines.append(f"DISPLAY={display is not None}")

        if display is not None:
            draw_calls = []

            class _SmokeApp(Gtk.Application):
                def __init__(self):
                    super().__init__(application_id="org.boinc.terminal.monitor.smoke")

                def do_activate(self):
                    try:
                        win = BoincMonitorWindow(self)
                        win.present()
                        lines.append(f"WINDOW_OPENED={win.get_title()}")

                        sample_msgs = [
                            {"seq": 1, "time": "12:00:01", "project": "BOINC", "priority": "1", "severity": "ok", "body": "Starting BOINC client"},
                            {"seq": 2, "time": "12:00:02", "project": "PrimeGrid", "priority": "4", "severity": "warn", "body": "Deferring communication"},
                            {"seq": 3, "time": "12:00:03", "project": "PrimeGrid", "priority": "2", "severity": "error", "body": "Computation error"},
                        ]
                        win.log_panel.update(sample_msgs, host_name="SmokeHost")
                        lbuf = win.log_panel.view.get_buffer()
                        ltxt = lbuf.get_text(lbuf.get_start_iter(), lbuf.get_end_iter(), False)
                        if "Starting BOINC client" not in ltxt or "[ERR]" not in ltxt:
                            errors.append(f"EventLogPanel buffer text missing expected entries: {ltxt!r}")
                        else:
                            lines.append(f"EVENT_LOG_OK chars={len(ltxt)} count={win.log_panel.lbl_count.get_text()}")

                        sample_stats = [{
                            "name": "PrimeGrid",
                            "url": "https://www.primegrid.com/",
                            "days": [
                                {"day_ts": 1700000000.0, "user_total": 1000.0, "user_rac": 50.0, "host_total": 500.0, "host_rac": 25.0},
                                {"day_ts": 1700086400.0, "user_total": 2500.0, "user_rac": 120.0, "host_total": 1200.0, "host_rac": 60.0},
                            ],
                            "latest": {"day_ts": 1700086400.0, "user_total": 2500.0, "user_rac": 120.0, "host_total": 1200.0, "host_rac": 60.0},
                        }]
                        dlg = StatisticsDialog(win, {"name": "SmokeHost"}, None, [])
                        orig_draw = dlg._draw_chart

                        def _traced_draw(area, cr, w, h):
                            try:
                                orig_draw(area, cr, w, h)
                                draw_calls.append((w, h, type(cr).__name__))
                            except Exception:
                                errors.append(traceback.format_exc())

                        dlg.drawing_area.set_draw_func(_traced_draw)
                        dlg._on_loaded(sample_stats, None)
                        dlg.present()

                        if sys.platform == "win32":
                            import ctypes
                            api = win.tray._win_backend._init_win32_api()
                            nid_sz = ctypes.sizeof(api["NOTIFYICONDATAW"])
                            if nid_sz != 976:
                                errors.append(f"Unexpected 64-bit NOTIFYICONDATAW size: {nid_sz} != 976")
                            active_before = win.tray.is_active
                            if active_before:
                                win.tray.update_state("SmokeTest: 2 Running", cpu_snoozed=True)
                                send_desktop_notification(self, "SmokeTest", "Tray toast verified")
                            win.tray.stop()
                            if win.tray.is_active:
                                errors.append("Win32 tray still active after stop()")
                            lines.append(f"WIN32_TRAY_OK nid_size={nid_sz} active_before={active_before} stopped_clean=True")
                    except Exception:
                        errors.append(traceback.format_exc())

                    def _finish():
                        if not draw_calls:
                            errors.append("StatisticsDialog DrawingArea draw_func never fired (Cairo foreign struct missing?)")
                        else:
                            lines.append(f"STATS_DRAW_OK calls={len(draw_calls)} sample={draw_calls[0]}")
                        try:
                            dlg.destroy()
                        except Exception:
                            pass
                        win.set_visible(False)
                        win._quit_from_tray()
                        if not win._closing or win._timer_id is not None or win.tray.is_active:
                            errors.append(
                                f"Clean shutdown check failed: closing={win._closing} timer={win._timer_id} tray={win.tray.is_active}"
                            )
                        else:
                            lines.append("CLEAN_SHUTDOWN_OK=True")
                        return False

                    GLib.timeout_add(600, _finish)

            _SmokeApp().run(None)

        if errors:
            _report_startup_error("\n".join(errors), out_file=out_file)
            return 1

        report = "\n".join(lines) + "\n"
        if out_file:
            with open(out_file, "w", encoding="utf-8") as f:
                f.write(report)
        elif sys.stdout is not None:
            sys.stdout.write(report)
        return 0
    except Exception:
        _report_startup_error(traceback.format_exc(), out_file=out_file)
        return 1


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        from core.version import APP_NAME, APP_VERSION
        sys.stdout.write(
            f"{APP_NAME} (GTK 4) v{APP_VERSION}\n\n"
            "Usage: boinc-gtk [--demo] [--smoke-test] [-h|--help]\n\n"
            "Options:\n"
            "  --demo         Run offline with synthetic demo fleet data (no network/RPC)\n"
            "  --smoke-test   Run automated headless/GUI startup smoke test\n"
            "  -h, --help     Show this help message and exit\n"
        )
        return 0

    if "--demo" in sys.argv[1:]:
        from core import demo_data
        demo_data.enable_demo_mode()

    if "--smoke-test" in sys.argv:
        out_file = None
        if "--smoke-test-out" in sys.argv:
            idx = sys.argv.index("--smoke-test-out")
            if idx + 1 < len(sys.argv):
                out_file = sys.argv[idx + 1]
        return _run_smoke_test(out_file=out_file)

    try:
        app = _create_app()
        rc = int(app.run(None) or 0)
    except Exception:
        _report_startup_error(traceback.format_exc())
        return 1

    # Ensure sockets and tray resources are released before process termination
    try:
        from core import boinc_prefs, ssh_telemetry
        boinc_prefs.close_all_rpc_sockets()
        ssh_telemetry.close_all_sockets()
    except Exception:
        pass
    try:
        from gui.gtk_tray import _cleanup_win32_tray_on_exit
        _cleanup_win32_tray_on_exit()
    except Exception:
        pass

    if sys.platform == "win32":
        try:
            if sys.stdout is not None:
                sys.stdout.flush()
            if sys.stderr is not None:
                sys.stderr.flush()
        except Exception:
            pass
        os._exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
