# ⚡ BOINC Monitor (`boinc_mon`)

[![CI](https://github.com/TarmoIlves/boinc_mon/actions/workflows/ci.yml/badge.svg)](https://github.com/TarmoIlves/boinc_mon/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![License: MIT](https://img.shields.io/badge/License-MIT-green)
[![Website & Manual](https://img.shields.io/badge/Docs-projects.tarmoilves.eu-00d7ff)](https://projects.tarmoilves.eu/boinc/manual/)

A fast, zero-pip-dependency **BOINC Manager** alternative for **Linux**, **Windows 10/11**, and **macOS (over SSH)**, featuring a unified launcher (**`boinc-mon`**), a native **GTK 4 desktop GUI** (**`boinc-gtk`** / standalone Windows x64 installer), and an interactive **Terminal UI** (**`boinc-watch`**).

> 🌐 **Website & Gallery:** [projects.tarmoilves.eu/boinc](https://projects.tarmoilves.eu/boinc/) &middot; 📖 **Full User Manual:** [projects.tarmoilves.eu/boinc/manual](https://projects.tarmoilves.eu/boinc/manual/) &middot; 📦 **APT Repository:** [projects.tarmoilves.eu/apt](https://projects.tarmoilves.eu/apt/)
>
> Sibling project to [Gridcoin Monitor (`gridcoin_mon`)](https://github.com/TarmoIlves/gridcoin_mon).

## Contents

- [Screenshots](#screenshots)
- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
  - [Windows 10 / 11 (Installer & Portable)](#windows-10--11-standalone-desktop-installer--gui)
  - [Linux — Debian / Ubuntu / Mint APT Repository](#linux--option-1-debian--ubuntu--linux-mint-apt-repository-auto-updates--recommended)
  - [Linux — `pipx` / `pip`](#linux--option-2-install-via-pipx-or-pip)
  - [Linux — Run from Source](#linux--option-3-run-from-source)
- [Launching](#launching)
- [Terminal UI Shortcuts](#terminal-ui-boinc-watch-shortcuts)
- [Configuration & Permissions](#configuration--permissions)
- [Testing](#testing)
- [License](#license)

## Screenshots

| GTK 4 Desktop UI (`boinc-gtk`) | Terminal UI (`boinc-watch`) |
| :---: | :---: |
| ![GTK 4 Desktop UI](docs/screenshot-gtk.png) | ![Terminal UI](docs/screenshot-cli.png) |

<details>
<summary><strong>More screenshots (Fleet, All-Computers Tasks, History, Statistics, XML Editors &amp; Rules)</strong></summary>

| Multi-Host Fleet (GTK 4) | Multi-Host Fleet (Terminal TUI) |
| :---: | :---: |
| ![Fleet Overview GTK](docs/fleet-gtk.png) | ![Fleet Overview TUI](docs/fleet-cli.png) |

| All-Computers Tasks (GTK 4) | All-Computers Tasks (Terminal TUI) |
| :---: | :---: |
| ![All Computers Tasks GTK](docs/all-tasks-gtk.png) | ![All Computers Tasks TUI](docs/all-tasks-cli.png) |

| Completed Task History (GTK 4) | Completed Task History (Terminal TUI) |
| :---: | :---: |
| ![Task History GTK](docs/history-gtk.png) | ![Task History TUI](docs/history-cli.png) |

| Credit Statistics (GTK 4 Cairo) | Credit Statistics (TUI `btop` Braille) |
| :---: | :---: |
| ![Credit Statistics GTK](docs/statistics-gtk.png) | ![Credit Statistics TUI](docs/statistics-cli.png) |

| Disk Usage Breakdown | Settings &rarr; Live Color Theme Previews |
| :---: | :---: |
| ![Disk Usage](docs/disk-usage-gtk.png) | ![Live Color Theme Previews](docs/settings-theme-gtk.png) |

| Per-Project `app_config.xml` Editor | `cc_config.xml` Editor |
| :---: | :---: |
| ![app_config.xml Editor](docs/app-config-gtk.png) | ![cc_config.xml Editor](docs/cc-config-gtk.png) |

| Computing Preferences (`global_prefs_override.xml`) | Automation Rules &amp; Alerts |
| :---: | :---: |
| ![Computing Preferences](docs/computing-prefs-gtk.png) | ![Automation Rules](docs/rules-gtk.png) |

| Settings &rarr; Hosts (SSH &amp; Tunnel Cards) | Project Notices |
| :---: | :---: |
| ![Host Settings](docs/settings-hosts-gtk.png) | ![Project Notices](docs/notices-gtk.png) |

| Host Properties &amp; Benchmarks | Project Properties &amp; Quick Links |
| :---: | :---: |
| ![Host Properties](docs/host-info-gtk.png) | ![Project Properties](docs/project-props-gtk.png) |

</details>

## Features

- **Dual Interfaces**: Native GTK 4 desktop application and full-featured ANSI/SGR-mouse terminal dashboard sharing a unified core over direct persistent TCP GUI RPC (port `31416` XML, zero `boinccmd` runtime dependency).
- **Multi-Host Management, Fleet Overview & All-Computers Views**: Switch seamlessly between local and remote BOINC nodes via the header pull-down menu or `◀`/`▶` (`Ctrl+←`/`Ctrl+→`, TUI `H`), monitor all nodes in the sortable **Fleet** tab with per-host timeout isolation (running/queued/suspended task counts, CPU vs GPU split, CPU/GPU/Net modes, combined RAC, total GPU power & `RAC/W`, temps, host alerts, and checkbox-targeted bulk actions), toggle **🌐 All Computers** in *All Tasks* or *File Transfers* (TUI `A`) or **🌐 All Hosts** in *Event Log* (TUI `L`) for BoincTasks-style unified multi-host views, and attach a BOINC project across all or selected hosts in a single step.
- **Completed Task History (BoincTasks-style Local Log)**: Automatically records finished, reported, failed, and aborted workunits locally (`task_history.jsonl`, configurable retention & entry limit) before BOINC discards them upon reporting. Browse in the **History** tab (`4` / `Ctrl+4`) with Today & 7-day completion/error summaries, host/status/text filtering, sortable columns, detail inspector, and **CSV / JSON export** in both GTK 4 and TUI.
- **Automation, Rules & Alerts Engine**: Pure-stdlib rule evaluator (`!` / `☰ → Rules & Automation`) with built-in presets, thermal hysteresis, per-target cooldowns, and a live **Rule Activity Log**. React to high CPU/GPU temperatures, stalled tasks (unchanged progress for N minutes), approaching deadlines, host disconnects, or repeated computation errors with desktop/in-app alerts or safe BOINC RPC actions (*Snooze CPU/GPU*, *Suspend CPU/GPU*, or *Suspend Offending Task*).
- **Customizable Task Columns & Efficiency Metrics**: Toggle optional columns (**CPU Eff %**, **Ckpt Age**, **RAM (WSS)**, **Swap**, and **Project Scheduling Priority**) by **right-clicking any task column header** (GTK 4), via **☰ → Settings → Task Columns**, or pressing `#` (GTK 4 & TUI), with left-click sorting, low-efficiency highlighting on CPU-only tasks, and Scheduling Priority / REC metrics in Project Properties.
- **Encrypted RPC over SSH Tunnel, ProxyJump & Remote OS Telemetry**: Forward BOINC GUI RPC securely over the internet via hardened OpenSSH local port forwarding (`Tunnel` + optional `Jump` bastion host, supporting both `-J` ProxyJump to SSH-capable LAN hosts and bastion-to-LAN forwarding to non-SSH Windows LAN machines, with strict option-injection protection and private `0700` ControlMaster socket directories). Monitors CPU load, physical cores/threads, active CPU frequency, uptime, RAM usage, color-coded CPU/GPU temperatures, VRAM, GPU power draw, fan speed, core clock, and GPU model on local and remote Linux/macOS hosts via `ControlMaster` SSH multiplexing (and Windows OpenSSH from Windows clients). Local Windows hosts report CPU usage, cores/threads, frequency, uptime, RAM, NVIDIA GPU telemetry natively via Win32 APIs + `nvidia-smi`, and optional CPU temperature via LibreHardwareMonitor / OpenHardwareMonitor WMI when running.
- **Full Project & Task Control**:
  - Attach projects from the official BOINC directory or custom URLs via **Sign In (Email & Password)**, **Create New Account**, or **32-char Account Key** (automatically remembering your last email and saved project keys), plus detach, update, suspend/resume, toggle *No New Tasks*, and **Reset Project** (with confirmation in both GTK 4 and TUI).
  - Suspend, resume, or abort individual or **multi-selected batches** of tasks and file transfers (with confirmation dialog in both GTK 4 and TUI); retry deferred file transfers; filter *All Tasks* by state and free-text/project search; view `<resources>` (CPU/GPU allocation); sort *Running* and *All Tasks* via clickable `▲`/`▼` column headers; scroll long lists smoothly in the TUI.
  - Visual alerts for approaching/overdue task deadlines (`<= 12h` / `<= 3h`), error tasks, and high-temperature fleet nodes.
  - Inspect detailed **Host**, **Project** (including clickable `<gui_url>` web links to Your Account, Tasks, Team & Forums), and **Task Properties** (resources, checkpoint CPU time, slot directory, scheduler backoff timers, Whetstone/Dhrystone benchmarks).
- **Disk Usage, Notices & Credit Statistics**:
  - **Disk Usage Breakdown** (`<get_disk_usage/>`): partition, BOINC overhead, and per-project storage bars in both GTK 4 (`☰ → Disk Usage`) and TUI (`D`).
  - **Project Notices** (`<get_notices/>`): HTML-cleaned scheduler, project, and client notices with live unread badge (`🔔 N` / `✉ N New`) in GTK 4 and TUI (`N`).
  - **Credit Statistics & Graphs** (`<get_statistics/>`): per-project daily Host/User Total & RAC charts rendered natively via Cairo (`Gtk.DrawingArea`, incl. multi-project overlay) in GTK 4 and responsive multi-row Unicode charts in TUI (`G`).
- **Event Log Severity, Text Search & Export**: Color-coded `[ERR]`, `[WRN]`, and `[OK ]` badges, `All` / `Warn+Err` / `Error` filtering, live free-text search (`M` / Search box), clipboard copy (GTK 4), and filtered/full export to file (`e` / `💾 Save`) inside a resizable paned log layout.
- **Live Preferences, `cc_config.xml`, `app_config.xml` & Proxy RPC Editors**:
  - Edit and reload `global_prefs_override.xml` (CPU/RAM/swap/disk limits, idle time, task switch & checkpoint intervals, `leave_apps_in_memory`, bandwidth & daily transfer caps, work buffer, daily & day-of-week computing/network schedules) via BOINC GUI RPC.
  - Edit `cc_config.xml` (curated options, custom `<options>`, **Exclusive Applications** `<exclusive_app>` / `<exclusive_gpu_app>`, log flags, and raw XML) via GUI RPC.
  - Edit per-project **`app_config.xml`** (`project_max_concurrent`, per-app `max_concurrent` / `gpu_usage` / `cpu_usage`, `<app_version>` `avg_ncpus` / `ngpus` / `cmdline`, auto-discovered project app names, XML validation, and multi-host apply) directly via `<get_app_config>` / `<set_app_config>` + `<read_cc_config/>` RPC (`@` / `⚙` / `☰ → Edit app_config.xml`).
  - Configure **HTTP & SOCKS (v4/v5) Proxy Settings** and `no_proxy` exclusions (`<get_proxy_settings/>` / `<set_proxy_settings>`) via GUI RPC (`☰ → Proxy Settings` / `y`).
- **Activity Controls, System Tray, Notifications, Updates & Themes**: Switch CPU, GPU, and Network modes (`Auto` / `Always` / `Never`) with live **BOINC Suspend Reason** display (*Computer in use*, *Exclusive app running*, *Time of day*, *High CPU load*, etc.), **Snooze CPU or GPU for 1 hour** with live countdown and cancel (`z` / `Z` / `💤`), run CPU benchmarks, gracefully shut down the connected BOINC client (`<quit/>` with confirmation), minimize to a native **System Tray** (Linux DBus StatusNotifierItem & Windows Win32 `Shell_NotifyIconW`) with quick menu & desktop alerts for new Notices, failed tasks, offline hosts, and configurable CPU/GPU high temperatures (GTK 4), receive non-intrusive **startup update notifications** (cached 24h, dismissible, opt-out in Settings / TUI `V`), access all tools from a compact 2-column `☰` menu, open Help & About (`?` / `F1` / `V`), and customize color themes (`Xed Cobalt`, `Gridcoin`, `Dracula`, `Nord`, `Gruvbox Dark`, `Matrix`, or custom hex colors).

## Requirements

- **Python 3.9+** (standard library only — zero `pip` packages required)
- **BOINC Client** (listening on GUI RPC port `31416`; `boinccmd` is no longer required)
- **OpenSSH Client** (`ssh`, optional — required only for remote host hardware telemetry)
- **GTK 4 Python bindings** (required only for the desktop GUI `boinc-gtk`; installed **automatically** by the Debian/Ubuntu/Mint APT / `.deb` package and bundled in the Windows installer):
  - **Debian / Ubuntu**: `sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 boinc-client`
  - **Fedora**: `sudo dnf install python3-gobject gtk4 boinc-client`
  - **Arch Linux**: `sudo pacman -S python-gobject gtk4 boinc`

## Installation

### Windows 10 / 11 (Standalone Desktop Installer — GUI)

Download the latest release assets from [GitHub Releases](https://github.com/TarmoIlves/boinc_mon/releases):

- **Installer (Recommended)**: `boinc_mon-setup-x64.exe` — installs to `C:\Program Files\BOINC Monitor` with Start Menu and optional Desktop shortcuts. Everything (Python, GTK 4, Cairo, icons) is bundled — no extra dependencies needed.
- **Portable Archive**: `boinc_mon-portable-x64.zip` — extract anywhere and run `boinc-mon.exe`. Includes `portable.txt` so `config.json` and cache files are stored right next to `boinc-mon.exe` (delete `portable.txt` to use `%APPDATA%\boinc-mon` instead).

> **SmartScreen note:** Because the Windows installer is currently not code-signed with a commercial certificate, Windows Defender SmartScreen may display *"Windows protected your PC"* on first launch. Click **More info → Run anyway** to proceed.
>
> **Graphics renderer:** On Windows, `boinc-mon.exe` uses the Cairo renderer (`GSK_RENDERER=cairo`) by default for maximum compatibility (including older Intel HD Graphics) and zero GPU/VRAM overhead on crunching rigs. Set `BOINC_MON_RENDERER=gl` or `vulkan` if you want to override it.

### Linux — Option 1: Debian / Ubuntu / Linux Mint APT Repository (Auto-Updates — Recommended)

Add the GPG-signed [TarmoIlves APT Repository](https://github.com/TarmoIlves/apt-repo) once to install and receive automatic updates via `sudo apt upgrade` (installs GTK 4 bindings, desktop menu entry, icon, and the `boinc-mon`, `boinc-gtk`, and `boinc-watch` commands):

```bash
sudo mkdir -p /etc/apt/keyrings
curl -fsSL https://tarmoilves.github.io/apt-repo/public.gpg | sudo gpg --dearmor -o /etc/apt/keyrings/tarmoilves-apt.gpg
sudo tee /etc/apt/sources.list.d/tarmoilves.sources >/dev/null <<'EOF'
Types: deb
URIs: https://tarmoilves.github.io/apt-repo
Suites: stable
Components: main
Signed-By: /etc/apt/keyrings/tarmoilves-apt.gpg
EOF
sudo apt update && sudo apt install boinc-mon
```

*(To opt into `dev` pre-release test builds, set `Suites: dev` in `/etc/apt/sources.list.d/tarmoilves.sources`.)*

Or download `boinc-mon_<version>_all.deb` manually from [GitHub Releases](https://github.com/TarmoIlves/boinc_mon/releases):

```bash
sudo apt install ./boinc-mon_*_all.deb

# Uninstall cleanly anytime
sudo apt remove boinc-mon
```

### Linux — Option 2: Install via `pipx` or `pip`

```bash
# Install via pipx (keeps system PyGObject/GTK 4 accessible)
pipx install --system-site-packages git+https://github.com/TarmoIlves/boinc_mon.git

# Or install via pip into user site-packages
pip install --user git+https://github.com/TarmoIlves/boinc_mon.git
```

### Linux — Option 3: Run from Source

```bash
git clone https://github.com/TarmoIlves/boinc_mon.git
cd boinc_mon

# Optional: install ~/.local/bin launchers (boinc-mon, boinc-gtk, boinc-watch) & desktop menu entry
./install.sh

# Or run directly without installing
./boinc_gtk.py     # GTK 4 Desktop UI
./boinc_watch.py   # Terminal UI
```

## Launching

After installing via **APT**, **`.deb`**, **`pipx`/`pip`**, or **`./install.sh`**, launch from your application menu or run from any terminal:

```bash
boinc-mon          # Smart launcher: opens GTK 4 on desktop or Terminal UI on SSH/TTY (supports --gtk / --tui)
boinc-gtk          # Launch GTK 4 Desktop UI directly
boinc-watch        # Launch Terminal UI directly
boinc-mon --demo   # Offline synthetic 3-host demo mode (zero network/SSH/disk writes; works with boinc-gtk/boinc-watch too)
```

## Terminal UI (`boinc-watch`) Shortcuts

| Key / Mouse | Action |
| :--- | :--- |
| `?` / `F1` (or Click `? Help`) | Open Help & Shortcuts legend (all keys, badges, and alerts) |
| `◀` / `▶` or `h` / `l` or `H` | Switch active host (`h`/`l`) or jump directly via Host Picker (`H`) |
| `1` – `5` or `Tab` or Click | Switch tab (*Running*, *All Tasks*, *Transfers*, *History*, *Fleet*) |
| `↑` / `↓` / `j` / `k` / `PgUp` / `PgDn` / Wheel | Select or scroll task, transfer, fleet, or history row |
| `/` / `\` / `A` (or Click) | Filter state/status (`/`), search text (`\`), or toggle **All Computers** (`A`) |
| `+` / `Insert` / `*` / `r` | Mark/unmark tasks (`+`), select/clear all (`*`), batch resume (`r`), batch pause (`Space`), batch abort (`x`) |
| `o` / `O` / `#` (or Click Header) | Cycle sort column (`o`), flip `▲`/`▼` (`O`), or toggle optional metric columns (`#`) |
| `Space` | Suspend / Resume selected task, Retry selected transfer, or Jump to fleet host |
| `x` / `Delete` | Abort selected task/transfer or clear Task History (with confirmation) |
| `Enter` / `v` | Inspect selected task or history entry details (or jump to selected fleet host) |
| `c` / `g` / `n` or Click | Cycle CPU / GPU / Network mode (`g`, `n` lowercase): `Auto` / `Always` / `Never` |
| `z` / `Z` | Snooze CPU (`z`) or GPU (`Z`) for 1 hour (press again to cancel & restore) |
| `f` / `F` or Click | Fleet-wide bulk actions across online hosts (*Update Projects*, *Retry Transfers*, *Set Modes*) |
| `m` / `M` / `L` / `e` (or Click Log bar) | Log severity (`m`), search (`M`), toggle **All Hosts** (`L`), or export log / history (`e`) |
| `a` / `d` / `U` / `P` (or Click project) | Attach / Detach (`d`) / Update all / Project properties (*Update*, *Suspend/Resume*, *NNT*, *app_config*, *Reset*) |
| `D` / `G` / `N` | Disk Usage Breakdown (`D`) / Credit Statistics & Graphs (`G`) / Project Notices (`N`) |
| `p` / `R` / `@` / `y` / `!` | Computing Prefs (`p`) / `cc_config` (`R`) / `app_config` (`@`) / Proxy (`y`) / Rules & Alerts (`!`) |
| `i` / `b` / `W` | Host Info (`i`) / CPU Benchmarks (`b`) / Shut down BOINC (`W`) |
| `s` / `t` / `T` / `V` / `q` | Enter SSH password / Cycle theme (`t`) / Theme preview picker (`T`) / About & Updates (`V`) / Quit |

## Configuration & Permissions

Configuration is stored automatically in `~/.config/boinc-watch/config.json` on Linux/macOS, `%APPDATA%\boinc-mon\config.json` for the Windows installer, or next to `boinc-mon.exe` when `portable.txt` is present (Windows portable build). Set `BOINC_MON_CONFIG_DIR` to override the config directory on any OS.

- **Local BOINC RPC**:
  - **Linux**: Add your user to the `boinc` group so `boinc_mon` can read `gui_rpc_auth.cfg` automatically without needing root:
    ```bash
    sudo usermod -aG boinc "$USER"
    ```
  - **Windows**: `boinc_mon` automatically discovers `gui_rpc_auth.cfg` from the Windows Registry (`BOINC Setup\DATADIR`) and `C:\ProgramData\BOINC`.
  - If BOINC uses a non-standard data directory on any OS, set `BOINC_DATA_DIR` before launching so `gui_rpc_auth.cfg` is discovered automatically.
- **Remote BOINC Nodes**: Enable remote GUI RPC on the target machine (`--allow_remote_gui_rpc` or `remote_hosts.cfg` + `gui_rpc_auth.cfg`) and add the host in **☰ → Settings → Hosts** (or `config.json`).
- **Remote SSH Telemetry & Tunnels**: For the best security and zero password prompts, prefer **SSH key-based authentication** (`ssh-keygen` + `ssh-copy-id` with `ssh-agent`). If using password or passphrase authentication, credentials are kept strictly in memory for the current session and wiped on exit; on Linux/macOS, `config.json` and `task_history.jsonl` are written atomically with `0600` permissions inside a `0700` config directory. After authenticating, initial remote hardware telemetry takes a few seconds to appear while the SSH connection samples CPU/GPU sensors.

## Testing

Run the zero-dependency unit test suite and warning-strict compilation check:

```bash
python3 -W error -c 'import pathlib, py_compile; [py_compile.compile(str(f), doraise=True) for f in pathlib.Path(".").rglob("*.py")]'
python3 -W error -m unittest discover -s tests -v
```

## License

MIT License — see [LICENSE](LICENSE) for details.

