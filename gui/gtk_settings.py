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
    scale_dialog_size,
    style_dialog_window,
)

class SettingsDialog(Gtk.Window):
    _TAB_KEYS = {
        "general": 0,
        "hosts": 1,
        "prefixes": 2,
        "task_columns": 3,
    }

    def __init__(self, parent, cfg, on_saved, initial_tab=None):
        super().__init__(title="BOINC Monitor Settings", transient_for=parent, modal=True)
        self.set_default_size(*scale_dialog_size(cfg, 900, 580))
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

        gen_cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        for m in ("top", "bottom", "start", "end"):
            getattr(gen_cols, f"set_margin_{m}")(16)

        left_grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        left_hdr = Gtk.Label(label="POLLING & APPEARANCE", xalign=0)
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

        left_grid.attach(Gtk.Label(label="Color Theme Preset:", xalign=0), 0, 4, 1, 1)
        self.preset_names = list(PRESET_THEMES.keys()) + ["Custom"]
        self.dd_preset = Gtk.DropDown.new_from_strings(self.preset_names)
        current_preset = cfg.get("theme", {}).get("preset", "Xed Cobalt")
        if current_preset not in self.preset_names:
            current_preset = "Xed Cobalt"
        self.dd_preset.set_selected(self.preset_names.index(current_preset))
        self.dd_preset.connect("notify::selected", self._on_preset_changed)
        left_grid.attach(self.dd_preset, 1, 4, 1, 1)

        left_grid.attach(Gtk.Label(label="Background Color:", xalign=0), 0, 5, 1, 1)
        self.btn_bg = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self._set_btn_hex(self.btn_bg, cfg.get("theme", {}).get("bg_hex", "#001b33"))
        self.btn_bg.connect("notify::rgba", self._on_color_picked)
        left_grid.attach(self.btn_bg, 1, 5, 1, 1)

        left_grid.attach(Gtk.Label(label="Accent Color:", xalign=0), 0, 6, 1, 1)
        self.btn_acc = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self._set_btn_hex(self.btn_acc, cfg.get("theme", {}).get("accent_hex", "#00d7ff"))
        self.btn_acc.connect("notify::rgba", self._on_color_picked)
        left_grid.attach(self.btn_acc, 1, 6, 1, 1)

        ui_scale, log_pt = clamp_font_settings(
            cfg.get("ui_font_scale", DEFAULT_UI_FONT_SCALE),
            cfg.get("log_font_size", DEFAULT_LOG_FONT_SIZE),
        )
        left_grid.attach(Gtk.Label(label="UI Font Scale (%):", xalign=0), 0, 7, 1, 1)
        self.spin_ui_scale = Gtk.SpinButton.new_with_range(MIN_UI_FONT_SCALE, MAX_UI_FONT_SCALE, 5)
        self.spin_ui_scale.set_value(ui_scale)
        self.spin_ui_scale.set_tooltip_text("Scale overall UI font size (80% – 200%, helpful on 4K / HiDPI displays)")
        left_grid.attach(self.spin_ui_scale, 1, 7, 1, 1)

        left_grid.attach(Gtk.Label(label="Event Log Font Size (pt):", xalign=0), 0, 8, 1, 1)
        self.spin_log_font = Gtk.SpinButton.new_with_range(MIN_LOG_FONT_SIZE, MAX_LOG_FONT_SIZE, 1)
        self.spin_log_font.set_value(log_pt)
        self.spin_log_font.set_tooltip_text("Monospace font size in pt for Event Log and Raw XML views (8 – 24 pt)")
        left_grid.attach(self.spin_log_font, 1, 8, 1, 1)

        right_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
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
        notebook.append_page(gen_cols, Gtk.Label(label="General & Theme"))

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

    def _on_preset_changed(self, *_):
        name = self.preset_names[self.dd_preset.get_selected()]
        if name in PRESET_THEMES:
            self._updating_preset = True
            self._set_btn_hex(self.btn_bg, PRESET_THEMES[name]["bg_hex"])
            self._set_btn_hex(self.btn_acc, PRESET_THEMES[name]["accent_hex"])
            self._updating_preset = False

    def _on_color_picked(self, *_):
        if not self._updating_preset:
            self.dd_preset.set_selected(self.preset_names.index("Custom"))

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
                self.notebook.set_current_page(1)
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
        self.cfg["hosts"] = new_hosts
        self.cfg["custom_prefixes"] = new_prefixes
        self.cfg["task_columns"] = {k: chk.get_active() for k, chk in self.col_checks.items()}
        self.cfg["highlight_low_efficiency"] = self.chk_hl_eff.get_active()

        config_manager.save_config(self.cfg)
        self.on_saved(self.cfg)
        self.close()

