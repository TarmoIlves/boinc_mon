import threading
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
from core import boinc_prefs

class ComputingPrefsDialog(Gtk.Window):
    def __init__(self, parent, active_host, data_dir, on_done):
        title = f"Computing Preferences — {active_host.get('name', 'Host')}"
        super().__init__(title=title, transient_for=parent, modal=True, default_width=560, default_height=460)
        self.set_titlebar(Gtk.HeaderBar())
        self.active_host = active_host
        self.data_dir = data_dir
        self.on_done = on_done
        self._widgets = {}

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(14)
        self.set_child(root)

        self.lbl_status = Gtk.Label(label="Loading current preferences...", xalign=0)
        self.lbl_status.add_css_class("muted")
        root.append(self.lbl_status)

        nb = Gtk.Notebook(vexpand=True)
        root.append(nb)

        # Tab 1: Computing (CPU & Activity)
        g_cpu = self._make_grid()
        self._add_spin(g_cpu, 0, "Use at most % of the CPUs:", "max_ncpus_pct", 1.0, 100.0, 1.0, 0)
        self._add_spin(g_cpu, 1, "Use at most % of CPU time:", "cpu_usage_limit", 1.0, 100.0, 1.0, 0)
        self._add_spin(g_cpu, 2, "Suspend when non-BOINC CPU > % (0=off):", "suspend_cpu_usage", 0.0, 100.0, 1.0, 0)
        self._add_check(g_cpu, 3, "Compute while on batteries", "run_on_batteries")
        self._add_check(g_cpu, 4, "Compute while computer is in use", "run_if_user_active")
        self._add_check(g_cpu, 5, "Use GPU while computer is in use", "run_gpu_if_user_active")
        nb.append_page(g_cpu, Gtk.Label(label="Computing"))

        # Tab 2: Memory & Disk
        g_mem = self._make_grid()
        self._add_spin(g_mem, 0, "RAM: when in use, use at most %:", "ram_max_used_busy_pct", 5.0, 100.0, 1.0, 0)
        self._add_spin(g_mem, 1, "RAM: when idle, use at most %:", "ram_max_used_idle_pct", 5.0, 100.0, 1.0, 0)
        self._add_spin(g_mem, 2, "Disk: leave at least GB free:", "disk_min_free_gb", 0.1, 1000.0, 0.5, 1)
        self._add_spin(g_mem, 3, "Disk: use no more than % of total:", "disk_max_used_pct", 5.0, 100.0, 1.0, 0)
        nb.append_page(g_mem, Gtk.Label(label="Memory & Disk"))

        # Tab 3: Network & Work Buffer
        g_net = self._make_grid()
        self._add_spin(g_net, 0, "Max download rate KB/s (0=unlimited):", "max_kbps_down", 0.0, 1000000.0, 50.0, 0)
        self._add_spin(g_net, 1, "Max upload rate KB/s (0=unlimited):", "max_kbps_up", 0.0, 1000000.0, 50.0, 0)
        self._add_spin(g_net, 2, "Store at least days of work:", "work_buf_min_days", 0.0, 10.0, 0.1, 2)
        self._add_spin(g_net, 3, "Store up to additional days of work:", "work_buf_additional_days", 0.0, 10.0, 0.1, 2)
        nb.append_page(g_net, Gtk.Label(label="Network & Buffer"))

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_clear = Gtk.Button(label="Clear Overrides (Use Web Prefs)")
        self.btn_clear.connect("clicked", lambda *_: self._submit(clear=True))
        spacer = Gtk.Box(hexpand=True)
        btn_cancel = Gtk.Button(label="Cancel")
        btn_cancel.connect("clicked", lambda *_: self.close())
        self.btn_save = Gtk.Button(label="Save & Apply")
        self.btn_save.add_css_class("suggested-action")
        self.btn_save.connect("clicked", lambda *_: self._submit(clear=False))

        for w in (self.btn_clear, spacer, btn_cancel, self.btn_save):
            bar.append(w)
        root.append(bar)

        self._load_async()

    def _make_grid(self):
        g = Gtk.Grid(column_spacing=16, row_spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(g, f"set_margin_{m}")(16)
        return g

    def _add_spin(self, grid, row, label, key, lo, hi, step, digits):
        grid.attach(Gtk.Label(label=label, xalign=0, hexpand=True), 0, row, 1, 1)
        sb = Gtk.SpinButton.new_with_range(lo, hi, step)
        sb.set_digits(digits)
        sb.set_value(float(boinc_prefs.DEFAULT_PREFS[key]))
        grid.attach(sb, 1, row, 1, 1)
        self._widgets[key] = sb

    def _add_check(self, grid, row, label, key):
        chk = Gtk.CheckButton(label=label, active=bool(boinc_prefs.DEFAULT_PREFS[key]))
        grid.attach(chk, 0, row, 2, 1)
        self._widgets[key] = chk

    def _load_async(self):
        def worker():
            prefs, has_ov, err = boinc_prefs.load_computing_prefs(self.active_host, cwd=self.data_dir)
            GLib.idle_add(self._on_loaded, prefs, has_ov, err)

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded(self, prefs, has_ov, err):
        if err:
            self.lbl_status.set_text(f"Note: {err}")
            self.lbl_status.add_css_class("status-warn")
        elif has_ov:
            self.lbl_status.set_text("Active: Local override file (global_prefs_override.xml)")
            self.lbl_status.add_css_class("status-ok")
        else:
            self.lbl_status.set_text("No local override file active (showing defaults)")

        for k, w in self._widgets.items():
            if isinstance(w, Gtk.CheckButton):
                w.set_active(bool(prefs.get(k)))
            else:
                w.set_value(float(prefs.get(k, 0.0)))
        return False

    def _submit(self, clear=False):
        self.btn_save.set_sensitive(False)
        self.btn_clear.set_sensitive(False)
        vals = {}
        for k, w in self._widgets.items():
            vals[k] = w.get_active() if isinstance(w, Gtk.CheckButton) else w.get_value()

        def worker():
            ok, msg = boinc_prefs.save_computing_prefs(vals, self.active_host, cwd=self.data_dir, clear=clear)
            GLib.idle_add(self._on_saved, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_saved(self, ok, msg):
        self.on_done(ok, msg)
        self.close()
        return False

