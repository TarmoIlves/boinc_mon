import sys
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk
from core import config_manager, ssh_telemetry, task_history
from gui.gtk_theme import (
    DEFAULT_LOG_FONT_SIZE,
    DEFAULT_UI_FONT_SCALE,
    MAX_LOG_FONT_SIZE,
    MAX_UI_FONT_SCALE,
    MIN_LOG_FONT_SIZE,
    MIN_UI_FONT_SCALE,
    PRESET_THEMES,
    clamp_font_settings,
    hex_to_rgb,
    resolve_theme,
    scale_dialog_size,
    style_dialog_window,
)


def _rgb_f(hex_color, fallback=(0, 27, 51)):
    r, g, b = hex_to_rgb(hex_color, fallback=fallback)
    return r / 255.0, g / 255.0, b / 255.0


def _lift(rgb, amt):
    return tuple(min(1.0, c + amt) for c in rgb)


def _draw_theme_swatch(cr, w, h, bg_hex, acc_hex, active=False, terminal_style=False):
    """Draw a compact Cairo color swatch (background + card + accent strip)."""
    bg = _rgb_f(bg_hex, (0, 27, 51))
    acc = _rgb_f(acc_hex, (0, 215, 255))
    card = _lift(bg, 0.05 if terminal_style else 0.08)

    cr.set_source_rgb(*bg)
    cr.rectangle(0, 0, w, h)
    cr.fill()

    cr.set_source_rgb(*card)
    cr.rectangle(3, 4, w - 6, h - 8)
    cr.fill()

    cr.set_source_rgb(*acc)
    cr.rectangle(3, 4, w - 6, 3.5)
    cr.fill()
    if terminal_style:
        cr.set_source_rgba(*acc, 0.72)
        cr.set_line_width(1.0)
        cr.rectangle(3.5, 4.5, w - 7, h - 9)
        cr.stroke()
    cr.set_source_rgb(*acc)
    cr.arc(9, h - 8, 2.5, 0, 6.2831853)
    cr.fill()
    cr.set_source_rgba(*(acc if terminal_style else (0.90, 0.94, 0.98)), 0.75)
    cr.rectangle(15, h - 9.5, max(5, w - 21), 3.0)
    cr.fill()

    cr.set_source_rgba(*(acc if active else (1.0, 1.0, 1.0)), 0.95 if active else 0.22)
    cr.set_line_width(2.0 if active else 1.0)
    cr.rectangle(0.5, 0.5, w - 1, h - 1)
    cr.stroke()


def _draw_boinc_theme_preview(cr, w, h, preset_name, bg_hex, acc_hex, text_hex="#f0f4f8", terminal_style=False):
    """Render a live BOINC Monitor dashboard preview using the selected theme & style."""
    bg = _rgb_f(bg_hex, (0, 27, 51))
    acc = _rgb_f(acc_hex, (0, 215, 255))
    fg = _rgb_f(text_hex or "#f0f4f8", (240, 244, 248))
    hdr = _lift(bg, 0.04 if terminal_style else 0.05)
    card = _lift(bg, 0.04 if terminal_style else 0.08)
    alt = _lift(bg, 0.08 if terminal_style else 0.12)
    ui_font = "Monospace" if terminal_style else "Sans"

    cr.set_source_rgb(*bg)
    cr.rectangle(0, 0, w, h)
    cr.fill()

    # Mini HeaderBar
    hh = 30.0
    cr.set_source_rgb(*hdr)
    cr.rectangle(0, 0, w, hh)
    cr.fill()
    cr.set_source_rgba(*acc, 0.65 if terminal_style else 0.50)
    cr.set_line_width(1.0)
    cr.move_to(0, hh)
    cr.line_to(w, hh)
    cr.stroke()

    # Crisp vector lightning bolt icon (avoids missing emoji glyph in toy Cairo font)
    cr.set_source_rgb(*acc)
    cr.move_to(18.5, 6.5)
    cr.line_to(12.5, 15.5)
    cr.line_to(16.5, 15.5)
    cr.line_to(14.5, 23.0)
    cr.line_to(21.0, 13.5)
    cr.line_to(17.0, 13.5)
    cr.close_path()
    cr.fill()

    cr.select_font_face(ui_font, 0, 1)
    cr.set_font_size(11.5)
    cr.set_source_rgb(*acc)
    cr.move_to(26, 19)
    cr.show_text("BOINC MONITOR")

    style_tag = "Terminal/Mono" if terminal_style else "Desktop GTK"
    cr.select_font_face("Monospace", 0, 0)
    cr.set_font_size(9.5)
    cr.set_source_rgba(*fg, 0.88)
    cr.move_to(164, 19)
    cr.show_text(f"{preset_name}  •  {style_tag}  •  BG {bg_hex.upper()}  •  Accent {acc_hex.upper()}")

    # Active toggle button pill on right of header
    btn_w = 112.0
    cr.set_source_rgba(*acc, 0.24)
    cr.rectangle(w - btn_w - 10, 5, btn_w, 20)
    cr.fill()
    cr.set_source_rgba(*acc, 0.92)
    cr.rectangle(w - btn_w - 10, 5, btn_w, 20)
    cr.stroke()
    cr.select_font_face(ui_font, 0, 1)
    cr.set_source_rgb(*acc)
    cr.set_font_size(9.0)
    cr.move_to(w - btn_w - 1, 18)
    cr.show_text("All Computers")

    # Mini telemetry strip
    pad = 10.0
    ty = hh + 8.0
    th_bar = 22.0
    cr.set_source_rgb(*card)
    cr.rectangle(pad, ty, w - 2 * pad, th_bar)
    cr.fill()
    cr.set_source_rgba(*acc, 0.55 if terminal_style else 0.30)
    cr.rectangle(pad, ty, w - 2 * pad, th_bar)
    cr.stroke()
    cr.select_font_face("Monospace", 0, 0)
    cr.set_font_size(9.5)
    cr.set_source_rgb(*acc)
    cr.move_to(pad + 10, ty + 14.5)
    cr.show_text("CPU 84%  58°C   •   RTX 4080  98%  62°C  218W   •   RAC 42,810")

    # Mini tasks card with zebra striping + progress bars
    y1 = ty + th_bar + 8.0
    ch = max(72.0, h - y1 - pad)
    cr.set_source_rgb(*card)
    cr.rectangle(pad, y1, w - 2 * pad, ch)
    cr.fill()
    cr.set_source_rgba(*acc, 0.58 if terminal_style else 0.30)
    cr.rectangle(pad, y1, w - 2 * pad, ch)
    cr.stroke()

    # Active tab bar strip
    tab_x = pad + 10
    cr.select_font_face(ui_font, 0, 1)
    for idx, tname in enumerate(("Running Tasks", "All Tasks", "Transfers", "History", "Fleet")):
        tw = len(tname) * 6.8 + 14
        if idx == 0:
            cr.set_source_rgba(*acc, 0.22)
            cr.rectangle(tab_x, y1 + 5, tw, 17)
            cr.fill()
            cr.set_source_rgb(*acc)
            cr.rectangle(tab_x, y1 + 21, tw, 2)
            cr.fill()
        else:
            cr.set_source_rgba(*fg, 0.65)
        cr.set_font_size(9.2)
        cr.move_to(tab_x + 6, y1 + 16.5)
        cr.show_text(tname)
        tab_x += tw + 6

    sample_rows = [
        ("Genefer 17 Mega 23.09", "0.5C + 1 NV", 0.74, acc if terminal_style else (0.96, 0.78, 0.22), "0:07:13", True),
        ("Mapping Cancer Markers 7.61", "1 CPU", 0.86, acc if terminal_style else (0.28, 0.88, 0.52), "0:24:41", False),
        ("Einstein@Home O3AS 1.07", "0.5C + 1 NV", 0.42, acc if terminal_style else (0.35, 0.76, 0.98), "0:38:15", True),
    ]
    ry = y1 + 28.0
    cr.select_font_face(ui_font, 0, 0)
    for app_lbl, res_lbl, frac, bar_rgb, rem_lbl, is_alt in sample_rows:
        if ry + 19 > y1 + ch - 4:
            break
        if is_alt:
            cr.set_source_rgb(*alt)
            cr.rectangle(pad + 2, ry, w - 2 * pad - 4, 20)
            cr.fill()
        cr.set_font_size(9.5)
        cr.set_source_rgb(*acc)
        cr.move_to(pad + 10, ry + 14)
        cr.show_text(app_lbl)

        cr.set_source_rgba(*fg, 0.84)
        cr.move_to(pad + 255, ry + 14)
        cr.show_text(res_lbl)

        # Progress bar
        bx = pad + 360
        bw = max(95.0, w - bx - 125)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.38)
        cr.rectangle(bx, ry + 5, bw, 10)
        cr.fill()
        cr.set_source_rgb(*bar_rgb)
        cr.rectangle(bx, ry + 5, bw * frac, 10)
        cr.fill()

        cr.set_source_rgba(*fg, 0.92)
        cr.move_to(bx + bw + 12, ry + 14)
        cr.show_text(f"{int(frac * 100)}%   {rem_lbl}")
        ry += 22.0

    # Outer border
    cr.set_source_rgba(*acc, 0.72 if terminal_style else 0.45)
    cr.set_line_width(1.2)
    cr.rectangle(0.5, 0.5, w - 1, h - 1)
    cr.stroke()


class SettingsDialog(Gtk.Window):
    _TAB_KEYS = {
        "general": 0,
        "themes": 1,
        "hosts": 2,
        "prefixes": 3,
        "task_columns": 4,
    }

    def __init__(self, parent, cfg, on_saved, initial_tab=None):
        super().__init__(title="BOINC Monitor Settings", transient_for=parent, modal=True)
        self.set_default_size(*scale_dialog_size(cfg, 920, 640))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.cfg = cfg
        self.on_saved = on_saved
        self._updating_preset = False

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(14)
        root.set_margin_end(14)
        self.set_child(root)

        notebook = Gtk.Notebook()
        notebook.set_vexpand(True)
        root.append(notebook)
        self.notebook = notebook

        # ── Tab 0: General ───────────────────────────────────────────────
        gen_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for m in ("top", "bottom", "start", "end"):
            getattr(gen_page, f"set_margin_{m}")(16)

        gen_cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=28)

        left_grid = Gtk.Grid(column_spacing=12, row_spacing=12)
        left_hdr = Gtk.Label(label="POLLING & FONTS", xalign=0)
        left_hdr.add_css_class("section-title")
        left_grid.attach(left_hdr, 0, 0, 2, 1)

        left_grid.attach(Gtk.Label(label="Refresh Interval (seconds):", xalign=0), 0, 1, 1, 1)
        self.spin_refresh = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.spin_refresh.set_value(cfg.get("refresh_seconds", 2))
        left_grid.attach(self.spin_refresh, 1, 1, 1, 1)

        left_grid.attach(Gtk.Label(label="Event Log Lines:", xalign=0), 0, 2, 1, 1)
        self.spin_msgs = Gtk.SpinButton.new_with_range(0, 50, 1)
        self.spin_msgs.set_value(cfg.get("message_count", 6))
        self.spin_msgs.set_tooltip_text("Visible Event Log height in lines (0 hides the Event Log panel)")
        left_grid.attach(self.spin_msgs, 1, 2, 1, 1)

        left_grid.attach(Gtk.Label(label="RPC Timeout (seconds):", xalign=0), 0, 3, 1, 1)
        self.spin_timeout = Gtk.SpinButton.new_with_range(1.0, 30.0, 0.5)
        self.spin_timeout.set_digits(1)
        self.spin_timeout.set_value(float(cfg.get("rpc_timeout_seconds", 4.0)))
        left_grid.attach(self.spin_timeout, 1, 3, 1, 1)

        ui_scale, log_pt = clamp_font_settings(
            cfg.get("ui_font_scale", DEFAULT_UI_FONT_SCALE),
            cfg.get("log_font_size", DEFAULT_LOG_FONT_SIZE),
        )
        left_grid.attach(Gtk.Label(label="UI Font Scale (%):", xalign=0), 0, 4, 1, 1)
        self.spin_ui_scale = Gtk.SpinButton.new_with_range(MIN_UI_FONT_SCALE, MAX_UI_FONT_SCALE, 5)
        self.spin_ui_scale.set_value(ui_scale)
        self.spin_ui_scale.set_tooltip_text("Scale overall UI font size (80% – 200%, helpful on 4K / HiDPI displays)")
        left_grid.attach(self.spin_ui_scale, 1, 4, 1, 1)

        left_grid.attach(Gtk.Label(label="Event Log Font Size (pt):", xalign=0), 0, 5, 1, 1)
        self.spin_log_font = Gtk.SpinButton.new_with_range(MIN_LOG_FONT_SIZE, MAX_LOG_FONT_SIZE, 1)
        self.spin_log_font.set_value(log_pt)
        self.spin_log_font.set_tooltip_text("Monospace font size in pt for Event Log and Raw XML views (8 – 24 pt)")
        left_grid.attach(self.spin_log_font, 1, 5, 1, 1)

        right_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9, hexpand=True)
        lbl_win = Gtk.Label(label="WINDOW & SYSTEM TRAY", xalign=0)
        lbl_win.add_css_class("section-title")
        right_box.append(lbl_win)

        self.chk_win_size = Gtk.CheckButton(label="Remember last window size and maximized state")
        self.chk_win_size.set_active(bool(cfg.get("remember_window_size", False)))
        right_box.append(self.chk_win_size)

        tray_lbl = "Show system tray icon" if sys.platform == "win32" else "Show system tray icon (StatusNotifierItem)"
        self.chk_tray = Gtk.CheckButton(label=tray_lbl)
        self.chk_tray.set_active(bool(cfg.get("tray_enabled", True)))
        right_box.append(self.chk_tray)

        self.chk_min_tray = Gtk.CheckButton(label="Minimize to system tray when closing window")
        self.chk_min_tray.set_active(bool(cfg.get("minimize_to_tray", False)))
        self.chk_min_tray.set_sensitive(self.chk_tray.get_active())
        self.chk_tray.connect("toggled", lambda b: self.chk_min_tray.set_sensitive(b.get_active()))
        right_box.append(self.chk_min_tray)

        right_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        lbl_notif = Gtk.Label(label="DESKTOP NOTIFICATIONS", xalign=0)
        lbl_notif.add_css_class("section-title")
        right_box.append(lbl_notif)

        self.chk_notify_notices = Gtk.CheckButton(label="Alerts for new Project Notices")
        self.chk_notify_notices.set_active(bool(cfg.get("notify_notices", True)))
        right_box.append(self.chk_notify_notices)

        self.chk_notify_errs = Gtk.CheckButton(label="Alerts for newly failed tasks")
        self.chk_notify_errs.set_active(bool(cfg.get("notify_task_errors", True)))
        right_box.append(self.chk_notify_errs)

        self.chk_notify_offline = Gtk.CheckButton(label="Alerts when a BOINC host goes offline")
        self.chk_notify_offline.set_active(bool(cfg.get("notify_host_offline", True)))
        right_box.append(self.chk_notify_offline)

        self.chk_notify_temp = Gtk.CheckButton(label="Alerts for high CPU / GPU temperature")
        self.chk_notify_temp.set_active(bool(cfg.get("notify_high_temp", True)))
        right_box.append(self.chk_notify_temp)

        temp_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        temp_row.set_margin_start(24)
        temp_row.append(Gtk.Label(label="CPU ≥"))
        self.spin_temp_cpu = Gtk.SpinButton.new_with_range(50, 110, 1)
        self.spin_temp_cpu.set_value(int(cfg.get("temp_alert_cpu_c", 85)))
        temp_row.append(self.spin_temp_cpu)
        temp_row.append(Gtk.Label(label="°C   GPU ≥"))
        self.spin_temp_gpu = Gtk.SpinButton.new_with_range(50, 115, 1)
        self.spin_temp_gpu.set_value(int(cfg.get("temp_alert_gpu_c", 90)))
        temp_row.append(self.spin_temp_gpu)
        temp_row.append(Gtk.Label(label="°C"))
        temp_row.set_sensitive(self.chk_notify_temp.get_active())
        self.chk_notify_temp.connect("toggled", lambda b: temp_row.set_sensitive(b.get_active()))
        right_box.append(temp_row)

        right_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        lbl_upd = Gtk.Label(label="UPDATES & TASK HISTORY", xalign=0)
        lbl_upd.add_css_class("section-title")
        right_box.append(lbl_upd)

        self.chk_check_updates = Gtk.CheckButton(label="Check for updates on startup (once every 24h)")
        self.chk_check_updates.set_active(bool(cfg.get("check_updates", True)))
        right_box.append(self.chk_check_updates)

        self.chk_history = Gtk.CheckButton(label="Record completed / failed task history locally")
        self.chk_history.set_active(bool(cfg.get("history_enabled", True)))
        right_box.append(self.chk_history)

        hist_days, hist_max = task_history.clamp_history_settings(
            cfg.get("history_retention_days", task_history.DEFAULT_RETENTION_DAYS),
            cfg.get("history_max_entries", task_history.DEFAULT_MAX_ENTRIES),
        )
        hist_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hist_row.set_margin_start(24)
        hist_row.append(Gtk.Label(label="Keep:"))
        self.spin_hist_days = Gtk.SpinButton.new_with_range(
            task_history.MIN_RETENTION_DAYS, task_history.MAX_RETENTION_DAYS, 1
        )
        self.spin_hist_days.set_value(hist_days)
        hist_row.append(self.spin_hist_days)
        hist_row.append(Gtk.Label(label="days   Max:"))
        self.spin_hist_max = Gtk.SpinButton.new_with_range(
            task_history.MIN_MAX_ENTRIES, task_history.MAX_MAX_ENTRIES, 500
        )
        self.spin_hist_max.set_value(hist_max)
        hist_row.append(self.spin_hist_max)
        hist_row.set_sensitive(self.chk_history.get_active())
        self.chk_history.connect("toggled", lambda b: hist_row.set_sensitive(b.get_active()))
        right_box.append(hist_row)

        gen_cols.append(left_grid)
        gen_cols.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        gen_cols.append(right_box)
        gen_page.append(gen_cols)
        notebook.append_page(gen_page, Gtk.Label(label="General"))

        # ── Tab 1: Themes & Appearance (dedicated spacious tab) ──────────
        theme_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(theme_page, f"set_margin_{m}")(16)

        lbl_th = Gtk.Label(label="COLOR THEME PRESETS", xalign=0)
        lbl_th.add_css_class("section-title")
        theme_page.append(lbl_th)

        resolved_th = resolve_theme(cfg)
        self.preset_names = list(PRESET_THEMES.keys()) + ["Custom"]
        current_preset = cfg.get("theme", {}).get("preset", "Xed Cobalt")
        if current_preset not in self.preset_names:
            current_preset = "Xed Cobalt"

        swatch_grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        self._preset_swatches = {}
        self._preset_buttons = {}
        for idx, (p_name, p_cols) in enumerate(PRESET_THEMES.items()):
            btn_p = Gtk.Button()
            btn_p.add_css_class("host-card")
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            sw = Gtk.DrawingArea()
            sw.set_content_width(40)
            sw.set_content_height(26)
            sw.set_draw_func(
                lambda _a, cr, w, h, pn=p_name, pc=p_cols: _draw_theme_swatch(
                    cr, w, h, pc["bg_hex"], pc["accent_hex"],
                    active=(self.preset_names[self.dd_preset.get_selected()] == pn),
                    terminal_style=bool(pc.get("terminal_style", False)),
                )
            )
            lbl_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            lbl_p = Gtk.Label(label=p_name, xalign=0)
            lbl_sub = Gtk.Label(
                label="CRT Mono" if p_cols.get("terminal_style") else p_cols["accent_hex"].upper(),
                xalign=0,
            )
            lbl_sub.add_css_class("muted")
            lbl_box.append(lbl_p)
            lbl_box.append(lbl_sub)
            inner.append(sw)
            inner.append(lbl_box)
            btn_p.set_child(inner)
            btn_p.set_tooltip_text(f"{p_name} ({p_cols['bg_hex']} / {p_cols['accent_hex']})")
            btn_p.connect("clicked", lambda _b, pn=p_name: self._select_preset_by_name(pn))
            swatch_grid.attach(btn_p, idx % 4, idx // 4, 1, 1)
            self._preset_swatches[p_name] = sw
            self._preset_buttons[p_name] = btn_p
        theme_page.append(swatch_grid)

        ctrl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        ctrl_row.add_css_class("host-card")
        ctrl_row.append(Gtk.Label(label="Active Preset:", xalign=0))
        self.dd_preset = Gtk.DropDown.new_from_strings(self.preset_names)
        self.dd_preset.set_selected(self.preset_names.index(current_preset))
        self.dd_preset.connect("notify::selected", self._on_preset_changed)
        ctrl_row.append(self.dd_preset)

        ctrl_row.append(Gtk.Label(label="Background:", xalign=0))
        self.btn_bg = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self._set_btn_hex(self.btn_bg, cfg.get("theme", {}).get("bg_hex", resolved_th["bg_hex"]))
        self.btn_bg.connect("notify::rgba", self._on_color_picked)
        ctrl_row.append(self.btn_bg)

        ctrl_row.append(Gtk.Label(label="Accent:", xalign=0))
        self.btn_acc = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self._set_btn_hex(self.btn_acc, cfg.get("theme", {}).get("accent_hex", resolved_th["accent_hex"]))
        self.btn_acc.connect("notify::rgba", self._on_color_picked)
        ctrl_row.append(self.btn_acc)
        theme_page.append(ctrl_row)

        self.chk_terminal_style = Gtk.CheckButton(
            label="Terminal / Monospace UI style (TUI-inspired sharp borders & monospace font — auto-enabled on Matrix CRT)"
        )
        self.chk_terminal_style.set_active(bool(resolved_th.get("terminal_style", False)))
        self.chk_terminal_style.connect("toggled", lambda *_: self._refresh_theme_preview())
        theme_page.append(self.chk_terminal_style)

        theme_page.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        prev_hdr = Gtk.Label(label="LIVE DASHBOARD PREVIEW", xalign=0)
        prev_hdr.add_css_class("section-title")
        theme_page.append(prev_hdr)

        self.theme_preview = Gtk.DrawingArea(hexpand=True, vexpand=True)
        self.theme_preview.set_content_height(175)
        self.theme_preview.set_draw_func(self._draw_live_preview)
        theme_page.append(self.theme_preview)

        notebook.append_page(theme_page, Gtk.Label(label="Themes"))

        # ── Tab 2: Hosts ─────────────────────────────────────────────────
        hosts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hosts_box.set_margin_top(12)
        hosts_box.set_margin_start(12)
        hosts_box.set_margin_end(12)
        hosts_box.set_margin_bottom(12)

        lbl_hosts_tip = Gtk.Label(
            label=(
                "Tip: Leave Host blank for default local BOINC (31416), or use host:port (e.g. 127.0.0.1:31418). "
                "Enable SSH for remote hardware telemetry and Tunnel for encrypted BOINC RPC over OpenSSH."
            ),
            xalign=0,
            wrap=True,
        )
        lbl_hosts_tip.add_css_class("muted")
        hosts_box.append(lbl_hosts_tip)

        self.lbl_hosts_err = Gtk.Label(label="", xalign=0, wrap=True)
        self.lbl_hosts_err.add_css_class("status-err")
        self.lbl_hosts_err.set_visible(False)
        hosts_box.append(self.lbl_hosts_err)

        scroll_h = Gtk.ScrolledWindow(vexpand=True)
        self.host_rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.host_rows_box.set_margin_end(4)
        scroll_h.set_child(self.host_rows_box)
        hosts_box.append(scroll_h)

        self.host_entries = []
        for h in cfg.get("hosts", []):
            self._add_host_row(
                h.get("name", ""),
                h.get("host") or "",
                h.get("passwd") or "",
                h.get("ssh_user") or "",
                h.get("ssh_port", 22),
                h.get("ssh_enabled", True),
                h.get("ssh_tunnel", False),
                h.get("ssh_jump") or "",
            )

        btn_add_host = Gtk.Button(label="+ Add Host")
        btn_add_host.connect("clicked", lambda *_: self._add_host_row("", "", "", "", 22, True, False, ""))
        hosts_box.append(btn_add_host)
        notebook.append_page(hosts_box, Gtk.Label(label="Hosts"))

        # ── Tab 3: Custom Prefixes ───────────────────────────────────────
        pfx_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        pfx_box.set_margin_top(12)
        pfx_box.set_margin_start(12)
        pfx_box.set_margin_end(12)
        pfx_box.set_margin_bottom(12)

        scroll_p = Gtk.ScrolledWindow(vexpand=True)
        self.pfx_rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroll_p.set_child(self.pfx_rows_box)
        pfx_box.append(scroll_p)

        self.pfx_entries = []
        for k, v in cfg.get("custom_prefixes", {}).items():
            self._add_prefix_row(k, v)

        btn_add_pfx = Gtk.Button(label="+ Add Prefix Override")
        btn_add_pfx.connect("clicked", lambda *_: self._add_prefix_row("", ""))
        pfx_box.append(btn_add_pfx)
        notebook.append_page(pfx_box, Gtk.Label(label="Custom Prefixes"))

        # ── Tab 4: Task Columns ──────────────────────────────────────────
        cols_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(cols_box, f"set_margin_{m}")(16)
        lbl_ct = Gtk.Label(label="OPTIONAL TASK COLUMNS & EFFICIENCY METRICS", xalign=0)
        lbl_ct.add_css_class("section-title")
        cols_box.append(lbl_ct)
        lbl_cd = Gtk.Label(
            label="Toggle additional metric columns in Running Tasks and All Tasks (applied immediately in both GTK 4 and TUI):",
            xalign=0,
            wrap=True,
        )
        lbl_cd.add_css_class("muted")
        cols_box.append(lbl_cd)

        saved_cols = cfg.get("task_columns") or {}
        self.col_checks = {}
        for col_key, col_label, col_desc in config_manager.OPTIONAL_TASK_COLUMNS:
            row_c = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row_c.add_css_class("host-card")
            chk = Gtk.CheckButton(label=col_label, active=bool(saved_cols.get(col_key, False)))
            chk.set_size_request(150, -1)
            desc = Gtk.Label(label=col_desc, xalign=0, hexpand=True, wrap=True)
            desc.add_css_class("muted")
            row_c.append(chk)
            row_c.append(desc)
            cols_box.append(row_c)
            self.col_checks[col_key] = chk

        cols_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        self.chk_hl_eff = Gtk.CheckButton(
            label="Highlight low CPU efficiency (<50% on CPU-only tasks running ≥ 1 min)",
            active=bool(cfg.get("highlight_low_efficiency", True)),
        )
        cols_box.append(self.chk_hl_eff)
        notebook.append_page(cols_box, Gtk.Label(label="Task Columns"))

        if initial_tab in self._TAB_KEYS:
            notebook.set_current_page(self._TAB_KEYS[initial_tab])

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        btn_cancel = Gtk.Button(label="Cancel")
        btn_cancel.connect("clicked", lambda *_: self.close())
        btn_save = Gtk.Button(label="Save & Apply")
        btn_save.add_css_class("suggested-action")
        btn_save.connect("clicked", self._save_and_close)
        btn_bar.append(btn_cancel)
        btn_bar.append(btn_save)
        root.append(btn_bar)

    @staticmethod
    def _set_btn_hex(btn, hex_str):
        rgba = Gdk.RGBA()
        rgba.parse(hex_str)
        btn.set_rgba(rgba)

    @staticmethod
    def _rgba_to_hex(rgba):
        return f"#{int(rgba.red * 255):02x}{int(rgba.green * 255):02x}{int(rgba.blue * 255):02x}"

    def _select_preset_by_name(self, name):
        if name in self.preset_names:
            self.dd_preset.set_selected(self.preset_names.index(name))

    def _refresh_theme_preview(self):
        if hasattr(self, "theme_preview") and self.theme_preview is not None:
            self.theme_preview.queue_draw()
        for sw in getattr(self, "_preset_swatches", {}).values():
            sw.queue_draw()

    def _draw_live_preview(self, _area, cr, w, h):
        preset = self.preset_names[self.dd_preset.get_selected()]
        bg_hex = self._rgba_to_hex(self.btn_bg.get_rgba())
        acc_hex = self._rgba_to_hex(self.btn_acc.get_rgba())
        text_hex = PRESET_THEMES.get(preset, {}).get("text_hex", "#f0f4f8")
        term_style = bool(self.chk_terminal_style.get_active()) if hasattr(self, "chk_terminal_style") else False
        _draw_boinc_theme_preview(cr, w, h, preset, bg_hex, acc_hex, text_hex=text_hex, terminal_style=term_style)

    def _on_preset_changed(self, *_):
        name = self.preset_names[self.dd_preset.get_selected()]
        if name in PRESET_THEMES:
            self._updating_preset = True
            self._set_btn_hex(self.btn_bg, PRESET_THEMES[name]["bg_hex"])
            self._set_btn_hex(self.btn_acc, PRESET_THEMES[name]["accent_hex"])
            if hasattr(self, "chk_terminal_style"):
                self.chk_terminal_style.set_active(bool(PRESET_THEMES[name].get("terminal_style", False)))
            self._updating_preset = False
        self._refresh_theme_preview()

    def _on_color_picked(self, *_):
        if not self._updating_preset:
            self.dd_preset.set_selected(self.preset_names.index("Custom"))
        self._refresh_theme_preview()

    @staticmethod
    def _ssh_mode_label(ssh_enabled, ssh_tunnel, ssh_jump):
        has_jump = bool((ssh_jump or "").strip())
        if ssh_tunnel and has_jump and not ssh_enabled:
            return "Bastion → LAN"
        if ssh_tunnel and has_jump and ssh_enabled:
            return "ProxyJump + Tunnel"
        if ssh_tunnel and ssh_enabled:
            return "SSH + Tunnel"
        if ssh_tunnel:
            return "SSH Tunnel"
        if has_jump:
            return "ProxyJump"
        return "SSH Telemetry"

    def _add_host_row(self, name, host, passwd, ssh_user="", ssh_port=22, ssh_enabled=True, ssh_tunnel=False, ssh_jump=""):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("host-card")

        row_main = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        e_name = Gtk.Entry(placeholder_text="Display Name", text=name, width_chars=13, hexpand=True)
        e_host = Gtk.Entry(placeholder_text="Host[:port] (blank=local)", text=host, width_chars=18, hexpand=True)
        e_host.set_tooltip_text("Hostname or IP, optionally with :port (e.g. 127.0.0.1:31418 for a second BOINC instance)")
        e_pass = Gtk.PasswordEntry(placeholder_text="RPC Password", show_peek_icon=True, hexpand=True)
        e_pass.set_text(passwd or "")
        e_pass.set_tooltip_text("BOINC GUI RPC password (gui_rpc_auth.cfg); leave blank for local auto-detection")
        chk_ssh = Gtk.CheckButton(label="SSH", active=bool(ssh_enabled))
        chk_ssh.set_tooltip_text("Collect remote hardware telemetry via SSH")
        chk_tun = Gtk.CheckButton(label="Tunnel", active=bool(ssh_tunnel))
        chk_tun.set_tooltip_text("Forward BOINC RPC port encrypted through an OpenSSH tunnel")
        btn_del = Gtk.Button(label="✕")
        btn_del.add_css_class("mini-btn")
        btn_del.set_tooltip_text("Remove host")

        for w in (e_name, e_host, e_pass, chk_ssh, chk_tun, btn_del):
            row_main.append(w)
        card.append(row_main)

        row_ssh = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row_ssh.set_margin_start(8)
        lbl_ssh_hdr = Gtk.Label(label="↳ SSH:")
        lbl_ssh_hdr.add_css_class("muted")
        e_user = Gtk.Entry(placeholder_text="SSH User (default: current)", text=ssh_user, width_chars=16, hexpand=True)
        lbl_port = Gtk.Label(label="Port:")
        lbl_port.add_css_class("muted")
        e_port = Gtk.Entry(placeholder_text="22", text=str(ssh_port or 22), width_chars=6)
        e_port.set_max_width_chars(6)
        e_jump = Gtk.Entry(placeholder_text="Jump / Bastion (user@bastion[:port])", text=ssh_jump, width_chars=24, hexpand=True)
        e_jump.set_tooltip_text(
            "Optional SSH Jump/Bastion host (user@bastion[:port]).\n"
            "With SSH checked: ProxyJump (-J) for both tunnel & telemetry.\n"
            "With SSH unchecked + Tunnel checked: forwards bastion -> LAN host:31416 (for Windows LAN hosts without SSH)."
        )
        lbl_mode = Gtk.Label(label=self._ssh_mode_label(ssh_enabled, ssh_tunnel, ssh_jump))
        lbl_mode.add_css_class("host-mode-pill")
        for w in (lbl_ssh_hdr, e_user, lbl_port, e_port, e_jump, lbl_mode):
            row_ssh.append(w)
        card.append(row_ssh)

        def _sync_ssh_row(*_):
            ssh_on = chk_ssh.get_active()
            tun_on = chk_tun.get_active()
            raw_h = e_host.get_text().strip()
            has_remote_host = bool(raw_h) and not ssh_telemetry.is_local_host(raw_h)
            has_ssh_fields = bool(e_user.get_text().strip() or e_jump.get_text().strip())
            visible = (ssh_on or tun_on) and (has_remote_host or tun_on or has_ssh_fields)
            row_ssh.set_visible(visible)
            lbl_mode.set_label(self._ssh_mode_label(ssh_on, tun_on, e_jump.get_text()))

        for sig_obj, sig_name in (
            (chk_ssh, "toggled"),
            (chk_tun, "toggled"),
            (e_host, "changed"),
            (e_jump, "changed"),
        ):
            sig_obj.connect(sig_name, _sync_ssh_row)
        _sync_ssh_row()

        item = (card, e_name, e_host, e_pass, e_user, e_port, e_jump, chk_ssh, chk_tun)
        self.host_entries.append(item)
        btn_del.connect("clicked", lambda *_: self._remove_row(self.host_rows_box, self.host_entries, item))
        self.host_rows_box.append(card)

    def _add_prefix_row(self, prefix, app_name):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        e_pfx = Gtk.Entry(placeholder_text="WU Prefix (e.g. s6m)", text=prefix, hexpand=True)
        e_app = Gtk.Entry(placeholder_text="App Name (e.g. lasievef)", text=app_name, hexpand=True)
        btn_del = Gtk.Button(label="✕")
        item = (row, e_pfx, e_app)
        self.pfx_entries.append(item)
        btn_del.connect("clicked", lambda *_: self._remove_row(self.pfx_rows_box, self.pfx_entries, item))
        for w in (e_pfx, e_app, btn_del):
            row.append(w)
        self.pfx_rows_box.append(row)

    def _remove_row(self, container, registry, item):
        container.remove(item[0])
        if item in registry:
            registry.remove(item)

    def _save_and_close(self, *_):
        self.lbl_hosts_err.set_visible(False)
        new_hosts = []
        for _, e_name, e_host, e_pass, e_user, e_port, e_jump, chk_ssh, chk_tun in self.host_entries:
            n = e_name.get_text().strip()
            h = e_host.get_text().strip() or None
            p = e_pass.get_text().strip() or None
            u = e_user.get_text().strip() or None
            j = e_jump.get_text().strip() or None
            port_raw = e_port.get_text().strip() or "22"
            if not n:
                continue
            try:
                port = ssh_telemetry.validate_ssh_port(port_raw, label=f"SSH port for '{n}'")
                if h and (chk_ssh.get_active() or chk_tun.get_active()) and not ssh_telemetry.is_local_host(h):
                    ssh_telemetry.validate_ssh_host(h, label=f"Host for '{n}'")
                if u:
                    ssh_telemetry.validate_ssh_user(u, label=f"SSH user for '{n}'")
                if j:
                    ssh_telemetry.validate_ssh_jump(j)
            except ValueError as exc:
                self.lbl_hosts_err.set_label(f"⚠ {exc}")
                self.lbl_hosts_err.set_visible(True)
                self.notebook.set_current_page(self._TAB_KEYS["hosts"])
                return

            entry = {
                "name": n, "host": h, "passwd": p,
                "ssh_user": u, "ssh_port": port, "ssh_enabled": chk_ssh.get_active(),
            }
            if chk_tun.get_active():
                entry["ssh_tunnel"] = True
            if j:
                entry["ssh_jump"] = j
            new_hosts.append(entry)
        if not new_hosts:
            new_hosts = [{"name": "Localhost", "host": None, "passwd": None, "ssh_user": None, "ssh_port": 22, "ssh_enabled": True}]

        new_prefixes = {}
        for _, e_pfx, e_app in self.pfx_entries:
            k = e_pfx.get_text().strip()
            v = e_app.get_text().strip()
            if k and v:
                new_prefixes[k] = v

        self.cfg["refresh_seconds"] = int(self.spin_refresh.get_value())
        self.cfg["rpc_timeout_seconds"] = round(float(self.spin_timeout.get_value()), 1)
        self.cfg["message_count"] = int(self.spin_msgs.get_value())
        ui_scale, log_pt = clamp_font_settings(self.spin_ui_scale.get_value(), self.spin_log_font.get_value())
        self.cfg["ui_font_scale"] = ui_scale
        self.cfg["log_font_size"] = log_pt
        self.cfg["remember_window_size"] = self.chk_win_size.get_active()
        self.cfg["tray_enabled"] = self.chk_tray.get_active()
        self.cfg["minimize_to_tray"] = self.chk_min_tray.get_active()
        self.cfg["notify_notices"] = self.chk_notify_notices.get_active()
        self.cfg["notify_task_errors"] = self.chk_notify_errs.get_active()
        self.cfg["notify_host_offline"] = self.chk_notify_offline.get_active()
        self.cfg["notify_high_temp"] = self.chk_notify_temp.get_active()
        self.cfg["temp_alert_cpu_c"] = int(self.spin_temp_cpu.get_value())
        self.cfg["temp_alert_gpu_c"] = int(self.spin_temp_gpu.get_value())
        self.cfg["check_updates"] = self.chk_check_updates.get_active()
        self.cfg["history_enabled"] = self.chk_history.get_active()
        h_days, h_max = task_history.clamp_history_settings(
            self.spin_hist_days.get_value(), self.spin_hist_max.get_value()
        )
        self.cfg["history_retention_days"] = h_days
        self.cfg["history_max_entries"] = h_max
        self.cfg["theme"]["preset"] = self.preset_names[self.dd_preset.get_selected()]
        self.cfg["theme"]["bg_hex"] = self._rgba_to_hex(self.btn_bg.get_rgba())
        self.cfg["theme"]["accent_hex"] = self._rgba_to_hex(self.btn_acc.get_rgba())
        self.cfg["theme"]["terminal_style"] = self.chk_terminal_style.get_active()
        self.cfg["hosts"] = new_hosts
        self.cfg["custom_prefixes"] = new_prefixes
        self.cfg["task_columns"] = {k: chk.get_active() for k, chk in self.col_checks.items()}
        self.cfg["highlight_low_efficiency"] = self.chk_hl_eff.get_active()

        config_manager.save_config(self.cfg)
        self.on_saved(self.cfg)
        self.close()
