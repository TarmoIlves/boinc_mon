import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk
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
            lbl_load = Gtk.Label(xalign=0, hexpand=True)
            for w in (p_cpu, p_mem, lbl_temp, lbl_load):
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
                lbl_pwr = Gtk.Label(xalign=0, hexpand=True)
                for w in (p_gb, p_gv, lbl_gt, lbl_pwr):
                    g_row.append(w)
                self.container.append(g_row)
                gpu_rows.append((p_gb, p_gv, lbl_gt, lbl_pwr))

            self._widgets = {
                "mode": "local",
                "gpu_count": gpu_count,
                "cpu": p_cpu,
                "mem": p_mem,
                "temp": lbl_temp,
                "load": lbl_load,
                "gpus": gpu_rows,
            }

        cpu_pct = hw["cpu_pct"] or 0.0
        self._widgets["cpu"].set_fraction(cpu_pct / 100.0)
        self._widgets["cpu"].set_text(f"CPU {cpu_pct:.1f}%")

        mem_pct = hw["mem_pct"] or 0.0
        self._widgets["mem"].set_fraction(mem_pct / 100.0)
        self._widgets["mem"].set_text(f"RAM {mem_pct:.1f}% ({hw['mem_used_gb']:.1f}/{hw['mem_total_gb']:.1f}GB)")

        self._widgets["temp"].set_text(f"CPU Temp: {hw['cpu_temp']:.1f}°C" if hw["cpu_temp"] is not None else "CPU Temp: N/A")
        self._widgets["load"].set_text(f"Load: {hw['load_str']}")

        for g, (p_gb, p_gv, lbl_gt, lbl_pwr) in zip(hw.get("gpus", []), self._widgets["gpus"]):
            busy = g["busy"] or 0.0
            p_gb.set_fraction(busy / 100.0)
            p_gb.set_text(f"{g['vendor']} GPU {busy:.1f}%")

            v_used, v_tot = g["vram_used_gb"] or 0.0, g["vram_total_gb"] or 0.0
            v_pct = (v_used / v_tot * 100.0) if v_tot > 0 else 0.0
            p_gv.set_fraction(v_pct / 100.0)
            p_gv.set_text(f"VRAM {v_pct:.1f}% ({v_used:.1f}/{v_tot:.1f}GB)")

            lbl_gt.set_text(f"GPU Temp: {g['temp']:.1f}°C" if g["temp"] is not None else "GPU Temp: N/A")
            pwr_txt = f"Power: {g['power_w']:.1f}W" if g["power_w"] is not None else "Power: N/A"
            if g.get("power_cap_w"):
                pwr_txt += f" / {g['power_cap_w']:.0f}W"
            lbl_pwr.set_text(pwr_txt)

class EventLogPanel(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        self.add_css_class("card-box")
        self._last_sig = None
        self._filter_mode = "all"
        self._search_query = ""
        self._host_name = "Localhost"
        self._all_messages = []
        self._feedback_timer = None

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_m = Gtk.Label(label="EVENT LOG", xalign=0)
        lbl_m.add_css_class("section-title")
        self.lbl_count = Gtk.Label(label="", xalign=0, hexpand=True)
        self.lbl_count.add_css_class("muted")
        self.lbl_feedback = Gtk.Label(label="", xalign=1)
        self.lbl_feedback.add_css_class("muted")

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search log...")
        self.search_entry.set_size_request(190, -1)
        self.search_entry.set_tooltip_text("Filter Event Log by text (project, body, time)")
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

        for w in (lbl_m, self.lbl_count, self.lbl_feedback, self.search_entry, self.dd_filter, self.btn_copy, self.btn_save):
            hdr.append(w)
        self.append(hdr)

        self.scroll = Gtk.ScrolledWindow(vexpand=True)
        self.scroll.set_min_content_height(180)  # ~10 lines of 12px monospace

        self.view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.view.add_css_class("log-view")
        self.scroll.set_child(self.view)
        self.append(self.scroll)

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
            len(self._all_messages),
            tuple((m.get("seq"), m.get("body")) for m in shown),
        )
        if msg_sig == self._last_sig:
            return
        self._last_sig = msg_sig

        buf = self.view.get_buffer()
        buf.set_text("")
        tag_table = buf.get_tag_table()

        def get_tag(tag_name, color_hex, bold=False):
            tag = tag_table.lookup(tag_name)
            if tag is None:
                tag = buf.create_tag(tag_name, foreground=color_hex, weight=700 if bold else 400)
            return tag

        t_time = get_tag("log_time", "#8fa6bf")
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
            buf.insert_with_tags(
                it,
                f"No messages matching '{lbl}'{q_hint} ({len(self._all_messages)} in buffer).",
                t_time,
            )
            return

        for idx, m in enumerate(shown):
            if idx > 0:
                buf.insert(it, "\n")
            proj = m["project"]
            proj_hex = get_project_hex(proj)
            t_proj = get_tag(f"proj_{proj_hex}", proj_hex, bold=True)
            sev = resolve_message_severity(m)
            body_tag = sev_tags[sev]
            badge = severity_badge(sev)
            buf.insert_with_tags(it, f"{m['time']} ", t_time)
            buf.insert_with_tags(it, f"{proj[:20]:<20}", t_proj)
            buf.insert_with_tags(it, " │ ", t_sep)
            buf.insert_with_tags(it, f"{badge} {m['body']}", body_tag)

        GLib.idle_add(self._scroll_to_bottom)

