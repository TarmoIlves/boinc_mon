BOINC Monitor (boinc_mon) — Architecture, Decisions & Roadmap (PLAN.md)

Repository: https://github.com/TarmoIlves/boinc_mon
Current Release: v1.1.1 (Python 3.9+ / PyGObject GTK 4, ~3,400+ LOC across 26 Python modules)
Local Workspace: ~/Töölaud/boinc_mon (synced across workstations via Nextcloud; debdd appliance excluded from routine deployment steps unless explicitly requested)

1. Core Architecture & Tech Stack


Tech Stack & Constraints

• Language: Python 3.9+ (strictly zero third-party pip dependencies; stdlib only for core/ and cli/).
• Desktop GUI: GTK 4 via system PyGObject (gi.repository.Gtk, Gdk, GLib).
• Terminal UI: Custom ANSI escape renderer + SGR mouse hitbox dispatcher (cli/terminal_box.py).
• BOINC Integration: Hybrid boinccmd subprocess wrapper + direct authenticated TCP GUI RPC over port 31416 (<auth1/> → MD5 nonce + passwd → <auth2/> + \x03 EOT framing).
• Remote OS Telemetry: OpenSSH ControlMaster=auto multiplexing (ControlPath=/tmp/boinc_mon_<uid>_%C, ControlPersist=300) + SSH_ASKPASS (SSH_ASKPASS_REQUIRE=force) executing stdlib Python over stdin (python3 -) on remote Linux/macOS targets.
• Packaging & CI: pyproject.toml (setuptools.build_meta) exposing boinc-watch and boinc-gtk entrypoints; GitHub Actions matrix (3.10–3.13) running python3 -W error py_compile, zero-dependency import verification, and +x executable permission checks.

Directory & Module Map

• Entrypoints:
	• boinc_watch.py — Terminal UI main loop, raw TTY termios/tty input handler, SGR mouse dispatcher, _cooked_input() wrapper for interactive prompts.
	• boinc_gtk.py — Gtk.Application (BoincMonitorApp) with main() console script entrypoint.
• Core Backend (core/):
	• boinc_rpc.py — find_data_dir(), find_local_passwd(), run_boinccmd(), get_all_tasks() (enriches tasks with slot, pid, deadline, checkpoint, ckpt_sec, wss_mb, swap_mb, ver_num), get_projects() (XML <get_project_status/> with user_name, team_name, resource_share, host_rac, disk_mb, jobs_ok, jobs_err, backoff), get_cc_status() (cpu_mode, gpu_mode, network_mode), get_host_info() (XML <get_host_info/> for CPU vendor/model, ncpus, Whetstone/Dhrystone MIPS, RAM/swap, disk), get_file_transfers(), get_messages().
	• boinc_actions.py — set_run_mode(), set_gpu_mode(), set_network_mode(), network_available(), run_benchmarks(), read_cc_config(), project_action(), attach_project(), task_action(), retry_transfer().
	• boinc_prefs.py — _rpc_call() (authenticated TCP port 31416 XML RPC), load_computing_prefs() (<get_global_prefs_override/>), save_computing_prefs() (<set_global_prefs_override> + --read_global_prefs_override).
	• boinc_cc_config.py — load_cc_config() (<get_cc_config/>), save_cc_config() (<set_cc_config> + --read_cc_config), parse_cc_config(), merge_cc_config_xml() (preserves unknown tags while merging curated options, dynamic extra_opts, and log_flags).
	• fleet_poller.py — poll_fleet() using concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(hosts))) to poll RPC tasks, projects, CC status, and SSH hardware snapshots across all configured hosts simultaneously.
	• sys_info.py — Local /proc, /sys/class/hwmon, nvidia-smi, rocm-smi telemetry dispatcher + remote delegation to ssh_telemetry.py.
	• ssh_telemetry.py — ControlMaster SSH telemetry collector, in-memory _SESSION_SECRETS, _ACTIVE_TARGETS, and close_all_sockets() registered via atexit (plus explicit UI close hooks).
	• ssh_askpass.py — Executable helper returning BOINC_MON_SSH_SECRET to OpenSSH.
	• config_manager.py — Loads/saves ~/.config/boinc-watch/config.json (hosts, SSH credentials/ports, refresh interval, RPC timeout, themes, custom task prefixes, window geometry).
	• prefixes.py & themes.py — Application name resolution rules and theme palettes (Xed Cobalt, Dracula, Nord, Gruvbox Dark, Matrix, custom hex).
• Terminal UI (cli/):
	• terminal_box.py — Responsive Unicode box renderer (MIN_BOX_WIDTH = 76, get_target_box_width()), ANSI width helpers, keyboard & SGR mouse parser (ROW_UP, ROW_DOWN, ROW_TOGGLE, ROW_ABORT, ROW_PROPS, HOST_PROPS, PROJ_PROPS, COMPUTING_PREFS, CYCLE_NET, RUN_BENCH, READ_CC_CFG, TAB_0..TAB_3).
	• terminal_views.py — TABS = ["1: Running", "2: All Tasks", "3: Transfers", "4: Fleet"], header mode badges (CPU, GPU, Net), responsive tables with ▸ row selection and mouse hitboxes, color-coded Au/Al/Nv fleet mode indicators.
	• terminal_prefs.py — Interactive cooked-mode editors: prompt_computing_prefs() (p) and prompt_cc_config() (R, supporting report_results_immediately, allow_remote_gui_rpc, dynamic custom <options>, and [a] Add/Set custom option).
	• terminal_props.py — show_task_properties() (Enter/v), show_host_properties() (i), prompt_project_properties() (P).
	• terminal_theme.py — ANSI color mappings and app badge colors.
• GTK 4 GUI (gui/):
	• gtk_window.py — BoincMonitorWindow (HeaderBar with CPU/GPU/Net mode dropdowns, ↻ network retry, ⏱ benchmarks, 📄 Cfg editor, ℹ Host info, ⚡ Prefs, host switcher, ⚙ settings; Gtk.Stack with Running Tasks, All Tasks, File Transfers, and Fleet Overview).
	• gtk_projects.py — Attached projects table with ℹ properties, ↻ Update, No New Tasks, Suspend/Resume, Detach, and project attach dialog.
	• gtk_tabs.py — RunningTasksPanel, populate_tasks_grid(), populate_transfers_grid() (with per-task ℹ, ⏸/▶, ✕ actions).
	• gtk_fleet.py — FleetPanel with live fleet aggregate bar, color-coded Au/Al/Nv mode markup, and Open → host jump buttons.
	• gtk_prefs.py — ComputingPrefsDialog (3-tab Gtk.Notebook: Computing, Memory & Disk, Network & Buffer + Clear Overrides).
	• gtk_cc_config.py — CcConfigDialog (3-tab Gtk.Notebook: Options with report_results_immediately, allow_remote_gui_rpc, dynamic custom <options> entries, and + Add Option modal; Log Flags; Raw XML with two-way tab sync).
	• gtk_props.py — TaskPropertiesDialog, ProjectPropertiesDialog, HostPropertiesDialog.
	• gtk_telemetry.py — TelemetryPanel (with SSH unlock trigger) and EventLogPanel.
	• gtk_settings.py & gtk_theme.py — App settings dialog and dynamic GTK 4 CSS generator.

2. Major Technical Decisions & Rationale

1. Direct BOINC TCP GUI RPC (_rpc_call on port 31416) for global_prefs_override.xml, cc_config.xml, Host Info, and Project Status:
	• Why: Writing XML files over SSH failed silently or hit PermissionError when remote boinc-client data directories varied (/var/lib/boinc-client vs /var/lib/boinc) or were owned by boinc:boinc. Similarly, boinccmd --get_host_info uses human-readable labels that differ from XML tags. Using BOINC's native <set_global_prefs_override>, <set_cc_config>, <get_host_info/>, and <get_project_status/> RPCs executes inside the boinc-client daemon itself—eliminating all file-permission, sudo, and directory-guessing issues across local and remote nodes.
2. Remote Python Execution via stdin (ssh ... python3 -) Instead of python3 -c "...":
	• Why: OpenSSH concatenates remote command arguments with spaces before passing them to the remote login shell (bash -c), breaking unquoted parentheses and semicolons. Piping the script over stdin completely avoids shell-escaping bugs.
3. ControlMaster SSH Socket Cleanup via atexit + UI Close Hooks:
	• Why: ControlPersist=300 leaves /tmp/boinc_mon_<uid>_* sockets and mux processes alive for 5 minutes after exit. Tracking _ACTIVE_TARGETS and running ssh -O exit + unlinking /tmp/boinc_mon_<uid>_* + clearing _SESSION_SECRETS on shutdown ensures clean exit in both GTK 4 and CLI.
4. Responsive CLI Minimum Width (MIN_BOX_WIDTH = 76) & Dedicated Help Sub-line:
	• Why: Forcing MIN_BOX_WIDTH = 138 and cramming all keybindings into the top header caused terminal line-wrapping corruption on standard 80–120 column windows (and tty1 consoles). Moving key hints to a truncated sub-line and scaling column widths dynamically fixed rendering at all terminal sizes.
5. Color-Coded Au / Al / Nv Mode Indicators in Fleet Overview:
	• Why: Single-letter abbreviations (A/A/N) made Auto and Always indistinguishable. Two-letter color-coded tags (Au Cyan, Al Green, Nv Red) remain compact while conveying exact state immediately.
6. Non-Blocking Multi-Part Script Delivery & Atomic Patching:
	• Why: Large single-message code dumps risk truncation, and blind string replacements risk partial file corruption. Splitting multi-file updates into <=3 parts and using pre-flight anchor checks + .bak backups + py_compile verification + rollback prevented broken intermediate states.
7. Exclusion of BAM! / Account Managers & Sandboxed Packaging (Flatpak/Snap):
	• Why: Account manager state adds complexity outside direct host/project control, and Flatpak/Snap sandboxes block /var/lib/boinc-client/gui_rpc_auth.cfg, /proc, /sys, and host SSH sockets. pyproject.toml (pipx install --system-site-packages) + install.sh provides clean native installation.

3. Current Bugs, Blockers & Operational Edge Cases

• No Active Code Bugs: All syntax, runtime, and UI issues discovered during development (remote SSH shell-quoting, remote global_prefs_override.xml permissions, --get_host_info regex mismatch, CLI narrow-window wrapping, Auto vs Always fleet ambiguity, and prompt_cc_config 6-tuple unpacking) have been resolved and verified in v1.1.1.
• Operational Edge Cases to Keep in Mind:
	• Nextcloud sync across workstations can strip +x file modes on boinc_watch.py, boinc_gtk.py, core/ssh_askpass.py, and install.sh — always verify +x before committing.
	• Remote BOINC nodes without --allow_remote_gui_rpc or remote_hosts.cfg + gui_rpc_auth.cfg will reject TCP GUI RPC on port 31416.
	• On Python 3.12+, invalid regex/string escape sequences trigger SyntaxWarning; CI compiles with python3 -W error to catch these early.

4. Next Roadmap Candidates

1. CI Unit Tests & Docs Catch-Up (Done in Step 1):
	• Zero-dependency unittest suite under tests/ wired into .github/workflows/ci.yml, README.md updated for Fleet & cc_config.xml editor, PLAN.md completed.
2. Fleet-Wide Bulk Actions (GTK 4 + TUI Parity):
	• Bulk actions across all online hosts (Update All Projects, Set CPU/GPU/Net mode across fleet, Retry All Transfers).
3. Direct TCP GUI RPC Polling Migration (core/boinc_rpc.py):
	• Migrate get_all_tasks(), get_wu_to_app_map(), get_file_transfers(), get_messages(), and get_cc_status() from boinccmd subprocesses to direct _rpc_call XML RPC.
4. Task & Project Control Parity / Safety Polish:
	• Task abort confirmation dialog in GTK 4, per-project Suspend/NNT controls in TUI, and windowed scrolling for long TUI task/transfer lists.

