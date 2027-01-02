import threading
import time
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from core import boinc_actions, boinc_prefs, boinc_rpc, config_manager, demo_data, fleet_poller, ssh_telemetry, ssh_tunnel, sys_info, task_history, update_check
from core.notifications import NotificationTracker
from core.rules_engine import RulesEngine
from core.version import APP_VERSION, open_url
from gui.gtk_projects import ProjectsPanel
from gui.gtk_tabs import RunningTasksPanel, populate_tasks_grid, populate_transfers_grid, task_selection_key
from gui.gtk_fleet import FleetPanel
from gui.gtk_history import HistoryPanel
from gui.gtk_telemetry import EventLogPanel, TelemetryPanel
from gui.gtk_theme import PRESET_THEMES, build_css, load_css_provider, resolve_theme, style_dialog_window
from gui.gtk_tray import ICONS_DIR, TrayManager, send_desktop_notification

class BoincMonitorWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        demo_suffix = " [DEMO]" if demo_data.is_demo_mode() else ""
        super().__init__(application=app, title=f"BOINC Monitor v{APP_VERSION}{demo_suffix}")
        self.cfg = config_manager.load_config()
        if self.cfg.get("remember_window_size", False):
            w = max(800, int(self.cfg.get("window_width", config_manager.DEFAULT_WINDOW_WIDTH)))
            h = max(550, int(self.cfg.get("window_height", config_manager.DEFAULT_WINDOW_HEIGHT)))
            self.set_default_size(w, h)
            if self.cfg.get("window_maximized", False):
                self.maximize()
        else:
            self.set_default_size(
                config_manager.DEFAULT_WINDOW_WIDTH,
                config_manager.DEFAULT_WINDOW_HEIGHT,
            )
        self.connect("close-request", self._on_close_request)
        self.data_dir = boinc_rpc.find_data_dir()
        self.host_idx = 0
        self._fetching = False
        self._pending_refresh = False
        self._hw_fetching = False
        self._hw_seq = 0
        self._last_hw = {}
        self._first_poll_done = False
        self._syncing_modes = False
        self._syncing_hosts = False
        self._host_labels_sig = ()
        self._timer_id = None
        self._prompted_ssh_hosts = set()
        self._last_all_tasks = []
        self._last_running_tasks = []
        self._last_projects = []
        self._last_cc_status = {}
        self._last_notices = {}
        self._last_notice_poll = {}
        self._history_sweeping = False
        self._last_history_sweep = 0.0
        self._last_old_results_poll = {}
        self._last_seen_task_keys = {}
        self._all_task_filter = "all"
        self._all_task_query = ""
        self._all_hosts_tasks_mode = False
        self._all_hosts_tasks_meta = (0, 0)
        self._all_hosts_transfers_mode = False
        self._all_hosts_transfers_meta = (0, 0)
        self._last_transfers = []
        self._selected_all_tasks = set()
        self._modal_scrim_depth = 0
        self._theme_toast_id = None
        self._force_quit = False
        self._closing = False
        self._update_result = None
        self._checking_updates = False
        self._notif_tracker = NotificationTracker()
        self._rules_engine = RulesEngine()
        self.tray = TrayManager(
            on_toggle_window=self._toggle_window_visibility,
            on_snooze_cpu=lambda: self._on_snooze_cpu(None),
            on_snooze_gpu=lambda: self._on_snooze_gpu(None),
            on_quit=self._quit_from_tray,
        )
        self._task_sort = {
            "running": ("default", False),
            "all": ("default", False),
        }

        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.set_property("gtk-application-prefer-dark-theme", True)

        display = Gdk.Display.get_default()
        if display is not None:
            icon_theme = Gtk.IconTheme.get_for_display(display)
            icon_theme.add_search_path(ICONS_DIR)
        Gtk.Window.set_default_icon_name("boinc-mon")
        self.set_icon_name("boinc-mon")

        self.css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            display,
            self.css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        self._apply_theme()

        key_capture = Gtk.EventControllerKey()
        key_capture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_capture.connect("key-pressed", self._on_key_pressed_capture)
        self.add_controller(key_capture)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        header = Gtk.HeaderBar()
        header.set_title_widget(Gtk.Box())
        self.set_titlebar(header)

        left_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        lbl_title = Gtk.Label(label="⚡ BOINC MONITOR")
        lbl_title.add_css_class("accent")
        lbl_ver = Gtk.Label(label=f"v{APP_VERSION}")
        lbl_ver.add_css_class("muted")
        title_box.append(lbl_title)
        title_box.append(lbl_ver)
        if demo_data.is_demo_mode():
            lbl_demo = Gtk.Label(label="DEMO")
            lbl_demo.add_css_class("host-mode-pill")
            lbl_demo.set_tooltip_text("Offline synthetic demo mode (zero network/SSH/disk writes)")
            title_box.append(lbl_demo)
        self.lbl_stats = Gtk.Label(label="Loading...")
        self.lbl_theme_toast = Gtk.Label(label="", visible=False)
        self.lbl_theme_toast.add_css_class("theme-toast")
        left_box.append(title_box)
        left_box.append(self.lbl_stats)
        left_box.append(self.lbl_theme_toast)
        header.pack_start(left_box)

        right_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self.dd_cpu_mode = Gtk.DropDown.new_from_strings(["CPU: Auto", "CPU: Always", "CPU: Never"])
        self.dd_cpu_mode.set_focus_on_click(False)
        self.dd_cpu_mode.connect("notify::selected", self._on_cpu_mode_changed)
        self.dd_gpu_mode = Gtk.DropDown.new_from_strings(["GPU: Auto", "GPU: Always", "GPU: Never"])
        self.dd_gpu_mode.set_focus_on_click(False)
        self.dd_gpu_mode.connect("notify::selected", self._on_gpu_mode_changed)
        self.dd_net_mode = Gtk.DropDown.new_from_strings(["Net: Auto", "Net: Always", "Net: Never"])
        self.dd_net_mode.set_focus_on_click(False)
        self.dd_net_mode.connect("notify::selected", self._on_net_mode_changed)

        self.btn_snooze_cpu = Gtk.Button(label="💤", visible=False)
        self.btn_snooze_cpu.add_css_class("status-warn")
        self.btn_snooze_cpu.set_tooltip_text("CPU Snoozed — click to cancel & resume")
        self.btn_snooze_cpu.connect("clicked", self._on_snooze_cpu)

        self.btn_snooze_gpu = Gtk.Button(label="💤G", visible=False)
        self.btn_snooze_gpu.add_css_class("status-warn")
        self.btn_snooze_gpu.set_tooltip_text("GPU Snoozed — click to cancel & resume")
        self.btn_snooze_gpu.connect("clicked", self._on_snooze_gpu)

        self.btn_notices = Gtk.Button(label="🔔 0", visible=False)
        self.btn_notices.add_css_class("accent")
        self.btn_notices.set_tooltip_text("Unread BOINC / project notices — click to view (N)")
        self.btn_notices.connect("clicked", self._open_notices)

        self.btn_prev = Gtk.Button(label="◀")
        self.btn_prev.set_tooltip_text("Previous host (← / Ctrl+←)")
        self.btn_prev.connect("clicked", lambda *_: self._switch_host(-1))

        self.dd_host = Gtk.DropDown()
        self.dd_host.set_focus_on_click(False)
        btn_factory = Gtk.SignalListItemFactory()
        btn_factory.connect("setup", self._on_host_btn_setup)
        btn_factory.connect("bind", self._on_host_btn_bind)
        list_factory = Gtk.SignalListItemFactory()
        list_factory.connect("setup", self._on_host_list_setup)
        list_factory.connect("bind", self._on_host_item_bind)
        self.dd_host.set_factory(btn_factory)
        self.dd_host.set_list_factory(list_factory)
        self.dd_host.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        if hasattr(self.dd_host, "set_search_match_mode"):
            self.dd_host.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
        self.dd_host.connect("notify::selected", self._on_host_dropdown_changed)
        self._wire_dropdown_focus_release(self.dd_host)
        self.dd_host.set_tooltip_text("Select active host — click to pick, or use ◀ / ▶ (← / →, Ctrl+← / Ctrl+→)")

        self.btn_next = Gtk.Button(label="▶")
        self.btn_next.set_tooltip_text("Next host (→ / Ctrl+→)")
        self.btn_next.connect("clicked", lambda *_: self._switch_host(1))
        self._sync_host_dropdown()

        self._menu_popover = Gtk.Popover()
        self._menu_popover.set_position(Gtk.PositionType.BOTTOM)
        self._menu_popover.set_halign(Gtk.Align.END)
        menu_cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for m in ("top", "bottom", "start", "end"):
            getattr(menu_cols, f"set_margin_{m}")(6)
        self._menu_popover.set_child(menu_cols)

        col_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        col_left.set_size_request(215, -1)
        col_right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        col_right.set_size_request(215, -1)
        menu_cols.append(col_left)
        menu_cols.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        menu_cols.append(col_right)

        def add_menu_hdr(col, text):
            lbl = Gtk.Label(label=text, xalign=0)
            lbl.add_css_class("menu-section-title")
            col.append(lbl)

        def add_menu_btn(col, label, cb, css_class=None, tooltip=None):
            b = Gtk.Button(label=label)
            b.add_css_class("menu-item-btn")
            if css_class:
                b.add_css_class(css_class)
            if tooltip:
                b.set_tooltip_text(tooltip)
            child = b.get_child()
            if isinstance(child, Gtk.Label):
                child.set_xalign(0)
            b.connect("clicked", lambda w: (self._menu_popover.popdown(), cb(w)))
            col.append(b)
            return b

        add_menu_hdr(col_left, "ACTIVITY & CONTROL")
        self._mi_snooze_cpu = add_menu_btn(col_left, "💤 Snooze CPU (1h)", self._on_snooze_cpu, tooltip="Temporarily suspend CPU computing for 1 hour")
        self._mi_snooze_gpu = add_menu_btn(col_left, "💤 Snooze GPU (1h)", self._on_snooze_gpu, tooltip="Temporarily suspend GPU computing for 1 hour")
        add_menu_btn(col_left, "↻ Retry Network Now", lambda b: self._run_action(boinc_actions.network_available), tooltip="Retry deferred network communications")
        add_menu_btn(col_left, "⏱ Run CPU Benchmarks", lambda b: self._run_action(boinc_actions.run_benchmarks), tooltip="Run BOINC CPU floating-point & integer benchmarks")
        add_menu_btn(col_left, "⏻ Shut Down Client", self._confirm_shutdown_client, css_class="status-err", tooltip="Gracefully shut down the connected BOINC client daemon")
        col_left.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        add_menu_hdr(col_left, "CONFIGURATION")
        add_menu_btn(col_left, "⚡ Computing Preferences", self._open_computing_prefs, tooltip="Edit BOINC computing preferences via GUI RPC (p)")
        add_menu_btn(col_left, "📄 Edit cc_config.xml", self._open_cc_config, tooltip="Edit & reload cc_config.xml via GUI RPC (R)")
        add_menu_btn(col_left, "🧩 Edit app_config.xml", lambda *_: self._open_app_config(), tooltip="Edit per-project app_config.xml via GUI RPC (@)")
        add_menu_btn(col_left, "🌐 Proxy Settings", self._open_proxy_settings, tooltip="Configure HTTP / SOCKS proxy via GUI RPC (y)")
        add_menu_btn(col_left, "⚙ Rules & Automation (!)", self._open_rules, tooltip="Configure automation rules, alerts & view Rule Activity Log (!)")

        add_menu_hdr(col_right, "INSPECTORS & REPORTS")
        add_menu_btn(col_right, "💾 Disk Usage Breakdown", self._open_disk_usage, tooltip="Inspect BOINC & per-project disk usage (D)")
        add_menu_btn(col_right, "📈 Credit Statistics", self._open_statistics, tooltip="View daily credit statistics & charts (G)")
        self._mi_notices = add_menu_btn(col_right, "🔔 Project Notices", self._open_notices, tooltip="View BOINC & project notices (N)")
        add_menu_btn(col_right, "ℹ Host Info & Specs", self._open_host_info, tooltip="View host CPU, benchmark, RAM & OS details (i)")
        col_right.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        add_menu_hdr(col_right, "APPLICATION")
        add_menu_btn(col_right, "⚙ Settings", self._open_settings, tooltip="Configure hosts, task columns, theme, font scale & notifications (Ctrl+,)")
        add_menu_btn(col_right, "⬆ Check for Updates", lambda *_: self._check_updates_async(force=True), tooltip="Check GitHub for newer boinc_mon releases")
        add_menu_btn(col_right, "? Help & Shortcuts (? / F1)", self._open_help, tooltip="Show keyboard shortcuts & status indicators (F1 / ?)")
        add_menu_btn(col_right, "⚡ About BOINC Monitor", self._open_about, tooltip="Version, project links & build info")

        btn_menu = Gtk.MenuButton(label="☰", popover=self._menu_popover)
        btn_menu.set_tooltip_text("Actions, Tools, Settings & Help  (F1 / ? for Help, F5 / Ctrl+R to Refresh)")

        for w in (
            self.dd_cpu_mode,
            self.dd_gpu_mode,
            self.dd_net_mode,
            self.btn_snooze_cpu,
            self.btn_snooze_gpu,
            self.btn_notices,
            self.btn_prev,
            self.dd_host,
            self.btn_next,
            btn_menu,
        ):
            right_box.append(w)
        header.pack_end(right_box)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        main_box.set_margin_top(12)
        main_box.set_margin_bottom(12)
        main_box.set_margin_start(12)
        main_box.set_margin_end(12)

        self._root_overlay = Gtk.Overlay()
        self._root_overlay.set_child(main_box)
        self._modal_scrim = Gtk.Box(visible=False, hexpand=True, vexpand=True)
        self._modal_scrim.add_css_class("modal-scrim")
        self._modal_scrim.set_can_target(False)
        self._root_overlay.add_overlay(self._modal_scrim)
        self.set_child(self._root_overlay)

        self.update_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, visible=False)
        self.update_banner.add_css_class("update-banner")
        self.lbl_update_banner = Gtk.Label(label="", xalign=0, hexpand=True, wrap=True)
        self.lbl_update_banner.add_css_class("accent")
        self.btn_update_open = Gtk.Button(label="Open Release")
        self.btn_update_open.add_css_class("suggested-action")
        self.btn_update_open.add_css_class("mini-btn")
        self.btn_update_open.connect("clicked", self._on_open_update_url)
        btn_update_dismiss = Gtk.Button(label="✕")
        btn_update_dismiss.add_css_class("mini-btn")
        btn_update_dismiss.set_tooltip_text("Dismiss notification for this version")
        btn_update_dismiss.connect("clicked", lambda *_: self._on_dismiss_update())
        for w in (self.lbl_update_banner, self.btn_update_open, btn_update_dismiss):
            self.update_banner.append(w)
        main_box.append(self.update_banner)

        self.projects_panel = ProjectsPanel(
            self._on_project_action,
            self._on_action_done,
            lambda: self.cfg,
            get_active_host=lambda: self._active_host()[0],
            data_dir=self.data_dir,
        )
        main_box.append(self.projects_panel)

        tasks_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, vexpand=True)
        tasks_card.add_css_class("card-box")
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self._tab_switcher = Gtk.StackSwitcher(stack=self.stack, halign=Gtk.Align.START)
        tasks_card.append(self._tab_switcher)

        self.running_panel = RunningTasksPanel(
            self._on_task_action,
            on_sort=lambda col: self._on_task_header_sort("running", col),
            on_columns_changed=self._on_task_columns_quick_change,
            on_open_column_settings=lambda: self._open_settings(initial_tab="task_columns"),
        )
        self.stack.add_titled(self.running_panel, "running", "Running Tasks")

        all_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        self.all_tasks_page = all_page
        all_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_af = Gtk.Label(label="Filter:")
        lbl_af.add_css_class("muted")
        self.dd_task_filter = Gtk.DropDown.new_from_strings(
            [boinc_rpc.TASK_FILTER_LABELS[m] for m in boinc_rpc.TASK_FILTER_MODES]
        )
        self.dd_task_filter.set_tooltip_text("Filter All Tasks by state")
        self.dd_task_filter.connect("notify::selected", self._on_all_task_filter_changed)

        self.e_task_search = Gtk.SearchEntry()
        self.e_task_search.set_placeholder_text("Search tasks / project / host...")
        self.e_task_search.set_size_request(220, -1)
        self.e_task_search.set_tooltip_text("Filter All Tasks by host, app, task name, project, or resource")
        self.e_task_search.connect("search-changed", self._on_all_task_search_changed)

        self.btn_all_hosts_tasks = Gtk.ToggleButton(label="🌐 All Computers", visible=False)
        self.btn_all_hosts_tasks.add_css_class("mini-btn")
        self.btn_all_hosts_tasks.set_tooltip_text("Show tasks from all online configured computers in one unified table")
        self.btn_all_hosts_tasks.connect("toggled", self._on_all_hosts_tasks_toggled)

        self.lbl_all_count = Gtk.Label(label="", xalign=1, hexpand=True)
        self.lbl_all_count.add_css_class("muted")
        for w in (lbl_af, self.dd_task_filter, self.e_task_search, self.btn_all_hosts_tasks, self.lbl_all_count):
            all_bar.append(w)
        all_page.append(all_bar)

        self.batch_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, visible=False)
        self.lbl_batch_sel = Gtk.Label(label="0 selected", xalign=0)
        self.lbl_batch_sel.add_css_class("accent")
        btn_bsus = Gtk.Button(label="⏸ Suspend")
        btn_bsus.add_css_class("mini-btn")
        btn_bsus.connect("clicked", lambda *_: self._on_batch_task_action("suspend"))
        btn_bres = Gtk.Button(label="▶ Resume")
        btn_bres.add_css_class("mini-btn")
        btn_bres.connect("clicked", lambda *_: self._on_batch_task_action("resume"))
        btn_bab = Gtk.Button(label="✕ Abort")
        btn_bab.add_css_class("mini-btn")
        btn_bab.add_css_class("status-err")
        btn_bab.connect("clicked", lambda *_: self._on_batch_task_action("abort"))
        btn_bclr = Gtk.Button(label="Clear")
        btn_bclr.add_css_class("mini-btn")
        btn_bclr.connect("clicked", lambda *_: self._clear_task_selection())
        for w in (self.lbl_batch_sel, btn_bsus, btn_bres, btn_bab, btn_bclr):
            self.batch_bar.append(w)
        all_page.append(self.batch_bar)

        self.all_tasks_hdr = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        all_page.append(self.all_tasks_hdr)

        self.all_tasks_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sc_all = Gtk.ScrolledWindow(vexpand=True)
        sc_all.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc_all.set_overlay_scrolling(True)
        sc_all.set_child(self.all_tasks_box)
        all_page.append(sc_all)
        self.stack.add_titled(all_page, "all", "All Tasks")

        transfers_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        xfer_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_all_hosts_transfers = Gtk.ToggleButton(label="🌐 All Computers", visible=False)
        self.btn_all_hosts_transfers.add_css_class("mini-btn")
        self.btn_all_hosts_transfers.set_tooltip_text("Show active & pending file transfers across all configured computers")
        self.btn_all_hosts_transfers.connect("toggled", self._on_all_hosts_transfers_toggled)
        self.lbl_xfer_count = Gtk.Label(label="", xalign=1, hexpand=True)
        self.lbl_xfer_count.add_css_class("muted")
        xfer_bar.append(self.btn_all_hosts_transfers)
        xfer_bar.append(self.lbl_xfer_count)
        transfers_page.append(xfer_bar)

        self.transfers_hdr = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        transfers_page.append(self.transfers_hdr)

        self.transfers_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sc_xfer = Gtk.ScrolledWindow(vexpand=True)
        sc_xfer.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc_xfer.set_overlay_scrolling(True)
        sc_xfer.set_child(self.transfers_box)
        transfers_page.append(sc_xfer)
        self.stack.add_titled(transfers_page, "transfers", "File Transfers")

        self.history_panel = HistoryPanel()
        self.stack.add_titled(self.history_panel, "history", "History")

        self.fleet_panel = FleetPanel(
            self._jump_to_host,
            self._on_fleet_bulk_action,
            on_attach_hosts=lambda indices: self.projects_panel._open_attach_dialog(preselected_indices=indices),
        )
        self.stack.add_titled(self.fleet_panel, "fleet", "Fleet Overview")

        tab_tips = (
            "Running Tasks — currently executing workunits (1 / Ctrl+1)",
            "All Tasks — full queue with filter, search & batch actions (2 / Ctrl+2)",
            "File Transfers — active & pending uploads/downloads (3 / Ctrl+3)",
            "Completed Task History — local finished/failed workunit log & export (4 / Ctrl+4)",
            "Fleet Overview — multi-host summary & bulk actions (5 / Ctrl+5)",
        )
        tab_btn = self._tab_switcher.get_first_child()
        for tip in tab_tips:
            if tab_btn is None:
                break
            tab_btn.set_tooltip_text(tip)
            tab_btn = tab_btn.get_next_sibling()

        tasks_card.append(self.stack)

        top_pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, vexpand=True)
        top_pane.append(tasks_card)

        self.telemetry_panel = TelemetryPanel(on_ssh_unlock=self._prompt_ssh_secret)
        top_pane.append(self.telemetry_panel)

        self.log_panel = EventLogPanel(on_scope_changed=lambda *_: self._poll_async())

        self.main_paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
        self.main_paned.set_start_child(top_pane)
        self.main_paned.set_resize_start_child(True)
        self.main_paned.set_shrink_start_child(False)
        self.main_paned.set_end_child(self.log_panel)
        self.main_paned.set_resize_end_child(False)
        self.main_paned.set_shrink_end_child(False)
        main_box.append(self.main_paned)
        self._apply_log_panel_height()

        sys_info.get_cpu_usage()
        self.stack.connect("notify::visible-child-name", self._on_tab_changed)
        if self.cfg.get("tray_enabled", True):
            self.tray.start()
        self._poll_async()
        self._poll_telemetry_async()
        self._restart_timer()
        GLib.timeout_add(1200, lambda: (self._poll_history_fleet_async(min_interval=0.0), False)[1])
        if self.cfg.get("check_updates", True):
            GLib.timeout_add(400, lambda: (self._check_updates_async(force=False), False)[1])

    def _toggle_window_visibility(self):
        if self.get_visible():
            self.set_visible(False)
        else:
            self.set_visible(True)
            if hasattr(self, "unminimize"):
                self.unminimize()
            self.present()
        return False

    def _perform_shutdown(self):
        if self._closing:
            return
        self._closing = True
        if self._timer_id is not None:
            try:
                GLib.source_remove(self._timer_id)
            except Exception:
                pass
            self._timer_id = None
        self.tray.stop()
        boinc_prefs.close_all_rpc_sockets()
        ssh_telemetry.close_all_sockets()
        if self.cfg.get("remember_window_size", False):
            is_max = self.is_maximized()
            self.cfg["window_maximized"] = is_max
            if not is_max:
                w, h = self.get_default_size()
                if w > 0 and h > 0:
                    self.cfg["window_width"] = w
                    self.cfg["window_height"] = h
            config_manager.save_config(self.cfg)

    def _quit_from_tray(self):
        self._force_quit = True
        self._perform_shutdown()
        app = self.get_application()
        self.destroy()
        if app is not None:
            app.quit()
        return False

    def _on_close_request(self, *_):
        if not self._force_quit and self.cfg.get("minimize_to_tray", False) and self.tray.is_active:
            self.set_visible(False)
            return True

        self._perform_shutdown()
        app = self.get_application()
        if app is not None:
            GLib.idle_add(lambda a=app: (a.quit(), False)[1])
        return False

    def push_modal_scrim(self):
        self._modal_scrim_depth += 1
        if hasattr(self, "_modal_scrim") and self._modal_scrim is not None:
            self._modal_scrim.set_visible(True)

    def pop_modal_scrim(self):
        self._modal_scrim_depth = max(0, self._modal_scrim_depth - 1)
        if self._modal_scrim_depth == 0 and hasattr(self, "_modal_scrim") and self._modal_scrim is not None:
            self._modal_scrim.set_visible(False)

    def _wire_dropdown_focus_release(self, dropdown):
        child = dropdown.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.ToggleButton):
                child.set_focus_on_click(False)
            elif isinstance(child, Gtk.Popover):
                child.connect("closed", lambda *_: GLib.idle_add(self._clear_dropdown_focus))
            child = child.get_next_sibling()

    def _clear_dropdown_focus(self):
        if self._closing:
            return False
        focus_w = self.get_focus()
        if focus_w is not None and not isinstance(focus_w, Gtk.Editable):
            self.set_focus(None)
        return False

    def _on_host_btn_setup(self, _factory, list_item):
        lbl = Gtk.Label(xalign=0.0, single_line_mode=True)
        lbl.add_css_class("accent")
        lbl.set_width_chars(18)
        lbl.set_max_width_chars(18)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        list_item.set_child(lbl)

    def _on_host_btn_bind(self, _factory, list_item):
        lbl = list_item.get_child()
        item = list_item.get_item()
        if lbl is not None and item is not None:
            hosts = self.cfg.get("hosts") or [{"name": "Localhost", "host": None, "passwd": None}]
            n = len(hosts)
            name = item.get_string()
            if n > 1:
                sel = self.dd_host.get_selected()
                pos = sel if 0 <= sel < n else self.host_idx
                lbl.set_text(f"[{pos + 1}/{n}] {name}")
            else:
                lbl.set_text(name)

    def _on_host_list_setup(self, _factory, list_item):
        lbl = Gtk.Label(xalign=0.0, single_line_mode=True)
        list_item.set_child(lbl)

    def _on_host_item_bind(self, _factory, list_item):
        lbl = list_item.get_child()
        item = list_item.get_item()
        if lbl is not None and item is not None:
            lbl.set_text(item.get_string())

    def _sync_host_dropdown(self):
        hosts = self.cfg.get("hosts") or [{"name": "Localhost", "host": None, "passwd": None}]
        n = len(hosts)
        self.host_idx = self.host_idx % n
        raw_names = [h.get("name") or h.get("host") or "Localhost" for h in hosts]
        labels = []
        for idx, base in enumerate(raw_names):
            if raw_names.count(base) > 1 and hosts[idx].get("host"):
                labels.append(f"{base} ({hosts[idx]['host']})")
            else:
                labels.append(base)
        sig = tuple(labels)
        self._syncing_hosts = True
        try:
            if sig != self._host_labels_sig:
                self._host_labels_sig = sig
                self.dd_host.set_model(Gtk.StringList.new(labels))
                self.dd_host.set_enable_search(n >= 4)
            if self.dd_host.get_selected() != self.host_idx:
                self.dd_host.set_selected(self.host_idx)
        finally:
            self._syncing_hosts = False

        active = hosts[self.host_idx]
        h_name = active.get("name") or active.get("host") or "Localhost"
        h_addr_lbl = active.get("host") or "localhost"
        prefix = f"[{self.host_idx + 1}/{n}] " if n > 1 else ""
        if n > 1:
            self.dd_host.set_tooltip_text(
                f"{prefix}{h_name} ({h_addr_lbl})\nClick to pick any host, or use ◀ / ▶ (← / →, Ctrl+← / Ctrl+→)"
            )
        else:
            self.dd_host.set_tooltip_text(f"{h_name} ({h_addr_lbl})")
        self.dd_host.set_sensitive(n > 1)
        self.btn_prev.set_sensitive(n > 1)
        self.btn_next.set_sensitive(n > 1)

    def _on_host_dropdown_changed(self, *_):
        if self._syncing_hosts:
            return
        sel = self.dd_host.get_selected()
        hosts = self.cfg.get("hosts") or [{"name": "Localhost", "host": None, "passwd": None}]
        if 0 <= sel < len(hosts) and sel != self.host_idx:
            self.host_idx = sel
            self._sync_host_dropdown()
            self._prompted_ssh_hosts.clear()
            self._reset_panels()
            self._poll_async()
            self._poll_telemetry_async()
        GLib.idle_add(self._clear_dropdown_focus)

    def _jump_to_host(self, target_idx):
        self.host_idx = target_idx
        self._sync_host_dropdown()
        self._prompted_ssh_hosts.clear()
        self._reset_panels()
        self.stack.set_visible_child_name("running")
        self._poll_async()
        self._poll_telemetry_async()

    def _reset_panels(self):
        self._hw_seq += 1
        self._last_all_tasks = []
        self._last_running_tasks = []
        self._selected_all_tasks.clear()
        self._update_batch_bar()
        self.projects_panel.reset()
        self.running_panel.reset()
        self.fleet_panel.reset()
        self.telemetry_panel.reset()
        self.log_panel.reset()

    def _on_all_hosts_tasks_toggled(self, btn):
        self._all_hosts_tasks_mode = bool(btn.get_active())
        self._selected_all_tasks.clear()
        self._update_batch_bar()
        self._poll_async()

    def _on_all_hosts_transfers_toggled(self, btn):
        self._all_hosts_transfers_mode = bool(btn.get_active())
        self._poll_async()

    def _render_transfers(self):
        inc_host = self._all_hosts_transfers_mode
        total = len(self._last_transfers)
        if inc_host:
            on_c, tot_c = self._all_hosts_transfers_meta
            suffix = f" across {on_c}/{tot_c} host(s)"
            self.lbl_xfer_count.set_text(f"{total} transfer(s){suffix}")
        else:
            self.lbl_xfer_count.set_text(f"{total} transfer(s)" if total else "")
        populate_transfers_grid(
            self.transfers_box,
            self._last_transfers,
            self._on_retry_transfer,
            self._on_abort_transfer,
            show_host=inc_host,
            header_container=self.transfers_hdr,
        )

    def _on_all_task_filter_changed(self, *_):
        f_idx = self.dd_task_filter.get_selected()
        if 0 <= f_idx < len(boinc_rpc.TASK_FILTER_MODES):
            self._all_task_filter = boinc_rpc.TASK_FILTER_MODES[f_idx]
        self._render_all_tasks()

    def _on_all_task_search_changed(self, entry):
        self._all_task_query = entry.get_text().strip()
        self._render_all_tasks()

    def _update_batch_bar(self):
        cnt = len(self._selected_all_tasks)
        self.lbl_batch_sel.set_text(f"{cnt} selected")
        self.batch_bar.set_visible(cnt > 0)

    def _on_toggle_task_select(self, t_key, checked):
        if checked:
            self._selected_all_tasks.add(t_key)
        else:
            self._selected_all_tasks.discard(t_key)
        self._update_batch_bar()

    def _on_toggle_all_tasks(self, keys, checked):
        if checked:
            self._selected_all_tasks.update(keys)
        else:
            for k in keys:
                self._selected_all_tasks.discard(k)
        self._update_batch_bar()
        self._render_all_tasks()

    def _clear_task_selection(self):
        self._selected_all_tasks.clear()
        self._update_batch_bar()
        self._render_all_tasks()

    def _on_batch_task_action(self, action):
        inc_host = self._all_hosts_tasks_mode
        chosen = [
            t for t in self._last_all_tasks
            if task_selection_key(t, include_host=inc_host) in self._selected_all_tasks
        ]
        if not chosen:
            self._clear_task_selection()
            return
        if action == "abort":
            from gui.gtk_props import AbortTasksBatchConfirmDialog
            AbortTasksBatchConfirmDialog(
                self,
                chosen,
                lambda items: self._run_batch_task_action(items, "abort"),
            ).present()
            return
        self._run_batch_task_action(chosen, action)

    def _run_batch_task_action(self, items, action):
        active, _ = self._active_host()
        def_addr, def_pass = active.get("host"), active.get("passwd")
        grouped = {}
        for t in items:
            ha = t["host_addr"] if "host_addr" in t else def_addr
            hp = t["host_passwd"] if "host_passwd" in t else def_pass
            grouped.setdefault((ha, hp), []).append(t)

        def worker():
            tot_ok = 0
            tot_fail = 0
            last_msg = ""
            for (h_addr, h_pass), h_items in grouped.items():
                ok_cnt, fail_cnt, msg = boinc_actions.batch_task_action(
                    h_items, action, cwd=self.data_dir, host=h_addr, passwd=h_pass
                )
                tot_ok += ok_cnt
                tot_fail += fail_cnt
                last_msg = msg
            summary = last_msg if len(grouped) == 1 else f"{action.title()}: {tot_ok} OK, {tot_fail} failed across {len(grouped)} host(s)"
            GLib.idle_add(self._on_batch_task_done, tot_fail == 0, summary)

        threading.Thread(target=worker, daemon=True).start()

    def _on_batch_task_done(self, ok, msg):
        self._selected_all_tasks.clear()
        self._update_batch_bar()
        self._on_action_done(ok, msg)
        return False

    def _on_task_header_sort(self, tab_name, col_key):
        cur_k, cur_d = self._task_sort.get(tab_name, ("default", False))
        self._task_sort[tab_name] = boinc_rpc.next_task_sort(cur_k, cur_d, col_key)
        if tab_name == "running":
            self._render_running_tasks()
        else:
            self._render_all_tasks()

    def _render_running_tasks(self):
        s_key, s_desc = self._task_sort["running"]
        shown = boinc_rpc.filter_and_sort_tasks(self._last_running_tasks, "all", s_key, s_desc)
        self.running_panel.update(
            shown,
            sort_state=(s_key, s_desc),
            task_columns=self.cfg.get("task_columns"),
            highlight_eff=bool(self.cfg.get("highlight_low_efficiency", True)),
        )

    def _render_all_tasks(self):
        inc_host = self._all_hosts_tasks_mode
        valid_keys = {task_selection_key(t, include_host=inc_host) for t in self._last_all_tasks}
        self._selected_all_tasks.intersection_update(valid_keys)
        self._update_batch_bar()

        total = len(self._last_all_tasks)
        s_key, s_desc = self._task_sort["all"]
        shown = boinc_rpc.filter_and_sort_tasks(
            self._last_all_tasks, self._all_task_filter, s_key, s_desc, query=self._all_task_query
        )
        host_suffix = ""
        if inc_host:
            on_c, tot_c = self._all_hosts_tasks_meta
            host_suffix = f" across {on_c}/{tot_c} host(s)"
        if self._all_task_filter != "all" or self._all_task_query:
            self.lbl_all_count.set_text(f"Showing {len(shown)}/{total}{host_suffix}")
        else:
            self.lbl_all_count.set_text(f"{total} task(s){host_suffix}" if total else (f"0 tasks{host_suffix}" if inc_host else ""))
        populate_tasks_grid(
            self.all_tasks_box,
            shown,
            self._on_task_action,
            sort_state=(s_key, s_desc),
            on_sort=lambda col: self._on_task_header_sort("all", col),
            selected_keys=self._selected_all_tasks,
            on_toggle_select=self._on_toggle_task_select,
            on_toggle_all=self._on_toggle_all_tasks,
            show_host=inc_host,
            header_container=self.all_tasks_hdr,
            task_columns=self.cfg.get("task_columns"),
            highlight_eff=bool(self.cfg.get("highlight_low_efficiency", True)),
            on_columns_changed=self._on_task_columns_quick_change,
            on_open_column_settings=lambda: self._open_settings(initial_tab="task_columns"),
            popover_parent=self.all_tasks_page,
        )

    def _on_task_columns_quick_change(self, new_cols, highlight_eff):
        cols = config_manager.normalize_task_columns(new_cols)
        self.cfg["task_columns"] = cols
        self.cfg["highlight_low_efficiency"] = bool(highlight_eff)
        config_manager.save_config(self.cfg)
        self._render_running_tasks()
        self._render_all_tasks()

    def _active_host(self):
        hosts = self.cfg.get("hosts") or [{"name": "Localhost", "host": None, "passwd": None}]
        self.host_idx = self.host_idx % len(hosts)
        return hosts[self.host_idx], len(hosts)

    def _apply_theme(self):
        th = resolve_theme(self.cfg)
        css = build_css(
            th["bg_hex"],
            th["accent_hex"],
            ui_font_scale=self.cfg.get("ui_font_scale", 100),
            log_font_size=self.cfg.get("log_font_size", 12),
            text_hex=th.get("text_hex"),
            terminal_style=th.get("terminal_style", False),
        )
        load_css_provider(self.css_provider, css)

    def _restart_timer(self):
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
        interval = max(1, int(self.cfg.get("refresh_seconds", 2)))
        self._timer_id = GLib.timeout_add_seconds(interval, self._on_timer_tick)

    def _on_tab_changed(self, *_):
        if self._closing:
            return
        if (self.stack.get_visible_child_name() or "") == "history":
            self.history_panel.refresh(self.cfg)
            self._poll_history_fleet_async(min_interval=8.0)
        self._poll_async()

    def _on_timer_tick(self):
        if self._closing:
            return False
        self._poll_async()
        self._poll_telemetry_async()
        self._poll_history_fleet_async(min_interval=30.0)
        return True

    def _poll_history_fleet_async(self, min_interval=30.0):
        if self._closing or self._history_sweeping or not self.cfg.get("history_enabled", True):
            return
        now_mono = time.monotonic()
        if min_interval > 0.0 and (now_mono - self._last_history_sweep) < min_interval:
            return
        all_hosts_cfg = list(self.cfg.get("hosts", []))
        if not all_hosts_cfg:
            return
        self._history_sweeping = True
        self._last_history_sweep = now_mono
        custom_pfx = self.cfg.get("custom_prefixes")
        hist_days = self.cfg.get("history_retention_days", task_history.DEFAULT_RETENTION_DAYS)
        hist_max = self.cfg.get("history_max_entries", task_history.DEFAULT_MAX_ENTRIES)

        def _worker():
            added = 0
            try:
                added = fleet_poller.poll_fleet_history(
                    all_hosts_cfg,
                    data_dir=self.data_dir,
                    custom_prefixes=custom_pfx,
                    retention_days=hist_days,
                    max_entries=hist_max,
                )
            except Exception:
                added = 0
            GLib.idle_add(self._on_history_sweep_done, added)

        threading.Thread(target=_worker, name="boinc-history-sweep", daemon=True).start()

    def _on_history_sweep_done(self, _added):
        self._history_sweeping = False
        if not self._closing and (self.stack.get_visible_child_name() or "") == "history":
            self.history_panel.refresh(self.cfg)
        return False

    def _on_key_pressed_capture(self, _ctrl, keyval, _keycode, state):
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(state & Gdk.ModifierType.ALT_MASK)
        if keyval == Gdk.KEY_F1 and not ctrl and not alt:
            self._open_help()
            return True
        if keyval == Gdk.KEY_F5 and not alt:
            self._poll_async()
            return True
        if ctrl and not alt:
            if keyval == Gdk.KEY_Left:
                if isinstance(self.get_focus(), Gtk.Editable):
                    return False
                self._switch_host(-1)
                return True
            if keyval == Gdk.KEY_Right:
                if isinstance(self.get_focus(), Gtk.Editable):
                    return False
                self._switch_host(1)
                return True
            tab_map = {
                Gdk.KEY_1: "running",
                Gdk.KEY_2: "all",
                Gdk.KEY_3: "transfers",
                Gdk.KEY_4: "history",
                Gdk.KEY_5: "fleet",
            }
            if keyval in tab_map:
                self.stack.set_visible_child_name(tab_map[keyval])
                return True
            if keyval in (Gdk.KEY_r, Gdk.KEY_R):
                self._poll_async()
                return True
            if keyval == Gdk.KEY_comma:
                self._open_settings()
                return True
        return False

    def _on_key_pressed(self, _ctrl, keyval, _keycode, state):
        if isinstance(self.get_focus(), Gtk.Editable):
            return False
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
            return False
        if keyval == Gdk.KEY_Left:
            self._switch_host(-1)
            return True
        if keyval == Gdk.KEY_Right:
            self._switch_host(1)
            return True
        tab_map = {
            Gdk.KEY_1: "running",
            Gdk.KEY_2: "all",
            Gdk.KEY_3: "transfers",
            Gdk.KEY_4: "history",
            Gdk.KEY_5: "fleet",
        }
        if keyval in tab_map:
            self.stack.set_visible_child_name(tab_map[keyval])
            return True
        if keyval in (Gdk.KEY_F1, Gdk.KEY_question):
            self._open_help()
            return True
        dialog_map = {
            Gdk.KEY_a: self.projects_panel._open_attach_dialog,
            Gdk.KEY_D: self._open_disk_usage,
            Gdk.KEY_G: self._open_statistics,
            Gdk.KEY_N: self._open_notices,
            Gdk.KEY_i: self._open_host_info,
            Gdk.KEY_p: self._open_computing_prefs,
            Gdk.KEY_R: self._open_cc_config,
            Gdk.KEY_t: self._cycle_theme,
            Gdk.KEY_y: self._open_proxy_settings,
            Gdk.KEY_exclam: self._open_rules,
            Gdk.KEY_at: self._open_app_config,
            Gdk.KEY_numbersign: lambda: self._open_settings(initial_tab="task_columns"),
        }
        if keyval in dialog_map:
            dialog_map[keyval]()
            return True
        return False

    def _cycle_theme(self, *_):
        names = list(PRESET_THEMES.keys())
        current = (self.cfg.get("theme") or {}).get("preset", "Xed Cobalt")
        idx = names.index(current) if current in names else -1
        nxt = names[(idx + 1) % len(names)]
        theme_cfg = self.cfg.setdefault("theme", {})
        theme_cfg["preset"] = nxt
        theme_cfg["bg_hex"] = PRESET_THEMES[nxt]["bg_hex"]
        theme_cfg["accent_hex"] = PRESET_THEMES[nxt]["accent_hex"]
        theme_cfg["terminal_style"] = bool(PRESET_THEMES[nxt].get("terminal_style", False))
        config_manager.save_config(self.cfg)
        self._apply_theme()
        self._show_theme_toast(f"Theme: {nxt}")

    def _show_theme_toast(self, text):
        if self._theme_toast_id is not None:
            try:
                GLib.source_remove(self._theme_toast_id)
            except Exception:
                pass
            self._theme_toast_id = None
        self.lbl_theme_toast.set_text(text)
        self.lbl_theme_toast.set_visible(True)

        def _hide():
            self._theme_toast_id = None
            if not self._closing:
                self.lbl_theme_toast.set_visible(False)
            return False

        self._theme_toast_id = GLib.timeout_add_seconds(2, _hide)

    def _switch_host(self, delta):
        hosts = self.cfg.get("hosts") or [{"name": "Localhost", "host": None, "passwd": None}]
        if len(hosts) > 1:
            self.host_idx = (self.host_idx + delta) % len(hosts)
            self._sync_host_dropdown()
            self._prompted_ssh_hosts.clear()
            self._reset_panels()
            self._poll_async()
            self._poll_telemetry_async()

    def _open_host_info(self, *_):
        from gui.gtk_props import HostPropertiesDialog
        active, _ = self._active_host()
        HostPropertiesDialog(self, active, self.data_dir, self._on_action_done).present()

    def _confirm_shutdown_client(self, *_):
        from gui.gtk_props import ShutdownClientConfirmDialog
        active, _ = self._active_host()
        host_name = active.get("name") or active.get("host") or "Localhost"
        ShutdownClientConfirmDialog(
            self,
            host_name,
            lambda: self._run_action(boinc_actions.quit_client),
        ).present()

    def _open_disk_usage(self, *_):
        from gui.gtk_props import DiskUsageDialog
        active, _ = self._active_host()
        DiskUsageDialog(self, active, self.data_dir, self._last_projects).present()

    def _open_statistics(self, *_):
        from gui.gtk_props import StatisticsDialog
        active, _ = self._active_host()
        StatisticsDialog(self, active, self.data_dir, self._last_projects).present()

    def _open_notices(self, *_):
        from gui.gtk_props import NoticesDialog
        active, _ = self._active_host()
        NoticesDialog(self, active, self.data_dir, on_read=self._refresh_notice_badges).present()

    def _refresh_notice_badges(self):
        active, _ = self._active_host()
        h_key = active.get("host") or "localhost"
        unread = boinc_rpc.get_unread_notice_count(active.get("host"), self._last_notices.get(h_key, []))
        if unread > 0:
            self.btn_notices.set_label(f"🔔 {unread}")
            self.btn_notices.set_visible(True)
            self._mi_notices.set_label(f"🔔 Project Notices ({unread} new)")
        else:
            self.btn_notices.set_visible(False)
            self._mi_notices.set_label("🔔 Project Notices")

    def _open_cc_config(self, *_):
        from gui.gtk_cc_config import CcConfigDialog
        active, _ = self._active_host()
        CcConfigDialog(self, active, self.data_dir, self._on_action_done).present()

    def _open_app_config(self, *_args, project_url=None):
        from gui.gtk_app_config import AppConfigDialog
        active, _ = self._active_host()
        AppConfigDialog(
            self,
            self.cfg,
            active,
            self.data_dir,
            self._last_projects,
            self._on_action_done,
            initial_project_url=project_url,
        ).present()

    def _open_computing_prefs(self, *_):
        from gui.gtk_prefs import ComputingPrefsDialog
        active, _ = self._active_host()
        ComputingPrefsDialog(self, active, self.data_dir, self._on_action_done).present()

    def _open_proxy_settings(self, *_):
        from gui.gtk_prefs import ProxySettingsDialog
        active, _ = self._active_host()
        ProxySettingsDialog(self, active, self.data_dir, self._on_action_done).present()

    def _open_rules(self, *_):
        from gui.gtk_rules import RulesDialog
        RulesDialog(
            self,
            self.cfg,
            self._rules_engine,
            on_changed=lambda new_cfg: setattr(self, "cfg", new_cfg),
        ).present()

    def _open_settings(self, *_args, initial_tab=None):
        from gui.gtk_settings import SettingsDialog
        SettingsDialog(self, self.cfg, self._on_settings_saved, initial_tab=initial_tab).present()

    def _open_help(self, *_):
        from gui.gtk_props import HelpDialog
        HelpDialog(self).present()

    def _open_about(self, *_):
        from gui.gtk_props import AboutDialog
        AboutDialog(
            self,
            on_open_url=self._open_url,
            on_check_updates=lambda: self._check_updates_async(force=True),
        ).present()

    def _open_url(self, url):
        open_url(url)

    def _on_open_update_url(self, *_):
        if self._update_result and self._update_result.get("url"):
            self._open_url(self._update_result["url"])

    def _on_dismiss_update(self, version=None):
        ver = version or (self._update_result or {}).get("latest_version") or ""
        if ver:
            update_check.dismiss_update(self.cfg, ver)
            config_manager.save_config(self.cfg)
        self.update_banner.set_visible(False)

    def _check_updates_async(self, force=False):
        if self._checking_updates:
            return
        self._checking_updates = True
        cfg_snap = dict(self.cfg)

        def worker():
            res = update_check.check_for_update(cfg_snap, force=force)
            GLib.idle_add(self._on_update_checked, res, force)

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_checked(self, res, force):
        self._checking_updates = False
        if res.get("config_changed") and res.get("cache_patch"):
            self.cfg.update(res["cache_patch"])
            config_manager.save_config(self.cfg)

        if res.get("update_available"):
            self._update_result = res
            lat = res.get("latest_version", "")
            cur = res.get("current_version", "")
            self.lbl_update_banner.set_text(f"⬆ Update available: v{lat}  (installed: v{cur})")
            self.update_banner.set_visible(True)
        elif not res.get("is_newer") and res.get("status") == "up_to_date":
            self.update_banner.set_visible(False)

        if force:
            from gui.gtk_props import UpdateDialog
            UpdateDialog(
                self,
                res,
                on_open_url=self._open_url,
                on_dismiss=self._on_dismiss_update if res.get("is_newer") else None,
            ).present()
        return False

    def _apply_log_panel_height(self):
        self.log_panel.apply_display_lines(
            self.cfg.get("message_count", 6),
            self.cfg.get("log_font_size", 12),
        )
        if hasattr(self, "main_paned") and self.main_paned is not None:
            self.main_paned.set_position(-1)

    def _on_settings_saved(self, new_cfg):
        self.cfg = new_cfg
        self._prompted_ssh_hosts.clear()
        self._last_history_sweep = 0.0
        self._last_old_results_poll.clear()
        self._last_seen_task_keys.clear()
        if self.cfg.get("tray_enabled", True):
            self.tray.start()
        else:
            self.tray.stop()
        self._apply_theme()
        self._apply_log_panel_height()
        self._restart_timer()
        boinc_prefs.close_all_rpc_sockets()
        ssh_tunnel.close_all_tunnels()
        self._sync_host_dropdown()
        self._reset_panels()
        self._poll_async()
        self._poll_telemetry_async()

    def _prompt_ssh_secret(self, host_cfg):
        bastion_only = bool(host_cfg.get("ssh_jump")) and not bool(host_cfg.get("ssh_enabled", True))
        if bastion_only:
            j_user, j_host, j_port = ssh_tunnel.parse_jump_spec(host_cfg.get("ssh_jump"))
            host = j_host
            user = j_user or host_cfg.get("ssh_user") or ""
            port = int(j_port or host_cfg.get("ssh_port") or 22)
        else:
            host = ssh_telemetry.strip_host_port(host_cfg.get("host") or "")
            user = host_cfg.get("ssh_user") or ""
            port = int(host_cfg.get("ssh_port") or 22)
        target = f"{user}@{host}" if user else host
        dlg = Gtk.Window(title="SSH Authentication", transient_for=self, modal=True, default_width=400)
        dlg.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(dlg, self)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{m}")(16)
        dlg.set_child(box)
        entry = Gtk.Entry(placeholder_text="Password or key passphrase", visibility=False, hexpand=True)
        chk_show = Gtk.CheckButton(label="Show")
        chk_show.connect("toggled", lambda b: entry.set_visibility(b.get_active()))
        in_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        in_row.append(entry)
        in_row.append(chk_show)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        b_cancel, b_ok = Gtk.Button(label="Cancel"), Gtk.Button(label="Connect")
        b_ok.add_css_class("suggested-action")
        dlg.set_default_widget(b_ok)
        def submit(*_):
            sec = entry.get_text()
            dlg.close()
            if sec:
                ssh_telemetry.set_session_secret(host, user, port, sec)
                self._poll_async()
                self._poll_telemetry_async()
        b_cancel.connect("clicked", lambda *_: dlg.close())
        b_ok.connect("clicked", submit)
        entry.connect("activate", submit)
        row.append(b_cancel); row.append(b_ok)
        box.append(Gtk.Label(label=f"Enter SSH password or key passphrase for {target}:", wrap=True, xalign=0))
        box.append(in_row); box.append(row)
        dlg.present()
        entry.grab_focus()

    def _run_action(self, fn, *args, btn=None, host_override=None):
        if btn is not None:
            btn.set_sensitive(False)
        if host_override is not None:
            h_addr, h_pass = host_override
        else:
            active, _ = self._active_host()
            h_addr, h_pass = active.get("host"), active.get("passwd")

        def worker():
            ok, msg = fn(*args, cwd=self.data_dir, host=h_addr, passwd=h_pass)
            GLib.idle_add(self._on_action_done, ok, msg, btn)

        threading.Thread(target=worker, daemon=True).start()

    def _on_action_done(self, ok, msg, btn=None):
        if btn is not None and btn.get_parent() is not None:
            btn.set_sensitive(True)
        if not ok:
            self.lbl_stats.set_text(f"Action failed: {msg}")
            self.lbl_stats.add_css_class("status-err")
        elif self._fetching:
            self._pending_refresh = True
        else:
            self._poll_async()
        return False

    def _on_cpu_mode_changed(self, *_):
        if not self._syncing_modes:
            modes = ["auto", "always", "never"]
            self._run_action(boinc_actions.set_run_mode, modes[self.dd_cpu_mode.get_selected()])

    def _on_gpu_mode_changed(self, *_):
        if not self._syncing_modes:
            modes = ["auto", "always", "never"]
            self._run_action(boinc_actions.set_gpu_mode, modes[self.dd_gpu_mode.get_selected()])

    def _on_net_mode_changed(self, *_):
        if not self._syncing_modes:
            modes = ["auto", "always", "never"]
            self._run_action(boinc_actions.set_network_mode, modes[self.dd_net_mode.get_selected()])

    def _on_snooze_cpu(self, btn):
        if self._last_cc_status.get("cpu_snoozed"):
            self._run_action(boinc_actions.cancel_snooze_cpu, btn=btn)
        else:
            self._run_action(boinc_actions.snooze_cpu, btn=btn)

    def _on_snooze_gpu(self, btn):
        if self._last_cc_status.get("gpu_snoozed"):
            self._run_action(boinc_actions.cancel_snooze_gpu, btn=btn)
        else:
            self._run_action(boinc_actions.snooze_gpu, btn=btn)

    def _on_project_action(self, proj, action, btn=None):
        self._run_action(boinc_actions.project_action, proj["url"], action, btn=btn)

    def _on_attach_project(self, url, key):
        self._run_action(boinc_actions.attach_project, url, key)

    def _on_task_action(self, task, action):
        if action == "properties":
            from gui.gtk_props import TaskPropertiesDialog
            TaskPropertiesDialog(self, task).present()
            return
        h_ov = (task["host_addr"], task.get("host_passwd")) if "host_addr" in task else None
        if action == "abort":
            from gui.gtk_props import AbortTaskConfirmDialog
            AbortTaskConfirmDialog(
                self,
                task,
                lambda t, ov=h_ov: self._run_action(
                    boinc_actions.task_action, t["project_url"], t["name"], "abort", host_override=ov
                ),
            ).present()
            return
        self._run_action(boinc_actions.task_action, task["project_url"], task["name"], action, host_override=h_ov)

    def _on_retry_transfer(self, ft):
        h_ov = (ft["host_addr"], ft.get("host_passwd")) if "host_addr" in ft else None
        self._run_action(boinc_actions.retry_transfer, ft["project_url"], ft["name"], host_override=h_ov)

    def _on_abort_transfer(self, ft):
        from gui.gtk_props import AbortTransferConfirmDialog
        h_ov = (ft["host_addr"], ft.get("host_passwd")) if "host_addr" in ft else None
        AbortTransferConfirmDialog(
            self,
            ft,
            lambda item, ov=h_ov: self._run_action(
                boinc_actions.abort_transfer, item["project_url"], item["name"], host_override=ov
            ),
        ).present()

    def _on_fleet_bulk_action(self, action, mode, online_indices):
        hosts = list(self.cfg.get("hosts") or [])
        self.fleet_panel.set_busy(True)

        def worker():
            res = fleet_poller.bulk_fleet_action(
                hosts, action, mode=mode, data_dir=self.data_dir, online_indices=online_indices
            )
            GLib.idle_add(self._on_fleet_bulk_done, res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_fleet_bulk_done(self, res):
        self.fleet_panel.set_status(res["summary"], is_err=res["fail_count"] > 0)
        self.fleet_panel.set_busy(False)
        if self._fetching:
            self._pending_refresh = True
        else:
            self._poll_async()
        return False

    def _poll_telemetry_async(self):
        """Fetch OS/GPU hardware telemetry independently so slow SSH/PowerShell never delays BOINC RPCs."""
        if self._closing or self._hw_fetching:
            return False
        active, _host_count = self._active_host()
        h_key = active.get("host") or "localhost"
        if not active.get("ssh_enabled", True):
            self._last_hw[h_key] = None
            self.telemetry_panel.update(None, active)
            return False

        self._hw_fetching = True
        req_seq = self._hw_seq
        host_snap = dict(active)

        def worker():
            try:
                hw = sys_info.get_system_snapshot(host_snap)
            except Exception:
                hw = None
            GLib.idle_add(self._on_telemetry_ready, req_seq, h_key, host_snap, hw)

        threading.Thread(target=worker, name="boinc-mon-telemetry", daemon=True).start()
        return False

    def _on_telemetry_ready(self, req_seq, h_key, host_snap, hw):
        self._hw_fetching = False
        if self._closing or req_seq != self._hw_seq:
            return False
        self._last_hw[h_key] = hw
        self.telemetry_panel.update(hw, host_snap)
        if isinstance(hw, dict) and hw.get("ssh_error") == "auth_required":
            s_key = (ssh_telemetry.strip_host_port(host_snap.get("host")), host_snap.get("ssh_user"), host_snap.get("ssh_port", 22))
            if s_key not in self._prompted_ssh_hosts:
                self._prompted_ssh_hosts.add(s_key)
                self._prompt_ssh_secret(host_snap)
        elif isinstance(hw, dict) and not hw.get("ssh_error"):
            cpu_lim = float(self.cfg.get("temp_alert_cpu_c", 85))
            gpu_lim = float(self.cfg.get("temp_alert_gpu_c", 90))
            if self.cfg.get("notify_high_temp", True):
                temp_alert = self._notif_tracker.check_temperatures(
                    h_key, host_snap.get("name") or h_key, hw, cpu_limit=cpu_lim, gpu_limit=gpu_lim
                )
                if temp_alert is not None:
                    send_desktop_notification(self.get_application(), temp_alert[0], temp_alert[1], notif_id=f"temp-{h_key}")
        return False

    def _poll_async(self):
        if self._closing:
            return False
        if self._fetching:
            return True
        self._fetching = True

        active, host_count = self._active_host()
        h_addr, h_pass = active.get("host"), active.get("passwd")
        boinc_rpc.set_rpc_timeout(self.cfg.get("rpc_timeout_seconds", 4.0))
        custom_pfx = self.cfg.get("custom_prefixes")
        msg_limit = max(int(self.cfg.get("message_count", 6)), 60)
        visible_tab = self.stack.get_visible_child_name() or "running"
        all_hosts_cfg = list(self.cfg.get("hosts", []))
        multi_tasks = self._all_hosts_tasks_mode and host_count > 1 and visible_tab == "all"
        multi_transfers = self._all_hosts_transfers_mode and host_count > 1 and visible_tab == "transfers"
        log_panel = getattr(self, "log_panel", None)
        multi_log = bool(log_panel is not None and log_panel.is_all_hosts_mode() and host_count > 1)
        is_first_poll = not self._first_poll_done
        cached_hw = self._last_hw.get(h_addr or "localhost")

        def worker():
            try:
                hist_enabled = bool(self.cfg.get("history_enabled", True))
                hist_days = self.cfg.get("history_retention_days", 30)
                hist_max = self.cfg.get("history_max_entries", 5000)
                fleet_rows = (
                    fleet_poller.poll_fleet(
                        all_hosts_cfg,
                        data_dir=self.data_dir,
                        custom_prefixes=custom_pfx,
                        history_cfg=self.cfg,
                    )
                    if visible_tab == "fleet"
                    else None
                )
                all_tasks, projects, err = boinc_rpc.get_state_bundle(
                    cwd=self.data_dir, host=h_addr, passwd=h_pass, custom_prefixes=custom_pfx
                )
                h_key = h_addr or "localhost"
                if not err and all_tasks is not None:
                    task_history.record_poll(
                        active.get("name") or h_addr or "Localhost",
                        h_addr,
                        all_tasks,
                        enabled=hist_enabled,
                        retention_days=hist_days,
                        max_entries=hist_max,
                    )
                    cur_tkeys = {
                        ((t.get("project_url") or "").rstrip("/"), t.get("name") or "")
                        for t in all_tasks
                    }
                    prev_tkeys = self._last_seen_task_keys.get(h_key)
                    vanished_any = bool(prev_tkeys and (prev_tkeys - cur_tkeys))
                    self._last_seen_task_keys[h_key] = cur_tkeys
                    now_hist_mono = time.monotonic()
                    need_old = (
                        hist_enabled
                        and (
                            h_key not in self._last_old_results_poll
                            or vanished_any
                            or visible_tab == "history"
                            or (now_hist_mono - self._last_old_results_poll.get(h_key, 0.0)) >= 20.0
                        )
                    )
                    if need_old:
                        old_res = boinc_rpc.get_old_results(
                            cwd=self.data_dir,
                            host=h_addr,
                            passwd=h_pass,
                            projects=projects,
                            custom_prefixes=custom_pfx,
                        )
                        self._last_old_results_poll[h_key] = now_hist_mono
                        if old_res:
                            task_history.record_old_results(
                                active.get("name") or h_addr or "Localhost",
                                h_addr,
                                old_res,
                                enabled=hist_enabled,
                                retention_days=hist_days,
                                max_entries=hist_max,
                            )
                fleet_tasks_bundle = (
                    fleet_poller.poll_fleet_tasks(
                        all_hosts_cfg, data_dir=self.data_dir, custom_prefixes=custom_pfx
                    )
                    if multi_tasks
                    else None
                )
                if fleet_tasks_bundle is not None and fleet_tasks_bundle[0]:
                    task_history.record_fleet_tasks(
                        fleet_tasks_bundle[0],
                        enabled=hist_enabled,
                        retention_days=hist_days,
                        max_entries=hist_max,
                    )
                cc_status = (
                    boinc_rpc.get_cc_status(cwd=self.data_dir, host=h_addr, passwd=h_pass)
                    if not err
                    else {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"}
                )
                fleet_transfers_bundle = (
                    fleet_poller.poll_fleet_transfers(all_hosts_cfg, data_dir=self.data_dir)
                    if multi_transfers
                    else None
                )
                transfers = (
                    boinc_rpc.get_file_transfers(cwd=self.data_dir, host=h_addr, passwd=h_pass)
                    if (not err and visible_tab == "transfers" and not multi_transfers)
                    else []
                )
                if multi_log:
                    messages = fleet_poller.poll_fleet_messages(
                        all_hosts_cfg, data_dir=self.data_dir, limit=max(msg_limit, 100)
                    )
                else:
                    messages = (
                        boinc_rpc.get_messages(cwd=self.data_dir, host=h_addr, passwd=h_pass, limit=msg_limit)
                        if not err
                        else []
                    )
                h_key = h_addr or "localhost"
                now_mono = time.monotonic()
                if not err and not is_first_poll and (now_mono - self._last_notice_poll.get(h_key, 0.0)) >= 30.0:
                    notices, n_err = boinc_rpc.get_notices(cwd=self.data_dir, host=h_addr, passwd=h_pass)
                    if not n_err and notices is not None:
                        self._last_notices[h_key] = notices
                    self._last_notice_poll[h_key] = now_mono
                hw = cached_hw if active.get("ssh_enabled", True) else None
                rule_events = self._rules_engine.evaluate_host(
                    self.cfg.get("automation_rules", []),
                    bool(self.cfg.get("automation_enabled", True)),
                    active,
                    tasks=all_tasks if not err else None,
                    hw=hw if isinstance(hw, dict) and not hw.get("ssh_error") else None,
                    online=not bool(err),
                    error_msg=err,
                    data_dir=self.data_dir,
                )
                if fleet_rows:
                    for fr in fleet_rows:
                        f_idx = fr.get("idx", -1)
                        if not (0 <= f_idx < len(all_hosts_cfg)):
                            continue
                        f_cfg = all_hosts_cfg[f_idx]
                        if (f_cfg.get("host") or "localhost") == (h_addr or "localhost"):
                            continue
                        rule_events.extend(
                            self._rules_engine.evaluate_host(
                                self.cfg.get("automation_rules", []),
                                bool(self.cfg.get("automation_enabled", True)),
                                f_cfg,
                                tasks=None,
                                hw=None,
                                online=bool(fr.get("online", False)),
                                error_msg=fr.get("error"),
                                data_dir=self.data_dir,
                            )
                        )
                GLib.idle_add(
                    self._update_ui, active, host_count, visible_tab, cc_status, all_tasks, projects, transfers, messages, hw, fleet_rows, fleet_tasks_bundle, fleet_transfers_bundle, rule_events, err
                )
            except Exception as exc:
                GLib.idle_add(
                    self._update_ui,
                    active, host_count, visible_tab,
                    {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                    [], [], [], [], None, None, None, None, [], f"Poll error: {exc}",
                )

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _update_ui(self, active, host_count, visible_tab, cc_status, all_tasks, projects, transfers, messages, hw, fleet_rows, fleet_tasks_bundle, fleet_transfers_bundle, rule_events, err):
        self._fetching = False
        self._first_poll_done = True
        if self._closing:
            return False
        if self._pending_refresh:
            self._pending_refresh = False
            GLib.idle_add(self._poll_async)

        self._sync_host_dropdown()
        self.btn_all_hosts_tasks.set_visible(host_count > 1)
        if host_count <= 1 and self._all_hosts_tasks_mode:
            self.btn_all_hosts_tasks.set_active(False)
        self.btn_all_hosts_transfers.set_visible(host_count > 1)
        if host_count <= 1 and self._all_hosts_transfers_mode:
            self.btn_all_hosts_transfers.set_active(False)
        self.log_panel.set_multi_host_available(host_count > 1)

        if rule_events:
            for ev in rule_events:
                send_desktop_notification(
                    self.get_application(),
                    f"Rule: {ev['rule_name']} ({ev['host_name']})",
                    f"{ev['detail']} → {ev['action_label']}: {ev['result']}",
                    notif_id=f"rule-{ev['rule_id']}-{ev['host_name']}",
                )
            last_ev = rule_events[-1]
            self._show_theme_toast(f"⚡ {last_ev['rule_name']}: {last_ev['detail']}")

        h_key = active.get("host") or "localhost"
        if err:
            self.lbl_stats.set_text(err)
            self.lbl_stats.add_css_class("status-err")
            self.lbl_stats.set_tooltip_text(None)
            if visible_tab == "all" and fleet_tasks_bundle is not None:
                f_tasks, on_c, tot_c = fleet_tasks_bundle
                self._last_all_tasks = list(f_tasks or [])
                self._all_hosts_tasks_meta = (on_c, tot_c)
                self._render_all_tasks()
            if visible_tab == "transfers" and fleet_transfers_bundle is not None:
                f_xfers, on_c, tot_c = fleet_transfers_bundle
                self._last_transfers = list(f_xfers or [])
                self._all_hosts_transfers_meta = (on_c, tot_c)
                self._render_transfers()
            if visible_tab == "history":
                self.history_panel.refresh(self.cfg)
            if self.log_panel.is_all_hosts_mode() and messages:
                self.log_panel.update(messages, host_name="All Hosts")
            if active.get("ssh_tunnel") and "ssh authentication required" in str(err).lower():
                t_key = (ssh_telemetry.strip_host_port(active.get("host")), active.get("ssh_user"), active.get("ssh_port", 22), active.get("ssh_jump"))
                if t_key not in self._prompted_ssh_hosts:
                    self._prompted_ssh_hosts.add(t_key)
                    self._prompt_ssh_secret(active)
            if self.cfg.get("notify_host_offline", True):
                off_alert = self._notif_tracker.check_host_online(h_key, active["name"], False, err)
                if off_alert is not None:
                    send_desktop_notification(
                        self.get_application(), off_alert[0], off_alert[1], notif_id=f"offline-{h_key}"
                    )
            return False

        self.lbl_stats.remove_css_class("status-err")
        running = [t for t in all_tasks if t["state_key"] == "running"]
        queued = [t for t in all_tasks if t["state_key"] == "queued"]
        alerts = boinc_rpc.task_alert_summary(all_tasks)
        stats_parts = [
            f'<span foreground="#4ade80" weight="bold">● {len(running)} Running</span>',
            f'<span foreground="#facc15" weight="bold">◷ {len(queued)} Queued</span>',
        ]
        if alerts["error"] > 0:
            stats_parts.append(f'<span foreground="#f87171" weight="bold">✕ {alerts["error"]} Err</span>')
        due_cnt = alerts["deadline_crit"] + alerts["deadline_warn"]
        if due_cnt > 0:
            d_col = "#f87171" if alerts["deadline_crit"] > 0 else "#facc15"
            stats_parts.append(f'<span foreground="{d_col}" weight="bold">! {due_cnt} Due</span>')
        suspend_txt = boinc_rpc.summarize_suspend_reasons(cc_status)
        if suspend_txt:
            esc_sus = GLib.markup_escape_text(suspend_txt)
            stats_parts.append(f'<span foreground="#facc15" weight="bold">⏸ {esc_sus}</span>')
            self.lbl_stats.set_tooltip_text(f"BOINC activity paused: {suspend_txt}")
        else:
            self.lbl_stats.set_tooltip_text(None)
        self.lbl_stats.set_markup("   ".join(stats_parts))

        self._last_cc_status = dict(cc_status)
        mode_order = ["auto", "always", "never"]
        self._syncing_modes = True
        self.dd_cpu_mode.set_selected(mode_order.index(cc_status["cpu_mode"]))
        self.dd_gpu_mode.set_selected(mode_order.index(cc_status["gpu_mode"]))
        self.dd_net_mode.set_selected(mode_order.index(cc_status.get("network_mode", "auto")))
        self._syncing_modes = False

        def _mode_tip(label, mode, reason):
            m_txt = (mode or "auto").title()
            if reason:
                return f"{label} Mode: {m_txt} — Paused: {reason}"
            return f"{label} Mode: {m_txt} — Active"

        self.dd_cpu_mode.set_tooltip_text(_mode_tip("CPU", cc_status.get("cpu_mode"), cc_status.get("cpu_suspend_reason")))
        self.dd_gpu_mode.set_tooltip_text(_mode_tip("GPU", cc_status.get("gpu_mode"), cc_status.get("gpu_suspend_reason")))
        self.dd_net_mode.set_tooltip_text(_mode_tip("Network", cc_status.get("network_mode"), cc_status.get("net_suspend_reason")))

        if cc_status.get("cpu_snoozed"):
            rem_c = boinc_rpc.fmt_snooze(cc_status.get("cpu_delay", 0.0))
            self.btn_snooze_cpu.set_label(f"💤 {rem_c}")
            self.btn_snooze_cpu.set_tooltip_text(f"CPU Snoozed ({rem_c} left) — click to cancel & resume")
            self.btn_snooze_cpu.set_visible(True)
            self._mi_snooze_cpu.set_label(f"▶ Cancel CPU Snooze ({rem_c})")
        else:
            self.btn_snooze_cpu.set_visible(False)
            self._mi_snooze_cpu.set_label("💤 Snooze CPU (1h)")

        if cc_status.get("gpu_snoozed"):
            rem_g = boinc_rpc.fmt_snooze(cc_status.get("gpu_delay", 0.0))
            self.btn_snooze_gpu.set_label(f"💤G {rem_g}")
            self.btn_snooze_gpu.set_tooltip_text(f"GPU Snoozed ({rem_g} left) — click to cancel & resume")
            self.btn_snooze_gpu.set_visible(True)
            self._mi_snooze_gpu.set_label(f"▶ Cancel GPU Snooze ({rem_g})")
        else:
            self.btn_snooze_gpu.set_visible(False)
            self._mi_snooze_gpu.set_label("💤 Snooze GPU (1h)")

        self._last_projects = list(projects or [])
        self.projects_panel.update(projects)
        self._refresh_notice_badges()

        h_key = active.get("host") or "localhost"
        tip_extra = ""
        if cc_status.get("cpu_snoozed"):
            tip_extra += f" | CPU Zzz {boinc_rpc.fmt_snooze(cc_status.get('cpu_delay', 0.0))}"
        if cc_status.get("gpu_snoozed"):
            tip_extra += f" | GPU Zzz {boinc_rpc.fmt_snooze(cc_status.get('gpu_delay', 0.0))}"
        self.tray.update_state(
            f"{active['name']}: {len(running)} Running, {len(queued)} Queued{tip_extra}",
            cpu_snoozed=bool(cc_status.get("cpu_snoozed")),
            gpu_snoozed=bool(cc_status.get("gpu_snoozed")),
        )

        self._notif_tracker.check_host_online(h_key, active["name"], True)
        if self.cfg.get("notify_task_errors", True):
            err_alert = self._notif_tracker.check_tasks(h_key, active["name"], all_tasks)
            if err_alert is not None:
                send_desktop_notification(self.get_application(), err_alert[0], err_alert[1], notif_id=f"err-{h_key}")
        if self.cfg.get("notify_notices", True) and h_key in self._last_notices:
            notice_alert = self._notif_tracker.check_notices(h_key, active["name"], self._last_notices[h_key])
            if notice_alert is not None:
                send_desktop_notification(self.get_application(), notice_alert[0], notice_alert[1], notif_id=f"notice-{h_key}")
        cpu_lim = float(self.cfg.get("temp_alert_cpu_c", 85))
        gpu_lim = float(self.cfg.get("temp_alert_gpu_c", 90))
        if self.cfg.get("notify_high_temp", True) and isinstance(hw, dict):
            temp_alert = self._notif_tracker.check_temperatures(
                h_key, active["name"], hw, cpu_limit=cpu_lim, gpu_limit=gpu_lim
            )
            if temp_alert is not None:
                send_desktop_notification(self.get_application(), temp_alert[0], temp_alert[1], notif_id=f"temp-{h_key}")

        if visible_tab == "running":
            self._last_running_tasks = list(running)
            self._render_running_tasks()
        elif visible_tab == "all":
            if fleet_tasks_bundle is not None:
                f_tasks, on_c, tot_c = fleet_tasks_bundle
                self._last_all_tasks = list(f_tasks or [])
                self._all_hosts_tasks_meta = (on_c, tot_c)
            else:
                self._last_all_tasks = list(all_tasks or [])
                self._all_hosts_tasks_meta = (1, host_count)
            self._render_all_tasks()
        elif visible_tab == "transfers":
            if fleet_transfers_bundle is not None:
                f_xfers, on_c, tot_c = fleet_transfers_bundle
                self._last_transfers = list(f_xfers or [])
                self._all_hosts_transfers_meta = (on_c, tot_c)
            else:
                self._last_transfers = list(transfers or [])
                self._all_hosts_transfers_meta = (1, host_count)
            self._render_transfers()
        elif visible_tab == "history":
            self.history_panel.refresh(self.cfg)
        elif visible_tab == "fleet":
            self.fleet_panel.update(fleet_rows, self.host_idx)
            if fleet_rows:
                fleet_temp_lim = min(cpu_lim, gpu_lim)
                for fr in fleet_rows:
                    fr_key = fr.get("host") or f"host-{fr.get('idx', 0)}"
                    if self.cfg.get("notify_host_offline", True):
                        f_off = self._notif_tracker.check_host_online(
                            fr_key, fr.get("name") or fr_key, fr.get("online", False), fr.get("error")
                        )
                        if f_off is not None:
                            send_desktop_notification(
                                self.get_application(), f_off[0], f_off[1], notif_id=f"offline-{fr_key}"
                            )
                    if self.cfg.get("notify_high_temp", True) and fr.get("online") and fr.get("max_temp") is not None:
                        f_tmp = self._notif_tracker.check_fleet_max_temp(
                            fr_key, fr.get("name") or fr_key, fr["max_temp"], limit=fleet_temp_lim
                        )
                        if f_tmp is not None:
                            send_desktop_notification(
                                self.get_application(), f_tmp[0], f_tmp[1], notif_id=f"temp-fleet-{fr_key}"
                            )

        if hw is not None or not active.get("ssh_enabled", True):
            self.telemetry_panel.update(hw, active)
        log_title = "All Hosts" if self.log_panel.is_all_hosts_mode() else active["name"]
        self.log_panel.update(messages, host_name=log_title)
        return False

