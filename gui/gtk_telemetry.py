import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from core.boinc_rpc import (
    LOG_FILTER_LABELS,
    LOG_FILTER_MODES,
    filter_messages,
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
        self._all_messages = []

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_m = Gtk.Label(label="EVENT LOG", xalign=0, hexpand=True)
        lbl_m.add_css_class("section-title")
        self.dd_filter = Gtk.DropDown.new_from_strings([LOG_FILTER_LABELS[m] for m in LOG_FILTER_MODES])
        self.dd_filter.set_tooltip_text("Filter Event Log by severity")
        self.dd_filter.connect("notify::selected", self._on_filter_changed)
        hdr.append(lbl_m)
        hdr.append(self.dd_filter)
        self.append(hdr)

        self.scroll = Gtk.ScrolledWindow(vexpand=True)
        self.scroll.set_min_content_height(180)  # ~10 lines of 12px monospace

        self.view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.view.add_css_class("log-view")
        self.scroll.set_child(self.view)
        self.append(self.scroll)

    def _on_filter_changed(self, *_):
        idx = self.dd_filter.get_selected()
        if 0 <= idx < len(LOG_FILTER_MODES):
            self._filter_mode = LOG_FILTER_MODES[idx]
            self._last_sig = None
            self.update(self._all_messages)

    def reset(self):
        self._last_sig = None
        self._all_messages = []

    def _scroll_to_bottom(self):
        adj = self.scroll.get_vadjustment()
        if adj is not None:
            adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    def update(self, messages):
        self._all_messages = list(messages or [])
        shown = filter_messages(self._all_messages, self._filter_mode)
        msg_sig = (
            self._filter_mode,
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
            buf.insert_with_tags(
                it,
                f"No messages matching '{lbl}' ({len(self._all_messages)} in buffer).",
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

