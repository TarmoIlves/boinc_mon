import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from core.boinc_rpc import fmt_credit, fmt_credit_compact
from core.fleet_poller import summarize_fleet
from gui.gtk_theme import clear_box

class FleetPanel(Gtk.ScrolledWindow):
    def __init__(self, on_select_host, on_bulk_action=None):
        super().__init__(vexpand=True)
        self.on_select_host = on_select_host
        self.on_bulk_action = on_bulk_action
        self._widgets = {}
        self._grid = None
        self._lbl_summary = None
        self._lbl_status = None
        self._bulk_controls = []
        self._dd_target = None
        self._dd_mode = None
        self._bulk_busy = False
        self._last_rows = []

        self.container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.set_child(self.container)

    def reset(self):
        self._widgets.clear()
        self._grid = None
        self._lbl_summary = None
        self._lbl_status = None
        self._bulk_controls.clear()
        self._dd_target = None
        self._dd_mode = None
        self._last_rows = []

    def set_busy(self, busy):
        self._bulk_busy = bool(busy)
        has_online = any(r["online"] for r in self._last_rows)
        enabled = (not self._bulk_busy) and has_online
        for w in self._bulk_controls:
            if w.get_parent() is not None:
                w.set_sensitive(enabled)

    def set_status(self, text, is_err=False):
        if self._lbl_status is None:
            return
        for cls in ("status-ok", "status-err", "muted"):
            self._lbl_status.remove_css_class(cls)
        if text:
            self._lbl_status.set_text(text)
            self._lbl_status.add_css_class("status-err" if is_err else "status-ok")
            self._lbl_status.set_visible(True)
        else:
            self._lbl_status.set_text("")
            self._lbl_status.set_visible(False)

    def _trigger_bulk(self, action, mode=None):
        if self.on_bulk_action is None or self._bulk_busy:
            return
        online_indices = {r["idx"] for r in self._last_rows if r["online"]}
        if not online_indices:
            self.set_status("No online hosts available for bulk action.", is_err=True)
            return
        self.set_status("Running fleet action...", is_err=False)
        self.on_bulk_action(action, mode, online_indices)

    def _on_apply_mode(self, *_):
        if self._dd_target is None or self._dd_mode is None:
            return
        actions = ("set_cpu_mode", "set_gpu_mode", "set_net_mode")
        modes = ("auto", "always", "never")
        self._trigger_bulk(actions[self._dd_target.get_selected()], modes[self._dd_mode.get_selected()])

    def update(self, fleet_rows, active_idx):
        if not fleet_rows:
            self.reset()
            clear_box(self.container)
            self.container.append(Gtk.Label(label="Polling all configured hosts...", xalign=0))
            return

        self._last_rows = list(fleet_rows)
        keys = [r["idx"] for r in fleet_rows]
        if self._grid is None or list(self._widgets.keys()) != keys:
            self._widgets.clear()
            self._bulk_controls.clear()
            clear_box(self.container)

            self._lbl_summary = Gtk.Label(xalign=0, wrap=True)
            self._lbl_summary.add_css_class("accent")
            self.container.append(self._lbl_summary)

            if self.on_bulk_action is not None:
                bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                btn_upd = Gtk.Button(label="↻ Update Projects")
                btn_upd.add_css_class("mini-btn")
                btn_upd.set_tooltip_text("Update all projects on every online host")
                btn_upd.connect("clicked", lambda *_: self._trigger_bulk("update_projects"))

                btn_xfer = Gtk.Button(label="⇄ Retry Transfers")
                btn_xfer.add_css_class("mini-btn")
                btn_xfer.set_tooltip_text("Retry all file transfers and network comms on every online host")
                btn_xfer.connect("clicked", lambda *_: self._trigger_bulk("retry_transfers"))

                sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                self._dd_target = Gtk.DropDown.new_from_strings(["CPU Mode", "GPU Mode", "Net Mode"])
                self._dd_mode = Gtk.DropDown.new_from_strings(["Auto", "Always", "Never"])

                btn_apply = Gtk.Button(label="Apply")
                btn_apply.add_css_class("mini-btn")
                btn_apply.set_tooltip_text("Set selected mode across every online host")
                btn_apply.connect("clicked", self._on_apply_mode)

                for w in (btn_upd, btn_xfer, self._dd_target, self._dd_mode, btn_apply):
                    self._bulk_controls.append(w)
                for w in (btn_upd, btn_xfer, sep, self._dd_target, self._dd_mode, btn_apply):
                    bar.append(w)
                self.container.append(bar)

                self._lbl_status = Gtk.Label(xalign=0, visible=False, wrap=True)
                self.container.append(self._lbl_status)

            grid = Gtk.Grid(column_spacing=14, row_spacing=6)
            headers = [
                ("HOST", 0, True),
                ("STATUS", 0, False),
                ("RUN / QUEUE", 1, False),
                ("MODES (C/G/N)", 0.5, False),
                ("TOTAL RAC", 1, False),
                ("CPU / RAM", 1, False),
                ("MAX TEMP", 1, False),
                ("GPU PWR", 1, False),
                ("ACTION", 0.5, False),
            ]
            for col_idx, (title, align, expand) in enumerate(headers):
                h_lbl = Gtk.Label(label=title, xalign=align, hexpand=expand)
                h_lbl.add_css_class("muted")
                grid.attach(h_lbl, col_idx, 0, 1, 1)
            grid.attach(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), 0, 1, len(headers), 1)

            for row_offset, item in enumerate(fleet_rows):
                r_idx = row_offset + 2
                h_i = item["idx"]

                lbl_name = Gtk.Label(xalign=0, hexpand=True)
                lbl_stat = Gtk.Label(xalign=0)
                lbl_tasks = Gtk.Label(xalign=1)
                lbl_modes = Gtk.Label(xalign=0.5)
                lbl_rac = Gtk.Label(xalign=1)
                lbl_rac.add_css_class("accent")
                lbl_hw = Gtk.Label(xalign=1)
                lbl_temp = Gtk.Label(xalign=1)
                lbl_pwr = Gtk.Label(xalign=1)

                btn_open = Gtk.Button(label="Open →")
                btn_open.add_css_class("mini-btn")
                btn_open.connect("clicked", lambda *_, target=h_i: self.on_select_host(target))

                for c_i, w in enumerate(
                    (lbl_name, lbl_stat, lbl_tasks, lbl_modes, lbl_rac, lbl_hw, lbl_temp, lbl_pwr, btn_open)
                ):
                    grid.attach(w, c_i, r_idx, 1, 1)

                self._widgets[h_i] = {
                    "name": lbl_name,
                    "stat": lbl_stat,
                    "tasks": lbl_tasks,
                    "modes": lbl_modes,
                    "rac": lbl_rac,
                    "hw": lbl_hw,
                    "temp": lbl_temp,
                    "pwr": lbl_pwr,
                }

            self._grid = grid
            self.container.append(grid)

        agg = summarize_fleet(fleet_rows)
        run_split = (
            f" ({agg['running_cpu']} CPU + {agg['running_gpu']} GPU)"
            if agg["running_gpu"] > 0
            else ""
        )
        pwr_summary = ""
        if agg["total_gpu_watts"] is not None:
            eff = f" ({fmt_credit_compact(agg['rac_per_watt'])} RAC/W)" if agg["rac_per_watt"] is not None else ""
            pwr_summary = f"  │  GPU Power: {agg['total_gpu_watts']:.1f}W{eff}"
        alert_bits = []
        if agg["errors"]:
            alert_bits.append(f"{agg['errors']} Err")
        if agg["deadline_alerts"]:
            alert_bits.append(f"{agg['deadline_alerts']} Due")
        if agg["hot_hosts"]:
            alert_bits.append(f"{agg['hot_hosts']} Hot")
        alert_summary = f"  │  ! {', '.join(alert_bits)}" if alert_bits else ""
        self._lbl_summary.set_text(
            f"FLEET TOTALS ({agg['online_count']}/{agg['total_hosts']} Online):  "
            f"● {agg['running']} Running{run_split}  │  ◷ {agg['queued']} Queued  │  "
            f"Combined RAC: {fmt_credit(agg['total_rac'])}{pwr_summary}{alert_summary}"
        )

        for r in fleet_rows:
            w = self._widgets[r["idx"]]
            marker = "▸ " if r["idx"] == active_idx else ""
            w["name"].set_text(f"{marker}{r['name']} ({r['host']})")

            for cls in ("status-ok", "status-err", "status-warn", "muted"):
                w["stat"].remove_css_class(cls)
                w["temp"].remove_css_class(cls)

            if r["online"]:
                notes = []
                if r.get("errors", 0) > 0:
                    notes.append(f"{r['errors']} error task(s)")
                if r.get("deadline_alerts", 0) > 0:
                    notes.append(f"{r['deadline_alerts']} approaching deadline(s)")
                if r.get("max_temp") is not None and r["max_temp"] >= 85:
                    notes.append(f"high temp ({r['max_temp']:.1f}°C)")
                if notes:
                    w["stat"].set_text("● Online !")
                    w["stat"].add_css_class("status-warn" if not r.get("errors", 0) else "status-err")
                    w["stat"].set_tooltip_text("; ".join(notes))
                else:
                    w["stat"].set_text("● Online")
                    w["stat"].add_css_class("status-ok")
                    w["stat"].set_tooltip_text(None)
                w["tasks"].set_text(f"{r['running']} / {r['queued']}")
                r_cpu = r.get("running_cpu", r["running"])
                r_gpu = r.get("running_gpu", 0)
                if r_gpu > 0:
                    w["tasks"].set_tooltip_text(f"{r_cpu} CPU + {r_gpu} GPU running, {r['queued']} queued")
                else:
                    w["tasks"].set_tooltip_text(f"{r['running']} CPU running, {r['queued']} queued")
                def _fmt_m(m):
                    ml = (m or "auto").lower()
                    if ml == "always":
                        return '<span foreground="#4ade80" weight="bold">Al</span>'
                    if ml == "never":
                        return '<span foreground="#f87171" weight="bold">Nv</span>'
                    return '<span foreground="#00d7ff" weight="bold">Au</span>'

                w["modes"].set_markup(
                    f"{_fmt_m(r['cpu_mode'])}/{_fmt_m(r['gpu_mode'])}/{_fmt_m(r['net_mode'])}"
                )
                w["rac"].set_text(fmt_credit(r["rac"]))
                if r["cpu_pct"] is not None and r["mem_pct"] is not None:
                    w["hw"].set_text(f"{r['cpu_pct']:.0f}% / {r['mem_pct']:.0f}%")
                else:
                    w["hw"].set_text("N/A")

                t_val = r["max_temp"]
                if t_val is not None:
                    w["temp"].set_text(f"{t_val:.1f}°C")
                    w["temp"].add_css_class("status-err" if t_val >= 85 else ("status-warn" if t_val >= 72 else "status-ok"))
                else:
                    w["temp"].set_text("N/A")
                    w["temp"].add_css_class("muted")

                w["pwr"].set_text(f"{r['gpu_watts']:.1f}W" if r["gpu_watts"] is not None else "N/A")
            else:
                w["stat"].set_text("✕ Offline")
                w["stat"].add_css_class("status-err")
                w["tasks"].set_text("-")
                w["modes"].set_text("-")
                w["rac"].set_text("-")
                w["hw"].set_text("-")
                w["temp"].set_text("-")
                w["pwr"].set_text("-")

        self.set_busy(self._bulk_busy)

