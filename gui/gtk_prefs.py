import threading
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk
from core import boinc_actions, boinc_prefs, boinc_proxy
from gui.gtk_theme import scale_dialog_size, style_dialog_window

class ComputingPrefsDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, on_done):
        title = f"Computing Preferences — {active_host.get('name', 'Host')}"
        sw, sh = scale_dialog_size(parent, 680, 560)
        super().__init__(title=title, transient_for=parent, modal=True, default_width=sw, default_height=sh)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.active_host = active_host
        self.data_dir = data_dir
        self.on_done = on_done
        self._widgets = {}
        self._hour_widgets = {}
        self._day_widgets = {}

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(14)
        self.set_child(root)

        self.lbl_status = Gtk.Label(label="Loading current preferences...", xalign=0)
        self.lbl_status.add_css_class("muted")
        root.append(self.lbl_status)

        nb = Gtk.Notebook(vexpand=True)
        root.append(nb)

        # Tab 1: Computing (CPU & Activity)
        g_cpu = self._make_grid()
        self._add_spin(g_cpu, 0, "Use at most % of the CPUs:", "max_ncpus_pct", 1.0, 100.0, 1.0, 0)
        self._add_spin(g_cpu, 1, "Use at most % of CPU time:", "cpu_usage_limit", 1.0, 100.0, 1.0, 0)
        self._add_spin(g_cpu, 2, "Suspend when non-BOINC CPU > % (0=off):", "suspend_cpu_usage", 0.0, 100.0, 1.0, 0)
        self._add_spin(g_cpu, 3, "Idle time before running when in use (min):", "idle_time_to_run", 0.5, 1440.0, 0.5, 1)
        self._add_spin(g_cpu, 4, "Switch between tasks every (minutes):", "cpu_scheduling_period_minutes", 1.0, 1440.0, 5.0, 0)
        self._add_spin(g_cpu, 5, "Request checkpoint at most every (sec):", "disk_interval", 1.0, 3600.0, 10.0, 0)
        self._add_check(g_cpu, 6, "Compute while on batteries", "run_on_batteries")
        self._add_check(g_cpu, 7, "Compute while computer is in use", "run_if_user_active")
        self._add_check(g_cpu, 8, "Use GPU while computer is in use", "run_gpu_if_user_active")
        self._add_check(g_cpu, 9, "Leave non-GPU tasks in memory while suspended", "leave_apps_in_memory")
        sc_cpu = Gtk.ScrolledWindow(vexpand=True)
        sc_cpu.set_child(g_cpu)
        nb.append_page(sc_cpu, Gtk.Label(label="Computing"))

        # Tab 2: Memory & Disk
        g_mem = self._make_grid()
        self._add_spin(g_mem, 0, "RAM: when in use, use at most %:", "ram_max_used_busy_pct", 5.0, 100.0, 1.0, 0)
        self._add_spin(g_mem, 1, "RAM: when idle, use at most %:", "ram_max_used_idle_pct", 5.0, 100.0, 1.0, 0)
        self._add_spin(g_mem, 2, "Page / swap file: use at most %:", "vm_max_used_pct", 0.0, 100.0, 5.0, 0)
        self._add_spin(g_mem, 3, "Disk: leave at least GB free:", "disk_min_free_gb", 0.1, 1000.0, 0.5, 1)
        self._add_spin(g_mem, 4, "Disk: use no more than % of total:", "disk_max_used_pct", 5.0, 100.0, 1.0, 0)
        self._add_spin(g_mem, 5, "Disk: use no more than GB (0=unlimited):", "disk_max_used_gb", 0.0, 100000.0, 1.0, 1)
        nb.append_page(g_mem, Gtk.Label(label="Memory & Disk"))

        # Tab 3: Network & Work Buffer
        g_net = self._make_grid()
        self._add_spin(g_net, 0, "Max download rate KB/s (0=unlimited):", "max_kbps_down", 0.0, 1000000.0, 50.0, 0)
        self._add_spin(g_net, 1, "Max upload rate KB/s (0=unlimited):", "max_kbps_up", 0.0, 1000000.0, 50.0, 0)
        self._add_spin(g_net, 2, "Store at least days of work:", "work_buf_min_days", 0.0, 10.0, 0.1, 2)
        self._add_spin(g_net, 3, "Store up to additional days of work:", "work_buf_additional_days", 0.0, 10.0, 0.1, 2)
        self._add_spin(g_net, 4, "Daily transfer limit MB (0=unlimited):", "daily_xfer_limit_mb", 0.0, 1000000.0, 50.0, 0)
        self._add_spin(g_net, 5, "Daily transfer period (days, 0=off):", "daily_xfer_period_days", 0.0, 365.0, 1.0, 0)
        nb.append_page(g_net, Gtk.Label(label="Network & Buffer"))

        # Tab 4: Daily Schedules
        sched_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(sched_box, f"set_margin_{m}")(14)

        lbl_hint = Gtk.Label(
            label="Format: HH:MM (e.g. 22:00 to 07:00). Equal start & end = no restriction (24h).",
            xalign=0,
            wrap=True,
        )
        lbl_hint.add_css_class("muted")
        sched_box.append(lbl_hint)

        g_def = Gtk.Grid(column_spacing=10, row_spacing=8)
        self._add_hour_pair(g_def, 0, "Compute every day between:", "start_hour", "end_hour")
        self._add_hour_pair(g_def, 1, "Network every day between:", "net_start_hour", "net_end_hour")
        sched_box.append(g_def)

        sched_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        lbl_dow = Gtk.Label(label="DAY-OF-WEEK OVERRIDES", xalign=0)
        lbl_dow.add_css_class("section-title")
        sched_box.append(lbl_dow)

        g_days = Gtk.Grid(column_spacing=8, row_spacing=6)
        for col, title_txt in enumerate(("Day", "Compute Start", "Compute End", "Net Start", "Net End")):
            lh = Gtk.Label(label=title_txt, xalign=0)
            lh.add_css_class("muted")
            g_days.attach(lh, col, 0, 1, 1)

        for dow, d_name in enumerate(boinc_prefs.DAY_NAMES):
            chk = Gtk.CheckButton(label=d_name)
            entries = {}
            for col_i, hk in enumerate(("start_hour", "end_hour", "net_start_hour", "net_end_hour"), 1):
                ent = Gtk.Entry(text="00:00", width_chars=6, max_width_chars=6, sensitive=False)
                g_days.attach(ent, col_i, dow + 1, 1, 1)
                entries[hk] = ent

            def _bind_toggle(chk_btn, ent_map):
                chk_btn.connect(
                    "toggled",
                    lambda b: [e.set_sensitive(b.get_active()) for e in ent_map.values()],
                )

            _bind_toggle(chk, entries)
            g_days.attach(chk, 0, dow + 1, 1, 1)
            self._day_widgets[dow] = (chk, entries)

        sc_days = Gtk.ScrolledWindow(vexpand=True)
        sc_days.set_child(g_days)
        sched_box.append(sc_days)
        nb.append_page(sched_box, Gtk.Label(label="Daily Schedules"))

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_reload = Gtk.Button(label="↻ Reload Disk Prefs")
        self.btn_reload.set_tooltip_text("Ask BOINC daemon to re-read global_prefs_override.xml without overwriting")
        self.btn_reload.connect("clicked", self._reload_only)
        self.btn_clear = Gtk.Button(label="Clear Overrides")
        self.btn_clear.set_tooltip_text("Remove local override file and use web preferences")
        self.btn_clear.connect("clicked", lambda *_: self._submit(clear=True))
        spacer = Gtk.Box(hexpand=True)
        btn_cancel = Gtk.Button(label="Cancel")
        btn_cancel.connect("clicked", lambda *_: self.close())
        self.btn_save = Gtk.Button(label="Save & Apply")
        self.btn_save.add_css_class("suggested-action")
        self.btn_save.connect("clicked", lambda *_: self._submit(clear=False))

        for w in (self.btn_reload, self.btn_clear, spacer, btn_cancel, self.btn_save):
            bar.append(w)
        root.append(bar)

        self._load_async()

    def _make_grid(self):
        g = Gtk.Grid(column_spacing=16, row_spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(g, f"set_margin_{m}")(16)
        return g

    def _add_spin(self, grid, row, label, key, lo, hi, step, digits):
        grid.attach(Gtk.Label(label=label, xalign=0, hexpand=True), 0, row, 1, 1)
        sb = Gtk.SpinButton.new_with_range(lo, hi, step)
        sb.set_digits(digits)
        sb.set_value(float(boinc_prefs.DEFAULT_PREFS[key]))
        grid.attach(sb, 1, row, 1, 1)
        self._widgets[key] = sb

    def _add_check(self, grid, row, label, key):
        chk = Gtk.CheckButton(label=label, active=bool(boinc_prefs.DEFAULT_PREFS[key]))
        grid.attach(chk, 0, row, 2, 1)
        self._widgets[key] = chk

    def _add_hour_pair(self, grid, row, label, start_key, end_key):
        grid.attach(Gtk.Label(label=label, xalign=0, hexpand=True), 0, row, 1, 1)
        e_start = Gtk.Entry(text="00:00", width_chars=6, max_width_chars=6)
        e_end = Gtk.Entry(text="00:00", width_chars=6, max_width_chars=6)
        grid.attach(e_start, 1, row, 1, 1)
        grid.attach(Gtk.Label(label="and"), 2, row, 1, 1)
        grid.attach(e_end, 3, row, 1, 1)
        self._hour_widgets[start_key] = e_start
        self._hour_widgets[end_key] = e_end

    def _load_async(self):
        def worker():
            prefs, has_ov, err = boinc_prefs.load_computing_prefs(self.active_host, cwd=self.data_dir)
            GLib.idle_add(self._on_loaded, prefs, has_ov, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded(self, prefs, has_ov, err):
        if err:
            self.lbl_status.set_text(f"Note: {err}")
            self.lbl_status.add_css_class("status-warn")
        elif has_ov:
            self.lbl_status.set_text("Active: Local override file (global_prefs_override.xml)")
            self.lbl_status.add_css_class("status-ok")
        else:
            self.lbl_status.set_text("No local override file active (showing defaults)")

        for k, w in self._widgets.items():
            if isinstance(w, Gtk.CheckButton):
                w.set_active(bool(prefs.get(k)))
            else:
                w.set_value(float(prefs.get(k, 0.0)))

        for hk, ent in self._hour_widgets.items():
            ent.set_text(boinc_prefs.fmt_hour(prefs.get(hk, 0.0)))

        day_prefs = prefs.get("day_prefs") or {}
        for dow, (chk, entries) in self._day_widgets.items():
            d_entry = day_prefs.get(dow)
            active = isinstance(d_entry, dict)
            chk.set_active(active)
            for hk, ent in entries.items():
                ent.set_sensitive(active)
                ent.set_text(boinc_prefs.fmt_hour(d_entry.get(hk, 0.0)) if active else "00:00")
        return False

    def _submit(self, clear=False):
        vals = {}
        for k, w in self._widgets.items():
            vals[k] = w.get_active() if isinstance(w, Gtk.CheckButton) else w.get_value()

        if not clear:
            try:
                for hk, ent in self._hour_widgets.items():
                    vals[hk] = boinc_prefs.parse_hour(ent.get_text())
                day_prefs = {}
                for dow, (chk, entries) in self._day_widgets.items():
                    if chk.get_active():
                        day_prefs[dow] = {
                            hk: boinc_prefs.parse_hour(ent.get_text())
                            for hk, ent in entries.items()
                        }
                vals["day_prefs"] = day_prefs
            except ValueError as e:
                self.lbl_status.remove_css_class("status-ok")
                self.lbl_status.remove_css_class("muted")
                self.lbl_status.add_css_class("status-err")
                self.lbl_status.set_text(f"Schedule format error: {e} (use HH:MM, e.g. 22:00)")
                return

        self.btn_save.set_sensitive(False)
        self.btn_clear.set_sensitive(False)
        self.btn_reload.set_sensitive(False)

        def worker():
            ok, msg = boinc_prefs.save_computing_prefs(vals, self.active_host, cwd=self.data_dir, clear=clear)
            GLib.idle_add(self._on_saved, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _reload_only(self, *_):
        self.btn_save.set_sensitive(False)
        self.btn_clear.set_sensitive(False)
        self.btn_reload.set_sensitive(False)
        h_addr, h_pass = self.active_host.get("host"), self.active_host.get("passwd")

        def worker():
            ok, msg = boinc_actions.reload_prefs(cwd=self.data_dir, host=h_addr, passwd=h_pass)
            GLib.idle_add(self._on_saved, ok, "Reloaded local computing preferences" if ok else msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_saved(self, ok, msg):
        self.on_done(ok, msg)
        self.close()
        return False


class ProxySettingsDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, on_done):
        title = f"Proxy Settings — {active_host.get('name', 'Host')}"
        sw, sh = scale_dialog_size(parent, 600, 500)
        super().__init__(title=title, transient_for=parent, modal=True, default_width=sw, default_height=sh)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.active_host = active_host
        self.data_dir = data_dir
        self.on_done = on_done

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(14)
        self.set_child(root)

        self.lbl_status = Gtk.Label(label="Loading proxy settings...", xalign=0, wrap=True)
        self.lbl_status.add_css_class("muted")
        root.append(self.lbl_status)

        nb = Gtk.Notebook(vexpand=True)
        root.append(nb)

        # Tab 1: HTTP Proxy
        g_http = self._make_grid()
        self.chk_http = Gtk.CheckButton(label="Connect via HTTP proxy server")
        self.chk_http.connect("toggled", lambda *_: self._sync_sensitivity())
        g_http.attach(self.chk_http, 0, 0, 2, 1)

        self.e_http_host = Gtk.Entry(placeholder_text="proxy.example.com", hexpand=True)
        self.sb_http_port = Gtk.SpinButton.new_with_range(1, 65535, 1)
        self.sb_http_port.set_digits(0)
        self.sb_http_port.set_value(8080)
        self.chk_http_auth = Gtk.CheckButton(label="Require HTTP proxy authentication")
        self.chk_http_auth.connect("toggled", lambda *_: self._sync_sensitivity())
        self.e_http_user = Gtk.Entry(hexpand=True)
        self.e_http_pass, self.http_pass_row = self._make_secret_row()

        g_http.attach(Gtk.Label(label="HTTP Server:", xalign=0), 0, 1, 1, 1)
        g_http.attach(self.e_http_host, 1, 1, 1, 1)
        g_http.attach(Gtk.Label(label="Port:", xalign=0), 0, 2, 1, 1)
        g_http.attach(self.sb_http_port, 1, 2, 1, 1)
        g_http.attach(self.chk_http_auth, 0, 3, 2, 1)
        g_http.attach(Gtk.Label(label="Username:", xalign=0), 0, 4, 1, 1)
        g_http.attach(self.e_http_user, 1, 4, 1, 1)
        g_http.attach(Gtk.Label(label="Password:", xalign=0), 0, 5, 1, 1)
        g_http.attach(self.http_pass_row, 1, 5, 1, 1)
        nb.append_page(g_http, Gtk.Label(label="HTTP Proxy"))

        # Tab 2: SOCKS Proxy
        g_socks = self._make_grid()
        self.chk_socks = Gtk.CheckButton(label="Connect via SOCKS proxy server")
        self.chk_socks.connect("toggled", lambda *_: self._sync_sensitivity())
        g_socks.attach(self.chk_socks, 0, 0, 2, 1)

        self.dd_socks_ver = Gtk.DropDown.new_from_strings(["SOCKS 5", "SOCKS 4"])
        self.dd_socks_ver.connect("notify::selected", lambda *_: self._sync_sensitivity())
        self.e_socks_host = Gtk.Entry(placeholder_text="socks.example.com", hexpand=True)
        self.sb_socks_port = Gtk.SpinButton.new_with_range(1, 65535, 1)
        self.sb_socks_port.set_digits(0)
        self.sb_socks_port.set_value(1080)
        self.e_socks_user = Gtk.Entry(placeholder_text="Optional (SOCKS 5 only)", hexpand=True)
        self.e_socks_pass, self.socks_pass_row = self._make_secret_row()

        g_socks.attach(Gtk.Label(label="SOCKS Version:", xalign=0), 0, 1, 1, 1)
        g_socks.attach(self.dd_socks_ver, 1, 1, 1, 1)
        g_socks.attach(Gtk.Label(label="SOCKS Server:", xalign=0), 0, 2, 1, 1)
        g_socks.attach(self.e_socks_host, 1, 2, 1, 1)
        g_socks.attach(Gtk.Label(label="Port:", xalign=0), 0, 3, 1, 1)
        g_socks.attach(self.sb_socks_port, 1, 3, 1, 1)
        g_socks.attach(Gtk.Label(label="SOCKS5 Username:", xalign=0), 0, 4, 1, 1)
        g_socks.attach(self.e_socks_user, 1, 4, 1, 1)
        g_socks.attach(Gtk.Label(label="SOCKS5 Password:", xalign=0), 0, 5, 1, 1)
        g_socks.attach(self.socks_pass_row, 1, 5, 1, 1)
        nb.append_page(g_socks, Gtk.Label(label="SOCKS Proxy"))

        # Tab 3: Exclusions
        excl_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(excl_box, f"set_margin_{m}")(16)
        lbl_np = Gtk.Label(
            label="Do not use proxy for these hosts or domains (comma-separated, e.g. localhost, 127.0.0.1, .local):",
            xalign=0,
            wrap=True,
        )
        lbl_np.add_css_class("muted")
        self.e_no_proxy = Gtk.Entry(placeholder_text="localhost,127.0.0.1,.local", hexpand=True)
        excl_box.append(lbl_np)
        excl_box.append(self.e_no_proxy)
        nb.append_page(excl_box, Gtk.Label(label="No Proxy"))

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_disable = Gtk.Button(label="Disable All Proxies")
        self.btn_disable.connect("clicked", self._disable_all)
        spacer = Gtk.Box(hexpand=True)
        btn_cancel = Gtk.Button(label="Cancel")
        btn_cancel.connect("clicked", lambda *_: self.close())
        self.btn_save = Gtk.Button(label="Save & Apply")
        self.btn_save.add_css_class("suggested-action")
        self.btn_save.connect("clicked", self._submit)
        for w in (self.btn_disable, spacer, btn_cancel, self.btn_save):
            bar.append(w)
        root.append(bar)

        self._sync_sensitivity()
        self._load_async()

    def _make_grid(self):
        g = Gtk.Grid(column_spacing=14, row_spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(g, f"set_margin_{m}")(16)
        return g

    def _make_secret_row(self):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ent = Gtk.Entry(visibility=False, hexpand=True)
        chk = Gtk.CheckButton(label="Show")
        chk.connect("toggled", lambda b: ent.set_visibility(b.get_active()))
        row.append(ent)
        row.append(chk)
        return ent, row

    def _sync_sensitivity(self):
        h_on = self.chk_http.get_active()
        for w in (self.e_http_host, self.sb_http_port, self.chk_http_auth):
            w.set_sensitive(h_on)
        ha_on = h_on and self.chk_http_auth.get_active()
        self.e_http_user.set_sensitive(ha_on)
        self.http_pass_row.set_sensitive(ha_on)

        s_on = self.chk_socks.get_active()
        for w in (self.dd_socks_ver, self.e_socks_host, self.sb_socks_port):
            w.set_sensitive(s_on)
        s5_on = s_on and self.dd_socks_ver.get_selected() == 0
        self.e_socks_user.set_sensitive(s5_on)
        self.socks_pass_row.set_sensitive(s5_on)

    def _load_async(self):
        def worker():
            cfg, err = boinc_proxy.load_proxy_settings(self.active_host, cwd=self.data_dir)
            GLib.idle_add(self._on_loaded, cfg, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded(self, cfg, err):
        if err:
            self.lbl_status.set_text(f"Note: {err}")
            self.lbl_status.add_css_class("status-warn")
        else:
            active_parts = []
            if cfg.get("use_http_proxy"):
                active_parts.append(f"HTTP ({cfg.get('http_server_name')}:{cfg.get('http_server_port')})")
            if cfg.get("use_socks_proxy"):
                active_parts.append(f"SOCKS{cfg.get('socks_version', 5)} ({cfg.get('socks_server_name')}:{cfg.get('socks_server_port')})")
            if active_parts:
                self.lbl_status.set_text("Active: " + " + ".join(active_parts))
                self.lbl_status.add_css_class("status-ok")
            else:
                self.lbl_status.set_text("Direct connection (no proxy enabled)")

        self.chk_http.set_active(bool(cfg.get("use_http_proxy")))
        self.e_http_host.set_text(str(cfg.get("http_server_name", "")))
        self.sb_http_port.set_value(int(cfg.get("http_server_port", 8080)))
        self.chk_http_auth.set_active(bool(cfg.get("use_http_auth")))
        self.e_http_user.set_text(str(cfg.get("http_user_name", "")))
        self.e_http_pass.set_text(str(cfg.get("http_user_passwd", "")))

        self.chk_socks.set_active(bool(cfg.get("use_socks_proxy")))
        self.dd_socks_ver.set_selected(1 if int(cfg.get("socks_version", 5)) == 4 else 0)
        self.e_socks_host.set_text(str(cfg.get("socks_server_name", "")))
        self.sb_socks_port.set_value(int(cfg.get("socks_server_port", 1080)))
        self.e_socks_user.set_text(str(cfg.get("socks5_user_name", "")))
        self.e_socks_pass.set_text(str(cfg.get("socks5_user_passwd", "")))

        self.e_no_proxy.set_text(str(cfg.get("no_proxy", "")))
        self._sync_sensitivity()
        return False

    def _collect(self):
        return {
            "use_http_proxy": self.chk_http.get_active(),
            "http_server_name": self.e_http_host.get_text().strip(),
            "http_server_port": int(self.sb_http_port.get_value()),
            "use_http_auth": self.chk_http_auth.get_active(),
            "http_user_name": self.e_http_user.get_text().strip(),
            "http_user_passwd": self.e_http_pass.get_text(),
            "use_socks_proxy": self.chk_socks.get_active(),
            "socks_version": 4 if self.dd_socks_ver.get_selected() == 1 else 5,
            "socks_server_name": self.e_socks_host.get_text().strip(),
            "socks_server_port": int(self.sb_socks_port.get_value()),
            "socks5_user_name": self.e_socks_user.get_text().strip(),
            "socks5_user_passwd": self.e_socks_pass.get_text(),
            "no_proxy": self.e_no_proxy.get_text().strip(),
        }

    def _disable_all(self, *_):
        self.chk_http.set_active(False)
        self.chk_socks.set_active(False)
        self._submit()

    def _submit(self, *_):
        vals = self._collect()
        self.btn_save.set_sensitive(False)
        self.btn_disable.set_sensitive(False)

        def worker():
            ok, msg = boinc_proxy.save_proxy_settings(vals, self.active_host, cwd=self.data_dir)
            GLib.idle_add(self._on_saved, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_saved(self, ok, msg):
        self.on_done(ok, msg)
        self.close()
        return False

