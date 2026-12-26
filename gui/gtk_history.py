import datetime
import os
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from core.boinc_rpc import fmt_seconds
from core.task_history import (
    HISTORY_STATUS_FILTERS,
    HISTORY_STATUS_LABELS,
    clear_history,
    export_history_csv,
    export_history_json,
    filter_and_sort_history,
    fmt_completed_full,
    fmt_completed_short,
    get_history,
    next_history_sort,
    summarize_history,
)
from gui.gtk_theme import clear_box, get_project_hex, scale_dialog_size, style_dialog_window

_MAX_RENDER_ROWS = 300


def _esc(text):
    return GLib.markup_escape_text(str(text or ""))


def _make_hist_col_header(title, align, expand, sort_key=None, sort_state=("completed", True), on_sort=None):
    if not sort_key or on_sort is None:
        lbl = Gtk.Label(label=title, xalign=align, hexpand=expand)
        lbl.add_css_class("muted")
        return lbl
    cur_key, cur_desc = sort_state
    active = cur_key == sort_key
    arrow = (" ▼" if cur_desc else " ▲") if active else ""
    btn = Gtk.Button(label=f"{title}{arrow}", hexpand=expand)
    btn.add_css_class("col-hdr-btn")
    if active:
        btn.add_css_class("col-hdr-active")
    child = btn.get_child()
    if isinstance(child, Gtk.Label):
        child.set_xalign(align)
    btn.set_tooltip_text(f"Sort History by {title.title()}")
    btn.connect("clicked", lambda *_, k=sort_key: on_sort(k))
    return btn


class HistoryEntryDialog(Gtk.Window):
    def __init__(self, parent, rec):
        super().__init__(title="Completed Task Details", transient_for=parent, modal=True)
        self.set_default_size(*scale_dialog_size(parent, 540, -1))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(16)
        self.set_child(root)

        grid = Gtk.Grid(column_spacing=14, row_spacing=6)
        el = float(rec.get("elapsed_sec") or 0.0)
        cpu = float(rec.get("cpu_sec") or 0.0)
        eff = f"{(cpu / el) * 100.0:.1f}%" if el > 0.5 else "N/A"
        rows = [
            ("Host:", f"{rec.get('host_name', 'Localhost')} ({rec.get('host_addr', 'localhost')})"),
            ("Project:", rec.get("project") or "Unknown"),
            ("Application:", rec.get("app_display") or rec.get("app") or "Unknown"),
            ("Plan Class:", rec.get("plan_class") or "-"),
            ("Task Name:", rec.get("name") or "Unknown"),
            ("Workunit:", rec.get("wu_name") or "-"),
            ("Resources:", rec.get("resources") or "1 CPU"),
            ("Status:", f"{rec.get('status_label', 'Completed')} (exit {rec.get('exit_status', 0)})"),
            ("Elapsed Time:", fmt_seconds(el)),
            ("CPU Time:", f"{fmt_seconds(cpu)}  ({eff} CPU eff.)"),
            ("Completed:", fmt_completed_full(rec.get("completed_ts"))),
        ]
        for idx, (k, v) in enumerate(rows):
            lk = Gtk.Label(label=k, xalign=0)
            lk.add_css_class("muted")
            lv = Gtk.Label(label=str(v), xalign=0, selectable=True, wrap=True, hexpand=True)
            grid.attach(lk, 0, idx, 1, 1)
            grid.attach(lv, 1, idx, 1, 1)
        root.append(grid)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, halign=Gtk.Align.END)
        b_close = Gtk.Button(label="Close")
        b_close.connect("clicked", lambda *_: self.close())
        btn_bar.append(b_close)
        root.append(btn_bar)


class HistoryPanel(Gtk.Box):
    """Completed Task History tab with filters, search, sticky sortable headers & export."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        self._all_entries = []
        self._filtered = []
        self._host_options = ["All Hosts"]
        self._host_filter = "all"
        self._status_filter = "all"
        self._query = ""
        self._sort_state = ("completed", True)
        self._syncing_hosts = False
        self._feedback_timer = None
        self._last_render_sig = None

        # Filter / action bar
        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        lbl_h = Gtk.Label(label="Host:")
        lbl_h.add_css_class("muted")
        self.dd_host = Gtk.DropDown.new_from_strings(["All Hosts"])
        self.dd_host.set_tooltip_text("Filter history by computer")
        self.dd_host.connect("notify::selected", self._on_host_filter_changed)

        lbl_s = Gtk.Label(label="Status:")
        lbl_s.add_css_class("muted")
        self.dd_status = Gtk.DropDown.new_from_strings(
            [HISTORY_STATUS_LABELS[m] for m in HISTORY_STATUS_FILTERS]
        )
        self.dd_status.set_tooltip_text("Filter history by completion status")
        self.dd_status.connect("notify::selected", self._on_status_filter_changed)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search app, task, project, host...")
        self.search_entry.set_size_request(230, -1)
        self.search_entry.set_hexpand(True)
        self.search_entry.connect("search-changed", self._on_search_changed)

        self.btn_export = Gtk.Button(label="💾 Export")
        self.btn_export.add_css_class("mini-btn")
        self.btn_export.set_tooltip_text("Export filtered or full task history to CSV or JSON")
        self.btn_export.connect("clicked", self._on_export_clicked)

        self.btn_clear = Gtk.Button(label="🗑 Clear")
        self.btn_clear.add_css_class("mini-btn")
        self.btn_clear.set_tooltip_text("Clear stored local task history (with confirmation)")
        self.btn_clear.connect("clicked", self._on_clear_clicked)

        for w in (lbl_h, self.dd_host, lbl_s, self.dd_status, self.search_entry, self.btn_export, self.btn_clear):
            top_bar.append(w)
        self.append(top_bar)

        # Summary bar
        sum_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.lbl_summary = Gtk.Label(xalign=0, hexpand=True)
        self.lbl_feedback = Gtk.Label(label="", xalign=1)
        self.lbl_feedback.add_css_class("muted")
        sum_bar.append(self.lbl_summary)
        sum_bar.append(self.lbl_feedback)
        self.append(sum_bar)

        # Sticky column header container
        self.hdr_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.append(self.hdr_box)

        # Scrollable rows container
        self.rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sc = Gtk.ScrolledWindow(vexpand=True)
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_overlay_scrolling(True)
        sc.set_child(self.rows_box)
        self.append(sc)

    def _show_feedback(self, text, is_err=False):
        if self._feedback_timer is not None:
            GLib.source_remove(self._feedback_timer)
            self._feedback_timer = None
        for cls in ("status-ok", "status-err", "muted"):
            self.lbl_feedback.remove_css_class(cls)
        self.lbl_feedback.add_css_class("status-err" if is_err else "status-ok")
        self.lbl_feedback.set_text(text)

        def _clear():
            self._feedback_timer = None
            self.lbl_feedback.set_text("")
            return False

        self._feedback_timer = GLib.timeout_add(3500, _clear)

    def _sync_host_options(self, configured_hosts):
        names = []
        seen = set()
        for h in (configured_hosts or []):
            n = (h.get("name") or h.get("host") or "Localhost").strip()
            if n and n.lower() not in seen:
                seen.add(n.lower())
                names.append(n)
        for rec in self._all_entries:
            n = (rec.get("host_name") or "").strip()
            if n and n.lower() not in seen:
                seen.add(n.lower())
                names.append(n)
        opts = ["All Hosts"] + names
        if opts != self._host_options:
            self._syncing_hosts = True
            try:
                cur_label = "All Hosts" if self._host_filter == "all" else self._host_filter
                self._host_options = opts
                self.dd_host.set_model(Gtk.StringList.new(opts))
                if cur_label in opts:
                    self.dd_host.set_selected(opts.index(cur_label))
                else:
                    self._host_filter = "all"
                    self.dd_host.set_selected(0)
            finally:
                self._syncing_hosts = False

    def _on_host_filter_changed(self, *_):
        if self._syncing_hosts:
            return
        idx = self.dd_host.get_selected()
        if idx <= 0 or idx >= len(self._host_options):
            self._host_filter = "all"
        else:
            self._host_filter = self._host_options[idx]
        self._last_render_sig = None
        self._render()

    def _on_status_filter_changed(self, *_):
        idx = self.dd_status.get_selected()
        if 0 <= idx < len(HISTORY_STATUS_FILTERS):
            self._status_filter = HISTORY_STATUS_FILTERS[idx]
            self._last_render_sig = None
            self._render()

    def _on_search_changed(self, entry):
        self._query = entry.get_text().strip()
        self._last_render_sig = None
        self._render()

    def _on_sort_clicked(self, col_key):
        self._sort_state = next_history_sort(self._sort_state[0], self._sort_state[1], col_key)
        self._last_render_sig = None
        self._render()

    def refresh(self, cfg=None, force=False):
        c = cfg or {}
        entries = get_history(
            retention_days=c.get("history_retention_days", 30),
            max_entries=c.get("history_max_entries", 5000),
        )
        self._all_entries = entries
        self._sync_host_options(c.get("hosts", []))
        if force:
            self._last_render_sig = None
        self._render(history_enabled=bool(c.get("history_enabled", True)))

    def _render(self, history_enabled=True):
        self._filtered = filter_and_sort_history(
            self._all_entries,
            host_filter=self._host_filter,
            status_filter=self._status_filter,
            query=self._query,
            sort_key=self._sort_state[0],
            sort_desc=self._sort_state[1],
        )
        stats = summarize_history(self._filtered)
        sum_markup = (
            f"<b>Today:</b> <span foreground='#4ade80'>{stats['today_completed']} ok</span>"
            + (f", <span foreground='#f87171'>{stats['today_errors']} err</span>" if stats["today_errors"] else "")
            + (f", <span foreground='#facc15'>{stats['today_aborted']} abrt</span>" if stats["today_aborted"] else "")
            + f"   │   <b>7d:</b> <span foreground='#4ade80'>{stats['week_completed']} ok</span>"
            + (f", <span foreground='#f87171'>{stats['week_errors']} err</span>" if stats["week_errors"] else "")
            + (f", <span foreground='#facc15'>{stats['week_aborted']} abrt</span>" if stats["week_aborted"] else "")
            + f"   │   <span foreground='#8fa6bf'>Showing {len(self._filtered)}/{len(self._all_entries)}</span>"
        )
        if not history_enabled:
            sum_markup += "   <span foreground='#facc15'>(History recording paused in Preferences)</span>"
        self.lbl_summary.set_markup(sum_markup)
        self.btn_export.set_sensitive(bool(self._all_entries))
        self.btn_clear.set_sensitive(bool(self._all_entries))

        top_ids = tuple(
            (r["id"], r["status"], r["elapsed_sec"], r["completed_ts"])
            for r in self._filtered[:_MAX_RENDER_ROWS]
        )
        sig = (self._sort_state, len(self._filtered), len(self._all_entries), top_ids)
        if sig == self._last_render_sig:
            return
        self._last_render_sig = sig

        clear_box(self.hdr_box)
        clear_box(self.rows_box)

        if not self._filtered:
            msg = (
                "No completed tasks recorded yet. Finished, failed, and aborted workunits will appear here automatically."
                if not self._all_entries
                else "No history entries match the active filter or search."
            )
            lbl = Gtk.Label(label=msg, xalign=0, wrap=True)
            lbl.add_css_class("muted")
            lbl.set_margin_top(6)
            self.rows_box.append(lbl)
            return

        cols = [
            ("HOST", 0.0, False, "host"),
            ("PROJECT", 0.0, False, "project"),
            ("APP", 0.0, False, "app"),
            ("TASK", 0.0, True, "name"),
            ("STATUS", 0.0, False, "status"),
            ("ELAPSED", 1.0, False, "elapsed"),
            ("CPU", 1.0, False, "cpu"),
            ("COMPLETED", 1.0, False, "completed"),
            ("", 1.0, False, None),
        ]
        sgs = [Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for _ in cols]

        hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        hdr_row.add_css_class("table-header-row")
        for col_i, (title, align, expand, skey) in enumerate(cols):
            w = _make_hist_col_header(title, align, expand, skey, self._sort_state, self._on_sort_clicked)
            sgs[col_i].add_widget(w)
            hdr_row.append(w)
        self.hdr_box.append(hdr_row)
        self.hdr_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        shown = self._filtered[:_MAX_RENDER_ROWS]
        for idx, rec in enumerate(shown):
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row_box.add_css_class("table-row")
            if idx % 2 == 1:
                row_box.add_css_class("table-row-alt")

            l_host = Gtk.Label(label=rec.get("host_name", "Localhost"), xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=14)
            l_host.add_css_class("accent")

            p_hex = get_project_hex(rec.get("project") or rec.get("app") or "Unknown")
            l_proj = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=16)
            l_proj.set_markup(f"<span foreground='{p_hex}'><b>{_esc(rec.get('project', 'Unknown'))}</b></span>")

            l_app = Gtk.Label(label=rec.get("app_display") or rec.get("app") or "Unknown", xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=22)

            l_name = Gtk.Label(label=rec.get("name", ""), xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
            l_name.set_tooltip_text(rec.get("name", ""))

            st = rec.get("status", "completed")
            l_st = Gtk.Label(label=rec.get("status_label", "Completed"), xalign=0, max_width_chars=15, ellipsize=Pango.EllipsizeMode.END)
            if st == "error":
                l_st.add_css_class("status-err")
            elif st == "aborted":
                l_st.add_css_class("status-warn")
            else:
                l_st.add_css_class("status-ok")

            l_el = Gtk.Label(label=fmt_seconds(rec.get("elapsed_sec", 0.0)), xalign=1)
            l_cpu = Gtk.Label(label=fmt_seconds(rec.get("cpu_sec", 0.0)), xalign=1)
            l_cpu.add_css_class("muted")
            l_ts = Gtk.Label(label=fmt_completed_short(rec.get("completed_ts")), xalign=1)
            l_ts.add_css_class("muted")

            b_info = Gtk.Button(label="ℹ")
            b_info.add_css_class("mini-btn")
            b_info.set_tooltip_text("Inspect completed task details")
            b_info.connect("clicked", lambda *_, r=rec: self._open_details(r))

            for col_i, w in enumerate((l_host, l_proj, l_app, l_name, l_st, l_el, l_cpu, l_ts, b_info)):
                sgs[col_i].add_widget(w)
                row_box.append(w)
            self.rows_box.append(row_box)

        if len(self._filtered) > _MAX_RENDER_ROWS:
            lbl_more = Gtk.Label(
                label=f"Showing latest {_MAX_RENDER_ROWS} of {len(self._filtered)} matching records — refine filter/search or Export for full history.",
                xalign=0,
            )
            lbl_more.add_css_class("muted")
            lbl_more.set_margin_top(6)
            self.rows_box.append(lbl_more)

    def _open_details(self, rec):
        parent = self.get_root()
        HistoryEntryDialog(parent if isinstance(parent, Gtk.Window) else None, rec).present()

    def _on_export_clicked(self, *_):
        if not self._all_entries:
            self._show_feedback("No history to export", is_err=True)
            return
        parent = self.get_root()
        win_parent = parent if isinstance(parent, Gtk.Window) else None
        dlg = Gtk.Window(title="Export Task History", transient_for=win_parent, modal=True)
        dlg.set_default_size(*scale_dialog_size(win_parent, 540, -1))
        dlg.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(dlg, win_parent)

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

        has_filter = self._host_filter != "all" or self._status_filter != "all" or bool(self._query)
        lbl = Gtk.Label(
            label=f"Export local Completed Task History ({len(self._filtered)} filtered / {len(self._all_entries)} total):",
            xalign=0,
            wrap=True,
        )
        box.append(lbl)

        fmt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        fmt_row.append(Gtk.Label(label="Format:"))
        dd_fmt = Gtk.DropDown.new_from_strings(["CSV (.csv)", "JSON (.json)"])
        fmt_row.append(dd_fmt)
        box.append(fmt_row)

        chk_filt = Gtk.CheckButton(label=f"Export filtered entries only ({len(self._filtered)} record(s))")
        chk_filt.set_active(has_filter)
        chk_filt.set_sensitive(has_filter)
        box.append(chk_filt)

        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        base_dir = os.path.expanduser("~")
        e_path = Gtk.Entry(text=os.path.join(base_dir, f"boinc-task-history-{stamp}.csv"), hexpand=True)
        box.append(e_path)

        def _on_fmt_changed(*_):
            p = e_path.get_text().strip()
            want_json = dd_fmt.get_selected() == 1
            if want_json and p.lower().endswith(".csv"):
                e_path.set_text(p[:-4] + ".json")
            elif not want_json and p.lower().endswith(".json"):
                e_path.set_text(p[:-5] + ".csv")

        dd_fmt.connect("notify::selected", _on_fmt_changed)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        b_cancel = Gtk.Button(label="Cancel")
        b_save = Gtk.Button(label="Export File")
        b_save.add_css_class("suggested-action")
        dlg.set_default_widget(b_save)

        def _do_export(*_):
            out_path = os.path.expanduser(e_path.get_text().strip())
            if not out_path:
                return
            items = self._filtered if (has_filter and chk_filt.get_active()) else self._all_entries
            try:
                if dd_fmt.get_selected() == 1 or out_path.lower().endswith(".json"):
                    n = export_history_json(items, out_path)
                else:
                    n = export_history_csv(items, out_path)
                dlg.close()
                self._show_feedback(f"Exported {n} record(s)")
            except OSError as exc:
                dlg.close()
                self._show_feedback(f"Export failed: {exc}", is_err=True)

        b_cancel.connect("clicked", lambda *_: dlg.close())
        b_save.connect("clicked", _do_export)
        e_path.connect("activate", _do_export)
        btn_row.append(b_cancel)
        btn_row.append(b_save)
        box.append(btn_row)
        dlg.present()

    def _on_clear_clicked(self, *_):
        if not self._all_entries:
            return
        parent = self.get_root()
        win_parent = parent if isinstance(parent, Gtk.Window) else None
        scope = self._host_filter if self._host_filter != "all" else None
        dlg = Gtk.Window(title="Clear Task History", transient_for=win_parent, modal=True)
        dlg.set_default_size(*scale_dialog_size(win_parent, 440, -1))
        dlg.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(dlg, win_parent)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (dlg.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        dlg.add_controller(key_ctrl)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        dlg.set_child(box)

        msg = (
            f"Permanently clear stored history for '{scope}'?"
            if scope
            else f"Permanently clear all {len(self._all_entries)} stored task history record(s)?"
        )
        box.append(Gtk.Label(label=msg, xalign=0, wrap=True))

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        b_cancel = Gtk.Button(label="Cancel")
        b_clear = Gtk.Button(label="Clear History")
        b_clear.add_css_class("status-err")

        def _confirm(*_):
            removed = clear_history(host_name=scope)
            dlg.close()
            self._all_entries = get_history()
            self._last_render_sig = None
            self._render()
            self._show_feedback(f"Cleared {removed} record(s)")

        b_cancel.connect("clicked", lambda *_: dlg.close())
        b_clear.connect("clicked", _confirm)
        btn_row.append(b_cancel)
        btn_row.append(b_clear)
        box.append(btn_row)
        dlg.present()
