import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk
from core import config_manager
from gui.gtk_theme import PRESET_THEMES

class SettingsDialog(Gtk.Window):
    def __init__(self, parent, cfg, on_saved):
        super().__init__(title="BOINC Monitor Preferences", transient_for=parent, modal=True)
        self.set_default_size(840, 520)
        self.set_titlebar(Gtk.HeaderBar())
        self.cfg = cfg
        self.on_saved = on_saved
        self._updating_preset = False

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(14)
        root.set_margin_end(14)
        self.set_child(root)

        notebook = Gtk.Notebook()
        notebook.set_vexpand(True)
        root.append(notebook)

        gen_grid = Gtk.Grid(column_spacing=14, row_spacing=12)
        gen_grid.set_margin_top(16)
        gen_grid.set_margin_start(16)
        gen_grid.set_margin_end(16)

        gen_grid.attach(Gtk.Label(label="Refresh Interval (seconds):", xalign=0), 0, 0, 1, 1)
        self.spin_refresh = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.spin_refresh.set_value(cfg.get("refresh_seconds", 2))
        gen_grid.attach(self.spin_refresh, 1, 0, 1, 1)

        gen_grid.attach(Gtk.Label(label="Event Log Lines:", xalign=0), 0, 1, 1, 1)
        self.spin_msgs = Gtk.SpinButton.new_with_range(0, 50, 1)
        self.spin_msgs.set_value(cfg.get("message_count", 6))
        gen_grid.attach(self.spin_msgs, 1, 1, 1, 1)

        gen_grid.attach(Gtk.Label(label="Color Theme Preset:", xalign=0), 0, 2, 1, 1)
        self.preset_names = list(PRESET_THEMES.keys()) + ["Custom"]
        self.dd_preset = Gtk.DropDown.new_from_strings(self.preset_names)
        current_preset = cfg.get("theme", {}).get("preset", "Xed Cobalt")
        if current_preset not in self.preset_names:
            current_preset = "Xed Cobalt"
        self.dd_preset.set_selected(self.preset_names.index(current_preset))
        self.dd_preset.connect("notify::selected", self._on_preset_changed)
        gen_grid.attach(self.dd_preset, 1, 2, 1, 1)

        gen_grid.attach(Gtk.Label(label="Background Color:", xalign=0), 0, 3, 1, 1)
        self.btn_bg = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self._set_btn_hex(self.btn_bg, cfg.get("theme", {}).get("bg_hex", "#001b33"))
        self.btn_bg.connect("notify::rgba", self._on_color_picked)
        gen_grid.attach(self.btn_bg, 1, 3, 1, 1)

        gen_grid.attach(Gtk.Label(label="Accent Color:", xalign=0), 0, 4, 1, 1)
        self.btn_acc = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self._set_btn_hex(self.btn_acc, cfg.get("theme", {}).get("accent_hex", "#00d7ff"))
        self.btn_acc.connect("notify::rgba", self._on_color_picked)
        gen_grid.attach(self.btn_acc, 1, 4, 1, 1)

        gen_grid.attach(Gtk.Label(label="RPC Timeout (seconds):", xalign=0), 0, 5, 1, 1)
        self.spin_timeout = Gtk.SpinButton.new_with_range(1.0, 30.0, 0.5)
        self.spin_timeout.set_digits(1)
        self.spin_timeout.set_value(float(cfg.get("rpc_timeout_seconds", 4.0)))
        gen_grid.attach(self.spin_timeout, 1, 5, 1, 1)

        gen_grid.attach(Gtk.Label(label="Window Size:", xalign=0), 0, 6, 1, 1)
        self.chk_win_size = Gtk.CheckButton(label="Remember last window size and maximized state")
        self.chk_win_size.set_active(bool(cfg.get("remember_window_size", False)))
        gen_grid.attach(self.chk_win_size, 1, 6, 1, 1)

        notebook.append_page(gen_grid, Gtk.Label(label="General & Theme"))

        hosts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hosts_box.set_margin_top(12)
        hosts_box.set_margin_start(12)
        hosts_box.set_margin_end(12)
        hosts_box.set_margin_bottom(12)

        scroll_h = Gtk.ScrolledWindow(vexpand=True)
        self.host_rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroll_h.set_child(self.host_rows_box)
        hosts_box.append(scroll_h)

        self.host_entries = []
        for h in cfg.get("hosts", []):
            self._add_host_row(
                h.get("name", ""),
                h.get("host") or "",
                h.get("passwd") or "",
                h.get("ssh_user") or "",
                h.get("ssh_port", 22),
                h.get("ssh_enabled", True),
            )

        btn_add_host = Gtk.Button(label="+ Add Host")
        btn_add_host.connect("clicked", lambda *_: self._add_host_row("", "", "", "", 22, True))
        hosts_box.append(btn_add_host)
        notebook.append_page(hosts_box, Gtk.Label(label="Hosts"))

        pfx_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        pfx_box.set_margin_top(12)
        pfx_box.set_margin_start(12)
        pfx_box.set_margin_end(12)
        pfx_box.set_margin_bottom(12)

        scroll_p = Gtk.ScrolledWindow(vexpand=True)
        self.pfx_rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroll_p.set_child(self.pfx_rows_box)
        pfx_box.append(scroll_p)

        self.pfx_entries = []
        for k, v in cfg.get("custom_prefixes", {}).items():
            self._add_prefix_row(k, v)

        btn_add_pfx = Gtk.Button(label="+ Add Prefix Override")
        btn_add_pfx.connect("clicked", lambda *_: self._add_prefix_row("", ""))
        pfx_box.append(btn_add_pfx)
        notebook.append_page(pfx_box, Gtk.Label(label="Custom Prefixes"))

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        btn_cancel = Gtk.Button(label="Cancel")
        btn_cancel.connect("clicked", lambda *_: self.close())
        btn_save = Gtk.Button(label="Save & Apply")
        btn_save.add_css_class("suggested-action")
        btn_save.connect("clicked", self._save_and_close)
        btn_bar.append(btn_cancel)
        btn_bar.append(btn_save)
        root.append(btn_bar)

    @staticmethod
    def _set_btn_hex(btn, hex_str):
        rgba = Gdk.RGBA()
        rgba.parse(hex_str)
        btn.set_rgba(rgba)

    @staticmethod
    def _rgba_to_hex(rgba):
        return f"#{int(rgba.red * 255):02x}{int(rgba.green * 255):02x}{int(rgba.blue * 255):02x}"

    def _on_preset_changed(self, *_):
        name = self.preset_names[self.dd_preset.get_selected()]
        if name in PRESET_THEMES:
            self._updating_preset = True
            self._set_btn_hex(self.btn_bg, PRESET_THEMES[name]["bg_hex"])
            self._set_btn_hex(self.btn_acc, PRESET_THEMES[name]["accent_hex"])
            self._updating_preset = False

    def _on_color_picked(self, *_):
        if not self._updating_preset:
            self.dd_preset.set_selected(self.preset_names.index("Custom"))

    def _add_host_row(self, name, host, passwd, ssh_user="", ssh_port=22, ssh_enabled=True):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        e_name = Gtk.Entry(placeholder_text="Name", text=name, hexpand=True)
        e_host = Gtk.Entry(placeholder_text="IP / Host (blank=local)", text=host, hexpand=True)
        e_pass = Gtk.Entry(placeholder_text="RPC Passwd", text=passwd, visibility=False, hexpand=True)
        e_user = Gtk.Entry(placeholder_text="SSH User", text=ssh_user, width_chars=10)
        e_port = Gtk.Entry(placeholder_text="22", text=str(ssh_port or 22), width_chars=5)
        chk_ssh = Gtk.CheckButton(label="SSH", active=bool(ssh_enabled))
        btn_del = Gtk.Button(label="✕")
        item = (row, e_name, e_host, e_pass, e_user, e_port, chk_ssh)
        self.host_entries.append(item)
        btn_del.connect("clicked", lambda *_: self._remove_row(self.host_rows_box, self.host_entries, item))
        for w in (e_name, e_host, e_pass, e_user, e_port, chk_ssh, btn_del):
            row.append(w)
        self.host_rows_box.append(row)

    def _add_prefix_row(self, prefix, app_name):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        e_pfx = Gtk.Entry(placeholder_text="WU Prefix (e.g. s6m)", text=prefix, hexpand=True)
        e_app = Gtk.Entry(placeholder_text="App Name (e.g. lasievef)", text=app_name, hexpand=True)
        btn_del = Gtk.Button(label="✕")
        item = (row, e_pfx, e_app)
        self.pfx_entries.append(item)
        btn_del.connect("clicked", lambda *_: self._remove_row(self.pfx_rows_box, self.pfx_entries, item))
        for w in (e_pfx, e_app, btn_del):
            row.append(w)
        self.pfx_rows_box.append(row)

    def _remove_row(self, container, registry, item):
        container.remove(item[0])
        if item in registry:
            registry.remove(item)

    def _save_and_close(self, *_):
        new_hosts = []
        for _, e_name, e_host, e_pass, e_user, e_port, chk_ssh in self.host_entries:
            n = e_name.get_text().strip()
            h = e_host.get_text().strip() or None
            p = e_pass.get_text().strip() or None
            u = e_user.get_text().strip() or None
            try:
                port = max(1, min(65535, int(e_port.get_text().strip() or 22)))
            except ValueError:
                port = 22
            if n:
                new_hosts.append({
                    "name": n, "host": h, "passwd": p,
                    "ssh_user": u, "ssh_port": port, "ssh_enabled": chk_ssh.get_active(),
                })
        if not new_hosts:
            new_hosts = [{"name": "Localhost", "host": None, "passwd": None, "ssh_user": None, "ssh_port": 22, "ssh_enabled": True}]

        new_prefixes = {}
        for _, e_pfx, e_app in self.pfx_entries:
            k = e_pfx.get_text().strip()
            v = e_app.get_text().strip()
            if k and v:
                new_prefixes[k] = v

        self.cfg["refresh_seconds"] = int(self.spin_refresh.get_value())
        self.cfg["rpc_timeout_seconds"] = round(float(self.spin_timeout.get_value()), 1)
        self.cfg["message_count"] = int(self.spin_msgs.get_value())
        self.cfg["remember_window_size"] = self.chk_win_size.get_active()
        self.cfg["theme"]["preset"] = self.preset_names[self.dd_preset.get_selected()]
        self.cfg["theme"]["bg_hex"] = self._rgba_to_hex(self.btn_bg.get_rgba())
        self.cfg["theme"]["accent_hex"] = self._rgba_to_hex(self.btn_acc.get_rgba())
        self.cfg["hosts"] = new_hosts
        self.cfg["custom_prefixes"] = new_prefixes

        config_manager.save_config(self.cfg)
        self.on_saved(self.cfg)
        self.close()

