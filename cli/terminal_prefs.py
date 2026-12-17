from cli.terminal_theme import BOLD, CYAN, GRAY, GREEN, RED, RESET, WHITE, YELLOW
from core import boinc_prefs

FIELDS = [
    ("max_ncpus_pct", "Max % of CPUs", "float", 1.0, 100.0),
    ("cpu_usage_limit", "Max % of CPU time", "float", 1.0, 100.0),
    ("suspend_cpu_usage", "Suspend when non-BOINC CPU > % (0=off)", "float", 0.0, 100.0),
    ("run_on_batteries", "Compute while on batteries", "bool", 0, 1),
    ("run_if_user_active", "Compute while computer is in use", "bool", 0, 1),
    ("run_gpu_if_user_active", "Use GPU while computer is in use", "bool", 0, 1),
    ("ram_max_used_busy_pct", "RAM max % when in use", "float", 5.0, 100.0),
    ("ram_max_used_idle_pct", "RAM max % when idle", "float", 5.0, 100.0),
    ("disk_min_free_gb", "Disk min free (GB)", "float", 0.1, 1000.0),
    ("disk_max_used_pct", "Disk max % of total", "float", 5.0, 100.0),
    ("max_kbps_down", "Max download KB/s (0=unlimited)", "float", 0.0, 1000000.0),
    ("max_kbps_up", "Max upload KB/s (0=unlimited)", "float", 0.0, 1000000.0),
    ("work_buf_min_days", "Store at least days of work", "float", 0.0, 10.0),
    ("work_buf_additional_days", "Store additional days of work", "float", 0.0, 10.0),
]

def prompt_computing_prefs(active_host, data_dir):
    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    prefs, has_ov, err = boinc_prefs.load_computing_prefs(active_host, cwd=data_dir)
    dirty = False

    while True:
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}⚡ COMPUTING PREFERENCES — {host_label}{RESET}")
        if err:
            print(f"{YELLOW}Note: {err}{RESET}")
        elif has_ov:
            print(f"{GREEN}Status: Local override active (global_prefs_override.xml){RESET}")
        else:
            print(f"{GRAY}Status: No local override active (showing defaults){RESET}")
        print()

        for idx, (key, label, ftype, _, _) in enumerate(FIELDS, 1):
            val = prefs.get(key)
            if ftype == "bool":
                disp = f"{GREEN}Yes{RESET}" if val else f"{RED}No{RESET}"
            else:
                disp = f"{CYAN}{float(val):g}{RESET}"
            print(f"  {CYAN}[{idx:>2}]{RESET} {WHITE}{label:<42}{RESET} {disp}")

        print()
        print(
            f"  {BOLD}{GREEN}[w]{RESET} Save & Apply   "
            f"{BOLD}{RED}[c]{RESET} Clear Overrides   "
            f"{BOLD}{GRAY}[q]{RESET} Cancel"
        )
        choice = input(f"\n{WHITE}Select #[1-{len(FIELDS)}] to edit, or action [w/c/q]: {RESET}").strip().lower()

        if choice in ("q", "quit", "exit", ""):
            if not choice and not dirty:
                return "Cancelled"
            if choice in ("q", "quit", "exit"):
                return "Cancelled"
        elif choice == "w":
            ok, msg = boinc_prefs.save_computing_prefs(prefs, active_host, cwd=data_dir, clear=False)
            return msg if ok else f"Err: {msg}"
        elif choice == "c":
            confirm = input(f"{YELLOW}Remove global_prefs_override.xml on {host_label}? [y/N]: {RESET}").strip().lower()
            if confirm in ("y", "yes"):
                ok, msg = boinc_prefs.save_computing_prefs(prefs, active_host, cwd=data_dir, clear=True)
                return msg if ok else f"Err: {msg}"
        elif choice.isdigit():
            num = int(choice)
            if 1 <= num <= len(FIELDS):
                key, label, ftype, lo, hi = FIELDS[num - 1]
                if ftype == "bool":
                    prefs[key] = not bool(prefs.get(key))
                    dirty = True
                else:
                    raw = input(f"{WHITE}New value for {CYAN}{label}{WHITE} [{lo}..{hi}]: {RESET}").strip()
                    try:
                        v = max(float(lo), min(float(hi), float(raw)))
                        prefs[key] = v
                        dirty = True
                    except ValueError:
                        pass

