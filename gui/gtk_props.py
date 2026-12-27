import math
import threading
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk
try:
    import cairo  # noqa: F401
    import gi._gi_cairo  # noqa: F401
except ImportError:
    pass
from core import boinc_actions, boinc_rpc
from core.help_text import HELP_SECTIONS
from core.version import APP_VERSION, get_about_info, open_url
from gui.gtk_theme import clear_box, get_project_hex, scale_dialog_size, style_dialog_window


def _hex_to_rgb(hex_color):
    h = (hex_color or "#00d7ff").lstrip("#")
    if len(h) != 6:
        return (0.0, 0.84, 1.0)
    try:
        return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
    except ValueError:
        return (0.0, 0.84, 1.0)

def _make_prop_grid(rows):
    grid = Gtk.Grid(column_spacing=16, row_spacing=8)
    for idx, (k, v) in enumerate(rows):
        lbl_k = Gtk.Label(label=f"{k}:", xalign=0)
        lbl_k.add_css_class("muted")
        lbl_v = Gtk.Label(label=str(v), xalign=0, hexpand=True, selectable=True, wrap=True)
        grid.attach(lbl_k, 0, idx, 1, 1)
        grid.attach(lbl_v, 1, idx, 1, 1)
    return grid

class TaskPropertiesDialog(Gtk.Window):
    def __init__(self, parent, task):
        sw, _ = scale_dialog_size(parent, 540)
        super().__init__(title="Task Properties", transient_for=parent, modal=True, default_width=sw)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        self.set_child(box)

        unckpt_sec = max(0.0, task.get("cpu_sec", 0.0) - task.get("ckpt_sec", 0.0))
        ver_s = task.get("ver_str") or boinc_rpc.format_app_version(task.get("ver_num"))
        p_cls = task.get("plan_class") or ""
        app_meta = ", ".join(p for p in (f"v{ver_s}" if ver_s else "", p_cls) if p)
        app_line = f"{task.get('app', 'Unknown')} ({app_meta})" if app_meta else task.get("app", "Unknown")
        rows = []
        if task.get("host_name"):
            rows.append(("Host", f"{task['host_name']} ({task.get('host_addr') or 'localhost'})"))
        rows.extend([
            ("Application", app_line),
            ("Task Name", task.get("name", "")),
            ("Workunit Name", task.get("wu_name", "")),
            ("Project", task.get("project") or task.get("project_url", "")),
            ("Project URL", task.get("project_url", "")),
            ("Resources", task.get("resources") or "1 CPU"),
            ("State", f"{task.get('state_label', '')} ({task.get('fraction', 0.0) * 100:.2f}%)"),
            ("Elapsed Time", task.get("elapsed", "0:00:00")),
            ("CPU Time", task.get("cpu", "0:00:00")),
            ("CPU Efficiency", task.get("cpu_eff_str") or boinc_rpc.format_cpu_eff(task.get("cpu_eff_pct"))),
            ("Checkpoint CPU Time", f"{task.get('checkpoint', '0:00:00')} (uncheckpointed: {boinc_rpc.fmt_seconds(unckpt_sec)})"),
            ("Remaining Time", task.get("remaining", "0:00:00")),
            ("Report Deadline", task.get("deadline", "N/A")),
            ("Slot / PID", f"Slot {task.get('slot', '-')}  |  PID {task.get('pid', '-')}"),
            ("Memory (RSS / Swap)", f"{task.get('wss_mb', 0.0):.1f} MB  /  {task.get('swap_mb', 0.0):.1f} MB"),
            ("Project Priority", task.get("proj_priority_str", "-")),
        ])
        box.append(_make_prop_grid(rows))

        btn_close = Gtk.Button(label="Close", halign=Gtk.Align.END, vexpand=True, valign=Gtk.Align.END)
        btn_close.connect("clicked", lambda *_: self.close())
        box.append(btn_close)


class AbortTaskConfirmDialog(Gtk.Window):
    def __init__(self, parent, task, on_confirm):
        super().__init__(title="Abort Workunit", transient_for=parent, modal=True, default_width=460)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        self.set_child(box)

        pct = float(task.get("fraction", 0.0)) * 100.0
        app = task.get("app", "Unknown")
        lbl = Gtk.Label(
            label=(
                f"Abort task '{task.get('name', '')}' ({app})?\n"
                f"Unfinished progress ({pct:.1f}%) will be permanently lost."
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
        btn_yes = Gtk.Button(label="Abort Task")
        btn_yes.add_css_class("status-err")
        btn_yes.connect("clicked", lambda *_: (on_confirm(task), self.close()))
        btn_bar.append(btn_no)
        btn_bar.append(btn_yes)
        box.append(btn_bar)


class AbortTasksBatchConfirmDialog(Gtk.Window):
    def __init__(self, parent, tasks, on_confirm):
        items = list(tasks or [])
        super().__init__(title=f"Abort {len(items)} Workunit(s)", transient_for=parent, modal=True, default_width=480)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        self.set_child(box)

        preview = [f"• {t.get('name', '')}" for t in items[:6]]
        if len(items) > 6:
            preview.append(f"... and {len(items) - 6} more")
        lbl = Gtk.Label(
            label=(
                f"Abort {len(items)} selected task(s)?\n"
                f"All computation progress for these workunits will be permanently lost:\n\n"
                + "\n".join(preview)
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
        btn_yes = Gtk.Button(label=f"Abort {len(items)} Task(s)")
        btn_yes.add_css_class("status-err")
        btn_yes.connect("clicked", lambda *_: (on_confirm(items), self.close()))
        btn_bar.append(btn_no)
        btn_bar.append(btn_yes)
        box.append(btn_bar)


class AbortTransferConfirmDialog(Gtk.Window):
    def __init__(self, parent, ft, on_confirm):
        super().__init__(title="Abort File Transfer", transient_for=parent, modal=True, default_width=460)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        self.set_child(box)

        lbl = Gtk.Label(
            label=(
                f"Abort {ft.get('direction', 'File').lower()} '{ft.get('name', '')}' "
                f"({ft.get('size_mb', 0.0):.1f} MB)?\n"
                f"The associated task may fail if this file is still required."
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
        btn_yes = Gtk.Button(label="Abort Transfer")
        btn_yes.add_css_class("status-err")
        btn_yes.connect("clicked", lambda *_: (on_confirm(ft), self.close()))
        btn_bar.append(btn_no)
        btn_bar.append(btn_yes)
        box.append(btn_bar)


class ShutdownClientConfirmDialog(Gtk.Window):
    def __init__(self, parent, host_name, on_confirm):
        super().__init__(title="Shut Down Connected Client", transient_for=parent, modal=True, default_width=460)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        self.set_child(box)

        lbl = Gtk.Label(
            label=(
                f"Shut down the BOINC client daemon on '{host_name}'?\n"
                f"All running tasks will checkpoint/exit and the host will appear offline "
                f"until BOINC is restarted (or automatically respawned by systemd)."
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
        btn_yes = Gtk.Button(label="⏻ Shut Down Client")
        btn_yes.add_css_class("status-err")
        btn_yes.connect("clicked", lambda *_: (on_confirm(), self.close()))
        btn_bar.append(btn_no)
        btn_bar.append(btn_yes)
        box.append(btn_bar)


class HelpDialog(Gtk.Window):
    def __init__(self, parent):
        super().__init__(title=f"Help & Shortcuts — boinc_mon v{APP_VERSION}", transient_for=parent, modal=True)
        self.set_default_size(*scale_dialog_size(parent, 700, 560))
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

        scroll = Gtk.ScrolledWindow(vexpand=True)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.set_margin_end(8)
        scroll.set_child(content)

        for section_title, items in HELP_SECTIONS:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.add_css_class("card-box")
            lbl_sec = Gtk.Label(label=section_title.upper(), xalign=0)
            lbl_sec.add_css_class("section-title")
            card.append(lbl_sec)

            grid = Gtk.Grid(column_spacing=18, row_spacing=4)
            for idx, (key_txt, desc_txt) in enumerate(items):
                lbl_k = Gtk.Label(label=key_txt, xalign=0, valign=Gtk.Align.START)
                lbl_k.add_css_class("accent")
                lbl_k.set_size_request(210, -1)
                lbl_d = Gtk.Label(label=desc_txt, xalign=0, hexpand=True, wrap=True)
                grid.attach(lbl_k, 0, idx, 1, 1)
                grid.attach(lbl_d, 1, idx, 1, 1)
            card.append(grid)
            content.append(card)

        root.append(scroll)
        btn_close = Gtk.Button(label="Close", halign=Gtk.Align.END)
        btn_close.connect("clicked", lambda *_: self.close())
        root.append(btn_close)


class UpdateDialog(Gtk.Window):
    def __init__(self, parent, result, on_open_url, on_dismiss=None):
        sw, _ = scale_dialog_size(parent, 520)
        super().__init__(title="Software Update", transient_for=parent, modal=True, default_width=sw)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(16)
        self.set_child(root)

        cur_ver = result.get("current_version") or APP_VERSION
        lat_ver = result.get("latest_version") or ""
        status = result.get("status")
        url = result.get("url") or ""

        if status == "error":
            hdr = Gtk.Label(label="Could not check for updates", xalign=0)
            hdr.add_css_class("status-err")
            root.append(hdr)
            root.append(
                Gtk.Label(
                    label=f"Installed version: v{cur_ver}\nError: {result.get('error') or 'Network unavailable'}",
                    xalign=0,
                    wrap=True,
                    selectable=True,
                )
            )
        elif result.get("is_newer"):
            hdr = Gtk.Label(label=f"⬆ Update Available: v{lat_ver}", xalign=0)
            hdr.add_css_class("accent")
            root.append(hdr)
            root.append(
                Gtk.Label(
                    label=f"Installed version: v{cur_ver}  →  Latest release: v{lat_ver}\nRelease page: {url}",
                    xalign=0,
                    wrap=True,
                    selectable=True,
                )
            )
            notes = (result.get("notes") or "").strip()
            if notes:
                sc = Gtk.ScrolledWindow(vexpand=True)
                sc.set_min_content_height(140)
                sc.set_max_content_height(240)
                tv = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
                tv.add_css_class("log-view")
                tv.get_buffer().set_text(notes[:4000], -1)
                sc.set_child(tv)
                root.append(sc)
        else:
            hdr = Gtk.Label(label=f"✓ boinc_mon v{cur_ver} is up to date", xalign=0)
            hdr.add_css_class("status-ok")
            root.append(hdr)
            sub = f"Latest GitHub release: v{lat_ver}" if lat_ver else "You are running the latest release."
            root.append(Gtk.Label(label=sub, xalign=0, wrap=True))

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        if result.get("is_newer") and on_dismiss is not None:
            btn_skip = Gtk.Button(label="Skip This Version")
            btn_skip.connect("clicked", lambda *_: (on_dismiss(lat_ver), self.close()))
            bar.append(btn_skip)
        if url:
            btn_open = Gtk.Button(label="Open Release Page" if result.get("is_newer") else "View Releases")
            if result.get("is_newer"):
                btn_open.add_css_class("suggested-action")
            btn_open.connect("clicked", lambda *_: (on_open_url(url), self.close()))
            bar.append(btn_open)
        btn_close = Gtk.Button(label="Close")
        btn_close.connect("clicked", lambda *_: self.close())
        bar.append(btn_close)
        root.append(bar)


class AboutDialog(Gtk.Window):
    def __init__(self, parent, on_open_url, on_check_updates=None):
        super().__init__(title="About BOINC Monitor", transient_for=parent, modal=True, default_width=520)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.set_resizable(False)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        gtk_ver = f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}"
        info = get_about_info(extra_runtime=gtk_ver)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(18)
        self.set_child(root)

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        icon = Gtk.Image.new_from_icon_name("boinc-mon")
        icon.set_pixel_size(56)
        icon.set_valign(Gtk.Align.START)
        hero.append(icon)

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        top_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_name = Gtk.Label(xalign=0)
        lbl_name.set_markup(f'<span size="large" weight="bold">{info["app_name"]}</span>')
        lbl_name.add_css_class("accent")
        lbl_ver = Gtk.Label(label=f"v{info['version']}", xalign=0)
        lbl_ver.add_css_class("muted")
        top_line.append(lbl_name)
        top_line.append(lbl_ver)
        title_box.append(top_line)

        lbl_desc = Gtk.Label(label=info["description"], xalign=0, wrap=True)
        title_box.append(lbl_desc)
        hero.append(title_box)
        root.append(hero)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("card-box")
        rows = [
            ("Author", info["author"]),
            ("License", info["license"]),
            ("Repository", info["repo_url"]),
            ("Runtime", info["runtime_summary"]),
        ]
        card.append(_make_prop_grid(rows))
        root.append(card)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_repo = Gtk.Button(label="GitHub")
        btn_repo.connect("clicked", lambda *_: on_open_url(info["repo_url"]))
        btn_issues = Gtk.Button(label="Report Issue")
        btn_issues.connect("clicked", lambda *_: on_open_url(info["issues_url"]))
        bar.append(btn_repo)
        bar.append(btn_issues)
        if on_check_updates is not None:
            btn_upd = Gtk.Button(label="⬆ Check for Updates")
            btn_upd.add_css_class("suggested-action")
            btn_upd.connect("clicked", lambda *_: (self.close(), on_check_updates()))
            bar.append(btn_upd)
        bar.append(Gtk.Box(hexpand=True))
        btn_close = Gtk.Button(label="Close")
        btn_close.connect("clicked", lambda *_: self.close())
        bar.append(btn_close)
        root.append(bar)


class DiskUsageDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, projects=None):
        title = f"Disk Usage — {active_host.get('name', 'Host')}"
        super().__init__(title=title, transient_for=parent, modal=True)
        self.set_default_size(*scale_dialog_size(parent, 700, 520))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.active_host = active_host
        self.data_dir = data_dir
        self.projects = list(projects or [])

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

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        scroll.set_child(self.content)
        root.append(scroll)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self.btn_refresh = Gtk.Button(label="↻ Refresh")
        self.btn_refresh.connect("clicked", lambda *_: self._load_async())
        btn_close = Gtk.Button(label="Close")
        btn_close.connect("clicked", lambda *_: self.close())
        btn_bar.append(self.btn_refresh)
        btn_bar.append(btn_close)
        root.append(btn_bar)

        self._load_async()

    def _load_async(self):
        self.btn_refresh.set_sensitive(False)
        clear_box(self.content)
        self.content.append(Gtk.Label(label="Fetching disk usage from BOINC client...", xalign=0))
        h_addr, h_pass = self.active_host.get("host"), self.active_host.get("passwd")

        def worker():
            data, err = boinc_rpc.get_disk_usage(
                cwd=self.data_dir, host=h_addr, passwd=h_pass, projects=self.projects
            )
            GLib.idle_add(self._render, data, err)

        threading.Thread(target=worker, daemon=True).start()

    def _render(self, data, err):
        self.btn_refresh.set_sensitive(True)
        clear_box(self.content)
        if err or not data:
            lbl = Gtk.Label(label=f"Error fetching disk usage: {err or 'Unknown error'}", xalign=0, wrap=True)
            lbl.add_css_class("status-err")
            self.content.append(lbl)
            return False

        tot = data["total_bytes"] or 1.0
        sum_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sum_card.add_css_class("card-box")
        lbl_s = Gtk.Label(label="PARTITION & BOINC OVERVIEW", xalign=0)
        lbl_s.add_css_class("section-title")
        sum_card.append(lbl_s)

        sum_grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        bars = [
            ("Used by BOINC", data["boinc_total_bytes"] / tot, f"{data['boinc_total_str']}  (projects {boinc_rpc.fmt_bytes(data['projects_bytes'])} + BOINC {data['boinc_other_str']})", "prog-high"),
            ("Used by Others", data["other_bytes"] / tot, data["other_str"], "prog-mid"),
            ("Free Disk Space", data["free_bytes"] / tot, f"{data['free_str']}  /  {data['total_str']} total", "prog-high"),
        ]
        for idx, (label_txt, frac, detail, css_cls) in enumerate(bars):
            lk = Gtk.Label(label=f"{label_txt}:", xalign=0)
            lk.add_css_class("muted")
            pb = Gtk.ProgressBar(fraction=max(0.0, min(1.0, frac)), show_text=True)
            pb.set_size_request(180, -1)
            pb.add_css_class(css_cls)
            lv = Gtk.Label(label=detail, xalign=0, hexpand=True, wrap=True)
            sum_grid.attach(lk, 0, idx, 1, 1)
            sum_grid.attach(pb, 1, idx, 1, 1)
            sum_grid.attach(lv, 2, idx, 1, 1)
        sum_card.append(sum_grid)

        lbl_allow = Gtk.Label(
            label=f"Allowed for BOINC: {data['allowed_str']}   │   Remaining BOINC budget: {data['boinc_avail_str']}",
            xalign=0,
            wrap=True,
        )
        lbl_allow.add_css_class("muted")
        sum_card.append(lbl_allow)
        self.content.append(sum_card)

        proj_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        proj_card.add_css_class("card-box")
        lbl_p = Gtk.Label(label="USAGE BY PROJECT", xalign=0)
        lbl_p.add_css_class("section-title")
        proj_card.append(lbl_p)

        if not data["projects"]:
            proj_card.append(Gtk.Label(label="No projects reported disk usage.", xalign=0))
        else:
            pgrid = Gtk.Grid(column_spacing=12, row_spacing=6)
            for idx, p in enumerate(data["projects"]):
                p_hex = get_project_hex(p["name"])
                safe = GLib.markup_escape_text(p["name"])
                ln = Gtk.Label(xalign=0, ellipsize=3)
                ln.set_max_width_chars(28)
                ln.set_tooltip_text(p["name"])
                ln.set_markup(f'<span foreground="{p_hex}" weight="bold">{safe}</span>')
                pb = Gtk.ProgressBar(fraction=max(0.0, min(1.0, p["share_boinc"])), show_text=True, hexpand=True)
                pb.set_size_request(150, -1)
                ls = Gtk.Label(label=p["size_str"], xalign=1)
                ls.add_css_class("accent")
                pgrid.attach(ln, 0, idx, 1, 1)
                pgrid.attach(pb, 1, idx, 1, 1)
                pgrid.attach(ls, 2, idx, 1, 1)
            proj_card.append(pgrid)
        self.content.append(proj_card)
        return False


class NoticesDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, on_read=None):
        title = f"Project Notices — {active_host.get('name', 'Host')}"
        super().__init__(title=title, transient_for=parent, modal=True)
        self.set_default_size(*scale_dialog_size(parent, 760, 560))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.active_host = active_host
        self.data_dir = data_dir
        self.on_read = on_read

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

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.content.set_margin_end(6)
        scroll.set_child(self.content)
        root.append(scroll)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self.btn_refresh = Gtk.Button(label="↻ Refresh")
        self.btn_refresh.connect("clicked", lambda *_: self._load_async())
        btn_close = Gtk.Button(label="Close")
        btn_close.connect("clicked", lambda *_: self.close())
        btn_bar.append(self.btn_refresh)
        btn_bar.append(btn_close)
        root.append(btn_bar)

        self._load_async()

    def _load_async(self):
        self.btn_refresh.set_sensitive(False)
        clear_box(self.content)
        self.content.append(Gtk.Label(label="Fetching project notices...", xalign=0))
        h_addr, h_pass = self.active_host.get("host"), self.active_host.get("passwd")

        def worker():
            notices, err = boinc_rpc.get_notices(cwd=self.data_dir, host=h_addr, passwd=h_pass)
            GLib.idle_add(self._render, notices, err)

        threading.Thread(target=worker, daemon=True).start()

    def _render(self, notices, err):
        self.btn_refresh.set_sensitive(True)
        clear_box(self.content)
        if err or notices is None:
            lbl = Gtk.Label(label=f"Error fetching notices: {err or 'Unknown error'}", xalign=0, wrap=True)
            lbl.add_css_class("status-err")
            self.content.append(lbl)
            return False

        boinc_rpc.mark_notices_read(self.active_host.get("host"), notices)
        if self.on_read is not None:
            self.on_read()

        if not notices:
            self.content.append(Gtk.Label(label="No project or client notices available.", xalign=0))
            return False

        for n in notices:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.add_css_class("card-box")

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            p_hex = get_project_hex(n["project"])
            safe_p = GLib.markup_escape_text(n["project"])
            cat_str = f" [{GLib.markup_escape_text(n['category'])}]" if n.get("category") else ""
            lbl_proj = Gtk.Label(xalign=0, hexpand=True, ellipsize=3)
            lbl_proj.set_markup(
                f'<span foreground="{p_hex}" weight="bold">{safe_p}</span>'
                f'<span foreground="#8fa6bf">{cat_str}</span>'
            )
            lbl_proj.set_tooltip_text(f"{n['project']}{(' [' + n['category'] + ']') if n.get('category') else ''}")
            hdr.append(lbl_proj)

            lbl_time = Gtk.Label(label=n["time_str"], xalign=1, hexpand=False)
            lbl_time.add_css_class("muted")
            hdr.append(lbl_time)
            card.append(hdr)

            if n["title"] and n["title"] != n["project"]:
                lbl_t = Gtk.Label(label=n["title"], xalign=0, wrap=True, selectable=True)
                lbl_t.add_css_class("accent")
                card.append(lbl_t)

            if n["body"]:
                lbl_b = Gtk.Label(label=n["body"], xalign=0, wrap=True, selectable=True)
                card.append(lbl_b)

            if n.get("link"):
                link_url = n["link"]
                link_btn = Gtk.Button(label="🌐 Open Notice Link", halign=Gtk.Align.START)
                link_btn.add_css_class("mini-btn")
                link_btn.set_tooltip_text(link_url)
                link_btn.connect("clicked", lambda _b, u=link_url: open_url(u))
                card.append(link_btn)

            self.content.append(card)
        return False


class StatisticsDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, projects=None):
        title = f"Credit Statistics — {active_host.get('name', 'Host')}"
        super().__init__(title=title, transient_for=parent, modal=True)
        self.set_default_size(*scale_dialog_size(parent, 760, 560))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.active_host = active_host
        self.data_dir = data_dir
        self.projects = list(projects or [])
        self._stats = []
        self._syncing = False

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

        ctrl_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lbl_p = Gtk.Label(label="Project:")
        lbl_p.add_css_class("muted")
        self.dd_project = Gtk.DropDown.new_from_strings(["Loading..."])
        self.dd_project.set_hexpand(True)
        self.dd_project.connect("notify::selected", self._on_selection_changed)

        lbl_m = Gtk.Label(label="Metric:")
        lbl_m.add_css_class("muted")
        self.dd_metric = Gtk.DropDown.new_from_strings(
            [boinc_rpc.STATS_METRIC_LABELS[m] for m in boinc_rpc.STATS_METRICS]
        )
        self.dd_metric.connect("notify::selected", self._on_selection_changed)

        for w in (lbl_p, self.dd_project, lbl_m, self.dd_metric):
            ctrl_bar.append(w)
        root.append(ctrl_bar)

        self.lbl_status = Gtk.Label(label="Fetching daily credit statistics...", xalign=0, wrap=True)
        self.lbl_status.add_css_class("muted")
        root.append(self.lbl_status)

        chart_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        chart_card.add_css_class("card-box")
        self.drawing_area = Gtk.DrawingArea(vexpand=True, hexpand=True)
        self.drawing_area.set_content_width(640)
        self.drawing_area.set_content_height(280)
        self.drawing_area.set_draw_func(self._draw_chart)
        chart_card.append(self.drawing_area)
        root.append(chart_card)

        self.summary_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.summary_card.add_css_class("card-box")
        root.append(self.summary_card)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self.btn_refresh = Gtk.Button(label="↻ Refresh")
        self.btn_refresh.connect("clicked", lambda *_: self._load_async())
        btn_close = Gtk.Button(label="Close")
        btn_close.connect("clicked", lambda *_: self.close())
        btn_bar.append(self.btn_refresh)
        btn_bar.append(btn_close)
        root.append(btn_bar)

        self._load_async()

    def _selected_metric(self):
        idx = self.dd_metric.get_selected()
        if 0 <= idx < len(boinc_rpc.STATS_METRICS):
            return boinc_rpc.STATS_METRICS[idx]
        return boinc_rpc.STATS_METRICS[0]

    def _is_overlay_mode(self):
        return len(self._stats) > 1 and self.dd_project.get_selected() == len(self._stats)

    def _active_series(self):
        if not self._stats:
            return []
        if self._is_overlay_mode():
            return [p for p in self._stats if p["days"]]
        idx = self.dd_project.get_selected()
        if 0 <= idx < len(self._stats):
            return [self._stats[idx]]
        return [self._stats[0]]

    def _load_async(self):
        self.btn_refresh.set_sensitive(False)
        self.lbl_status.remove_css_class("status-err")
        self.lbl_status.add_css_class("muted")
        self.lbl_status.set_text("Fetching daily credit statistics...")
        h_addr, h_pass = self.active_host.get("host"), self.active_host.get("passwd")

        def worker():
            stats, err = boinc_rpc.get_statistics(
                cwd=self.data_dir, host=h_addr, passwd=h_pass, projects=self.projects
            )
            GLib.idle_add(self._on_loaded, stats, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded(self, stats, err):
        self.btn_refresh.set_sensitive(True)
        if err or stats is None:
            self._stats = []
            self.lbl_status.remove_css_class("muted")
            self.lbl_status.add_css_class("status-err")
            self.lbl_status.set_text(f"Error fetching statistics: {err or 'Unknown error'}")
            self._update_summary()
            self.drawing_area.queue_draw()
            return False

        prev_url = None
        prev_idx = self.dd_project.get_selected()
        prev_overlay = self._is_overlay_mode()
        if 0 <= prev_idx < len(self._stats):
            prev_url = self._stats[prev_idx]["url"]

        self._stats = stats
        self._syncing = True
        try:
            if not stats:
                self.dd_project.set_model(Gtk.StringList.new(["No projects"]))
                self.lbl_status.set_text("No credit statistics reported by this BOINC host yet.")
            else:
                labels = [p["name"] for p in stats]
                if len(stats) > 1:
                    labels.append("All Projects (Overlay)")
                self.dd_project.set_model(Gtk.StringList.new(labels))
                target = 0
                if prev_overlay and len(stats) > 1:
                    target = len(stats)
                elif prev_url:
                    for i, p in enumerate(stats):
                        if p["url"] == prev_url:
                            target = i
                            break
                self.dd_project.set_selected(target)
                self.lbl_status.set_text(f"Loaded daily history for {len(stats)} project(s).")
        finally:
            self._syncing = False

        self._update_summary()
        self.drawing_area.queue_draw()
        return False

    def _on_selection_changed(self, *_):
        if self._syncing:
            return
        self._update_summary()
        self.drawing_area.queue_draw()

    def _update_summary(self):
        clear_box(self.summary_card)
        metric = self._selected_metric()
        metric_lbl = boinc_rpc.STATS_METRIC_LABELS[metric]
        series = self._active_series()
        if not series:
            lbl = Gtk.Label(label="No daily statistics to display.", xalign=0)
            lbl.add_css_class("muted")
            self.summary_card.append(lbl)
            return

        if self._is_overlay_mode():
            hdr = Gtk.Label(label=f"LEGEND — {metric_lbl.upper()}", xalign=0)
            hdr.add_css_class("section-title")
            self.summary_card.append(hdr)
            grid = Gtk.Grid(column_spacing=16, row_spacing=4)
            for idx, p in enumerate(series):
                p_hex = get_project_hex(p["name"])
                safe = GLib.markup_escape_text(p["name"])
                ln = Gtk.Label(xalign=0)
                ln.set_markup(f'<span foreground="{p_hex}" weight="bold">● {safe}</span>')
                lv = Gtk.Label(label=boinc_rpc.fmt_credit(p["latest"][metric]), xalign=1, hexpand=True)
                lv.add_css_class("accent")
                ld = Gtk.Label(label=f"{len(p['days'])} day(s)", xalign=1)
                ld.add_css_class("muted")
                grid.attach(ln, 0, idx, 1, 1)
                grid.attach(lv, 1, idx, 1, 1)
                grid.attach(ld, 2, idx, 1, 1)
            self.summary_card.append(grid)
            return

        proj = series[0]
        s = boinc_rpc.summarize_statistics_series(proj["days"], metric)
        p_hex = get_project_hex(proj["name"])
        safe = GLib.markup_escape_text(proj["name"])
        hdr = Gtk.Label(xalign=0)
        hdr.set_markup(
            f'<span foreground="{p_hex}" weight="bold">{safe}</span>  —  {GLib.markup_escape_text(metric_lbl)}'
        )
        self.summary_card.append(hdr)

        if s["count"] == 0:
            lbl = Gtk.Label(label="No daily data points recorded for this project yet.", xalign=0)
            lbl.add_css_class("muted")
            self.summary_card.append(lbl)
            return

        delta_sign = "+" if s["delta"] >= 0 else ""
        rows = [
            ("Latest", f"{boinc_rpc.fmt_credit(s['latest'])}   (Period Δ: {delta_sign}{boinc_rpc.fmt_credit(s['delta'])})"),
            ("Min / Max", f"{boinc_rpc.fmt_credit(s['min_val'])}  /  {boinc_rpc.fmt_credit(s['max_val'])}"),
            ("Date Range", f"{s['first_date']}  →  {s['last_date']}  ({s['count']} point(s), {s['span_days']} day span)"),
        ]
        self.summary_card.append(_make_prop_grid(rows))

    def _draw_chart(self, _area, cr, width, height):
        pad_l, pad_r, pad_t, pad_b = 76, 20, 18, 34
        pw = max(20, width - pad_l - pad_r)
        ph = max(20, height - pad_t - pad_b)

        # Plot background & frame
        cr.set_source_rgba(0.03, 0.06, 0.12, 0.55)
        cr.rectangle(pad_l, pad_t, pw, ph)
        cr.fill()
        cr.set_source_rgba(0.58, 0.64, 0.72, 0.28)
        cr.set_line_width(1.0)
        cr.rectangle(pad_l + 0.5, pad_t + 0.5, pw - 1.0, ph - 1.0)
        cr.stroke()

        metric = self._selected_metric()
        series = [p for p in self._active_series() if p["days"]]
        if not series:
            cr.select_font_face("Sans")
            cr.set_font_size(13)
            msg = "No daily statistics available."
            ext = cr.text_extents(msg)
            cr.set_source_rgba(0.60, 0.68, 0.78, 0.85)
            cr.move_to(pad_l + (pw - ext.width) / 2.0, pad_t + ph / 2.0 + ext.height / 2.0)
            cr.show_text(msg)
            return

        all_vals = [d[metric] for p in series for d in p["days"]]
        all_ts = [d["day_ts"] for p in series for d in p["days"]]

        y_min = 0.0 if metric in ("host_rac", "user_rac") else min(all_vals)
        y_max = max(all_vals)
        if y_max <= y_min:
            pad = max(10.0, abs(y_max) * 0.1)
            y_min = max(0.0, y_min - pad)
            y_max = y_max + pad
        else:
            span = y_max - y_min
            y_max += span * 0.06
            if y_min > 0.0:
                y_min = max(0.0, y_min - span * 0.04)

        ts_min, ts_max = min(all_ts), max(all_ts)

        def x_for(ts):
            if ts_max <= ts_min:
                return pad_l + pw / 2.0
            return pad_l + ((ts - ts_min) / (ts_max - ts_min)) * pw

        def y_for(val):
            return pad_t + ph - ((val - y_min) / (y_max - y_min)) * ph

        # Horizontal gridlines & Y ticks
        cr.select_font_face("Sans")
        cr.set_font_size(11)
        for i in range(5):
            frac = i / 4.0
            val = y_min + (y_max - y_min) * frac
            yy = pad_t + ph - frac * ph
            cr.set_source_rgba(0.58, 0.64, 0.72, 0.18)
            cr.set_line_width(1.0)
            cr.move_to(pad_l, yy)
            cr.line_to(pad_l + pw, yy)
            cr.stroke()

            lbl = boinc_rpc.fmt_credit_compact(val)
            ext = cr.text_extents(lbl)
            cr.set_source_rgba(0.80, 0.85, 0.92, 0.9)
            cr.move_to(pad_l - ext.width - 10, yy + ext.height / 2.0)
            cr.show_text(lbl)

        # X-axis date ticks (start, mid, end)
        tick_fracs = [0.5] if ts_max <= ts_min else [0.0, 0.5, 1.0]
        if pw >= 460 and ts_max > ts_min:
            tick_fracs = [0.0, 0.25, 0.5, 0.75, 1.0]
        for frac in tick_fracs:
            ts = ts_min + (ts_max - ts_min) * frac
            xx = pad_l + frac * pw
            lbl = boinc_rpc._format_epoch(ts, "%b %d")
            ext = cr.text_extents(lbl)
            tx = max(pad_l, min(pad_l + pw - ext.width, xx - ext.width / 2.0))
            cr.set_source_rgba(0.58, 0.64, 0.72, 0.35)
            cr.set_line_width(1.0)
            cr.move_to(xx, pad_t + ph)
            cr.line_to(xx, pad_t + ph + 4)
            cr.stroke()
            cr.set_source_rgba(0.80, 0.85, 0.92, 0.9)
            cr.move_to(tx, pad_t + ph + 20)
            cr.show_text(lbl)

        # Plot lines (+ translucent area fill for single project)
        single = len(series) == 1
        for proj in series:
            r, g, b = _hex_to_rgb(get_project_hex(proj["name"]))
            pts = [(x_for(d["day_ts"]), y_for(d[metric])) for d in proj["days"]]
            if not pts:
                continue

            if single and len(pts) >= 2:
                cr.set_source_rgba(r, g, b, 0.16)
                cr.move_to(pts[0][0], pad_t + ph)
                for px, py in pts:
                    cr.line_to(px, py)
                cr.line_to(pts[-1][0], pad_t + ph)
                cr.close_path()
                cr.fill()

            if len(pts) >= 2:
                cr.set_source_rgba(r, g, b, 0.95)
                cr.set_line_width(2.4)
                cr.move_to(pts[0][0], pts[0][1])
                for px, py in pts[1:]:
                    cr.line_to(px, py)
                cr.stroke()

            if len(pts) <= 45:
                radius = 4.2 if len(pts) == 1 else 2.8
                cr.set_source_rgba(r, g, b, 1.0)
                for px, py in pts:
                    cr.arc(px, py, radius, 0.0, 2.0 * math.pi)
                    cr.fill()

class ProjectPropertiesDialog(Gtk.Window):
    def __init__(self, parent, proj):
        sw, _ = scale_dialog_size(parent, 580)
        super().__init__(title="Project Properties", transient_for=parent, modal=True, default_width=sw)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        self.set_child(box)

        rows = [
            ("Project Name", proj.get("name", "")),
            ("Master URL", proj.get("url", "")),
            ("Account / User", proj.get("user_name", "N/A")),
            ("Team", proj.get("team_name", "None")),
            ("Resource Share", proj.get("resource_share", "100")),
            ("Scheduling Priority / REC", f"{proj.get('sched_priority', '+0.00')}  (REC: {proj.get('rec', '0.0')})"),
            ("Status", proj.get("status_label", "Active")),
            ("Account Manager", "Yes" if proj.get("acct_mgr") else "No"),
            ("User Credit / RAC", f"{proj.get('user_credit', '0.0')}  (RAC: {proj.get('rac', '0.0')})"),
            ("Host Credit / RAC", f"{proj.get('host_credit', '0.0')}  (RAC: {proj.get('host_rac', '0.0')})"),
            ("Disk Usage", proj.get("disk_mb", "0.0 MB")),
            ("Tasks (Succeeded / Failed)", f"{proj.get('jobs_ok', '0')}  /  {proj.get('jobs_err', '0')}"),
            ("Scheduler RPC Status", proj.get("backoff", "Ready")),
        ]
        box.append(_make_prop_grid(rows))

        links = [item for item in (proj.get("gui_urls") or []) if item.get("url")]
        master_url = (proj.get("url") or "").strip()
        if not links and master_url.lower().startswith(("http://", "https://")):
            links = [{"name": "Project Website", "description": "Open project home page", "url": master_url}]

        if links:
            box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
            lbl_links = Gtk.Label(label="WEB LINKS", xalign=0)
            lbl_links.add_css_class("section-title")
            box.append(lbl_links)

            link_grid = Gtk.Grid(column_spacing=6, row_spacing=6)
            cols = 3
            for idx, item in enumerate(links):
                u = item.get("url", "")
                btn = Gtk.Button(label=f"🌐 {item.get('name', 'Link')}", hexpand=True)
                btn.add_css_class("mini-btn")
                desc = (item.get("description") or "").strip()
                btn.set_tooltip_text(f"{desc}\n{u}" if desc else u)
                btn.connect("clicked", lambda _b, target=u: self._open_url(target))
                link_grid.attach(btn, idx % cols, idx // cols, 1, 1)
            box.append(link_grid)

        btn_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            halign=Gtk.Align.END,
            vexpand=True,
            valign=Gtk.Align.END,
        )
        btn_close = Gtk.Button(label="Close")
        btn_close.connect("clicked", lambda *_: self.close())
        btn_bar.append(btn_close)
        box.append(btn_bar)

    def _open_url(self, url):
        open_url(url)

class HostPropertiesDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, on_action_done):
        title = f"Host Properties — {active_host.get('name', 'Host')}"
        sw, _ = scale_dialog_size(parent, 560)
        super().__init__(title=title, transient_for=parent, modal=True, default_width=sw)
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.active_host = active_host
        self.data_dir = data_dir
        self.on_action_done = on_action_done

        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(self.box, f"set_margin_{m}")(16)
        self.set_child(self.box)

        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.content.append(Gtk.Label(label="Loading BOINC host info...", xalign=0))
        self.box.append(self.content)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_bench = Gtk.Button(label="⏱ Run CPU Benchmarks")
        self.btn_bench.connect("clicked", self._run_bench)
        spacer = Gtk.Box(hexpand=True)
        btn_close = Gtk.Button(label="Close")
        btn_close.connect("clicked", lambda *_: self.close())
        for w in (self.btn_bench, spacer, btn_close):
            bar.append(w)
        self.box.append(bar)

        self._load_async()

    def _load_async(self):
        h_addr, h_pass = self.active_host.get("host"), self.active_host.get("passwd")

        def worker():
            info, err = boinc_rpc.get_host_info(cwd=self.data_dir, host=h_addr, passwd=h_pass)
            GLib.idle_add(self._on_loaded, info, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded(self, info, err):
        child = self.content.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.content.remove(child)
            child = nxt

        if err or not info:
            lbl = Gtk.Label(label=f"Error fetching host info: {err}", xalign=0, wrap=True)
            lbl.add_css_class("status-err")
            self.content.append(lbl)
            return False

        rows = [
            ("Hostname / Domain", info["domain"]),
            ("Operating System", f"{info['os_name']} ({info['os_version']})"),
            ("CPU Model", f"{info['cpu_vendor']} {info['cpu_model']}"),
            ("Logical CPUs", info["ncpus"]),
            ("Floating Point (Whetstone)", info["fp_mips"]),
            ("Integer (Dhrystone)", info["int_mips"]),
            ("Total RAM / Swap", f"{info['ram_gb']}  /  {info['swap_gb']}"),
            ("BOINC Disk Space", info["disk_gb"]),
        ]
        self.content.append(_make_prop_grid(rows))
        return False

    def _run_bench(self, *_):
        self.btn_bench.set_sensitive(False)
        h_addr, h_pass = self.active_host.get("host"), self.active_host.get("passwd")

        def worker():
            ok, msg = boinc_actions.run_benchmarks(cwd=self.data_dir, host=h_addr, passwd=h_pass)
            GLib.idle_add(self._on_bench_done, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_bench_done(self, ok, msg):
        self.on_action_done(ok, msg)
        self.close()
        return False

