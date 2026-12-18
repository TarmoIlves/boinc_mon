AGENTS.md — Operational Rules & Guardrails for boinc_mon

This document defines mandatory coding standards, architectural invariants, delivery rules, and verification steps for any AI coding assistant or contributor working on boinc_mon (https://github.com/TarmoIlves/boinc_mon).

1. Core Architectural Invariants

1. Zero Third-Party pip Dependencies:
	• core/ and cli/ must use Python 3.9+ standard library modules only (os, re, sys, socket, hashlib, subprocess, threading, concurrent.futures, xml.etree.ElementTree, termios, tty, atexit, etc.). Never add external pip packages to pyproject.toml.
	• gui/ must use system PyGObject (gi.repository.Gtk 4.0, Gdk 4.0, GLib, Gio) only.
2. Strict Parity Between GTK 4 and Terminal TUI:
	• Any user-facing feature, setting, inspector, or control added to gui/ (boinc_gtk.py) must have an equivalent keyboard/mouse workflow in cli/ (boinc_watch.py), and vice versa.
	• Keep business logic, XML parsing, RPC calls, and SSH telemetry strictly inside core/ so both frontends share a single source of truth.
3. Direct BOINC TCP GUI RPC Over File-System Hacks:
	• Always read/write global_prefs_override.xml and cc_config.xml via authenticated BOINC TCP GUI RPC (core.boinc_prefs._rpc_call on port 31416 using <get_global_prefs_override/>, <set_global_prefs_override>, <get_cc_config/>, <set_cc_config>), followed by boinccmd --read_global_prefs_override or --read_cc_config.
	• Never write BOINC XML configuration files over SSH or guess remote data directories (/var/lib/boinc-client vs /var/lib/boinc), as this causes permission errors and silent failures.
4. Safe Remote SSH Execution:
	• Always pipe remote Python scripts over stdin (ssh ... python3 -) rather than python3 -c "..." to avoid remote login shell (bash -c) quoting/splitting bugs.
	• Keep ControlMaster=auto (ControlPath=/tmp/boinc_mon_<uid>_%C) lifecycle cleanup intact in core/ssh_telemetry.py (close_all_sockets() via atexit + UI close hooks) so mux sockets and in-memory secrets are purged on exit.
5. Responsive Terminal Rendering:
	• Keep MIN_BOX_WIDTH = 76 in cli/terminal_box.py. Never hardcode wide minimum column widths or cram unbounded help strings into the top header row of cli/terminal_views.py, or terminal line-wrapping will corrupt the TUI box layout on 80–120 column screens and tty1 consoles.

2. Code Delivery & Patching Protocol

1. Multi-Part Delivery Limit:
	• Never output giant single-message code dumps that risk response truncation. Split multi-file changes or large modules into small, self-contained parts (<= 3 parts) and wait for confirmation (next) between parts.
2. Atomic, Verified Patch Scripts:
	• When modifying existing files via Python patch scripts, always:
		• Verify exact anchor uniqueness (txt.count(old) == 1) before writing any file.
		• Create .bak backups before modifying files.
		• Run py_compile.compile(fp, doraise=True) with warnings.simplefilter("error") (catching invalid regex escape SyntaxWarnings in Python 3.12+).
		• Automatically roll back from .bak on any failure.
	• Always remind the user to delete temporary patch_*.py, fix_*.py, and *.bak files before git add.

3. Repository Hygiene & CI Guardrails

1. Executable Permissions (+x):
	• boinc_watch.py, boinc_gtk.py, core/ssh_askpass.py, and install.sh must remain executable (100755).
	• Because the local workspace (~/Töölaud/boinc_mon) is synced via Nextcloud—which can strip +x file modes—always run chmod +x boinc_watch.py boinc_gtk.py core/ssh_askpass.py install.sh before git add / git commit.
2. CI Compliance (.github/workflows/ci.yml):
	• Every push to main is tested across Python 3.10, 3.11, 3.12, and 3.13 for:
		1. Zero-warning compilation (python3 -W error + py_compile across all *.py files).
		2. Clean imports of all core.* and cli.* modules without GTK installed.
		3. Unit tests (python3 -W error -m unittest discover -s tests -v).
		4. Executable (test -x) verification on all four entrypoint/helper scripts.
3. Excluded Deployment Targets:
	• Do not include rsync / scp / SSH deployment commands for the debdd appliance in routine workflows or commit instructions unless the user explicitly asks to deploy to debdd.
4. Security & Secrets:
	• Never commit config.json, gui_rpc_auth.cfg, SSH keys, IP addresses, or credentials. Keep .gitignore enforced.

4. Pre-Commit Verification Checklist

Before committing any change to main:
```bash
rm -f patch_*.py fix_*.py *.bak core/*.bak gui/*.bak cli/*.bak tests/*.bak
chmod +x boinc_watch.py boinc_gtk.py core/ssh_askpass.py install.sh
python3 -W error -c 'import pathlib, py_compile; [py_compile.compile(str(f), doraise=True) for f in pathlib.Path(".").rglob("*.py")]'
python3 -W error -m unittest discover -s tests -v
git status
```
