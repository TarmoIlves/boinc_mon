import threading
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from core import boinc_app_config
from gui.gtk_theme import clear_box, scale_dialog_size, style_dialog_window


def _opt_float_text(val):
    if val is None:
        return ""
    f = float(val)
    return str(int(f)) if f == int(f) else f"{f:.4f}".rstrip("0").rstrip(".")


def _parse_entry_float(entry, label, allow_zero=True):
    txt = entry.get_text().strip()
    if not txt:
        return None
    try:
        v = float(txt)
    except ValueError:
        raise ValueError(f"Invalid {label}: {txt!r}")
    if v < 0.0 or (not allow_zero and v <= 0.0):
        raise ValueError(f"{label} must be {'>= 0' if allow_zero else '> 0'}")
    return v


class AppConfigDialog(Gtk.Window):
    """Per-project app_config.xml editor via direct BOINC TCP GUI RPC."""

    def __init__(self, parent, cfg, active_host, data_dir, projects, on_done, initial_project_url=None):
        host_name = (active_host or {}).get("name", "Host")
        sw, sh = scale_dialog_size(parent, 780, 620)
        super().__init__(
            title=f"Project App Config (app_config.xml) — {host_name}",
            transient_for=parent,
            modal=True,
            default_width=sw,
            default_height=sh,
        )
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.cfg = cfg or {}
        self.active_host = active_host or {"name": "Localhost", "host": None, "passwd": None}
        self.hosts = list(self.cfg.get("hosts") or [self.active_host])
        self.data_dir = data_dir
        self.projects = list(projects or [])
        self.on_done = on_done

        self._base_xml = boinc_app_config.BASE_APP_CONFIG_XML
        self._known_apps = []
        self._known_plans = {}
        self._app_rows = []
        self._av_rows = []
        self._host_checks = []
        self._syncing_tabs = False
        self._prev_page = 0
        self._raw_page_idx = 2
        self._busy = False

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if (kv == Gdk.KEY_Escape and not self._busy) else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(14)
        self.set_child(root)

        # Project selector bar
        proj_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_p = Gtk.Label(label="Project:")
        lbl_p.add_css_class("muted")
        proj_labels = [f"{p.get('name', p.get('url', ''))}" for p in self.projects] or ["(No projects attached)"]
        self.dd_project = Gtk.DropDown.new_from_strings(proj_labels)
        self.dd_project.set_hexpand(True)
        init_idx = 0
        if initial_project_url and self.projects:
            norm_init = initial_project_url.strip().rstrip("/").lower()
            for i, p in enumerate(self.projects):
                if (p.get("url") or "").strip().rstrip("/").lower() == norm_init:
                    init_idx = i
                    break
        self.dd_project.set_selected(init_idx)
        self.dd_project.set_sensitive(bool(self.projects))
        self.dd_project.connect("notify::selected", lambda *_: self._load_selected_project())
        proj_bar.append(lbl_p)
        proj_bar.append(self.dd_project)
        root.append(proj_bar)

        self.lbl_status = Gtk.Label(label="Select a project to load app_config.xml...", xalign=0, wrap=True)
        self.lbl_status.add_css_class("muted")
        root.append(self.lbl_status)

        self.nb = Gtk.Notebook(vexpand=True)
        self.nb.connect("switch-page", self._on_tab_switched)
        root.append(self.nb)

        # Tab 1: Project & Apps
        sc_apps = Gtk.ScrolledWindow(vexpand=True)
        apps_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(apps_wrap, f"set_margin_{m}")(12)
        sc_apps.set_child(apps_wrap)

        g_top = Gtk.Grid(column_spacing=12, row_spacing=8)
        g_top.attach(Gtk.Label(label="Project Max Concurrent (0 = unlimited):", xalign=0), 0, 0, 1, 1)
        self.spin_proj_mc = Gtk.SpinButton.new_with_range(0, 512, 1)
        self.spin_proj_mc.set_tooltip_text("Maximum simultaneous tasks across all apps in this project (0 = unlimited)")
        g_top.attach(self.spin_proj_mc, 1, 0, 1, 1)

        self.chk_rri = Gtk.CheckButton(label="Report completed results immediately for this project")
        g_top.attach(self.chk_rri, 0, 1, 2, 1)
        apps_wrap.append(g_top)

        apps_wrap.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        app_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_ah = Gtk.Label(label="PER-APPLICATION RULES (<app>)", xalign=0, hexpand=True)
        lbl_ah.add_css_class("section-title")
        self.dd_known_app = Gtk.DropDown.new_from_strings(["(Custom app name)"])
        self.dd_known_app.set_tooltip_text("Auto-discovered internal BOINC application names for this project")
        btn_add_app = Gtk.Button(label="+ Add App")
        btn_add_app.add_css_class("mini-btn")
        btn_add_app.connect("clicked", self._on_add_app_clicked)
        for w in (lbl_ah, self.dd_known_app, btn_add_app):
            app_hdr.append(w)
        apps_wrap.append(app_hdr)

        self.apps_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        apps_wrap.append(self.apps_list_box)
        self.nb.append_page(sc_apps, Gtk.Label(label="Project & Apps"))

        # Tab 2: App Versions & Cmdline
        sc_av = Gtk.ScrolledWindow(vexpand=True)
        av_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(av_wrap, f"set_margin_{m}")(12)
        sc_av.set_child(av_wrap)

        av_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_avh = Gtk.Label(
            label="APP VERSION OVERRIDES (<app_version>: avg_ncpus, ngpus, cmdline)",
            xalign=0,
            hexpand=True,
        )
        lbl_avh.add_css_class("section-title")
        btn_add_av = Gtk.Button(label="+ Add App Version")
        btn_add_av.add_css_class("mini-btn")
        btn_add_av.connect("clicked", lambda *_: self._add_av_row())
        av_hdr.append(lbl_avh)
        av_hdr.append(btn_add_av)
        av_wrap.append(av_hdr)

        self.av_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        av_wrap.append(self.av_list_box)
        self.nb.append_page(sc_av, Gtk.Label(label="App Versions & Cmdline"))

        # Tab 3: Raw XML
        raw_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for m in ("top", "bottom", "start", "end"):
            getattr(raw_page, f"set_margin_{m}")(10)
        raw_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_rh = Gtk.Label(label="Direct XML view (synced two-way with structured tabs):", xalign=0, hexpand=True)
        lbl_rh.add_css_class("muted")
        btn_val = Gtk.Button(label="✓ Validate XML")
        btn_val.add_css_class("mini-btn")
        btn_val.connect("clicked", self._on_validate_raw)
        raw_bar.append(lbl_rh)
        raw_bar.append(btn_val)
        raw_page.append(raw_bar)

        self.raw_view = Gtk.TextView(monospace=True)
        self.raw_view.add_css_class("log-view")
        sc_raw = Gtk.ScrolledWindow(vexpand=True)
        sc_raw.set_child(self.raw_view)
        raw_page.append(sc_raw)
        self.nb.append_page(raw_page, Gtk.Label(label="Raw XML"))

        # Optional multi-host target selector when >1 host is configured
        if len(self.hosts) > 1:
            tgt_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            tgt_card.add_css_class("card-box")
            tgt_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            lbl_t = Gtk.Label(label="APPLY TO HOSTS", xalign=0, hexpand=True)
            lbl_t.add_css_class("section-title")
            btn_all = Gtk.Button(label="All Hosts")
            btn_all.add_css_class("mini-btn")
            btn_all.connect("clicked", lambda *_: self._set_all_hosts(True))
            btn_act = Gtk.Button(label="Active Only")
            btn_act.add_css_class("mini-btn")
            btn_act.connect("clicked", lambda *_: self._set_only_active_host())
            for w in (lbl_t, btn_all, btn_act):
                tgt_hdr.append(w)
            tgt_card.append(tgt_hdr)

            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_column_spacing(10)
            flow.set_row_spacing(4)
            flow.set_max_children_per_line(4)
            a_name = self.active_host.get("name")
            a_addr = self.active_host.get("host")
            for idx, h in enumerate(self.hosts):
                is_act = (h.get("name") == a_name and h.get("host") == a_addr)
                chk = Gtk.CheckButton(label=h.get("name") or h.get("host") or "Localhost", active=is_act)
                chk.set_tooltip_text(h.get("host") or "localhost")
                flow.append(chk)
                self._host_checks.append((h, chk))
            tgt_card.append(flow)
            root.append(tgt_card)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_clear = Gtk.Button(label="Reset / Clear")
        self.btn_clear.set_tooltip_text("Reset this project's app_config.xml to empty defaults")
        self.btn_clear.connect("clicked", self._on_reset_clicked)
        spacer = Gtk.Box(hexpand=True)
        b_cancel = Gtk.Button(label="Cancel")
        b_cancel.connect("clicked", lambda *_: self.close())
        self.btn_save = Gtk.Button(label="Save & Reload")
        self.btn_save.add_css_class("suggested-action")
        self.btn_save.connect("clicked", self._on_save_clicked)
        self.btn_save.set_sensitive(bool(self.projects))
        for w in (self.btn_clear, spacer, b_cancel, self.btn_save):
            btn_bar.append(w)
        root.append(btn_bar)

        if self.projects:
            self._load_selected_project()
        else:
            self._set_status("No projects attached on this host.", is_err=True)

    def _set_status(self, text, is_err=False, is_ok=False):
        for cls in ("muted", "status-err", "status-ok"):
            self.lbl_status.remove_css_class(cls)
        self.lbl_status.add_css_class("status-err" if is_err else ("status-ok" if is_ok else "muted"))
        self.lbl_status.set_text(text)

    def _current_project(self):
        idx = self.dd_project.get_selected()
        if 0 <= idx < len(self.projects):
            return self.projects[idx]
        return None

    def _set_all_hosts(self, val):
        for _h, chk in self._host_checks:
            chk.set_active(bool(val))

    def _set_only_active_host(self):
        a_name = self.active_host.get("name")
        a_addr = self.active_host.get("host")
        for h, chk in self._host_checks:
            chk.set_active(h.get("name") == a_name and h.get("host") == a_addr)

    def _selected_target_hosts(self):
        if not self._host_checks:
            return [self.active_host]
        chosen = [h for h, chk in self._host_checks if chk.get_active()]
        return chosen

    def _set_raw_text(self, text):
        self.raw_view.get_buffer().set_text(text)

    def _get_raw_text(self):
        buf = self.raw_view.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

    def _add_app_row(self, app=None):
        item = app or {}
        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        card.add_css_class("host-card")

        e_name = Gtk.Entry(placeholder_text="Internal app name", text=item.get("name", ""), width_chars=18, hexpand=True)
        e_mc = Gtk.Entry(placeholder_text="0", text=str(item.get("max_concurrent") or 0), width_chars=5)
        e_mc.set_tooltip_text("max_concurrent (0 = unlimited)")
        e_gpu = Gtk.Entry(placeholder_text="e.g. 0.5", text=_opt_float_text(item.get("gpu_usage")), width_chars=7)
        e_gpu.set_tooltip_text("gpu_versions/gpu_usage (optional, e.g. 0.5 for 2 tasks per GPU)")
        e_cpu = Gtk.Entry(placeholder_text="e.g. 0.5", text=_opt_float_text(item.get("cpu_usage")), width_chars=7)
        e_cpu.set_tooltip_text("gpu_versions/cpu_usage (optional CPU fraction per GPU task)")
        chk_exact = Gtk.CheckButton(label="Exact%", active=bool(item.get("fraction_done_exact", False)))
        chk_exact.set_tooltip_text("fraction_done_exact (trust app progress % directly)")
        b_del = Gtk.Button(label="✕")
        b_del.add_css_class("mini-btn")

        rec = (card, e_name, e_mc, e_gpu, e_cpu, chk_exact)
        self._app_rows.append(rec)
        b_del.connect("clicked", lambda *_: self._remove_row(self.apps_list_box, self._app_rows, rec))

        for lbl_txt, widget in (
            ("App:", e_name),
            ("Max:", e_mc),
            ("GPU:", e_gpu),
            ("CPU:", e_cpu),
        ):
            lb = Gtk.Label(label=lbl_txt)
            lb.add_css_class("muted")
            card.append(lb)
            card.append(widget)
        card.append(chk_exact)
        card.append(b_del)
        self.apps_list_box.append(card)

    def _add_av_row(self, av=None):
        item = av or {}
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("host-card")

        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        e_name = Gtk.Entry(placeholder_text="app_name", text=item.get("app_name", ""), width_chars=18, hexpand=True)
        e_plan = Gtk.Entry(placeholder_text="plan_class (e.g. opencl-nvidia)", text=item.get("plan_class", ""), width_chars=16, hexpand=True)
        e_cpus = Gtk.Entry(placeholder_text="avg_ncpus", text=_opt_float_text(item.get("avg_ncpus")), width_chars=8)
        e_gpus = Gtk.Entry(placeholder_text="ngpus", text=_opt_float_text(item.get("ngpus")), width_chars=6)
        b_del = Gtk.Button(label="✕")
        b_del.add_css_class("mini-btn")
        for lbl_txt, widget in (("App:", e_name), ("Plan:", e_plan), ("CPUs:", e_cpus), ("GPUs:", e_gpus)):
            lb = Gtk.Label(label=lbl_txt)
            lb.add_css_class("muted")
            row1.append(lb)
            row1.append(widget)
        row1.append(b_del)
        card.append(row1)

        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lb_cmd = Gtk.Label(label="Cmdline:")
        lb_cmd.add_css_class("muted")
        e_cmd = Gtk.Entry(placeholder_text="Optional command-line arguments (e.g. --nthreads 4)", text=item.get("cmdline", ""), hexpand=True)
        row2.append(lb_cmd)
        row2.append(e_cmd)
        card.append(row2)

        rec = (card, e_name, e_plan, e_cpus, e_gpus, e_cmd)
        self._av_rows.append(rec)
        b_del.connect("clicked", lambda *_: self._remove_row(self.av_list_box, self._av_rows, rec))
        self.av_list_box.append(card)

    def _remove_row(self, box, registry, rec):
        box.remove(rec[0])
        if rec in registry:
            registry.remove(rec)

    def _on_add_app_clicked(self, *_):
        idx = self.dd_known_app.get_selected()
        chosen = ""
        if idx > 0 and (idx - 1) < len(self._known_apps):
            chosen = self._known_apps[idx - 1]
        self._add_app_row({"name": chosen, "max_concurrent": 0})

    def _populate_structured(self, data):
        self.spin_proj_mc.set_value(int(data.get("project_max_concurrent", 0)))
        self.chk_rri.set_active(bool(data.get("report_results_immediately", False)))
        clear_box(self.apps_list_box)
        self._app_rows.clear()
        for app in data.get("apps", []):
            self._add_app_row(app)
        clear_box(self.av_list_box)
        self._av_rows.clear()
        for av in data.get("app_versions", []):
            self._add_av_row(av)

    def _collect_structured(self):
        apps = []
        for _card, e_name, e_mc, e_gpu, e_cpu, chk_exact in self._app_rows:
            name = e_name.get_text().strip()
            if not name:
                continue
            mc_raw = e_mc.get_text().strip() or "0"
            try:
                mc = int(mc_raw)
                if mc < 0:
                    raise ValueError()
            except ValueError:
                raise ValueError(f"App '{name}': max_concurrent must be an integer >= 0")
            apps.append({
                "name": name,
                "max_concurrent": mc,
                "gpu_usage": _parse_entry_float(e_gpu, f"App '{name}' gpu_usage", allow_zero=False),
                "cpu_usage": _parse_entry_float(e_cpu, f"App '{name}' cpu_usage", allow_zero=True),
                "fraction_done_exact": chk_exact.get_active(),
            })

        app_versions = []
        for _card, e_name, e_plan, e_cpus, e_gpus, e_cmd in self._av_rows:
            aname = e_name.get_text().strip()
            if not aname:
                continue
            app_versions.append({
                "app_name": aname,
                "plan_class": e_plan.get_text().strip(),
                "avg_ncpus": _parse_entry_float(e_cpus, f"AppVersion '{aname}' avg_ncpus", allow_zero=True),
                "ngpus": _parse_entry_float(e_gpus, f"AppVersion '{aname}' ngpus", allow_zero=True),
                "cmdline": e_cmd.get_text().strip(),
            })

        return {
            "project_max_concurrent": int(self.spin_proj_mc.get_value()),
            "report_results_immediately": self.chk_rri.get_active(),
            "apps": apps,
            "app_versions": app_versions,
        }

    def _on_tab_switched(self, _nb, _page, page_num):
        if self._syncing_tabs:
            return
        self._syncing_tabs = True
        try:
            if page_num == self._raw_page_idx and self._prev_page != self._raw_page_idx:
                try:
                    data = self._collect_structured()
                    merged = boinc_app_config.merge_app_config_xml(self._base_xml, data)
                    self._base_xml = merged
                    self._set_raw_text(merged)
                except ValueError as exc:
                    self._set_status(str(exc), is_err=True)
            elif self._prev_page == self._raw_page_idx and page_num != self._raw_page_idx:
                raw_txt = self._get_raw_text()
                ok, res = boinc_app_config.validate_app_config_xml(raw_txt)
                if ok:
                    self._base_xml = res
                    parsed, _ = boinc_app_config.parse_app_config(res)
                    self._populate_structured(parsed)
                else:
                    self._set_status(res, is_err=True)
            self._prev_page = page_num
        finally:
            self._syncing_tabs = False

    def _on_validate_raw(self, *_):
        ok, res = boinc_app_config.validate_app_config_xml(self._get_raw_text())
        if ok:
            self._base_xml = res
            self._set_raw_text(res)
            self._set_status("XML is valid and formatted.", is_ok=True)
        else:
            self._set_status(res, is_err=True)

    def _on_reset_clicked(self, *_):
        self._base_xml = boinc_app_config.BASE_APP_CONFIG_XML
        self._populate_structured(boinc_app_config.default_app_config())
        self._set_raw_text(self._base_xml)
        self._set_status("Cleared to empty <app_config/> — click Save & Reload to apply.")

    def _load_selected_project(self):
        proj = self._current_project()
        if not proj:
            return
        p_url = proj.get("url", "")
        p_name = proj.get("name", p_url)
        self._set_status(f"Loading app_config.xml for {p_name}...")
        self.btn_save.set_sensitive(False)

        def worker():
            data, xml_str, has_ex, err = boinc_app_config.load_app_config(
                p_url, host_cfg=self.active_host, cwd=self.data_dir
            )
            apps, plans = boinc_app_config.get_project_known_apps(
                p_url, host_cfg=self.active_host, cwd=self.data_dir
            )
            GLib.idle_add(self._on_loaded, p_name, data, xml_str, has_ex, err, apps, plans)

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded(self, p_name, data, xml_str, has_ex, err, apps, plans):
        self._known_apps = list(apps or [])
        self._known_plans = dict(plans or {})
        self.dd_known_app.set_model(Gtk.StringList.new(["(Custom app name)"] + self._known_apps))
        self.dd_known_app.set_selected(0)
        self._base_xml = xml_str
        self._syncing_tabs = True
        try:
            self._populate_structured(data)
            self._set_raw_text(xml_str)
        finally:
            self._syncing_tabs = False
        self.btn_save.set_sensitive(err is None)
        if err:
            self._set_status(f"Failed to load: {err}", is_err=True)
        elif has_ex:
            self._set_status(f"Loaded existing app_config.xml for {p_name}.", is_ok=True)
        else:
            disc = f" ({len(self._known_apps)} app(s) discovered)" if self._known_apps else ""
            self._set_status(f"No app_config.xml yet for {p_name}{disc} — edit & Save to create.")
        return False

    def _on_save_clicked(self, *_):
        proj = self._current_project()
        if not proj:
            return
        targets = self._selected_target_hosts()
        if not targets:
            self._set_status("Select at least one target host.", is_err=True)
            return

        if self.nb.get_current_page() == self._raw_page_idx:
            xml_body = self._get_raw_text()
        else:
            try:
                data = self._collect_structured()
            except ValueError as exc:
                self._set_status(str(exc), is_err=True)
                return
            xml_body = boinc_app_config.merge_app_config_xml(self._base_xml, data)

        ok_xml, clean_or_err = boinc_app_config.validate_app_config_xml(xml_body)
        if not ok_xml:
            self._set_status(clean_or_err, is_err=True)
            return

        self._busy = True
        self.btn_save.set_sensitive(False)
        self._set_status(f"Saving & reloading app_config.xml on {len(targets)} host(s)...")
        p_url = proj.get("url", "")

        def worker():
            res = boinc_app_config.save_app_config_multi_host(
                p_url, clean_or_err, targets, cwd=self.data_dir
            )
            GLib.idle_add(self._on_saved, res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_saved(self, res):
        self._busy = False
        self.btn_save.set_sensitive(True)
        if res["fail_count"] == 0:
            self._set_status(res["summary"], is_ok=True)
            if self.on_done:
                self.on_done()
            self.close()
        else:
            self._set_status(res["summary"], is_err=True)
        return False
