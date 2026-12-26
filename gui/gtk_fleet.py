import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from core.boinc_rpc import fmt_credit, fmt_credit_compact
from core.fleet_poller import next_fleet_sort, sort_fleet_rows, summarize_fleet
from gui.gtk_theme import clear_box


def _make_fleet_col_header(title, align, expand, sort_key=None, sort_state=("default", False), on_sort=None):
    if not sort_key or on_sort is None:
        h_lbl = Gtk.Label(label=title, xalign=align, hexpand=expand)
        h_lbl.add_css_class("muted")
        return h_lbl
    cur_key, cur_desc = sort_state
    active = cur_key == sort_key
    arrow = (" ▼" if cur_desc else " ▲") if active else ""
    btn = Gtk.Button(label=f"{title}{arrow}", hexpand=expand)
    btn.add_css_class("col-hdr-btn")
    if active:
        btn.add_css_class("col-hdr-active")
    lbl_child = btn.get_child()
    if isinstance(lbl_child, Gtk.Label):
        lbl_child.set_xalign(align)
    btn.set_tooltip_text(f"Sort Fleet by {title.title()}")
    btn.connect("clicked", lambda *_, k=sort_key: on_sort(k))
    return btn


class FleetPanel(Gtk.Box):
    def __init__(self, on_select_host, on_bulk_action=None, on_attach_hosts=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        self.on_select_host = on_select_host
        self.on_bulk_action = on_bulk_action
        self.on_attach_hosts = on_attach_hosts
        self._widgets = {}
        self._hdr_btns = {}
        self._size_groups = []
        self._grid = None
        self._lbl_summary = None
        self._lbl_status = None
        self._lbl_scope = None
        self._btn_clear_sel = None
        self._chk_all = None
        self._bulk_controls = []
        self._dd_target = None
        self._dd_mode = None
        self._bulk_busy = False
        self._syncing_checks = False
        self._sort_state = ("default", False)
        self._selected_hosts = set()
        self._last_rows = []
        self._last_active_idx = 0

        self.top_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.append(self.top_box)

        self._scroll = Gtk.ScrolledWindow(vexpand=True)
        self._scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._scroll.set_overlay_scrolling(True)
        self.container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._scroll.set_child(self.container)
        self.append(self._scroll)

    def reset(self):
        self._widgets.clear()
        self._hdr_btns.clear()
        self._size_groups = []
        self._grid = None
        self._lbl_summary = None
        self._lbl_status = None
        self._lbl_scope = None
        self._btn_clear_sel = None
        self._chk_all = None
        self._bulk_controls.clear()
        self._dd_target = None
        self._dd_mode = None
        self._last_rows = []
        clear_box(self.top_box)

    def set_busy(self, busy):
        self._bulk_busy = bool(busy)
        has_target = bool(self._target_online_indices())
        enabled = (not self._bulk_busy) and has_target
        for w in self._bulk_controls:
            if w.get_parent() is not None:
                w.set_sensitive(enabled)

    def _target_online_indices(self):
        online_all = {r["idx"] for r in self._last_rows if r.get("online")}
        if self._selected_hosts:
            return online_all & self._selected_hosts
        return online_all

    def _update_scope_badge(self):
        if self._lbl_scope is None:
            return
        for cls in ("accent", "muted", "status-warn"):
            self._lbl_scope.remove_css_class(cls)
        if self._selected_hosts:
            online_sel = self._target_online_indices()
            total_sel = len(self._selected_hosts)
            if online_sel:
                self._lbl_scope.set_text(
                    f"Target: {len(online_sel)}/{total_sel} selected online"
                    if len(online_sel) != total_sel
                    else f"Target: {total_sel} selected"
                )
                self._lbl_scope.add_css_class("accent")
            else:
                self._lbl_scope.set_text(f"Target: {total_sel} selected (offline)")
                self._lbl_scope.add_css_class("status-warn")
            if self._btn_clear_sel is not None:
                self._btn_clear_sel.set_visible(True)
        else:
            self._lbl_scope.set_text("Target: All online hosts")
            self._lbl_scope.add_css_class("muted")
            if self._btn_clear_sel is not None:
                self._btn_clear_sel.set_visible(False)

        if self._chk_all is not None and self._last_rows:
            all_ids = {r["idx"] for r in self._last_rows}
            self._syncing_checks = True
            try:
                self._chk_all.set_active(bool(all_ids) and all_ids.issubset(self._selected_hosts))
            finally:
                self._syncing_checks = False

        self.set_busy(self._bulk_busy)

    def _on_toggle_host_select(self, host_idx, checked):
        if self._syncing_checks:
            return
        if checked:
            self._selected_hosts.add(host_idx)
        else:
            self._selected_hosts.discard(host_idx)
        self._update_scope_badge()

    def _on_toggle_all_hosts(self, btn):
        if self._syncing_checks:
            return
        checked = btn.get_active()
        if checked:
            self._selected_hosts.update(r["idx"] for r in self._last_rows)
        else:
            self._selected_hosts.clear()
        self._syncing_checks = True
        try:
            for h_i, w in self._widgets.items():
                w["chk"].set_active(h_i in self._selected_hosts)
        finally:
            self._syncing_checks = False
        self._update_scope_badge()

    def _clear_host_selection(self):
        self._selected_hosts.clear()
        self._syncing_checks = True
        try:
            for w in self._widgets.values():
                w["chk"].set_active(False)
        finally:
            self._syncing_checks = False
        self._update_scope_badge()

    def _on_sort_clicked(self, col_key):
        cur_k, cur_d = self._sort_state
        self._sort_state = next_fleet_sort(cur_k, cur_d, col_key)
        if self._last_rows:
            self.update(self._last_rows, self._last_active_idx)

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
        target_indices = self._target_online_indices()
        if not target_indices:
            msg = (
                "No online hosts among selected hosts."
                if self._selected_hosts
                else "No online hosts available for bulk action."
            )
            self.set_status(msg, is_err=True)
            return
        scope_txt = f"{len(target_indices)} selected host(s)" if self._selected_hosts else f"{len(target_indices)} online host(s)"
        self.set_status(f"Running fleet action on {scope_txt}...", is_err=False)
        self.on_bulk_action(action, mode, target_indices)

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
        self._last_active_idx = active_idx
        valid_ids = {r["idx"] for r in fleet_rows}
        self._selected_hosts.intersection_update(valid_ids)

        s_key, s_desc = self._sort_state
        ordered_rows = sort_fleet_rows(fleet_rows, s_key, s_desc)
        keys = [r["idx"] for r in ordered_rows]
        if self._grid is None or list(self._widgets.keys()) != keys:
            self._widgets.clear()
            self._hdr_btns.clear()
            self._bulk_controls.clear()
            clear_box(self.top_box)
            clear_box(self.container)

            self._lbl_summary = Gtk.Label(xalign=0, wrap=True)
            self._lbl_summary.add_css_class("accent")
            self.top_box.append(self._lbl_summary)

            if self.on_bulk_action is not None:
                bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                btn_upd = Gtk.Button(label="↻ Update Projects")
                btn_upd.add_css_class("mini-btn")
                btn_upd.set_tooltip_text("Update all projects on checked hosts (or all online hosts if none checked)")
                btn_upd.connect("clicked", lambda *_: self._trigger_bulk("update_projects"))

                btn_xfer = Gtk.Button(label="⇄ Retry Transfers")
                btn_xfer.add_css_class("mini-btn")
                btn_xfer.set_tooltip_text("Retry all file transfers & network comms on checked hosts (or all online)")
                btn_xfer.connect("clicked", lambda *_: self._trigger_bulk("retry_transfers"))

                sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                self._dd_target = Gtk.DropDown.new_from_strings(["CPU Mode", "GPU Mode", "Net Mode"])
                self._dd_mode = Gtk.DropDown.new_from_strings(["Auto", "Always", "Never"])

                btn_apply = Gtk.Button(label="Apply")
                btn_apply.add_css_class("mini-btn")
                btn_apply.set_tooltip_text("Set selected mode across checked hosts (or all online hosts if none checked)")
                btn_apply.connect("clicked", self._on_apply_mode)

                self._lbl_scope = Gtk.Label(label="Target: All online hosts", xalign=1, hexpand=True)
                self._lbl_scope.add_css_class("muted")
                self._btn_clear_sel = Gtk.Button(label="Clear", visible=False)
                self._btn_clear_sel.add_css_class("mini-btn")
                self._btn_clear_sel.set_tooltip_text("Clear host selection checkboxes")
                self._btn_clear_sel.connect("clicked", lambda *_: self._clear_host_selection())

                for w in (btn_upd, btn_xfer, self._dd_target, self._dd_mode, btn_apply):
                    self._bulk_controls.append(w)
                bar_widgets = [btn_upd, btn_xfer]
                if self.on_attach_hosts is not None:
                    btn_att = Gtk.Button(label="+ Attach Project")
                    btn_att.add_css_class("mini-btn")
                    btn_att.set_tooltip_text("Attach a BOINC project across checked hosts (or all online hosts)")
                    btn_att.connect("clicked", lambda *_: self.on_attach_hosts(self._target_online_indices()))
                    self._bulk_controls.append(btn_att)
                    bar_widgets.append(btn_att)
                bar_widgets.extend([sep, self._dd_target, self._dd_mode, btn_apply, self._lbl_scope, self._btn_clear_sel])
                for w in bar_widgets:
                    bar.append(w)
                self.top_box.append(bar)

                self._lbl_status = Gtk.Label(xalign=0, visible=False, wrap=True)
                self.top_box.append(self._lbl_status)

            self._chk_all = Gtk.CheckButton(
                active=bool(valid_ids) and valid_ids.issubset(self._selected_hosts)
            )
            self._chk_all.set_tooltip_text(
                "Select / deselect all hosts for targeted bulk actions (leave unchecked to target all online hosts)"
            )
            self._chk_all.connect("toggled", self._on_toggle_all_hosts)

            headers = [
                ("HOST", 0, True, "host"),
                ("STATUS", 0, False, "status"),
                ("RUN / QUE / SUS", 1, False, "tasks"),
                ("MODES (C/G/N)", 0.5, False, None),
                ("TOTAL RAC", 1, False, "rac"),
                ("CPU / RAM", 1, False, None),
                ("MAX TEMP", 1, False, "temp"),
                ("GPU PWR", 1, False, "power"),
                ("ACTION", 0.5, False, None),
            ]
            col_expands = [False] + [expand for _, _, expand, _ in headers]
            sgs = [None if expand else Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for expand in col_expands]
            self._size_groups = sgs

            hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            hdr_row.add_css_class("table-header-row")
            hdr_widgets = [self._chk_all]
            for title, align, expand, sk in headers:
                hdr_w = _make_fleet_col_header(title, align, expand, sk, self._sort_state, self._on_sort_clicked)
                hdr_widgets.append(hdr_w)
                if sk:
                    self._hdr_btns[sk] = (hdr_w, title)
            for w, sg in zip(hdr_widgets, sgs):
                if sg is not None:
                    sg.add_widget(w)
                hdr_row.append(w)
            self.top_box.append(hdr_row)
            self.top_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

            for row_offset, item in enumerate(ordered_rows):
                h_i = item["idx"]

                chk = Gtk.CheckButton(active=h_i in self._selected_hosts)
                chk.set_tooltip_text(f"Include '{item['name']}' in targeted bulk actions")
                chk.connect("toggled", lambda b, idx_val=h_i: self._on_toggle_host_select(idx_val, b.get_active()))

                lbl_name = Gtk.Label(xalign=0, hexpand=True, ellipsize=3)
                lbl_stat = Gtk.Label(xalign=0)
                lbl_tasks = Gtk.Label(xalign=1)
                lbl_modes = Gtk.Label(xalign=0.5)
                lbl_rac = Gtk.Label(xalign=1)
                lbl_rac.add_css_class("accent")
                lbl_hw = Gtk.Label(xalign=1)
                lbl_temp = Gtk.Label(xalign=1)
                lbl_pwr = Gtk.Label(xalign=1)

                btn_open = Gtk.Button(label="Open →", valign=Gtk.Align.CENTER)
                btn_open.add_css_class("mini-btn")
                btn_open.set_tooltip_text(f"Switch to '{item['name']}' and view Running Tasks")
                btn_open.connect("clicked", lambda *_, target=h_i: self.on_select_host(target))

                row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                row_box.add_css_class("table-row")
                if row_offset % 2 == 1:
                    row_box.add_css_class("table-row-alt")
                for w, sg in zip(
                    (chk, lbl_name, lbl_stat, lbl_tasks, lbl_modes, lbl_rac, lbl_hw, lbl_temp, lbl_pwr, btn_open),
                    sgs,
                ):
                    if sg is not None:
                        sg.add_widget(w)
                    row_box.append(w)
                self.container.append(row_box)

                self._widgets[h_i] = {
                    "chk": chk,
                    "name": lbl_name,
                    "stat": lbl_stat,
                    "tasks": lbl_tasks,
                    "modes": lbl_modes,
                    "rac": lbl_rac,
                    "hw": lbl_hw,
                    "temp": lbl_temp,
                    "pwr": lbl_pwr,
                }

            self._grid = True

        for sk, (btn, title) in self._hdr_btns.items():
            active = s_key == sk
            arrow = (" ▼" if s_desc else " ▲") if active else ""
            btn.set_label(f"{title}{arrow}")
            if active:
                btn.add_css_class("col-hdr-active")
            else:
                btn.remove_css_class("col-hdr-active")

        agg = summarize_fleet(ordered_rows)
        run_split = (
            f" ({agg['running_cpu']} CPU + {agg['running_gpu']} GPU)"
            if agg["running_gpu"] > 0
            else ""
        )
        sus_summary = f"  │  ⏸ {agg['suspended']} Suspended" if agg.get("suspended", 0) > 0 else ""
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
            f"● {agg['running']} Running{run_split}  │  ◷ {agg['queued']} Queued{sus_summary}  │  "
            f"Combined RAC: {fmt_credit(agg['total_rac'])}{pwr_summary}{alert_summary}"
        )

        for r in ordered_rows:
            w = self._widgets[r["idx"]]
            marker = "▸ " if r["idx"] == active_idx else ""
            w["name"].set_text(f"{marker}{r['name']} ({r['host']})")

            for cls in ("status-ok", "status-err", "status-warn", "muted"):
                w["stat"].remove_css_class(cls)
                w["tasks"].remove_css_class(cls)
                w["temp"].remove_css_class(cls)

            if r["online"]:
                notes = []
                if r.get("errors", 0) > 0:
                    notes.append(f"{r['errors']} error task(s)")
                if r.get("deadline_alerts", 0) > 0:
                    notes.append(f"{r['deadline_alerts']} approaching deadline(s)")
                if r.get("max_temp") is not None and r["max_temp"] >= 85:
                    notes.append(f"high temp ({r['max_temp']:.1f}°C)")
                if r.get("suspend_reason"):
                    notes.append(r["suspend_reason"])
                if notes:
                    w["stat"].set_text("● Online !")
                    w["stat"].add_css_class("status-warn" if not r.get("errors", 0) else "status-err")
                    w["stat"].set_tooltip_text("; ".join(notes))
                else:
                    w["stat"].set_text("● Online")
                    w["stat"].add_css_class("status-ok")
                    w["stat"].set_tooltip_text(None)

                sus_cnt = int(r.get("suspended") or 0)
                rdy_cnt = int(r.get("ready") or 0)
                if sus_cnt > 0:
                    w["tasks"].set_text(f"{r['running']} / {r['queued']} ({sus_cnt}⏸)")
                    if r["running"] == 0:
                        w["tasks"].add_css_class("status-warn")
                else:
                    w["tasks"].set_text(f"{r['running']} / {r['queued']}")

                r_cpu = r.get("running_cpu", r["running"])
                r_gpu = r.get("running_gpu", 0)
                tip_parts = [
                    f"{r_cpu} CPU + {r_gpu} GPU running" if r_gpu > 0 else f"{r['running']} running",
                    f"{r['queued']} queued",
                ]
                if sus_cnt > 0:
                    tip_parts.append(f"{sus_cnt} suspended")
                if rdy_cnt > 0:
                    tip_parts.append(f"{rdy_cnt} ready to report")
                if r.get("errors", 0) > 0:
                    tip_parts.append(f"{r['errors']} error")
                tip_txt = ", ".join(tip_parts)
                if r.get("suspend_reason"):
                    tip_txt += f"\n{r['suspend_reason']}"
                w["tasks"].set_tooltip_text(tip_txt)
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
                w["stat"].set_tooltip_text(r.get("error") or "Host unreachable")
                w["tasks"].set_text("-")
                w["tasks"].set_tooltip_text(None)
                w["modes"].set_text("-")
                w["rac"].set_text("-")
                w["hw"].set_text("-")
                w["temp"].set_text("-")
                w["pwr"].set_text("-")

        self._update_scope_badge()

