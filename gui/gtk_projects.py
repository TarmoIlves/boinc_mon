import threading
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from core import config_manager
from core.prefixes import get_official_boinc_projects
from gui.gtk_props import ProjectPropertiesDialog
from gui.gtk_theme import clear_box, get_project_hex

class AttachProjectDialog(Gtk.Window):
    def __init__(self, parent, cfg, on_attach):
        super().__init__(title="Attach BOINC Project", transient_for=parent, modal=True)
        self.set_default_size(560, 340)
        self.set_titlebar(Gtk.HeaderBar())
        self.cfg = cfg
        self.on_attach = on_attach
        self.directory = []

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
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

        grid.attach(Gtk.Label(label="Account Key:", xalign=0), 0, 3, 1, 1)
        self.e_key = Gtk.Entry(placeholder_text="32-character weak or strong account key", hexpand=True)
        grid.attach(self.e_key, 1, 3, 2, 1)

        self.chk_save = Gtk.CheckButton(label="Remember this project URL & key in config.json")
        self.chk_save.set_active(True)
        grid.attach(self.chk_save, 1, 4, 2, 1)

        btn_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=8,
            halign=Gtk.Align.END,
            vexpand=True,
            valign=Gtk.Align.END,
        )
        btn_cancel = Gtk.Button(label="Cancel")
        btn_cancel.connect("clicked", lambda *_: self.close())
        btn_ok = Gtk.Button(label="Attach Project")
        btn_ok.add_css_class("suggested-action")
        btn_ok.connect("clicked", self._submit)
        btn_bar.append(btn_cancel)
        btn_bar.append(btn_ok)
        root.append(btn_bar)

        self._load_directory(force=False)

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

    def _on_dir_selected(self, *_):
        idx = self.dd_dir.get_selected()
        if idx > 0 and (idx - 1) < len(self.directory):
            self.e_url.set_text(self.directory[idx - 1]["url"])

    def _submit(self, *_):
        url = self.e_url.get_text().strip()
        key = self.e_key.get_text().strip()
        if not url or not key:
            return

        if self.chk_save.get_active():
            dir_idx = self.dd_dir.get_selected()
            proj_name = (
                self.directory[dir_idx - 1]["name"]
                if (dir_idx > 0 and (dir_idx - 1) < len(self.directory))
                else url
            )
            saved = [s for s in self.cfg.get("saved_projects", []) if s.get("url") != url]
            saved.append({"name": proj_name, "url": url, "key": key})
            self.cfg["saved_projects"] = saved
            config_manager.save_config(self.cfg)

        self.on_attach(url, key)
        self.close()
class DetachConfirmDialog(Gtk.Window):
    def __init__(self, parent, proj, on_confirm):
        super().__init__(title="Confirm Project Detach", transient_for=parent, modal=True)
        self.set_default_size(420, 170)
        self.set_titlebar(Gtk.HeaderBar())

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
    def __init__(self, on_project_action, on_attach_project, get_cfg):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("card-box")
        self.on_project_action = on_project_action
        self.on_attach_project = on_attach_project
        self.get_cfg = get_cfg
        self._widgets = {}
        self._grid = None

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_p = Gtk.Label(label="PROJECTS", xalign=0, hexpand=True)
        lbl_p.add_css_class("section-title")
        btn_attach = Gtk.Button(label="+ Attach Project")
        btn_attach.add_css_class("mini-btn")
        btn_attach.connect("clicked", self._open_attach_dialog)
        top_bar.append(lbl_p)
        top_bar.append(btn_attach)
        self.append(top_bar)

        self.container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.append(self.container)

    def _open_attach_dialog(self, *_):
        root = self.get_root()
        AttachProjectDialog(root, self.get_cfg(), self.on_attach_project).present()

    def _confirm_detach(self, proj):
        root = self.get_root()
        DetachConfirmDialog(root, proj, lambda p: self.on_project_action(p, "detach")).present()

    def _confirm_reset(self, proj):
        root = self.get_root()
        ResetConfirmDialog(root, proj, lambda p: self.on_project_action(p, "reset")).present()

    def reset(self):
        self._widgets.clear()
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
            grid = Gtk.Grid(column_spacing=24, row_spacing=6)
            headers = [
                ("PROJECT", 0, True),
                ("USER CREDIT", 1, False),
                ("HOST CREDIT", 1, False),
                ("RAC", 1, False),
                ("STATUS", 0, False),
                ("ACTIONS", 0.5, False),
            ]
            for col_idx, (title, align, expand) in enumerate(headers):
                h_lbl = Gtk.Label(label=title, xalign=align, hexpand=expand)
                h_lbl.add_css_class("muted")
                grid.attach(h_lbl, col_idx, 0, 1, 1)
            grid.attach(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), 0, 1, len(headers), 1)

            for idx, p in enumerate(projects):
                r_idx = idx + 2
                key = p["url"] or p["name"]
                p_hex = get_project_hex(p["name"])
                safe_p = GLib.markup_escape_text(f"◈ {p['name']}")
                lbl_n = Gtk.Label(xalign=0, hexpand=True)
                lbl_n.set_markup(f'<span foreground="{p_hex}" weight="bold">{safe_p}</span>')

                lbl_uc = Gtk.Label(xalign=1)
                lbl_uc.add_css_class("accent")
                lbl_hc = Gtk.Label(xalign=1)
                lbl_rac = Gtk.Label(xalign=1)
                lbl_st = Gtk.Label(xalign=0)

                p_acts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                btn_info = Gtk.Button(label="ℹ")
                btn_info.add_css_class("mini-btn")
                btn_info.set_tooltip_text("Project Properties")
                btn_info.connect("clicked", lambda *_, k=key: ProjectPropertiesDialog(self.get_root(), self._widgets[k]["data"]).present())

                btn_upd = Gtk.Button(label="↻ Update")
                btn_upd.add_css_class("mini-btn")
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

                for b in (btn_info, btn_upd, btn_nnt, btn_sus, btn_rst, btn_det):
                    p_acts.append(b)

                grid.attach(lbl_n, 0, r_idx, 1, 1)
                grid.attach(lbl_uc, 1, r_idx, 1, 1)
                grid.attach(lbl_hc, 2, r_idx, 1, 1)
                grid.attach(lbl_rac, 3, r_idx, 1, 1)
                grid.attach(lbl_st, 4, r_idx, 1, 1)
                grid.attach(p_acts, 5, r_idx, 1, 1)

                self._widgets[key] = {
                    "data": p,
                    "uc": lbl_uc,
                    "hc": lbl_hc,
                    "rac": lbl_rac,
                    "st": lbl_st,
                    "btn_nnt": btn_nnt,
                    "btn_sus": btn_sus,
                }

            self._grid = grid
            self.container.append(grid)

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
            w["btn_sus"].set_label("Resume" if p["suspended"] else "Suspend")

