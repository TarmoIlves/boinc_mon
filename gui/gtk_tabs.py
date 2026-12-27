import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from core.boinc_rpc import (
    format_app_version,
    format_cpu_eff,
    format_deadline_short,
    format_mb_compact,
    task_deadline_alert,
    task_efficiency_level,
)
from gui.gtk_theme import clear_box, get_project_hex

_OPT_COL_SPECS = (
    ("cpu_eff", "CPU EFF", "eff"),
    ("ckpt_age", "CKPT AGE", "ckpt_age"),
    ("ram", "RAM", "ram"),
    ("swap", "SWAP", "swap"),
    ("priority", "PRIORITY", "priority"),
)


def _active_optional_cols(task_columns):
    if not isinstance(task_columns, dict):
        return []
    return [(k, title, skey) for k, title, skey in _OPT_COL_SPECS if task_columns.get(k)]


def _apply_optional_cell(lbl, col_key, task, highlight_eff=True):
    for cls in ("muted", "accent", "status-ok", "status-warn", "status-err"):
        lbl.remove_css_class(cls)
    if col_key == "cpu_eff":
        txt = task.get("cpu_eff_str") or format_cpu_eff(task.get("cpu_eff_pct"))
        lbl.set_text(txt)
        lvl = task_efficiency_level(task)
        if lvl == "good":
            lbl.add_css_class("status-ok")
        elif lvl == "low" and highlight_eff:
            lbl.add_css_class("status-warn")
        else:
            lbl.add_css_class("muted")
        lbl.set_tooltip_text(f"CPU efficiency: {txt} (CPU {task.get('cpu', '-')} / Elapsed {task.get('elapsed', '-')})")
    elif col_key == "ckpt_age":
        txt = task.get("ckpt_age") or "-"
        lbl.set_text(txt)
        age_sec = task.get("ckpt_age_sec")
        if age_sec is not None and age_sec >= 1800.0:
            lbl.add_css_class("status-warn")
        else:
            lbl.add_css_class("muted")
        lbl.set_tooltip_text(f"Uncheckpointed CPU time: {txt}")
    elif col_key == "ram":
        txt = task.get("ram_str") or format_mb_compact(task.get("wss_mb"))
        lbl.set_text(txt)
        lbl.add_css_class("muted")
        lbl.set_tooltip_text(f"Working Set (RAM): {task.get('wss_mb', 0.0):.1f} MB")
    elif col_key == "swap":
        txt = task.get("swap_str") or format_mb_compact(task.get("swap_mb"))
        lbl.set_text(txt)
        lbl.add_css_class("muted")
        lbl.set_tooltip_text(f"Virtual / Swap: {task.get('swap_mb', 0.0):.1f} MB")
    elif col_key == "priority":
        txt = task.get("proj_priority_str") or "-"
        lbl.set_text(txt)
        lbl.add_css_class("muted")
        lbl.set_tooltip_text(f"Project scheduling priority: {txt}")


def _make_col_header(title, align, expand, sort_key=None, sort_state=("default", False), on_sort=None):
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
    btn.set_tooltip_text(f"Sort by {title.title()}")
    btn.connect("clicked", lambda *_, k=sort_key: on_sort(k))
    return btn


def _make_size_groups(col_specs):
    """Create one HORIZONTAL Gtk.SizeGroup per non-expanding column (None for expanding cols)."""
    return [
        None if expand else Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for expand in col_specs
    ]


def _append_aligned_row(parent, widgets, size_groups, spacing=12, css_classes=()):
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
    for cls in css_classes:
        row.add_css_class(cls)
    for w, sg in zip(widgets, size_groups):
        if sg is not None:
            sg.add_widget(w)
        row.append(w)
    parent.append(row)
    return row


class RunningTasksPanel(Gtk.Box):
    def __init__(self, on_task_action, on_sort=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, vexpand=True)
        self.on_task_action = on_task_action
        self.on_sort = on_sort
        self._widgets = {}
        self._hdr_btns = {}
        self._size_groups = []
        self._opt_col_sig = ()
        self._built = False

        self.hdr_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.append(self.hdr_box)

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
        self._opt_col_sig = ()
        self._built = False
        clear_box(self.hdr_box)

    def update(self, running, sort_state=("default", False), task_columns=None, highlight_eff=True):
        if not running:
            self.reset()
            clear_box(self.container)
            self.container.append(Gtk.Label(label="No tasks currently executing.", xalign=0))
            return

        keys = [t["name"] for t in running]
        opt_cols = _active_optional_cols(task_columns)
        opt_sig = tuple(k for k, _t, _s in opt_cols)
        headers = [
            ("APPLICATION", 0, False, "app"),
            ("TASK NAME", 0, True, "name"),
            ("RESOURCES", 0, False, None),
            ("PROGRESS", 0.5, False, "progress"),
            ("ELAPSED", 1, False, "elapsed"),
            ("CPU TIME", 1, False, "cpu"),
            ("REMAINING", 1, False, "remaining"),
        ]
        for _ck, c_title, c_skey in opt_cols:
            headers.append((c_title, 1, False, c_skey))
        headers.extend([
            ("DEADLINE", 1, False, "deadline"),
            ("ACTIONS", 0.5, False, None),
        ])
        if (not self._built) or list(self._widgets.keys()) != keys or opt_sig != self._opt_col_sig:
            self._widgets.clear()
            self._hdr_btns.clear()
            self._opt_col_sig = opt_sig
            clear_box(self.hdr_box)
            clear_box(self.container)

            sgs = _make_size_groups([expand for _, _, expand, _ in headers])
            self._size_groups = sgs

            hdr_widgets = []
            for title, align, expand, s_key in headers:
                hdr_w = _make_col_header(title, align, expand, s_key, sort_state, self.on_sort)
                hdr_widgets.append(hdr_w)
                if s_key:
                    self._hdr_btns[s_key] = (hdr_w, title)
            _append_aligned_row(
                self.hdr_box, hdr_widgets, sgs, spacing=14, css_classes=("table-header-row",)
            )
            self.hdr_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

            for idx, t in enumerate(running):
                tname = t["name"]
                app_hex = get_project_hex(t["app"])
                safe_app = GLib.markup_escape_text(t["app"])
                ver_s = t.get("ver_str") or format_app_version(t.get("ver_num"))
                lbl_app = Gtk.Label(xalign=0)
                if ver_s and ver_s not in t["app"]:
                    safe_ver = GLib.markup_escape_text(ver_s)
                    lbl_app.set_markup(
                        f'<span foreground="{app_hex}" weight="bold">{safe_app}</span> '
                        f'<span foreground="#8fa6bf">{safe_ver}</span>'
                    )
                else:
                    lbl_app.set_markup(f'<span foreground="{app_hex}" weight="bold">{safe_app}</span>')
                p_cls = t.get("plan_class") or ""
                if ver_s or p_cls:
                    tip_parts = [t["app"]]
                    if ver_s:
                        tip_parts.append(f"v{ver_s}")
                    if p_cls:
                        tip_parts.append(f"({p_cls})")
                    lbl_app.set_tooltip_text(" ".join(tip_parts))

                lbl_name = Gtk.Label(label=tname, xalign=0, hexpand=True, ellipsize=3)
                res_txt = t.get("resources") or "1 CPU"
                lbl_res = Gtk.Label(label=res_txt, xalign=0, ellipsize=3)
                lbl_res.set_max_width_chars(22)
                lbl_res.set_tooltip_text(res_txt)
                lbl_res.add_css_class("accent" if "gpu" in res_txt.lower() else "muted")

                pbar = Gtk.ProgressBar(show_text=True, valign=Gtk.Align.CENTER)
                pbar.set_size_request(175, -1)

                lbl_el = Gtk.Label(xalign=1)
                lbl_cpu = Gtk.Label(xalign=1)
                lbl_cpu.add_css_class("muted")
                lbl_rem = Gtk.Label(xalign=1)
                lbl_rem.add_css_class("accent")
                lbl_dl = Gtk.Label(xalign=1)
                lbl_dl.add_css_class("muted")
                opt_lbls = {}
                for ck, _ct, _cs in opt_cols:
                    ol = Gtk.Label(xalign=1)
                    ol.add_css_class("muted")
                    opt_lbls[ck] = ol

                act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, valign=Gtk.Align.CENTER)
                btn_info = Gtk.Button(label="ℹ")
                btn_info.add_css_class("mini-btn")
                btn_info.set_tooltip_text("Task Properties")
                btn_info.connect("clicked", lambda *_, k=tname: self.on_task_action(self._widgets[k]["data"], "properties"))
                btn_sus = Gtk.Button(label="⏸")
                btn_sus.add_css_class("mini-btn")
                btn_sus.set_tooltip_text("Suspend task")
                btn_sus.connect("clicked", lambda *_, k=tname: self.on_task_action(self._widgets[k]["data"], "suspend"))
                btn_ab = Gtk.Button(label="✕")
                btn_ab.add_css_class("mini-btn")
                btn_ab.set_tooltip_text("Abort task")
                btn_ab.connect("clicked", lambda *_, k=tname: self.on_task_action(self._widgets[k]["data"], "abort"))
                act_box.append(btn_info)
                act_box.append(btn_sus)
                act_box.append(btn_ab)

                row_widgets = [lbl_app, lbl_name, lbl_res, pbar, lbl_el, lbl_cpu, lbl_rem]
                row_widgets.extend(opt_lbls[ck] for ck, _ct, _cs in opt_cols)
                row_widgets.extend([lbl_dl, act_box])

                row_classes = ("table-row", "table-row-alt") if (idx % 2 == 1) else ("table-row",)
                _append_aligned_row(
                    self.container,
                    row_widgets,
                    sgs,
                    spacing=14,
                    css_classes=row_classes,
                )

                self._widgets[tname] = {
                    "data": t,
                    "res": lbl_res,
                    "pbar": pbar,
                    "el": lbl_el,
                    "cpu": lbl_cpu,
                    "rem": lbl_rem,
                    "dl": lbl_dl,
                    "opt": opt_lbls,
                }

            self._built = True

        cur_key, cur_desc = sort_state
        for s_key, (btn, title) in self._hdr_btns.items():
            active = cur_key == s_key
            arrow = (" ▼" if cur_desc else " ▲") if active else ""
            btn.set_label(f"{title}{arrow}")
            if active:
                btn.add_css_class("col-hdr-active")
            else:
                btn.remove_css_class("col-hdr-active")

        for t in running:
            w = self._widgets[t["name"]]
            w["data"] = t
            w["pbar"].set_fraction(t["fraction"])
            pct = t["fraction"] * 100
            for cls in ("prog-low", "prog-mid", "prog-high"):
                w["pbar"].remove_css_class(cls)
            w["pbar"].add_css_class("prog-low" if pct < 25 else ("prog-mid" if pct < 75 else "prog-high"))
            w["el"].set_text(t["elapsed"])
            w["cpu"].set_text(t["cpu"])
            for ck, ol in w.get("opt", {}).items():
                _apply_optional_cell(ol, ck, t, highlight_eff=highlight_eff)
            dl_alert = task_deadline_alert(t)
            dl_short = t.get("deadline_short") or format_deadline_short(t.get("deadline_ts"))
            for cls in ("accent", "status-warn", "status-err"):
                w["rem"].remove_css_class(cls)
            for cls in ("muted", "status-warn", "status-err"):
                w["dl"].remove_css_class(cls)
            if dl_alert == "critical":
                w["rem"].set_text(f"! {t['remaining']}")
                w["rem"].add_css_class("status-err")
                tip = f"Deadline critical (<=3h/overdue): {t.get('deadline', 'N/A')}"
                w["rem"].set_tooltip_text(tip)
                w["dl"].set_text(f"! {dl_short}")
                w["dl"].add_css_class("status-err")
                w["dl"].set_tooltip_text(tip)
            elif dl_alert == "warn":
                w["rem"].set_text(f"! {t['remaining']}")
                w["rem"].add_css_class("status-warn")
                tip = f"Deadline approaching (<=12h): {t.get('deadline', 'N/A')}"
                w["rem"].set_tooltip_text(tip)
                w["dl"].set_text(f"! {dl_short}")
                w["dl"].add_css_class("status-warn")
                w["dl"].set_tooltip_text(tip)
            else:
                w["rem"].set_text(t["remaining"])
                w["rem"].add_css_class("accent")
                tip = f"Deadline: {t.get('deadline', 'N/A')}"
                w["rem"].set_tooltip_text(tip)
                w["dl"].set_text(dl_short)
                w["dl"].add_css_class("muted")
                w["dl"].set_tooltip_text(tip)


def task_selection_key(task, include_host=False):
    if include_host:
        return (task.get("host_idx", 0), task.get("project_url", ""), task.get("name", ""))
    return (task.get("project_url", ""), task.get("name", ""))


def populate_tasks_grid(
    container,
    tasks,
    on_task_action,
    sort_state=("default", False),
    on_sort=None,
    selected_keys=None,
    on_toggle_select=None,
    on_toggle_all=None,
    show_host=False,
    header_container=None,
    task_columns=None,
    highlight_eff=True,
):
    clear_box(container)
    if header_container is not None:
        clear_box(header_container)
    if not tasks:
        container._col_size_groups = []
        container.append(Gtk.Label(label="No tasks matching current filter.", xalign=0))
        return

    use_select = selected_keys is not None and on_toggle_select is not None
    opt_cols = _active_optional_cols(task_columns)
    headers = []
    if show_host:
        headers.append(("HOST", 0, False, "host"))
    headers.extend([
        ("APPLICATION", 0, False, "app"),
        ("TASK NAME", 0, True, "name"),
        ("RESOURCES", 0, False, None),
        ("STATE", 0, False, "state"),
        ("PROGRESS", 0.5, False, "progress"),
        ("REMAINING", 1, False, "remaining"),
    ])
    for _ck, c_title, c_skey in opt_cols:
        headers.append((c_title, 1, False, c_skey))
    headers.extend([
        ("DEADLINE", 1, False, "deadline"),
        ("ACTIONS", 0.5, False, None),
    ])

    col_expands = ([False] if use_select else []) + [expand for _, _, expand, _ in headers]
    sgs = _make_size_groups(col_expands)
    container._col_size_groups = sgs

    hdr_widgets = []
    if use_select:
        visible_keys = [task_selection_key(t, include_host=show_host) for t in tasks]
        all_checked = bool(visible_keys) and all(k in selected_keys for k in visible_keys)
        chk_all = Gtk.CheckButton(active=all_checked)
        chk_all.set_tooltip_text("Select / deselect all visible tasks")
        if on_toggle_all is not None:
            chk_all.connect("toggled", lambda b, ks=visible_keys: on_toggle_all(ks, b.get_active()))
        hdr_widgets.append(chk_all)

    for title, align, expand, s_key in headers:
        hdr_widgets.append(_make_col_header(title, align, expand, s_key, sort_state, on_sort))

    hdr_target = header_container if header_container is not None else container
    _append_aligned_row(hdr_target, hdr_widgets, sgs, spacing=12, css_classes=("table-header-row",))
    hdr_target.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

    for idx, t in enumerate(tasks):
        t_key = task_selection_key(t, include_host=show_host)
        row_widgets = []
        if use_select:
            chk = Gtk.CheckButton(active=t_key in selected_keys)
            chk.connect("toggled", lambda b, k=t_key: on_toggle_select(k, b.get_active()))
            row_widgets.append(chk)

        if show_host:
            h_lbl_txt = t.get("host_name") or t.get("host_addr") or "Localhost"
            lbl_host = Gtk.Label(label=h_lbl_txt, xalign=0, ellipsize=3)
            lbl_host.set_max_width_chars(16)
            lbl_host.add_css_class("accent")
            lbl_host.set_tooltip_text(f"{h_lbl_txt} ({t.get('host_addr') or 'localhost'})")
            row_widgets.append(lbl_host)

        app_hex = get_project_hex(t["app"])
        safe_app = GLib.markup_escape_text(t["app"])
        ver_s = t.get("ver_str") or format_app_version(t.get("ver_num"))
        lbl_app = Gtk.Label(xalign=0)
        if ver_s and ver_s not in t["app"]:
            safe_ver = GLib.markup_escape_text(ver_s)
            lbl_app.set_markup(
                f'<span foreground="{app_hex}" weight="bold">{safe_app}</span> '
                f'<span foreground="#8fa6bf">{safe_ver}</span>'
            )
        else:
            lbl_app.set_markup(f'<span foreground="{app_hex}" weight="bold">{safe_app}</span>')
        p_cls = t.get("plan_class") or ""
        if ver_s or p_cls:
            tip_parts = [t["app"]]
            if ver_s:
                tip_parts.append(f"v{ver_s}")
            if p_cls:
                tip_parts.append(f"({p_cls})")
            lbl_app.set_tooltip_text(" ".join(tip_parts))

        lbl_name = Gtk.Label(label=t["name"], xalign=0, hexpand=True, ellipsize=3)

        res_txt = t.get("resources") or "1 CPU"
        lbl_res = Gtk.Label(label=res_txt, xalign=0, ellipsize=3)
        lbl_res.set_max_width_chars(20)
        lbl_res.set_tooltip_text(res_txt)
        lbl_res.add_css_class("accent" if "gpu" in res_txt.lower() else "muted")

        lbl_st = Gtk.Label(label=t["state_label"], xalign=0)
        lbl_st.add_css_class("status-ok" if t["state_key"] == "running" else ("status-err" if t["state_key"] == "error" else "status-warn"))

        pbar = Gtk.ProgressBar(fraction=t["fraction"], show_text=True, valign=Gtk.Align.CENTER)
        pbar.set_size_request(175, -1)
        pct = t["fraction"] * 100
        pbar.add_css_class("prog-low" if pct < 25 else ("prog-mid" if pct < 75 else "prog-high"))

        dl_alert = task_deadline_alert(t)
        dl_short = t.get("deadline_short") or format_deadline_short(t.get("deadline_ts"))
        rem_txt = f"! {t['remaining']}" if dl_alert else t["remaining"]
        dl_txt = f"! {dl_short}" if dl_alert else dl_short
        lbl_rem = Gtk.Label(label=rem_txt, xalign=1)
        lbl_dl = Gtk.Label(label=dl_txt, xalign=1)
        if dl_alert == "critical":
            tip = f"Deadline critical (<=3h/overdue): {t.get('deadline', 'N/A')}"
            lbl_rem.add_css_class("status-err")
            lbl_rem.set_tooltip_text(tip)
            lbl_dl.add_css_class("status-err")
            lbl_dl.set_tooltip_text(tip)
        elif dl_alert == "warn":
            tip = f"Deadline approaching (<=12h): {t.get('deadline', 'N/A')}"
            lbl_rem.add_css_class("status-warn")
            lbl_rem.set_tooltip_text(tip)
            lbl_dl.add_css_class("status-warn")
            lbl_dl.set_tooltip_text(tip)
        else:
            tip = f"Deadline: {t.get('deadline', 'N/A')}"
            lbl_rem.add_css_class("accent")
            lbl_rem.set_tooltip_text(tip)
            lbl_dl.add_css_class("muted")
            lbl_dl.set_tooltip_text(tip)

        act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, valign=Gtk.Align.CENTER)
        btn_info = Gtk.Button(label="ℹ")
        btn_info.add_css_class("mini-btn")
        btn_info.set_tooltip_text("Task Properties")
        btn_info.connect("clicked", lambda *_, task=t: on_task_action(task, "properties"))

        toggle_act = "resume" if t["suspended"] else "suspend"
        btn_toggle = Gtk.Button(label="▶" if t["suspended"] else "⏸")
        btn_toggle.add_css_class("mini-btn")
        btn_toggle.set_tooltip_text("Resume task" if t["suspended"] else "Suspend task")
        btn_toggle.connect("clicked", lambda *_, task=t, act=toggle_act: on_task_action(task, act))

        btn_abort = Gtk.Button(label="✕")
        btn_abort.add_css_class("mini-btn")
        btn_abort.set_tooltip_text("Abort task")
        btn_abort.connect("clicked", lambda *_, task=t: on_task_action(task, "abort"))

        act_box.append(btn_info)
        act_box.append(btn_toggle)
        act_box.append(btn_abort)

        opt_cells = []
        for ck, _ct, _cs in opt_cols:
            ol = Gtk.Label(xalign=1)
            _apply_optional_cell(ol, ck, t, highlight_eff=highlight_eff)
            opt_cells.append(ol)

        row_widgets.extend([lbl_app, lbl_name, lbl_res, lbl_st, pbar, lbl_rem])
        row_widgets.extend(opt_cells)
        row_widgets.extend([lbl_dl, act_box])
        row_classes = ("table-row", "table-row-alt") if (idx % 2 == 1) else ("table-row",)
        _append_aligned_row(container, row_widgets, sgs, spacing=12, css_classes=row_classes)


def populate_transfers_grid(
    container,
    transfers,
    on_retry_transfer,
    on_abort_transfer=None,
    show_host=False,
    header_container=None,
):
    clear_box(container)
    if header_container is not None:
        clear_box(header_container)
    if not transfers:
        container._col_size_groups = []
        container.append(Gtk.Label(label="No active or pending file transfers.", xalign=0))
        return

    headers = []
    if show_host:
        headers.append(("HOST", 0, False))
    headers.extend([
        ("DIRECTION", 0, False),
        ("FILE NAME", 0, True),
        ("SIZE", 1, False),
        ("PROGRESS", 0.5, False),
        ("STATUS", 0, False),
        ("ACTIONS", 0.5, False),
    ])

    sgs = _make_size_groups([expand for _, _, expand in headers])
    container._col_size_groups = sgs

    hdr_widgets = []
    for title, align, expand in headers:
        h_lbl = Gtk.Label(label=title, xalign=align, hexpand=expand)
        h_lbl.add_css_class("muted")
        hdr_widgets.append(h_lbl)

    hdr_target = header_container if header_container is not None else container
    _append_aligned_row(hdr_target, hdr_widgets, sgs, spacing=16, css_classes=("table-header-row",))
    hdr_target.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

    for idx, ft in enumerate(transfers):
        row_widgets = []
        if show_host:
            h_lbl_txt = ft.get("host_name") or ft.get("host_addr") or "Localhost"
            lbl_host = Gtk.Label(label=h_lbl_txt, xalign=0, ellipsize=3)
            lbl_host.set_max_width_chars(16)
            lbl_host.add_css_class("accent")
            lbl_host.set_tooltip_text(f"{h_lbl_txt} ({ft.get('host_addr') or 'localhost'})")
            row_widgets.append(lbl_host)

        lbl_dir = Gtk.Label(label=ft["direction"], xalign=0)
        lbl_dir.add_css_class("accent")

        lbl_name = Gtk.Label(label=ft["name"], xalign=0, hexpand=True, ellipsize=3)
        lbl_size = Gtk.Label(label=f"{ft['size_mb']:.1f} MB", xalign=1)
        lbl_size.add_css_class("muted")

        pbar = Gtk.ProgressBar(fraction=ft["fraction"], show_text=True, valign=Gtk.Align.CENTER)
        pbar.set_size_request(180, -1)

        lbl_st = Gtk.Label(label=ft["status"], xalign=0)
        lbl_st.add_css_class("status-warn")

        act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, valign=Gtk.Align.CENTER)
        btn_retry = Gtk.Button(label="↻ Retry")
        btn_retry.add_css_class("mini-btn")
        btn_retry.set_tooltip_text("Retry file transfer now")
        btn_retry.connect("clicked", lambda *_, item=ft: on_retry_transfer(item))
        act_box.append(btn_retry)

        if on_abort_transfer is not None:
            btn_abort = Gtk.Button(label="✕")
            btn_abort.add_css_class("mini-btn")
            btn_abort.set_tooltip_text("Abort File Transfer")
            btn_abort.connect("clicked", lambda *_, item=ft: on_abort_transfer(item))
            act_box.append(btn_abort)

        row_widgets.extend([lbl_dir, lbl_name, lbl_size, pbar, lbl_st, act_box])
        row_classes = ("table-row", "table-row-alt") if (idx % 2 == 1) else ("table-row",)
        _append_aligned_row(container, row_widgets, sgs, spacing=16, css_classes=row_classes)
