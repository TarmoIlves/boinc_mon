import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from core.boinc_rpc import format_app_version, format_deadline_short, task_deadline_alert
from gui.gtk_theme import clear_box, get_project_hex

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


class RunningTasksPanel(Gtk.ScrolledWindow):
    def __init__(self, on_task_action, on_sort=None):
        super().__init__(vexpand=True)
        self.on_task_action = on_task_action
        self.on_sort = on_sort
        self._widgets = {}
        self._hdr_btns = {}
        self._grid = None

        self.container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.set_child(self.container)

    def reset(self):
        self._widgets.clear()
        self._hdr_btns.clear()
        self._grid = None

    def update(self, running, sort_state=("default", False)):
        if not running:
            self.reset()
            clear_box(self.container)
            self.container.append(Gtk.Label(label="No tasks currently executing.", xalign=0))
            return

        keys = [t["name"] for t in running]
        headers = [
            ("APPLICATION", 0, False, "app"),
            ("TASK NAME", 0, True, "name"),
            ("RESOURCES", 0, False, None),
            ("PROGRESS", 0.5, False, "progress"),
            ("ELAPSED", 1, False, "elapsed"),
            ("CPU TIME", 1, False, "cpu"),
            ("REMAINING", 1, False, "remaining"),
            ("DEADLINE", 1, False, "deadline"),
            ("ACTIONS", 0.5, False, None),
        ]
        if self._grid is None or list(self._widgets.keys()) != keys:
            self._widgets.clear()
            self._hdr_btns.clear()
            clear_box(self.container)
            grid = Gtk.Grid(column_spacing=14, row_spacing=6)
            for col_idx, (title, align, expand, s_key) in enumerate(headers):
                hdr_w = _make_col_header(title, align, expand, s_key, sort_state, self.on_sort)
                grid.attach(hdr_w, col_idx, 0, 1, 1)
                if s_key:
                    self._hdr_btns[s_key] = (hdr_w, title)
            grid.attach(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), 0, 1, len(headers), 1)

            for idx, t in enumerate(running):
                r_idx = idx + 2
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

                pbar = Gtk.ProgressBar(show_text=True)
                pbar.set_size_request(175, -1)

                lbl_el = Gtk.Label(xalign=1)
                lbl_cpu = Gtk.Label(xalign=1)
                lbl_cpu.add_css_class("muted")
                lbl_rem = Gtk.Label(xalign=1)
                lbl_rem.add_css_class("accent")
                lbl_dl = Gtk.Label(xalign=1)
                lbl_dl.add_css_class("muted")

                act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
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

                grid.attach(lbl_app, 0, r_idx, 1, 1)
                grid.attach(lbl_name, 1, r_idx, 1, 1)
                grid.attach(lbl_res, 2, r_idx, 1, 1)
                grid.attach(pbar, 3, r_idx, 1, 1)
                grid.attach(lbl_el, 4, r_idx, 1, 1)
                grid.attach(lbl_cpu, 5, r_idx, 1, 1)
                grid.attach(lbl_rem, 6, r_idx, 1, 1)
                grid.attach(lbl_dl, 7, r_idx, 1, 1)
                grid.attach(act_box, 8, r_idx, 1, 1)

                self._widgets[tname] = {
                    "data": t,
                    "res": lbl_res,
                    "pbar": pbar,
                    "el": lbl_el,
                    "cpu": lbl_cpu,
                    "rem": lbl_rem,
                    "dl": lbl_dl,
                }

            self._grid = grid
            self.container.append(grid)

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
):
    clear_box(container)
    if not tasks:
        container.append(Gtk.Label(label="No tasks matching current filter.", xalign=0))
        return

    use_select = selected_keys is not None and on_toggle_select is not None
    col_off = 1 if use_select else 0
    grid = Gtk.Grid(column_spacing=12, row_spacing=6)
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
        ("DEADLINE", 1, False, "deadline"),
        ("ACTIONS", 0.5, False, None),
    ])
    if use_select:
        visible_keys = [task_selection_key(t, include_host=show_host) for t in tasks]
        all_checked = bool(visible_keys) and all(k in selected_keys for k in visible_keys)
        chk_all = Gtk.CheckButton(active=all_checked)
        chk_all.set_tooltip_text("Select / deselect all visible tasks")
        if on_toggle_all is not None:
            chk_all.connect("toggled", lambda b, ks=visible_keys: on_toggle_all(ks, b.get_active()))
        grid.attach(chk_all, 0, 0, 1, 1)

    for col_idx, (title, align, expand, s_key) in enumerate(headers):
        hdr_w = _make_col_header(title, align, expand, s_key, sort_state, on_sort)
        grid.attach(hdr_w, col_idx + col_off, 0, 1, 1)

    grid.attach(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), 0, 1, len(headers) + col_off, 1)

    for idx, t in enumerate(tasks):
        r_idx = idx + 2
        t_key = task_selection_key(t, include_host=show_host)
        if use_select:
            chk = Gtk.CheckButton(active=t_key in selected_keys)
            chk.connect("toggled", lambda b, k=t_key: on_toggle_select(k, b.get_active()))
            grid.attach(chk, 0, r_idx, 1, 1)

        c_pos = col_off
        if show_host:
            h_lbl_txt = t.get("host_name") or t.get("host_addr") or "Localhost"
            lbl_host = Gtk.Label(label=h_lbl_txt, xalign=0, ellipsize=3)
            lbl_host.set_max_width_chars(16)
            lbl_host.add_css_class("accent")
            lbl_host.set_tooltip_text(f"{h_lbl_txt} ({t.get('host_addr') or 'localhost'})")
            grid.attach(lbl_host, c_pos, r_idx, 1, 1)
            c_pos += 1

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

        pbar = Gtk.ProgressBar(fraction=t["fraction"], show_text=True)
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

        act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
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

        grid.attach(lbl_app, c_pos + 0, r_idx, 1, 1)
        grid.attach(lbl_name, c_pos + 1, r_idx, 1, 1)
        grid.attach(lbl_res, c_pos + 2, r_idx, 1, 1)
        grid.attach(lbl_st, c_pos + 3, r_idx, 1, 1)
        grid.attach(pbar, c_pos + 4, r_idx, 1, 1)
        grid.attach(lbl_rem, c_pos + 5, r_idx, 1, 1)
        grid.attach(lbl_dl, c_pos + 6, r_idx, 1, 1)
        grid.attach(act_box, c_pos + 7, r_idx, 1, 1)

    container.append(grid)

def populate_transfers_grid(container, transfers, on_retry_transfer, on_abort_transfer=None):
    clear_box(container)
    if not transfers:
        container.append(Gtk.Label(label="No active or pending file transfers.", xalign=0))
        return

    grid = Gtk.Grid(column_spacing=16, row_spacing=6)
    headers = [
        ("DIRECTION", 0, False),
        ("FILE NAME", 0, True),
        ("SIZE", 1, False),
        ("PROGRESS", 0.5, False),
        ("STATUS", 0, False),
        ("ACTIONS", 0.5, False),
    ]
    for col_idx, (title, align, expand) in enumerate(headers):
        h_lbl = Gtk.Label(label=title, xalign=align, hexpand=expand)
        h_lbl.add_css_class("muted")
        grid.attach(h_lbl, col_idx, 0, 1, 1)

    grid.attach(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), 0, 1, len(headers), 1)

    for idx, ft in enumerate(transfers):
        r_idx = idx + 2
        lbl_dir = Gtk.Label(label=ft["direction"], xalign=0)
        lbl_dir.add_css_class("accent")

        lbl_name = Gtk.Label(label=ft["name"], xalign=0, hexpand=True, ellipsize=3)
        lbl_size = Gtk.Label(label=f"{ft['size_mb']:.1f} MB", xalign=1)
        lbl_size.add_css_class("muted")

        pbar = Gtk.ProgressBar(fraction=ft["fraction"], show_text=True)
        pbar.set_size_request(180, -1)

        lbl_st = Gtk.Label(label=ft["status"], xalign=0)
        lbl_st.add_css_class("status-warn")

        act_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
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

        grid.attach(lbl_dir, 0, r_idx, 1, 1)
        grid.attach(lbl_name, 1, r_idx, 1, 1)
        grid.attach(lbl_size, 2, r_idx, 1, 1)
        grid.attach(pbar, 3, r_idx, 1, 1)
        grid.attach(lbl_st, 4, r_idx, 1, 1)
        grid.attach(act_box, 5, r_idx, 1, 1)

    container.append(grid)

