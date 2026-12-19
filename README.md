# ⚡ BOINC Monitor (`boinc_mon`)

[![CI](https://github.com/TarmoIlves/boinc_mon/actions/workflows/ci.yml/badge.svg)](https://github.com/TarmoIlves/boinc_mon/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![License: MIT](https://img.shields.io/badge/License-MIT-green)

A fast, zero-pip-dependency **BOINC Manager** alternative for Linux (and macOS over SSH), featuring both a **GTK 4 desktop GUI** (`boinc_gtk.py`) and an interactive **Terminal UI** (`boinc_watch.py`).

## Screenshots

| GTK 4 Desktop UI (`boinc_gtk.py`) | Terminal UI (`boinc_watch.py`) |
| :---: | :---: |
| ![GTK 4 Desktop UI](docs/screenshot-gtk.png) | ![Terminal UI](docs/screenshot-cli.png) |

## Features

- **Dual Interfaces**: Native GTK 4 desktop application and full-featured ANSI/SGR-mouse terminal dashboard sharing a unified core over direct persistent TCP GUI RPC (port `31416` XML, zero `boinccmd` runtime dependency).
- **Multi-Host Management & Fleet Overview**: Switch seamlessly between local and remote BOINC nodes (`◀` / `▶` or arrow keys) or monitor all configured nodes at once in the **Fleet** tab (live task counts, CPU/GPU/Net modes, combined RAC, temps, GPU power, host alert indicators, and fleet-wide bulk actions across online hosts: Update Projects, Retry Transfers, and Set CPU/GPU/Net mode).
- **Remote OS Hardware Telemetry (SSH)**: Monitors CPU load, RAM usage, CPU/GPU temperatures, VRAM, and GPU power draw on remote Linux and macOS hosts via `ControlMaster` SSH multiplexing. Supports SSH keys, passphrase-protected keys, and standard SSH passwords (`SSH_ASKPASS`).
- **Full Project & Task Control**:
  - Attach projects from the official BOINC directory or saved account keys, detach, update, suspend/resume, and toggle *No New Tasks* (in both GTK 4 and TUI).
  - Suspend, resume, or abort individual tasks (with confirmation dialog in both GTK 4 and TUI); retry deferred file transfers; filter *All Tasks* by state; sort *Running* and *All Tasks* via clickable `▲`/`▼` column headers; scroll long lists smoothly in the TUI.
  - Visual alerts for approaching/overdue task deadlines (`<= 12h` / `<= 3h`), error tasks, and high-temperature fleet nodes.
  - Inspect detailed **Host**, **Project**, and **Task Properties** (checkpoint CPU time, slot directory, scheduler backoff timers, Whetstone/Dhrystone benchmarks).
- **Event Log Severity Highlighting & Filtering**: Color-coded `[ERR]`, `[WRN]`, and `[OK ]` badges (combining BOINC priority levels with message classification) plus instant `All` / `Warn+Err` / `Error` filtering in both GTK 4 and TUI.
- **Live Preferences & `cc_config.xml` RPC Editors**: Edit and apply `global_prefs_override.xml` (CPU %, CPU time %, RAM limits, disk limits, bandwidth caps, work buffer) and `cc_config.xml` (curated flags, custom `<options>`, log flags, and raw XML) locally or remotely via BOINC GUI RPC.
- **Activity Controls, Help & Themes**: Switch CPU, GPU, and Network modes (`Auto` / `Always` / `Never`), run CPU benchmarks, open the built-in Help & Shortcuts menu (`?` / `F1`), and customize color themes (`Xed Cobalt`, `Dracula`, `Nord`, `Gruvbox Dark`, `Matrix`, or custom hex colors).

## Requirements

- **Python 3.9+** (standard library only — zero `pip` packages required)
- **BOINC Client** (listening on GUI RPC port `31416`; `boinccmd` is no longer required)
- **OpenSSH Client** (`ssh`, optional — required only for remote host hardware telemetry)
- **GTK 4 Python bindings** (required only for `boinc_gtk.py`):
  - **Debian / Ubuntu**: `sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 boinc-client`
  - **Fedora**: `sudo dnf install python3-gobject gtk4 boinc-client`
  - **Arch Linux**: `sudo pacman -S python-gobject gtk4 boinc`

## Installation

### Option 1: Install via `pipx` or `pip` (Recommended)

```bash
# Install via pipx (keeps system PyGObject/GTK 4 accessible)
pipx install --system-site-packages git+https://github.com/TarmoIlves/boinc_mon.git

# Or install via pip into user site-packages
pip install --user git+https://github.com/TarmoIlves/boinc_mon.git
```

Once installed, run `boinc-watch` (Terminal UI) or `boinc-gtk` (GTK 4 Desktop UI) from anywhere.

### Option 2: Run from Source

```bash
git clone https://github.com/TarmoIlves/boinc_mon.git
cd boinc_mon

# Run Terminal UI
./boinc_watch.py

# Run GTK 4 Desktop UI
./boinc_gtk.py

# Optional: install ~/.local/bin symlinks & desktop menu entry
./install.sh
```

## Terminal UI (`boinc_watch.py`) Shortcuts

| Key / Mouse | Action |
| :--- | :--- |
| `?` / `F1` (or Click `? Help`) | Open Help & Shortcuts legend (all keys, badges, and alerts) |
| `◀` / `▶` or `h` / `l` or Click | Switch active host |
| `1` / `2` / `3` / `4` or `Tab` or Click | Switch tab (*Running*, *All Tasks*, *Transfers*, *Fleet*) |
| `↑` / `↓` / `j` / `k` / `PgUp` / `PgDn` / Wheel | Select or scroll task, file transfer, or fleet host row |
| `/` (or Click Filter) | Filter *All Tasks*: *All*, *Running*, *Queued*, *Suspended*, *Ready*, *Error* |
| `o` / `O` (or Click Column Header) | Cycle sort column (`o`), flip `▲`/`▼` (`O`), or click column header |
| `Space` | Suspend / Resume selected task, Retry selected transfer, or Jump to fleet host |
| `x` / `Delete` | Abort selected task (with confirmation) |
| `Enter` / `v` | View selected task properties (or jump to selected fleet host) |
| `c` / `g` / `n` or Click | Cycle CPU / GPU / Network mode (`Auto` / `Always` / `Never`) |
| `f` / `F` or Click | Fleet-wide bulk actions across online hosts (*Update Projects*, *Retry Transfers*, *Set Modes*) |
| `m` / `M` (or Click Log Filter) | Cycle Event Log filter: *All* → *Warn+Err* → *Error* |
| `a` / `d` / `U` / `P` (or Click project) | Attach / Detach / Update all / Project properties & controls (*Update*, *Suspend/Resume*, *NNT*) |
| `p` / `i` / `b` / `R` | Computing Preferences (`p`) / Host Info / Run Benchmarks / Edit & Reload `cc_config.xml` (`R`) |
| `s` / `t` / `q` | Enter SSH password or passphrase / Cycle theme / Quit |

## Configuration & Permissions

Configuration is stored automatically in `~/.config/boinc-watch/config.json`.

- **Local BOINC RPC**: On Linux, add your user to the `boinc` group so `boinc_mon` can read `gui_rpc_auth.cfg` automatically without needing root:
  ```bash
  sudo usermod -aG boinc "$USER"
  ```
  If BOINC uses a non-standard data directory, set `BOINC_DATA_DIR` before launching so `gui_rpc_auth.cfg` is discovered automatically.
- **Remote BOINC Nodes**: Enable remote GUI RPC on the target machine (`--allow_remote_gui_rpc` or `remote_hosts.cfg` + `gui_rpc_auth.cfg`) and add the host in **Preferences (`⚙`) → Hosts** (or `config.json`).

## Testing

Run the zero-dependency unit test suite and warning-strict compilation check:

```bash
python3 -W error -c 'import pathlib, py_compile; [py_compile.compile(str(f), doraise=True) for f in pathlib.Path(".").rglob("*.py")]'
python3 -W error -m unittest discover -s tests -v
```

## License

MIT License — see [LICENSE](LICENSE) for details.

