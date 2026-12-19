import threading
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk
from core import boinc_actions, boinc_rpc
from core.help_text import HELP_SECTIONS
from gui.gtk_theme import clear_box, get_project_hex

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
        super().__init__(title="Task Properties", transient_for=parent, modal=True, default_width=520)
        self.set_titlebar(Gtk.HeaderBar())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        self.set_child(box)

        unckpt_sec = max(0.0, task.get("cpu_sec", 0.0) - task.get("ckpt_sec", 0.0))
        rows = [
            ("Application", f"{task.get('app', 'Unknown')} (v{task.get('ver_num', 'N/A')})"),
            ("Task Name", task.get("name", "")),
            ("Workunit Name", task.get("wu_name", "")),
            ("Project URL", task.get("project_url", "")),
            ("State", f"{task.get('state_label', '')} ({task.get('fraction', 0.0) * 100:.2f}%)"),
            ("Elapsed Time", task.get("elapsed", "0:00:00")),
            ("CPU Time", task.get("cpu", "0:00:00")),
            ("Checkpoint CPU Time", f"{task.get('checkpoint', '0:00:00')} (uncheckpointed: {boinc_rpc.fmt_seconds(unckpt_sec)})"),
            ("Remaining Time", task.get("remaining", "0:00:00")),
            ("Report Deadline", task.get("deadline", "N/A")),
            ("Slot / PID", f"Slot {task.get('slot', '-')}  |  PID {task.get('pid', '-')}"),
            ("Memory (RSS / Swap)", f"{task.get('wss_mb', 0.0):.1f} MB  /  {task.get('swap_mb', 0.0):.1f} MB"),
        ]
        box.append(_make_prop_grid(rows))

        btn_close = Gtk.Button(label="Close", halign=Gtk.Align.END)
        btn_close.connect("clicked", lambda *_: self.close())
        box.append(btn_close)


class AbortTaskConfirmDialog(Gtk.Window):
    def __init__(self, parent, task, on_confirm):
        super().__init__(title="Abort Workunit", transient_for=parent, modal=True, default_width=460)
        self.set_titlebar(Gtk.HeaderBar())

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


class AbortTransferConfirmDialog(Gtk.Window):
    def __init__(self, parent, ft, on_confirm):
        super().__init__(title="Abort File Transfer", transient_for=parent, modal=True, default_width=460)
        self.set_titlebar(Gtk.HeaderBar())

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


class HelpDialog(Gtk.Window):
    def __init__(self, parent):
        super().__init__(title="Help & Shortcuts", transient_for=parent, modal=True)
        self.set_default_size(680, 560)
        self.set_titlebar(Gtk.HeaderBar())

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


class DiskUsageDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, projects=None):
        title = f"Disk Usage — {active_host.get('name', 'Host')}"
        super().__init__(title=title, transient_for=parent, modal=True)
        self.set_default_size(600, 480)
        self.set_titlebar(Gtk.HeaderBar())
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
                ln = Gtk.Label(xalign=0)
                ln.set_markup(f'<span foreground="{p_hex}" weight="bold">{safe}</span>')
                pb = Gtk.ProgressBar(fraction=max(0.0, min(1.0, p["share_boinc"])), show_text=True, hexpand=True)
                pb.set_size_request(160, -1)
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
        self.set_default_size(660, 520)
        self.set_titlebar(Gtk.HeaderBar())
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
            lbl_proj = Gtk.Label(xalign=0)
            lbl_proj.set_markup(f'<span foreground="{p_hex}" weight="bold">{safe_p}</span>')
            hdr.append(lbl_proj)

            if n.get("category"):
                lbl_cat = Gtk.Label(label=f"[{n['category']}]", xalign=0)
                lbl_cat.add_css_class("muted")
                hdr.append(lbl_cat)

            lbl_time = Gtk.Label(label=n["time_str"], xalign=1, hexpand=True)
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
                link_btn = Gtk.LinkButton(uri=n["link"], label=n["link"], halign=Gtk.Align.START)
                card.append(link_btn)

            self.content.append(card)
        return False

class ProjectPropertiesDialog(Gtk.Window):
    def __init__(self, parent, proj):
        super().__init__(title="Project Properties", transient_for=parent, modal=True, default_width=500)
        self.set_titlebar(Gtk.HeaderBar())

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
            ("Status", proj.get("status_label", "Active")),
            ("Account Manager", "Yes" if proj.get("acct_mgr") else "No"),
            ("User Credit / RAC", f"{proj.get('user_credit', '0.0')}  (RAC: {proj.get('rac', '0.0')})"),
            ("Host Credit / RAC", f"{proj.get('host_credit', '0.0')}  (RAC: {proj.get('host_rac', '0.0')})"),
            ("Disk Usage", proj.get("disk_mb", "0.0 MB")),
            ("Tasks (Succeeded / Failed)", f"{proj.get('jobs_ok', '0')}  /  {proj.get('jobs_err', '0')}"),
            ("Scheduler RPC Status", proj.get("backoff", "Ready")),
        ]
        box.append(_make_prop_grid(rows))

        btn_close = Gtk.Button(label="Close", halign=Gtk.Align.END)
        btn_close.connect("clicked", lambda *_: self.close())
        box.append(btn_close)

class HostPropertiesDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, on_action_done):
        title = f"Host Properties — {active_host.get('name', 'Host')}"
        super().__init__(title=title, transient_for=parent, modal=True, default_width=520)
        self.set_titlebar(Gtk.HeaderBar())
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

