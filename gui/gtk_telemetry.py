import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango
from core.boinc_rpc import (
    LOG_FILTER_LABELS,
    LOG_FILTER_MODES,
    default_log_export_path,
    export_messages_to_file,
    filter_messages,
    format_messages_text,
    resolve_message_severity,
    severity_badge,
)
from core.ssh_telemetry import format_cores_threads
from gui.gtk_theme import clear_box, get_project_hex

class TelemetryPanel(Gtk.Box):
    def __init__(self, on_ssh_unlock=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("card-box")
        self._widgets = {}
        self._on_ssh_unlock = on_ssh_unlock

        lbl_s = Gtk.Label(label="SYSTEM & GPU TELEMETRY", xalign=0)
        lbl_s.add_css_class("section-title")
        self.append(lbl_s)

        self.container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.append(self.container)

    def reset(self):
        self._widgets.clear()

    def update(self, hw, active_host):
        err = hw.get("ssh_error") if isinstance(hw, dict) else "SSH telemetry disabled"
        if hw is None or err:
            reason = "Authentication required" if err == "auth_required" else err
            sig = ("err", active_host.get("host"), active_host.get("ssh_user"), active_host.get("ssh_port"), reason)
            self._current_host = active_host
            if self._widgets.get("mode") != sig:
                self._widgets = {"mode": sig}
                clear_box(self.container)
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                row.append(
                    Gtk.Label(
                        label=f"◈ Remote Host ({active_host.get('host')}) — {reason}",
                        xalign=0,
                    )
                )
                if err == "auth_required" and self._on_ssh_unlock is not None:
                    btn = Gtk.Button(label="🔑 Enter SSH Password / Passphrase")
                    btn.connect("clicked", lambda *_: self._on_ssh_unlock(self._current_host))
                    row.append(btn)
                self.container.append(row)
            return

        gpu_count = len(hw.get("gpus", []))
        if self._widgets.get("mode") != "local" or self._widgets.get("gpu_count") != gpu_count:
            clear_box(self.container)
            sys_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
            p_cpu = Gtk.ProgressBar(show_text=True)
            p_cpu.set_size_request(180, -1)
            p_mem = Gtk.ProgressBar(show_text=True)
            p_mem.set_size_request(240, -1)
            lbl_temp = Gtk.Label()
            lbl_freq = Gtk.Label()
            lbl_cores = Gtk.Label(xalign=0)
            lbl_up = Gtk.Label(xalign=1, hexpand=True)
            lbl_up.add_css_class("muted")
            for w in (p_cpu, p_mem, lbl_temp, lbl_freq, lbl_cores, lbl_up):
                sys_row.append(w)
            self.container.append(sys_row)

            gpu_rows = []
            for _ in range(gpu_count):
                g_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
                p_gb = Gtk.ProgressBar(show_text=True)
                p_gb.set_size_request(180, -1)
                p_gv = Gtk.ProgressBar(show_text=True)
                p_gv.set_size_request(240, -1)
                lbl_gt = Gtk.Label()
                lbl_pwr = Gtk.Label()
                lbl_fan = Gtk.Label()
                lbl_clk = Gtk.Label()
                lbl_gname = Gtk.Label(xalign=1, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
                lbl_gname.add_css_class("muted")
                for w in (p_gb, p_gv, lbl_gt, lbl_pwr, lbl_fan, lbl_clk, lbl_gname):
                    g_row.append(w)
                self.container.append(g_row)
                gpu_rows.append((p_gb, p_gv, lbl_gt, lbl_pwr, lbl_fan, lbl_clk, lbl_gname))

            self._widgets = {
                "mode": "local",
                "gpu_count": gpu_count,
                "cpu": p_cpu,
                "mem": p_mem,
                "temp": lbl_temp,
                "freq": lbl_freq,
                "cores": lbl_cores,
                "up": lbl_up,
                "gpus": gpu_rows,
            }

        def _set_temp_style(lbl, temp_val, warn_c, crit_c):
            for cls in ("status-ok", "status-warn", "status-err", "muted"):
                lbl.remove_css_class(cls)
            if temp_val is None:
                lbl.add_css_class("muted")
            elif temp_val >= crit_c:
                lbl.add_css_class("status-err")
            elif temp_val >= warn_c:
                lbl.add_css_class("status-warn")
            else:
                lbl.add_css_class("status-ok")

        cpu_pct = hw["cpu_pct"] or 0.0
        self._widgets["cpu"].set_fraction(cpu_pct / 100.0)
        self._widgets["cpu"].set_text(f"CPU {cpu_pct:.1f}%")

        mem_pct = hw["mem_pct"] or 0.0
        self._widgets["mem"].set_fraction(mem_pct / 100.0)
        self._widgets["mem"].set_text(f"RAM {mem_pct:.1f}% ({hw['mem_used_gb']:.1f}/{hw['mem_total_gb']:.1f}GB)")

        c_temp = hw.get("cpu_temp")
        self._widgets["temp"].set_text(f"CPU Temp: {c_temp:.1f}°C" if c_temp is not None else "CPU Temp: N/A")
        _set_temp_style(self._widgets["temp"], c_temp, 70.0, 85.0)

        c_freq = hw.get("cpu_freq_ghz")
        self._widgets["freq"].set_text(f"Freq: {c_freq:.2f} GHz" if c_freq is not None else "")
        self._widgets["freq"].set_visible(c_freq is not None)

        ct_str = format_cores_threads(hw.get("cpu_cores"), hw.get("cpu_threads"))
        self._widgets["cores"].set_text(f"Cores: {ct_str}" if ct_str else "")
        self._widgets["cores"].set_visible(bool(ct_str))
        load_str = hw.get("load_str")
        self._widgets["cores"].set_tooltip_text(
            f"Load Avg (1/5/15m): {load_str}" if load_str and load_str != "N/A" else None
        )

        up_str = hw.get("uptime_str")
        self._widgets["up"].set_text(f"Up: {up_str}" if up_str else "")
        self._widgets["up"].set_visible(bool(up_str))

        for g, (p_gb, p_gv, lbl_gt, lbl_pwr, lbl_fan, lbl_clk, lbl_gname) in zip(hw.get("gpus", []), self._widgets["gpus"]):
            busy = g["busy"] or 0.0
            p_gb.set_fraction(busy / 100.0)
            p_gb.set_text(f"{g['vendor']} GPU {busy:.1f}%")
            g_model = (g.get("name") or "").strip()
            p_gb.set_tooltip_text(g_model or f"{g['vendor']} GPU")

            v_used, v_tot = g["vram_used_gb"] or 0.0, g["vram_total_gb"] or 0.0
            v_pct = (v_used / v_tot * 100.0) if v_tot > 0 else 0.0
            p_gv.set_fraction(v_pct / 100.0)
            p_gv.set_text(f"VRAM {v_pct:.1f}% ({v_used:.1f}/{v_tot:.1f}GB)")

            g_temp = g.get("temp")
            lbl_gt.set_text(f"GPU Temp: {g_temp:.1f}°C" if g_temp is not None else "GPU Temp: N/A")
            _set_temp_style(lbl_gt, g_temp, 75.0, 90.0)

            pwr_txt = f"Power: {g['power_w']:.1f}W" if g["power_w"] is not None else "Power: N/A"
            if g.get("power_cap_w"):
                pwr_txt += f" / {g['power_cap_w']:.0f}W"
            lbl_pwr.set_text(pwr_txt)

            fan = g.get("fan_pct")
            lbl_fan.set_text(f"Fan: {fan:.0f}%" if fan is not None else "")
            lbl_fan.set_visible(fan is not None)

            clk = g.get("clock_mhz")
            lbl_clk.set_text(f"Clk: {clk:.0f} MHz" if clk is not None else "")
            lbl_clk.set_visible(clk is not None)

            lbl_gname.set_text(g_model)
            lbl_gname.set_visible(bool(g_model))
            lbl_gname.set_tooltip_text(g_model if g_model else None)

class EventLogPanel(Gtk.Box):
    def __init__(self, on_scope_changed=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        self.add_css_class("card-box")
        self._last_sig = None
        self._filter_mode = "all"
        self._search_query = ""
        self._host_name = "Localhost"
        self._all_hosts_mode = False
        self._on_scope_changed = on_scope_changed
        self._all_messages = []
        self._feedback_timer = None

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_m = Gtk.Label(label="EVENT LOG", xalign=0)
        lbl_m.add_css_class("section-title")
        self.lbl_count = Gtk.Label(label="", xalign=0, hexpand=True)
        self.lbl_count.add_css_class("muted")
        self.lbl_feedback = Gtk.Label(label="", xalign=1)
        self.lbl_feedback.add_css_class("muted")

        self.btn_all_hosts = Gtk.ToggleButton(label="🌐 All Hosts", visible=False)
        self.btn_all_hosts.add_css_class("mini-btn")
        self.btn_all_hosts.set_tooltip_text("Merge Event Log messages chronologically across all configured hosts")
        self.btn_all_hosts.connect("toggled", self._on_all_hosts_toggled)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search log...")
        self.search_entry.set_size_request(190, -1)
        self.search_entry.set_tooltip_text("Filter Event Log by text (host, project, body, time)")
        self.search_entry.connect("search-changed", self._on_search_changed)

        self.dd_filter = Gtk.DropDown.new_from_strings([LOG_FILTER_LABELS[m] for m in LOG_FILTER_MODES])
        self.dd_filter.set_tooltip_text("Filter Event Log by severity")
        self.dd_filter.connect("notify::selected", self._on_filter_changed)

        self.btn_copy = Gtk.Button(label="📋 Copy")
        self.btn_copy.set_tooltip_text("Copy visible Event Log lines to clipboard")
        self.btn_copy.connect("clicked", self._on_copy_clicked)

        self.btn_save = Gtk.Button(label="💾 Save")
        self.btn_save.set_tooltip_text("Export Event Log (visible or full) to a text file")
        self.btn_save.connect("clicked", self._on_save_clicked)

        for w in (lbl_m, self.lbl_count, self.lbl_feedback, self.btn_all_hosts, self.search_entry, self.dd_filter, self.btn_copy, self.btn_save):
            hdr.append(w)
        self.append(hdr)

        self.scroll = Gtk.ScrolledWindow(vexpand=True)
        self.scroll.set_min_content_height(130)

        self.view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.view.add_css_class("log-view")
        self.scroll.set_child(self.view)
        self.append(self.scroll)

    def apply_display_lines(self, lines, log_font_pt=12):
        """Show/hide Event Log and size its viewport height to match configured Event Log Lines."""
        try:
            n_lines = max(0, int(lines))
        except (TypeError, ValueError):
            n_lines = 6
        if n_lines <= 0:
            self.set_visible(False)
            return
        self.set_visible(True)
        try:
            pt = max(8.0, min(24.0, float(log_font_pt)))
        except (TypeError, ValueError):
            pt = 12.0
        line_px = max(14, int(round(pt * 1.65)))
        target_h = min(460, max(44, n_lines * line_px + 8))
        self.scroll.set_min_content_height(target_h)

    def _visible_messages(self):
        return filter_messages(self._all_messages, self._filter_mode, self._search_query)

    def _show_feedback(self, text, is_err=False):
        if self._feedback_timer is not None:
            GLib.source_remove(self._feedback_timer)
            self._feedback_timer = None
        self.lbl_feedback.remove_css_class("status-err")
        self.lbl_feedback.remove_css_class("status-ok")
        self.lbl_feedback.remove_css_class("muted")
        self.lbl_feedback.add_css_class("status-err" if is_err else "status-ok")
        self.lbl_feedback.set_text(text)

        def clear():
            self._feedback_timer = None
            self.lbl_feedback.set_text("")
            return False

        self._feedback_timer = GLib.timeout_add(3000, clear)

    def set_multi_host_available(self, available):
        self.btn_all_hosts.set_visible(bool(available))
        if not available and self._all_hosts_mode:
            self.btn_all_hosts.set_active(False)

    def is_all_hosts_mode(self):
        return bool(self._all_hosts_mode)

    def _on_all_hosts_toggled(self, btn):
        self._all_hosts_mode = bool(btn.get_active())
        self._last_sig = None
        if self._on_scope_changed is not None:
            self._on_scope_changed(self._all_hosts_mode)

    def _on_search_changed(self, entry):
        self._search_query = entry.get_text().strip()
        self._last_sig = None
        self.update(self._all_messages)

    def _on_filter_changed(self, *_):
        idx = self.dd_filter.get_selected()
        if 0 <= idx < len(LOG_FILTER_MODES):
            self._filter_mode = LOG_FILTER_MODES[idx]
            self._last_sig = None
            self.update(self._all_messages)

    def _on_copy_clicked(self, *_):
        shown = self._visible_messages()
        if not shown:
            self._show_feedback("Nothing to copy", is_err=True)
            return
        display = Gdk.Display.get_default()
        if display is None:
            self._show_feedback("Clipboard unavailable", is_err=True)
            return
        display.get_clipboard().set(format_messages_text(shown))
        self._show_feedback(f"Copied {len(shown)} line(s)")

    def _on_save_clicked(self, *_):
        if not self._all_messages:
            self._show_feedback("No messages to export", is_err=True)
            return
        shown = self._visible_messages()
        has_filter = self._filter_mode != "all" or bool(self._search_query)
        parent = self.get_root()
        dlg = Gtk.Window(
            title="Export Event Log",
            transient_for=parent if isinstance(parent, Gtk.Window) else None,
            modal=True,
            default_width=520,
        )
        dlg.set_titlebar(Gtk.HeaderBar())

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (dlg.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        dlg.add_controller(key_ctrl)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        dlg.set_child(box)

        lbl_info = Gtk.Label(
            label=f"Export Event Log for {self._host_name} ({len(shown)} visible / {len(self._all_messages)} total buffered):",
            xalign=0,
            wrap=True,
        )
        box.append(lbl_info)

        chk_filtered = Gtk.CheckButton(
            label=f"Export filtered/searched messages only ({len(shown)} line(s))"
        )
        chk_filtered.set_active(has_filter)
        chk_filtered.set_sensitive(has_filter)
        box.append(chk_filtered)

        entry_path = Gtk.Entry(text=default_log_export_path(self._host_name), hexpand=True)
        box.append(entry_path)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        b_cancel = Gtk.Button(label="Cancel")
        b_save = Gtk.Button(label="Save File")
        b_save.add_css_class("suggested-action")
        dlg.set_default_widget(b_save)

        def do_save(*_):
            path_txt = entry_path.get_text().strip()
            target_msgs = shown if (has_filter and chk_filtered.get_active()) else self._all_messages
            ok, msg = export_messages_to_file(target_msgs, path_txt)
            dlg.close()
            self._show_feedback(msg if not ok else f"Saved {len(target_msgs)} line(s)", is_err=not ok)

        b_cancel.connect("clicked", lambda *_: dlg.close())
        b_save.connect("clicked", do_save)
        entry_path.connect("activate", do_save)
        btn_row.append(b_cancel)
        btn_row.append(b_save)
        box.append(btn_row)
        dlg.present()
        entry_path.grab_focus()

    def reset(self):
        self._last_sig = None
        self._all_messages = []

    def _scroll_to_bottom(self):
        adj = self.scroll.get_vadjustment()
        if adj is not None:
            adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    def update(self, messages, host_name=None):
        if host_name:
            self._host_name = host_name
        self._all_messages = list(messages or [])
        shown = self._visible_messages()
        has_filter = self._filter_mode != "all" or bool(self._search_query)
        if not self._all_messages:
            self.lbl_count.set_text("")
        elif has_filter:
            self.lbl_count.set_text(f"({len(shown)}/{len(self._all_messages)})")
        else:
            self.lbl_count.set_text(f"({len(self._all_messages)})")

        msg_sig = (
            self._filter_mode,
            self._search_query,
            self._all_hosts_mode,
            len(self._all_messages),
            tuple((m.get("host_name"), m.get("seq"), m.get("body")) for m in shown),
        )
        if msg_sig == self._last_sig:
            return
        self._last_sig = msg_sig

        buf = self.view.get_buffer()
        buf.set_text("", 0)
        tag_table = buf.get_tag_table()

        def get_tag(tag_name, color_hex, bold=False):
            tag = tag_table.lookup(tag_name)
            if tag is None:
                tag = Gtk.TextTag(name=tag_name, foreground=color_hex, weight=700 if bold else 400)
                tag_table.add(tag)
            return tag

        def insert_tagged(it_pos, text, tag=None):
            if not text:
                return
            start_off = it_pos.get_offset()
            buf.insert(it_pos, text, -1)
            if tag is not None:
                start_it = buf.get_iter_at_offset(start_off)
                if isinstance(start_it, tuple):
                    start_it = start_it[-1]
                buf.apply_tag(tag, start_it, it_pos)

        t_time = get_tag("log_time", "#8fa6bf")
        t_host = get_tag("log_host", "#38bdf8", bold=True)
        t_sep = get_tag("log_sep", "#64748b")
        t_info = get_tag("log_info", "#f0f4f8")
        t_ok = get_tag("log_ok", "#4ade80")
        t_warn = get_tag("log_warn", "#facc15")
        t_err = get_tag("log_err", "#f87171", bold=True)
        sev_tags = {"error": t_err, "warn": t_warn, "ok": t_ok, "info": t_info}

        it = buf.get_end_iter()
        if not shown and self._all_messages:
            lbl = LOG_FILTER_LABELS.get(self._filter_mode, self._filter_mode)
            q_hint = f" & '{self._search_query}'" if self._search_query else ""
            insert_tagged(
                it,
                f"No messages matching '{lbl}'{q_hint} ({len(self._all_messages)} in buffer).",
                t_time,
            )
            return

        for idx, m in enumerate(shown):
            if idx > 0:
                buf.insert(it, "\n", -1)
            proj = m["project"]
            proj_hex = get_project_hex(proj)
            t_proj = get_tag(f"proj_{proj_hex}", proj_hex, bold=True)
            sev = resolve_message_severity(m)
            body_tag = sev_tags[sev]
            badge = severity_badge(sev)
            insert_tagged(it, f"{m['time']} ", t_time)
            if m.get("host_name"):
                insert_tagged(it, f"[{m['host_name'][:14]:<14}] ", t_host)
                insert_tagged(it, f"{proj[:16]:<16}", t_proj)
            else:
                insert_tagged(it, f"{proj[:20]:<20}", t_proj)
            insert_tagged(it, " │ ", t_sep)
            insert_tagged(it, f"{badge} {m['body']}", body_tag)

        GLib.idle_add(self._scroll_to_bottom)

