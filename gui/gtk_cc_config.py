import threading
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from core import boinc_actions, boinc_cc_config

class CcConfigDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, on_done):
        title = f"Client Configuration (cc_config.xml) — {active_host.get('name', 'Host')}"
        super().__init__(title=title, transient_for=parent, modal=True, default_width=600, default_height=520)
        self.set_titlebar(Gtk.HeaderBar())
        self.active_host = active_host
        self.data_dir = data_dir
        self.on_done = on_done
        self._opt_widgets = {}
        self._flag_widgets = {}
        self._extra_entries = {}
        self._base_xml = boinc_cc_config.BASE_XML
        self._syncing_tabs = False

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(14)
        self.set_child(root)

        self.lbl_status = Gtk.Label(label="Loading cc_config.xml from BOINC daemon...", xalign=0)
        self.lbl_status.add_css_class("muted")
        root.append(self.lbl_status)

        self.nb = Gtk.Notebook(vexpand=True)
        self.nb.connect("switch-page", self._on_tab_switched)
        root.append(self.nb)

        # Tab 1: Client Options (scrollable + dynamic extra <options>)
        sc_opt = Gtk.ScrolledWindow(vexpand=True)
        opt_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(opt_wrap, f"set_margin_{m}")(14)
        sc_opt.set_child(opt_wrap)

        g_opt = Gtk.Grid(column_spacing=16, row_spacing=10)
        self._add_check(g_opt, 0, "Use all GPUs (do not ignore dissimilar GPUs)", "use_all_gpus")
        self._add_check(g_opt, 1, "Report completed results immediately (report_results_immediately)", "report_results_immediately")
        self._add_check(g_opt, 2, "Allow remote GUI RPC connections (allow_remote_gui_rpc)", "allow_remote_gui_rpc")
        self._add_spin(g_opt, 3, "Override CPU count (-1 = auto-detect):", "ncpus", -1, 512, 1)
        self._add_spin(g_opt, 4, "Max concurrent file transfers:", "max_file_xfers", 1, 64, 1)
        self._add_spin(g_opt, 5, "Max file transfers per project:", "max_file_xfers_per_project", 1, 32, 1)
        self._add_check(g_opt, 6, "Fetch minimal work (keep queue small)", "fetch_minimal_work")
        self._add_check(g_opt, 7, "Skip automatic CPU benchmarks", "skip_cpu_benchmarks")
        self._add_check(g_opt, 8, "Force HTTP/1.0 for compatibility", "http_1_0")
        opt_wrap.append(g_opt)

        opt_wrap.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        extra_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_ex = Gtk.Label(label="Custom <options> Tags (leave value blank to remove):", xalign=0, hexpand=True)
        lbl_ex.add_css_class("muted")
        btn_add_opt = Gtk.Button(label="+ Add Option")
        btn_add_opt.add_css_class("mini-btn")
        btn_add_opt.connect("clicked", self._prompt_add_option)
        extra_hdr.append(lbl_ex)
        extra_hdr.append(btn_add_opt)
        opt_wrap.append(extra_hdr)

        self.extra_grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        opt_wrap.append(self.extra_grid)
        self.nb.append_page(sc_opt, Gtk.Label(label="Options"))
        # Tab 2: Event Log Debug Flags
        g_flg = self._make_grid()
        flag_labels = [
            ("sched_op_debug", "Scheduler RPC requests & replies (sched_op_debug)"),
            ("cpu_sched_debug", "CPU/GPU task scheduling decisions (cpu_sched_debug)"),
            ("coproc_debug", "GPU / coprocessor detection details (coproc_debug)"),
            ("work_fetch_debug", "Work fetch buffer calculations (work_fetch_debug)"),
            ("file_xfer_debug", "File upload & download progress details (file_xfer_debug)"),
            ("http_debug", "Low-level HTTP connection trace (http_debug)"),
        ]
        for row_i, (fkey, flabel) in enumerate(flag_labels):
            chk = Gtk.CheckButton(label=flabel, active=False)
            g_flg.attach(chk, 0, row_i, 1, 1)
            self._flag_widgets[fkey] = chk
        self.nb.append_page(g_flg, Gtk.Label(label="Log Flags"))

        # Tab 3: Raw XML Editor
        sc_xml = Gtk.ScrolledWindow(vexpand=True)
        self.xml_view = Gtk.TextView(monospace=True)
        self.xml_view.add_css_class("log-view")
        self.xml_buf = self.xml_view.get_buffer()
        self.xml_buf.set_text(self._base_xml)
        sc_xml.set_child(self.xml_view)
        self.nb.append_page(sc_xml, Gtk.Label(label="Raw XML"))

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_reload = Gtk.Button(label="↻ Reload Disk XML")
        self.btn_reload.set_tooltip_text("Run --read_cc_config without overwriting")
        self.btn_reload.connect("clicked", self._reload_only)
        spacer = Gtk.Box(hexpand=True)
        btn_cancel = Gtk.Button(label="Cancel")
        btn_cancel.connect("clicked", lambda *_: self.close())
        self.btn_save = Gtk.Button(label="Save & Apply")
        self.btn_save.add_css_class("suggested-action")
        self.btn_save.connect("clicked", self._submit)

        for w in (self.btn_reload, spacer, btn_cancel, self.btn_save):
            bar.append(w)
        root.append(bar)

        self._load_async()

    def _make_grid(self):
        g = Gtk.Grid(column_spacing=16, row_spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(g, f"set_margin_{m}")(16)
        return g

    def _add_spin(self, grid, row, label, key, lo, hi, step):
        grid.attach(Gtk.Label(label=label, xalign=0, hexpand=True), 0, row, 1, 1)
        sb = Gtk.SpinButton.new_with_range(lo, hi, step)
        sb.set_digits(0)
        sb.set_value(int(boinc_cc_config.DEFAULT_OPTIONS[key]))
        grid.attach(sb, 1, row, 1, 1)
        self._opt_widgets[key] = sb

    def _add_check(self, grid, row, label, key):
        chk = Gtk.CheckButton(label=label, active=bool(boinc_cc_config.DEFAULT_OPTIONS[key]))
        grid.attach(chk, 0, row, 2, 1)
        self._opt_widgets[key] = chk
    def _rebuild_extra_grid(self, extra_opts):
        child = self.extra_grid.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.extra_grid.remove(child)
            child = nxt
        self._extra_entries.clear()

        for row_i, (tag, val) in enumerate(sorted(extra_opts.items())):
            lbl = Gtk.Label(label=f"<{tag}>", xalign=0, hexpand=True)
            ent = Gtk.Entry(text=str(val), width_chars=14)
            btn_del = Gtk.Button(label="✕")
            btn_del.add_css_class("mini-btn")
            btn_del.connect("clicked", lambda *_, e=ent: e.set_text(""))
            self.extra_grid.attach(lbl, 0, row_i, 1, 1)
            self.extra_grid.attach(ent, 1, row_i, 1, 1)
            self.extra_grid.attach(btn_del, 2, row_i, 1, 1)
            self._extra_entries[tag] = ent

    def _prompt_add_option(self, *_):
        dlg = Gtk.Window(title="Add <option> Tag", transient_for=self, modal=True, default_width=380)
        dlg.set_titlebar(Gtk.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        dlg.set_child(box)

        e_tag = Gtk.Entry(placeholder_text="Option tag (e.g. max_tasks_reported)")
        e_val = Gtk.Entry(placeholder_text="Value (e.g. 1 or 50)")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        b_cancel, b_ok = Gtk.Button(label="Cancel"), Gtk.Button(label="Add")
        b_ok.add_css_class("suggested-action")

        def submit(*_):
            tag = e_tag.get_text().strip().strip("<>")
            val = e_val.get_text().strip()
            dlg.close()
            if not tag or not val:
                return
            if tag in self._opt_widgets:
                w = self._opt_widgets[tag]
                if isinstance(w, Gtk.CheckButton):
                    w.set_active(val in ("1", "true", "True", "yes"))
                else:
                    try:
                        w.set_value(int(float(val)))
                    except ValueError:
                        pass
                return
            cur = {k: ent.get_text().strip() for k, ent in self._extra_entries.items()}
            cur[tag] = val
            self._rebuild_extra_grid(cur)

        b_cancel.connect("clicked", lambda *_: dlg.close())
        b_ok.connect("clicked", submit)
        e_val.connect("activate", submit)
        row.append(b_cancel)
        row.append(b_ok)
        box.append(Gtk.Label(label="Enter BOINC <options> tag name and value:", xalign=0))
        box.append(e_tag)
        box.append(e_val)
        box.append(row)
        dlg.present()
        e_tag.grab_focus()

    def _collect_form_xml(self):
        opts = {
            k: (w.get_active() if isinstance(w, Gtk.CheckButton) else int(w.get_value()))
            for k, w in self._opt_widgets.items()
        }
        flags = {k: w.get_active() for k, w in self._flag_widgets.items()}
        extra = {k: ent.get_text().strip() for k, ent in self._extra_entries.items()}
        return boinc_cc_config.merge_cc_config_xml(self._base_xml, opts, flags, extra)

    def _apply_xml_to_form(self, xml_str):
        opts, flags, extra_opts, clean_xml = boinc_cc_config.parse_cc_config(xml_str)
        self._base_xml = clean_xml
        for k, w in self._opt_widgets.items():
            if isinstance(w, Gtk.CheckButton):
                w.set_active(bool(opts.get(k)))
            else:
                w.set_value(int(opts.get(k, 0)))
        for k, w in self._flag_widgets.items():
            w.set_active(bool(flags.get(k)))
        self._rebuild_extra_grid(extra_opts)

    def _on_tab_switched(self, _nb, _page, page_num):
        if self._syncing_tabs:
            return
        self._syncing_tabs = True
        if page_num == 2:
            merged = self._collect_form_xml()
            self._base_xml = merged
            self.xml_buf.set_text(merged)
        else:
            s, e = self.xml_buf.get_bounds()
            raw_txt = self.xml_buf.get_text(s, e, False)
            self._apply_xml_to_form(raw_txt)
        self._syncing_tabs = False

    def _load_async(self):
        def worker():
            opts, flags, extra_opts, xml_str, has_ex, err = boinc_cc_config.load_cc_config(
                self.active_host, cwd=self.data_dir
            )
            GLib.idle_add(self._on_loaded, xml_str, has_ex, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded(self, xml_str, has_ex, err):
        if err:
            self.lbl_status.set_text(f"Note: {err}")
            self.lbl_status.add_css_class("status-warn")
        elif has_ex:
            self.lbl_status.set_text("Active: Loaded cc_config.xml from BOINC daemon")
            self.lbl_status.add_css_class("status-ok")
        else:
            self.lbl_status.set_text("No cc_config.xml found on host (showing defaults)")

        self._syncing_tabs = True
        self._apply_xml_to_form(xml_str)
        self.xml_buf.set_text(xml_str)
        self._syncing_tabs = False
        return False

    def _reload_only(self, *_):
        self.btn_reload.set_sensitive(False)
        h_addr, h_pass = self.active_host.get("host"), self.active_host.get("passwd")

        def worker():
            ok, msg = boinc_actions.read_cc_config(cwd=self.data_dir, host=h_addr, passwd=h_pass)
            GLib.idle_add(self._on_saved, ok, "Reloaded cc_config.xml" if ok else msg)

        threading.Thread(target=worker, daemon=True).start()

    def _submit(self, *_):
        self.btn_save.set_sensitive(False)
        self.btn_reload.set_sensitive(False)
        if self.nb.get_current_page() == 2:
            s, e = self.xml_buf.get_bounds()
            xml_body = self.xml_buf.get_text(s, e, False)
        else:
            xml_body = self._collect_form_xml()

        def worker():
            ok, msg = boinc_cc_config.save_cc_config(xml_body, self.active_host, cwd=self.data_dir)
            GLib.idle_add(self._on_saved, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_saved(self, ok, msg):
        self.on_done(ok, msg)
        self.close()
        return False

