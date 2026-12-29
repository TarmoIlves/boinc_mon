import threading
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk
from core import boinc_actions, config_manager
from core.prefixes import get_official_boinc_projects
from gui.gtk_theme import clear_box, get_project_hex, scale_dialog_size, style_dialog_window

class AttachProjectDialog(Gtk.Window):
    def __init__(self, parent, cfg, active_host, data_dir, on_done, preselected_indices=None):
        hosts = list((cfg or {}).get("hosts") or [])
        if not hosts:
            hosts = [active_host or {"name": "Localhost", "host": None, "passwd": None}]
        host_name = (active_host or {}).get("name", "Host")
        title = "Attach BOINC Project" if len(hosts) > 1 else f"Attach BOINC Project — {host_name}"
        super().__init__(title=title, transient_for=parent, modal=True)
        base_h = 540 if len(hosts) > 1 else 480
        self.set_default_size(*scale_dialog_size(cfg, 640, base_h))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.cfg = cfg
        self.hosts = hosts
        self.active_host = active_host or hosts[0]
        self.data_dir = data_dir
        self.on_done = on_done
        self.directory = []
        self._busy = False
        self._host_checks = []

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if (kv == Gdk.KEY_Escape and not self._busy) else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(16)
        self.set_child(root)

        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        root.append(grid)

        self.saved = cfg.get("saved_projects", [])
        grid.attach(Gtk.Label(label="Saved Project Keys:", xalign=0), 0, 0, 1, 1)
        saved_labels = ["-- Select Saved Key --"] + [f"{s['name']} ({s['url']})" for s in self.saved]
        self.dd_saved = Gtk.DropDown.new_from_strings(saved_labels)
        self.dd_saved.set_hexpand(True)
        self.dd_saved.connect("notify::selected", self._on_saved_selected)
        grid.attach(self.dd_saved, 1, 0, 2, 1)

        grid.attach(Gtk.Label(label="BOINC Directory:", xalign=0), 0, 1, 1, 1)
        self.dd_dir = Gtk.DropDown.new_from_strings(["Loading official project list..."])
        self.dd_dir.set_hexpand(True)
        self.dd_dir.connect("notify::selected", self._on_dir_selected)
        btn_ref = Gtk.Button(label="↻")
        btn_ref.set_tooltip_text("Refresh Official BOINC Project Directory")
        btn_ref.connect("clicked", lambda *_: self._load_directory(force=True))
        grid.attach(self.dd_dir, 1, 1, 1, 1)
        grid.attach(btn_ref, 2, 1, 1, 1)

        grid.attach(Gtk.Label(label="Project URL:", xalign=0), 0, 2, 1, 1)
        self.e_url = Gtk.Entry(placeholder_text="https://example.org", hexpand=True)
        grid.attach(self.e_url, 1, 2, 2, 1)

        grid.attach(Gtk.Label(label="Authentication:", xalign=0), 0, 3, 1, 1)
        self.dd_auth_mode = Gtk.DropDown.new_from_strings([
            "Sign In (Email & Password)",
            "Create New Account (Email & Password)",
            "Account Key (32-char Authenticator)",
        ])
        self.dd_auth_mode.set_hexpand(True)
        self.dd_auth_mode.connect("notify::selected", lambda *_: self._sync_auth_fields())
        grid.attach(self.dd_auth_mode, 1, 3, 2, 1)

        self.lbl_email = Gtk.Label(label="Email Address:", xalign=0)
        self.e_email = Gtk.Entry(
            text=str(cfg.get("last_attach_email") or ""),
            placeholder_text="you@example.com",
            hexpand=True,
        )
        grid.attach(self.lbl_email, 0, 4, 1, 1)
        grid.attach(self.e_email, 1, 4, 2, 1)

        self.lbl_pass = Gtk.Label(label="Password:", xalign=0)
        self.pass_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.e_pass = Gtk.Entry(placeholder_text="Project account password", visibility=False, hexpand=True)
        chk_show = Gtk.CheckButton(label="Show")
        chk_show.connect("toggled", lambda b: self.e_pass.set_visibility(b.get_active()))
        self.pass_row.append(self.e_pass)
        self.pass_row.append(chk_show)
        grid.attach(self.lbl_pass, 0, 5, 1, 1)
        grid.attach(self.pass_row, 1, 5, 2, 1)

        self.lbl_user = Gtk.Label(label="Username:", xalign=0)
        self.e_user = Gtk.Entry(placeholder_text="Optional display name (defaults to email prefix)", hexpand=True)
        grid.attach(self.lbl_user, 0, 6, 1, 1)
        grid.attach(self.e_user, 1, 6, 2, 1)

        self.lbl_key = Gtk.Label(label="Account Key:", xalign=0)
        self.e_key = Gtk.Entry(placeholder_text="32-character weak or strong account key", hexpand=True)
        grid.attach(self.lbl_key, 0, 7, 1, 1)
        grid.attach(self.e_key, 1, 7, 2, 1)

        self.chk_save = Gtk.CheckButton(label="Remember project URL & account key in config.json")
        self.chk_save.set_active(True)
        grid.attach(self.chk_save, 1, 8, 2, 1)

        if len(self.hosts) > 1:
            active_idx = 0
            a_addr = self.active_host.get("host")
            a_name = self.active_host.get("name")
            for i, h in enumerate(self.hosts):
                if h.get("host") == a_addr and h.get("name") == a_name:
                    active_idx = i
                    break
            pre_set = set(preselected_indices) if preselected_indices else {active_idx}

            tgt_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            tgt_card.add_css_class("card-box")
            tgt_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            lbl_tgt = Gtk.Label(label="TARGET HOSTS", xalign=0, hexpand=True)
            lbl_tgt.add_css_class("section-title")
            btn_all = Gtk.Button(label="All Hosts")
            btn_all.add_css_class("mini-btn")
            btn_all.connect("clicked", lambda *_: self._set_all_hosts(True))
            btn_act = Gtk.Button(label="Active Only")
            btn_act.add_css_class("mini-btn")
            btn_act.connect("clicked", lambda *_, ai=active_idx: self._set_only_host(ai))
            for w in (lbl_tgt, btn_all, btn_act):
                tgt_hdr.append(w)
            tgt_card.append(tgt_hdr)

            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_column_spacing(10)
            flow.set_row_spacing(4)
            flow.set_max_children_per_line(3)
            flow.set_homogeneous(False)
            for idx, h in enumerate(self.hosts):
                h_lbl = h.get("name") or h.get("host") or "Localhost"
                chk = Gtk.CheckButton(label=h_lbl, active=(idx in pre_set))
                chk.set_tooltip_text(h.get("host") or "localhost")
                chk.connect("toggled", lambda *_: self._sync_submit_label())
                flow.append(chk)
                self._host_checks.append((idx, chk))
            tgt_card.append(flow)
            root.append(tgt_card)

        self.lbl_status = Gtk.Label(label="", xalign=0, wrap=True)
        self.lbl_status.add_css_class("muted")
        root.append(self.lbl_status)

        btn_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
            halign=Gtk.Align.END,
            vexpand=True,
            valign=Gtk.Align.END,
        )
        self.btn_cancel = Gtk.Button(label="Cancel")
        self.btn_cancel.connect("clicked", lambda *_: self.close())
        self.btn_ok = Gtk.Button(label="Attach Project")
        self.btn_ok.add_css_class("suggested-action")
        self.btn_ok.connect("clicked", self._submit)
        self.e_pass.connect("activate", self._submit)
        self.e_key.connect("activate", self._submit)
        btn_bar.append(self.btn_cancel)
        btn_bar.append(self.btn_ok)
        root.append(btn_bar)

        self._sync_auth_fields()
        self._sync_submit_label()
        self._load_directory(force=False)

    def _set_all_hosts(self, checked):
        for _idx, chk in self._host_checks:
            chk.set_active(bool(checked))
        self._sync_submit_label()

    def _set_only_host(self, target_idx):
        for idx, chk in self._host_checks:
            chk.set_active(idx == target_idx)
        self._sync_submit_label()

    def _selected_target_hosts(self):
        if not self._host_checks:
            return [self.active_host]
        return [self.hosts[idx] for idx, chk in self._host_checks if chk.get_active()]

    def _sync_submit_label(self):
        if not self._host_checks:
            self.btn_ok.set_label("Attach Project")
            return
        cnt = sum(1 for _idx, chk in self._host_checks if chk.get_active())
        if cnt <= 1:
            self.btn_ok.set_label("Attach Project")
        else:
            self.btn_ok.set_label(f"Attach to {cnt} Hosts")

    def _sync_auth_fields(self):
        mode = self.dd_auth_mode.get_selected()
        use_creds = mode in (0, 1)
        is_create = mode == 1
        use_key = mode == 2

        for w in (self.lbl_email, self.e_email, self.lbl_pass, self.pass_row):
            w.set_visible(use_creds)
        for w in (self.lbl_user, self.e_user):
            w.set_visible(is_create)
        for w in (self.lbl_key, self.e_key):
            w.set_visible(use_key)

    def _set_status(self, text, css_cls="muted"):
        for c in ("muted", "status-err", "status-ok", "status-warn"):
            self.lbl_status.remove_css_class(c)
        self.lbl_status.add_css_class(css_cls)
        self.lbl_status.set_text(text)

    def _load_directory(self, force=False):
        def worker():
            projs = get_official_boinc_projects(force_refresh=force)
            GLib.idle_add(self._apply_directory, projs)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_directory(self, projs):
        self.directory = projs
        if not projs:
            self.dd_dir.set_model(Gtk.StringList.new(["(Offline — enter URL manually below)"]))
            return False
        items = ["-- Choose from Official BOINC Directory --"] + [
            f"{p['name']} [{p['area']}]" if p.get("area") else p["name"] for p in projs
        ]
        self.dd_dir.set_model(Gtk.StringList.new(items))
        return False

    def _on_saved_selected(self, *_):
        idx = self.dd_saved.get_selected()
        if idx > 0 and (idx - 1) < len(self.saved):
            item = self.saved[idx - 1]
            self.e_url.set_text(item.get("url", ""))
            self.e_key.set_text(item.get("key", ""))
            self.dd_auth_mode.set_selected(2)
            self._sync_auth_fields()

    def _on_dir_selected(self, *_):
        idx = self.dd_dir.get_selected()
        if idx > 0 and (idx - 1) < len(self.directory):
            self.e_url.set_text(self.directory[idx - 1]["url"])

    def _resolve_proj_name(self, url):
        dir_idx = self.dd_dir.get_selected()
        if dir_idx > 0 and (dir_idx - 1) < len(self.directory):
            return self.directory[dir_idx - 1]["name"]
        saved_idx = self.dd_saved.get_selected()
        if saved_idx > 0 and (saved_idx - 1) < len(self.saved):
            return self.saved[saved_idx - 1].get("name") or url
        return url

    def _submit(self, *_):
        if self._busy:
            return
        url = self.e_url.get_text().strip()
        if not url:
            self._set_status("Please select a project or enter a Project URL.", "status-err")
            return

        targets = self._selected_target_hosts()
        if not targets:
            self._set_status("Please select at least one target host.", "status-err")
            return

        mode = self.dd_auth_mode.get_selected()
        proj_name = self._resolve_proj_name(url)
        n_tgt = len(targets)

        if mode == 2:
            key = self.e_key.get_text().strip()
            if not key:
                self._set_status("Please enter your 32-character Account Key.", "status-err")
                return
            self._set_busy(
                True,
                f"Attaching project to {n_tgt} host(s)..." if n_tgt > 1 else "Attaching project...",
            )

            def worker_key():
                res = boinc_actions.attach_project_multi(
                    targets, url, key, cwd=self.data_dir, project_name=proj_name
                )
                GLib.idle_add(self._on_finished, res["fail_count"] == 0, res["summary"], url, proj_name, key, "", res)

            threading.Thread(target=worker_key, daemon=True).start()
            return

        email = self.e_email.get_text().strip()
        pw = self.e_pass.get_text()
        uname = self.e_user.get_text().strip()
        if not email or not pw:
            self._set_status("Please enter both email address and password.", "status-err")
            return

        is_create = mode == 1
        busy_txt = (
            f"Creating account & attaching to {n_tgt} host(s)..."
            if (is_create and n_tgt > 1)
            else ("Creating project account & attaching..." if is_create else (f"Signing in & attaching to {n_tgt} host(s)..." if n_tgt > 1 else "Signing in to project server..."))
        )
        self._set_busy(True, busy_txt)

        def worker_creds():
            ok, msg, auth_key, res = boinc_actions.attach_with_credentials_multi(
                targets,
                url,
                email,
                pw,
                create=is_create,
                user_name=uname,
                project_name=proj_name,
                cwd=self.data_dir,
            )
            GLib.idle_add(self._on_finished, ok, msg, url, proj_name, auth_key, email, res)

        threading.Thread(target=worker_creds, daemon=True).start()

    def _set_busy(self, busy, status_msg=""):
        self._busy = busy
        self.btn_ok.set_sensitive(not busy)
        self.btn_cancel.set_sensitive(not busy)
        if status_msg:
            self._set_status(status_msg, "muted")

    def _on_finished(self, ok, msg, url, proj_name, auth_key, used_email="", multi_res=None):
        self._set_busy(False)
        cfg_changed = False
        if used_email and auth_key and self.cfg.get("last_attach_email") != used_email:
            self.cfg["last_attach_email"] = used_email
            cfg_changed = True
        if self.chk_save.get_active() and auth_key:
            saved = [s for s in self.cfg.get("saved_projects", []) if s.get("url") != url]
            saved.append({"name": proj_name, "url": url, "key": auth_key})
            self.cfg["saved_projects"] = saved
            cfg_changed = True
        if cfg_changed:
            config_manager.save_config(self.cfg)

        if not ok:
            detail_lines = [msg]
            if multi_res and multi_res.get("results"):
                for r in multi_res["results"]:
                    if not r["ok"]:
                        detail_lines.append(f"• {r['name']}: {r['msg']}")
            self._set_status("\n".join(detail_lines[:5]), "status-err")
            if multi_res and (multi_res.get("ok_count", 0) > 0 or multi_res.get("already_count", 0) > 0):
                if self.on_done is not None:
                    self.on_done(True, msg)
            return False

        if self.on_done is not None:
            self.on_done(True, msg or f"Attached {proj_name}")
        self.close()
        return False
class DetachConfirmDialog(Gtk.Window):
    def __init__(self, parent, proj, on_confirm):
        super().__init__(title="Confirm Project Detach", transient_for=parent, modal=True)
        self.set_default_size(420, 170)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        self.set_child(box)

        lbl = Gtk.Label(
            label=f"Detach '{proj['name']}' from this host?\nAll unfinished workunits for this project will be aborted.",
            xalign=0,
            wrap=True,
        )
        box.append(lbl)

        btn_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
            halign=Gtk.Align.END,
            vexpand=True,
            valign=Gtk.Align.END,
        )
        btn_no = Gtk.Button(label="Cancel")
        btn_no.connect("clicked", lambda *_: self.close())
        btn_yes = Gtk.Button(label="Detach Project")
        btn_yes.add_css_class("status-err")
        btn_yes.connect("clicked", lambda *_: (on_confirm(proj), self.close()))
        btn_bar.append(btn_no)
        btn_bar.append(btn_yes)
        box.append(btn_bar)


class ResetConfirmDialog(Gtk.Window):
    def __init__(self, parent, proj, on_confirm):
        super().__init__(title="Confirm Project Reset", transient_for=parent, modal=True)
        self.set_default_size(440, 175)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        self.set_child(box)

        lbl = Gtk.Label(
            label=(
                f"Reset '{proj['name']}' on this host?\n"
                f"All unfinished workunits and cached files for this project will be aborted and re-downloaded."
            ),
            xalign=0,
            wrap=True,
        )
        box.append(lbl)

        btn_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
            halign=Gtk.Align.END,
            vexpand=True,
            valign=Gtk.Align.END,
        )
        btn_no = Gtk.Button(label="Cancel")
        btn_no.connect("clicked", lambda *_: self.close())
        btn_yes = Gtk.Button(label="Reset Project")
        btn_yes.add_css_class("status-err")
        btn_yes.connect("clicked", lambda *_: (on_confirm(proj), self.close()))
        btn_bar.append(btn_no)
        btn_bar.append(btn_yes)
        box.append(btn_bar)

class ProjectsPanel(Gtk.Box):
    def __init__(self, on_project_action, on_attach_done, get_cfg, get_active_host=None, data_dir=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("card-box")
        self.on_project_action = on_project_action
        self.on_attach_done = on_attach_done
        self.get_cfg = get_cfg
        self.get_active_host = get_active_host
        self.data_dir = data_dir
        self._widgets = {}
        self._size_groups = []
        self._grid = None

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_p = Gtk.Label(label="PROJECTS", xalign=0, hexpand=True)
        lbl_p.add_css_class("section-title")
        btn_attach = Gtk.Button(label="+ Attach Project")
        btn_attach.add_css_class("mini-btn")
        btn_attach.set_tooltip_text("Attach a new BOINC project to this host (a)")
        btn_attach.connect("clicked", self._open_attach_dialog)
        top_bar.append(lbl_p)
        top_bar.append(btn_attach)
        self.append(top_bar)

        self.container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.append(self.container)

    def _open_attach_dialog(self, *_ , preselected_indices=None):
        root = self.get_root()
        active_host = self.get_active_host() if self.get_active_host is not None else {"name": "Localhost", "host": None, "passwd": None}
        AttachProjectDialog(
            root,
            self.get_cfg(),
            active_host,
            self.data_dir,
            self.on_attach_done,
            preselected_indices=preselected_indices,
        ).present()

    def _confirm_detach(self, proj):
        root = self.get_root()
        DetachConfirmDialog(root, proj, lambda p: self.on_project_action(p, "detach")).present()

    def _confirm_reset(self, proj):
        root = self.get_root()
        ResetConfirmDialog(root, proj, lambda p: self.on_project_action(p, "reset")).present()

    def reset(self):
        self._widgets.clear()
        self._size_groups = []
        self._grid = None

    def update(self, projects):
        if not projects:
            self.reset()
            clear_box(self.container)
            self.container.append(Gtk.Label(label="No projects attached or host unreachable.", xalign=0))
            return

        keys = [p["url"] or p["name"] for p in projects]
        if self._grid is None or list(self._widgets.keys()) != keys:
            self._widgets.clear()
            clear_box(self.container)
            headers = [
                ("PROJECT", 0, True),
                ("USER CREDIT", 1, False),
                ("HOST CREDIT", 1, False),
                ("RAC", 1, False),
                ("STATUS", 0, False),
                ("ACTIONS", 0.5, False),
            ]
            sgs = [None if expand else Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for _, _, expand in headers]
            self._size_groups = sgs

            hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
            hdr_row.add_css_class("table-header-row")
            for (title, align, expand), sg in zip(headers, sgs):
                h_lbl = Gtk.Label(label=title, xalign=align, hexpand=expand)
                h_lbl.add_css_class("muted")
                if sg is not None:
                    sg.add_widget(h_lbl)
                hdr_row.append(h_lbl)
            self.container.append(hdr_row)
            self.container.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

            for idx, p in enumerate(projects):
                key = p["url"] or p["name"]
                p_hex = get_project_hex(p["name"])
                safe_p = GLib.markup_escape_text(f"◈ {p['name']}")
                lbl_n = Gtk.Label(xalign=0, hexpand=True, ellipsize=3)
                lbl_n.set_markup(f'<span foreground="{p_hex}" weight="bold">{safe_p}</span>')

                lbl_uc = Gtk.Label(xalign=1)
                lbl_uc.add_css_class("accent")
                lbl_hc = Gtk.Label(xalign=1)
                lbl_rac = Gtk.Label(xalign=1)
                lbl_st = Gtk.Label(xalign=0)

                p_acts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, valign=Gtk.Align.CENTER)
                btn_info = Gtk.Button(label="ℹ")
                btn_info.add_css_class("mini-btn")
                btn_info.set_tooltip_text("Project Properties")
                def _open_p_info(_b, k=key):
                    from gui.gtk_props import ProjectPropertiesDialog
                    ProjectPropertiesDialog(self.get_root(), self._widgets[k]["data"]).present()

                btn_info.connect("clicked", _open_p_info)

                btn_appcfg = Gtk.Button(label="⚙")
                btn_appcfg.add_css_class("mini-btn")
                btn_appcfg.set_tooltip_text("Edit project app_config.xml via BOINC GUI RPC (@)")
                btn_appcfg.connect(
                    "clicked",
                    lambda *_, k=key: self.get_root()._open_app_config(project_url=self._widgets[k]["data"].get("url")),
                )

                btn_upd = Gtk.Button(label="↻ Update")
                btn_upd.add_css_class("mini-btn")
                btn_upd.set_tooltip_text("Contact project scheduler to report results & request work")
                btn_upd.connect(
                    "clicked",
                    lambda b, k=key: self.on_project_action(self._widgets[k]["data"], "update", btn=b),
                )

                btn_nnt = Gtk.Button()
                btn_nnt.add_css_class("mini-btn")
                btn_nnt.connect(
                    "clicked",
                    lambda b, k=key: self.on_project_action(
                        self._widgets[k]["data"],
                        "allowmorework" if self._widgets[k]["data"]["no_new_tasks"] else "nomorework",
                        btn=b,
                    ),
                )

                btn_sus = Gtk.Button()
                btn_sus.add_css_class("mini-btn")
                btn_sus.connect(
                    "clicked",
                    lambda b, k=key: self.on_project_action(
                        self._widgets[k]["data"],
                        "resume" if self._widgets[k]["data"]["suspended"] else "suspend",
                        btn=b,
                    ),
                )

                btn_rst = Gtk.Button(label="⟲")
                btn_rst.add_css_class("mini-btn")
                btn_rst.set_tooltip_text("Reset Project (abort unfinished work & re-download files)")
                btn_rst.connect("clicked", lambda *_, k=key: self._confirm_reset(self._widgets[k]["data"]))

                btn_det = Gtk.Button(label="✕")
                btn_det.add_css_class("mini-btn")
                btn_det.set_tooltip_text("Detach Project")
                btn_det.connect("clicked", lambda *_, k=key: self._confirm_detach(self._widgets[k]["data"]))

                for b in (btn_info, btn_appcfg, btn_upd, btn_nnt, btn_sus, btn_rst, btn_det):
                    p_acts.append(b)

                row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
                row_box.add_css_class("table-row")
                if idx % 2 == 1:
                    row_box.add_css_class("table-row-alt")
                for w, sg in zip((lbl_n, lbl_uc, lbl_hc, lbl_rac, lbl_st, p_acts), sgs):
                    if sg is not None:
                        sg.add_widget(w)
                    row_box.append(w)
                self.container.append(row_box)

                self._widgets[key] = {
                    "data": p,
                    "uc": lbl_uc,
                    "hc": lbl_hc,
                    "rac": lbl_rac,
                    "st": lbl_st,
                    "btn_nnt": btn_nnt,
                    "btn_sus": btn_sus,
                }

            self._grid = True

        for p in projects:
            key = p["url"] or p["name"]
            w = self._widgets[key]
            w["data"] = p
            w["uc"].set_text(p["user_credit"])
            w["hc"].set_text(p["host_credit"])
            w["rac"].set_markup(f'<span foreground="#facc15" weight="bold">{p["rac"]}</span>')
            w["st"].set_text(f"● {p['status_label']}")
            w["st"].remove_css_class("status-ok")
            w["st"].remove_css_class("status-warn")
            w["st"].add_css_class("status-ok" if p["status_key"] == "active" else "status-warn")
            w["btn_nnt"].set_label("Allow Tasks" if p["no_new_tasks"] else "No New Tasks")
            w["btn_nnt"].set_tooltip_text(
                "Allow downloading new tasks from this project"
                if p["no_new_tasks"]
                else "Finish existing tasks without downloading new work"
            )
            w["btn_sus"].set_label("Resume" if p["suspended"] else "Suspend")
            w["btn_sus"].set_tooltip_text(
                "Resume tasks for this project" if p["suspended"] else "Pause all tasks for this project"
            )

