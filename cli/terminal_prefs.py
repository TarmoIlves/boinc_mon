from cli.terminal_theme import BOLD, CYAN, GRAY, GREEN, RED, RESET, WHITE, YELLOW
from core import boinc_actions, boinc_cc_config, boinc_prefs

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

        if choice in ("q", "quit", "exit") or (not choice and not dirty):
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

CC_FIELDS = [
    ("opt", "use_all_gpus", "Use all GPUs (use_all_gpus)", "bool", 0, 1),
    ("opt", "report_results_immediately", "Report results immediately", "bool", 0, 1),
    ("opt", "allow_remote_gui_rpc", "Allow remote GUI RPC", "bool", 0, 1),
    ("opt", "ncpus", "Override CPU count (-1=auto)", "int", -1, 512),
    ("opt", "max_file_xfers", "Max concurrent file transfers", "int", 1, 64),
    ("opt", "max_file_xfers_per_project", "Max transfers per project", "int", 1, 32),
    ("opt", "fetch_minimal_work", "Fetch minimal work", "bool", 0, 1),
    ("opt", "skip_cpu_benchmarks", "Skip automatic CPU benchmarks", "bool", 0, 1),
    ("opt", "http_1_0", "Force HTTP/1.0", "bool", 0, 1),
    ("flg", "sched_op_debug", "Log: sched_op_debug", "bool", 0, 1),
    ("flg", "cpu_sched_debug", "Log: cpu_sched_debug", "bool", 0, 1),
    ("flg", "coproc_debug", "Log: coproc_debug", "bool", 0, 1),
    ("flg", "work_fetch_debug", "Log: work_fetch_debug", "bool", 0, 1),
    ("flg", "file_xfer_debug", "Log: file_xfer_debug", "bool", 0, 1),
    ("flg", "http_debug", "Log: http_debug", "bool", 0, 1),
]

def prompt_cc_config(active_host, data_dir):
    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    h_addr, h_pass = active_host.get("host"), active_host.get("passwd")
    opts, flags, extra_opts, base_xml, has_ex, err = boinc_cc_config.load_cc_config(active_host, cwd=data_dir)
    dirty = False

    while True:
        dynamic_fields = list(CC_FIELDS) + [
            ("extra", tag, f"Custom <{tag}>", "str", 0, 0) for tag in sorted(extra_opts.keys())
        ]
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}📄 CLIENT CONFIGURATION (cc_config.xml) — {host_label}{RESET}")
        if err:
            print(f"{YELLOW}Note: {err}{RESET}")
        elif has_ex:
            print(f"{GREEN}Status: Loaded active cc_config.xml from daemon{RESET}")
        else:
            print(f"{GRAY}Status: No cc_config.xml on host (showing defaults){RESET}")
        print()

        for idx, (sec, key, label, ftype, _, _) in enumerate(dynamic_fields, 1):
            if sec == "opt":
                val = opts.get(key)
            elif sec == "flg":
                val = flags.get(key)
            else:
                val = extra_opts.get(key, "")

            if ftype == "bool":
                disp = f"{GREEN}Yes{RESET}" if val else f"{RED}No{RESET}"
            elif ftype == "int":
                disp = f"{CYAN}{int(val)}{RESET}"
            else:
                disp = f"{YELLOW}{val}{RESET}" if val else f"{GRAY}(removed){RESET}"
            print(f"  {CYAN}[{idx:>2}]{RESET} {WHITE}{label:<40}{RESET} {disp}")

        print()
        print(
            f"  {BOLD}{GREEN}[w]{RESET} Save & Apply   "
            f"{BOLD}{YELLOW}[a]{RESET} Add/Set Custom <option>   "
            f"{BOLD}{CYAN}[r]{RESET} Reload Disk XML   "
            f"{BOLD}{GRAY}[q]{RESET} Cancel"
        )
        choice = input(f"\n{WHITE}Select #[1-{len(dynamic_fields)}] to edit, or action [w/a/r/q]: {RESET}").strip().lower()

        if choice in ("q", "quit", "exit") or (not choice and not dirty):
            return "Cancelled"
        elif choice == "r":
            ok, msg = boinc_actions.read_cc_config(cwd=data_dir, host=h_addr, passwd=h_pass)
            return "Reloaded cc_config.xml" if ok else f"Err: {msg}"
        elif choice == "a":
            tag = input(f"{WHITE}Option tag name (e.g. max_tasks_reported): {RESET}").strip().strip("<>")
            if tag:
                val = input(f"{WHITE}Value for <{CYAN}{tag}{WHITE}>: {RESET}").strip()
                if val:
                    if tag in opts:
                        if tag in boinc_cc_config.BOOL_OPTIONS:
                            opts[tag] = val in ("1", "true", "True", "yes")
                        else:
                            try:
                                opts[tag] = int(float(val))
                            except ValueError:
                                pass
                    else:
                        extra_opts[tag] = val
                    dirty = True
        elif choice == "w":
            merged = boinc_cc_config.merge_cc_config_xml(base_xml, opts, flags, extra_opts)
            ok, msg = boinc_cc_config.save_cc_config(merged, active_host, cwd=data_dir)
            return msg if ok else f"Err: {msg}"
        elif choice.isdigit():
            num = int(choice)
            if 1 <= num <= len(dynamic_fields):
                sec, key, label, ftype, lo, hi = dynamic_fields[num - 1]
                if sec in ("opt", "flg"):
                    target = opts if sec == "opt" else flags
                    if ftype == "bool":
                        target[key] = not bool(target.get(key))
                        dirty = True
                    else:
                        raw = input(f"{WHITE}New integer for {CYAN}{label}{WHITE} [{lo}..{hi}]: {RESET}").strip()
                        try:
                            target[key] = max(int(lo), min(int(hi), int(raw)))
                            dirty = True
                        except ValueError:
                            pass
                else:
                    raw = input(f"{WHITE}New value for <{CYAN}{key}{WHITE}> (blank to remove): {RESET}").strip()
                    extra_opts[key] = raw
                    dirty = True
