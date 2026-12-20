import getpass
from cli.terminal_theme import BOLD, CYAN, GRAY, GREEN, RED, RESET, WHITE, YELLOW
from core import boinc_actions, boinc_cc_config, boinc_prefs, boinc_proxy

FIELDS = [
    ("max_ncpus_pct", "Max % of CPUs", "float", 1.0, 100.0),
    ("cpu_usage_limit", "Max % of CPU time", "float", 1.0, 100.0),
    ("suspend_cpu_usage", "Suspend when non-BOINC CPU > % (0=off)", "float", 0.0, 100.0),
    ("idle_time_to_run", "Idle time before running when in use (min)", "float", 0.5, 1440.0),
    ("cpu_scheduling_period_minutes", "Switch between tasks every (minutes)", "float", 1.0, 1440.0),
    ("disk_interval", "Request checkpoint at most every (sec)", "float", 1.0, 3600.0),
    ("run_on_batteries", "Compute while on batteries", "bool", 0, 1),
    ("run_if_user_active", "Compute while computer is in use", "bool", 0, 1),
    ("run_gpu_if_user_active", "Use GPU while computer is in use", "bool", 0, 1),
    ("leave_apps_in_memory", "Leave non-GPU tasks in memory when paused", "bool", 0, 1),
    ("ram_max_used_busy_pct", "RAM max % when in use", "float", 5.0, 100.0),
    ("ram_max_used_idle_pct", "RAM max % when idle", "float", 5.0, 100.0),
    ("vm_max_used_pct", "Page / swap file max %", "float", 0.0, 100.0),
    ("disk_min_free_gb", "Disk min free (GB)", "float", 0.1, 1000.0),
    ("disk_max_used_pct", "Disk max % of total", "float", 5.0, 100.0),
    ("disk_max_used_gb", "Disk max GB (0=unlimited)", "float", 0.0, 100000.0),
    ("max_kbps_down", "Max download KB/s (0=unlimited)", "float", 0.0, 1000000.0),
    ("max_kbps_up", "Max upload KB/s (0=unlimited)", "float", 0.0, 1000000.0),
    ("daily_xfer_limit_mb", "Daily transfer limit MB (0=unlimited)", "float", 0.0, 1000000.0),
    ("daily_xfer_period_days", "Daily transfer period days (0=off)", "int", 0, 365),
    ("work_buf_min_days", "Store at least days of work", "float", 0.0, 10.0),
    ("work_buf_additional_days", "Store additional days of work", "float", 0.0, 10.0),
    ("start_hour", "Compute schedule start (HH:MM, =end off)", "hour", 0.0, 24.0),
    ("end_hour", "Compute schedule end (HH:MM, =start off)", "hour", 0.0, 24.0),
    ("net_start_hour", "Network schedule start (HH:MM, =end off)", "hour", 0.0, 24.0),
    ("net_end_hour", "Network schedule end (HH:MM, =start off)", "hour", 0.0, 24.0),
]


def _prompt_day_overrides(prefs, host_label):
    day_prefs = prefs.setdefault("day_prefs", {})
    changed = False
    while True:
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}🗓 DAY-OF-WEEK SCHEDULE OVERRIDES — {host_label}{RESET}")
        print(f"{GRAY}Format: HH:MM (e.g. 22:00). Equal start & end = unrestricted (24h).{RESET}\n")

        for dow, d_name in enumerate(boinc_prefs.DAY_NAMES):
            ent = day_prefs.get(dow)
            if isinstance(ent, dict):
                cs, ce = boinc_prefs.fmt_hour(ent.get("start_hour", 0.0)), boinc_prefs.fmt_hour(ent.get("end_hour", 0.0))
                ns, ne = boinc_prefs.fmt_hour(ent.get("net_start_hour", 0.0)), boinc_prefs.fmt_hour(ent.get("net_end_hour", 0.0))
                c_disp = f"{CYAN}{cs}-{ce}{RESET}" if cs != ce else f"{GRAY}24h{RESET}"
                n_disp = f"{YELLOW}{ns}-{ne}{RESET}" if ns != ne else f"{GRAY}24h{RESET}"
                summary = f"Compute: {c_disp}   Net: {n_disp}"
            else:
                summary = f"{GRAY}(uses daily default){RESET}"
            print(f"  {CYAN}[{dow + 1}]{RESET} {BOLD}{WHITE}{d_name:<4}{RESET}  {summary}")

        choice = input(f"\n{WHITE}Select day [1-7] to edit/clear, or {CYAN}[Enter]{WHITE} to return: {RESET}").strip().lower()
        if not choice or choice == "q":
            return changed
        if choice.isdigit() and 1 <= int(choice) <= 7:
            dow = int(choice) - 1
            d_name = boinc_prefs.DAY_NAMES[dow]
            cur = day_prefs.get(dow) or {"start_hour": 0.0, "end_hour": 0.0, "net_start_hour": 0.0, "net_end_hour": 0.0}
            print(f"\n{BOLD}{WHITE}Edit {d_name} override{RESET} {GRAY}(type 'clear' to remove override, blank keeps current){RESET}")
            raw_cs = input(f"  Compute start [{boinc_prefs.fmt_hour(cur['start_hour'])}]: ").strip()
            if raw_cs.lower() == "clear":
                if dow in day_prefs:
                    del day_prefs[dow]
                    changed = True
                continue
            raw_ce = input(f"  Compute end   [{boinc_prefs.fmt_hour(cur['end_hour'])}]: ").strip()
            raw_ns = input(f"  Network start [{boinc_prefs.fmt_hour(cur['net_start_hour'])}]: ").strip()
            raw_ne = input(f"  Network end   [{boinc_prefs.fmt_hour(cur['net_end_hour'])}]: ").strip()
            try:
                new_ent = {
                    "start_hour": boinc_prefs.parse_hour(raw_cs, cur["start_hour"]) if raw_cs else cur["start_hour"],
                    "end_hour": boinc_prefs.parse_hour(raw_ce, cur["end_hour"]) if raw_ce else cur["end_hour"],
                    "net_start_hour": boinc_prefs.parse_hour(raw_ns, cur["net_start_hour"]) if raw_ns else cur["net_start_hour"],
                    "net_end_hour": boinc_prefs.parse_hour(raw_ne, cur["net_end_hour"]) if raw_ne else cur["net_end_hour"],
                }
                if new_ent["start_hour"] == new_ent["end_hour"] and new_ent["net_start_hour"] == new_ent["net_end_hour"]:
                    day_prefs.pop(dow, None)
                else:
                    day_prefs[dow] = new_ent
                changed = True
            except ValueError:
                pass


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
            elif ftype == "int":
                disp = f"{CYAN}{int(round(float(val or 0)))}{RESET}"
            elif ftype == "hour":
                disp = f"{CYAN}{boinc_prefs.fmt_hour(val)}{RESET}"
            else:
                disp = f"{CYAN}{float(val):g}{RESET}"
            print(f"  {CYAN}[{idx:>2}]{RESET} {WHITE}{label:<44}{RESET} {disp}")

        day_cnt = len(prefs.get("day_prefs") or {})
        day_tag = f" ({day_cnt} active)" if day_cnt else ""
        print()
        print(
            f"  {BOLD}{GREEN}[w]{RESET} Save & Apply   "
            f"{BOLD}{YELLOW}[d]{RESET} Day Overrides{day_tag}   "
            f"{BOLD}{CYAN}[r]{RESET} Reload Disk Prefs   "
            f"{BOLD}{RED}[c]{RESET} Clear Overrides   "
            f"{BOLD}{GRAY}[q]{RESET} Cancel"
        )
        choice = input(f"\n{WHITE}Select #[1-{len(FIELDS)}] to edit, or action [w/d/r/c/q]: {RESET}").strip().lower()

        if choice in ("q", "quit", "exit") or (not choice and not dirty):
            return "Cancelled"
        elif choice == "r":
            ok, msg = boinc_actions.reload_prefs(
                cwd=data_dir, host=active_host.get("host"), passwd=active_host.get("passwd")
            )
            return "Reloaded local computing preferences" if ok else f"Err: {msg}"
        elif choice == "d":
            if _prompt_day_overrides(prefs, host_label):
                dirty = True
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
                elif ftype == "hour":
                    raw = input(f"{WHITE}New time for {CYAN}{label}{WHITE} (HH:MM or 0..24): {RESET}").strip()
                    try:
                        prefs[key] = boinc_prefs.parse_hour(raw)
                        dirty = True
                    except ValueError:
                        pass
                elif ftype == "int":
                    raw = input(f"{WHITE}New integer for {CYAN}{label}{WHITE} [{lo}..{hi}]: {RESET}").strip()
                    try:
                        prefs[key] = max(int(lo), min(int(hi), int(raw)))
                        dirty = True
                    except ValueError:
                        pass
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

def _prompt_exclusive_apps(excl_apps, excl_gpu_apps, host_label):
    changed = False
    while True:
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}🎮 EXCLUSIVE APPLICATIONS (cc_config.xml) — {host_label}{RESET}")
        print(f"{GRAY}Suspend BOINC automatically while these executables are running.{RESET}\n")

        combined = []
        print(f"  {BOLD}{WHITE}EXCLUSIVE APPS (Suspend CPU + GPU){RESET}")
        if not excl_apps:
            print(f"    {GRAY}None configured.{RESET}")
        else:
            for app in excl_apps:
                combined.append(("cpu", app))
                print(f"    {CYAN}[{len(combined):>2}]{RESET} {WHITE}{app}{RESET}")

        print(f"\n  {BOLD}{WHITE}EXCLUSIVE GPU APPS (Suspend GPU only){RESET}")
        if not excl_gpu_apps:
            print(f"    {GRAY}None configured.{RESET}")
        else:
            for app in excl_gpu_apps:
                combined.append(("gpu", app))
                print(f"    {CYAN}[{len(combined):>2}]{RESET} {YELLOW}{app}{RESET}")

        print()
        print(
            f"  {BOLD}{GREEN}[a]{RESET} Add CPU+GPU App   "
            f"{BOLD}{YELLOW}[g]{RESET} Add GPU-only App   "
            f"{BOLD}{RED}[d]{RESET} Remove #   "
            f"{BOLD}{CYAN}[Enter]{RESET} Return"
        )
        choice = input(f"\n{WHITE}Action [a/g/d/Enter]: {RESET}").strip().lower()
        if not choice or choice == "q":
            return changed
        elif choice == "a":
            name = input(f"{WHITE}Executable name (e.g. blender, steam): {RESET}").strip()
            if name and name not in excl_apps:
                excl_apps.append(name)
                changed = True
        elif choice == "g":
            name = input(f"{WHITE}GPU executable name (e.g. obs, ffmpeg): {RESET}").strip()
            if name and name not in excl_gpu_apps:
                excl_gpu_apps.append(name)
                changed = True
        elif choice == "d" and combined:
            num_s = input(f"{WHITE}Remove item #[1-{len(combined)}]: {RESET}").strip()
            if num_s.isdigit() and 1 <= int(num_s) <= len(combined):
                kind, name = combined[int(num_s) - 1]
                target = excl_apps if kind == "cpu" else excl_gpu_apps
                if name in target:
                    target.remove(name)
                    changed = True


def prompt_cc_config(active_host, data_dir):
    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    h_addr, h_pass = active_host.get("host"), active_host.get("passwd")
    opts, flags, extra_opts, base_xml, has_ex, err = boinc_cc_config.load_cc_config(active_host, cwd=data_dir)
    excl_apps, excl_gpu_apps = boinc_cc_config.parse_exclusive_apps(base_xml)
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

        excl_total = len(excl_apps) + len(excl_gpu_apps)
        excl_tag = f" ({excl_total})" if excl_total else ""
        print()
        print(
            f"  {BOLD}{GREEN}[w]{RESET} Save & Apply   "
            f"{BOLD}{YELLOW}[e]{RESET} Exclusive Apps{excl_tag}   "
            f"{BOLD}{YELLOW}[a]{RESET} Add <option>   "
            f"{BOLD}{CYAN}[r]{RESET} Reload XML   "
            f"{BOLD}{GRAY}[q]{RESET} Cancel"
        )
        choice = input(f"\n{WHITE}Select #[1-{len(dynamic_fields)}] to edit, or action [w/e/a/r/q]: {RESET}").strip().lower()

        if choice in ("q", "quit", "exit") or (not choice and not dirty):
            return "Cancelled"
        elif choice == "e":
            if _prompt_exclusive_apps(excl_apps, excl_gpu_apps, host_label):
                dirty = True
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
                    elif tag == "exclusive_app":
                        if val not in excl_apps:
                            excl_apps.append(val)
                    elif tag == "exclusive_gpu_app":
                        if val not in excl_gpu_apps:
                            excl_gpu_apps.append(val)
                    else:
                        extra_opts[tag] = val
                    dirty = True
        elif choice == "w":
            merged = boinc_cc_config.merge_cc_config_xml(
                base_xml,
                opts,
                flags,
                extra_opts,
                exclusive_apps=excl_apps,
                exclusive_gpu_apps=excl_gpu_apps,
            )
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


PROXY_FIELDS = [
    ("use_http_proxy", "Use HTTP proxy", "bool", 0, 1),
    ("http_server_name", "HTTP proxy host", "str", 0, 0),
    ("http_server_port", "HTTP proxy port", "int", 1, 65535),
    ("use_http_auth", "HTTP proxy authentication", "bool", 0, 1),
    ("http_user_name", "HTTP proxy username", "str", 0, 0),
    ("http_user_passwd", "HTTP proxy password", "secret", 0, 0),
    ("use_socks_proxy", "Use SOCKS proxy", "bool", 0, 1),
    ("socks_version", "SOCKS version (4 or 5)", "socks_ver", 4, 5),
    ("socks_server_name", "SOCKS proxy host", "str", 0, 0),
    ("socks_server_port", "SOCKS proxy port", "int", 1, 65535),
    ("socks5_user_name", "SOCKS5 username", "str", 0, 0),
    ("socks5_user_passwd", "SOCKS5 password", "secret", 0, 0),
    ("no_proxy", "No-proxy hosts (comma-separated)", "str", 0, 0),
]


def prompt_proxy_settings(active_host, data_dir):
    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    cfg, err = boinc_proxy.load_proxy_settings(active_host, cwd=data_dir)
    dirty = False

    while True:
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}🌐 PROXY SETTINGS — {host_label}{RESET}")
        if err:
            print(f"{YELLOW}Note: {err}{RESET}")
        else:
            active_parts = []
            if cfg.get("use_http_proxy"):
                active_parts.append(f"HTTP ({cfg.get('http_server_name')}:{cfg.get('http_server_port')})")
            if cfg.get("use_socks_proxy"):
                active_parts.append(f"SOCKS{cfg.get('socks_version', 5)} ({cfg.get('socks_server_name')}:{cfg.get('socks_server_port')})")
            if active_parts:
                print(f"{GREEN}Status: Active — {' + '.join(active_parts)}{RESET}")
            else:
                print(f"{GRAY}Status: Direct connection (no proxy enabled){RESET}")
        print()

        for idx, (key, label, ftype, _, _) in enumerate(PROXY_FIELDS, 1):
            val = cfg.get(key)
            if ftype == "bool":
                disp = f"{GREEN}Yes{RESET}" if val else f"{RED}No{RESET}"
            elif ftype in ("int", "socks_ver"):
                disp = f"{CYAN}{int(val)}{RESET}"
            elif ftype == "secret":
                disp = f"{YELLOW}••••••{RESET}" if val else f"{GRAY}(empty){RESET}"
            else:
                disp = f"{WHITE}{val}{RESET}" if val else f"{GRAY}(empty){RESET}"
            print(f"  {CYAN}[{idx:>2}]{RESET} {WHITE}{label:<36}{RESET} {disp}")

        print()
        print(
            f"  {BOLD}{GREEN}[w]{RESET} Save & Apply   "
            f"{BOLD}{RED}[d]{RESET} Disable All Proxies   "
            f"{BOLD}{GRAY}[q]{RESET} Cancel"
        )
        choice = input(f"\n{WHITE}Select #[1-{len(PROXY_FIELDS)}] to edit, or action [w/d/q]: {RESET}").strip().lower()

        if choice in ("q", "quit", "exit") or (not choice and not dirty):
            return "Cancelled"
        elif choice == "d":
            cfg["use_http_proxy"] = False
            cfg["use_socks_proxy"] = False
            ok, msg = boinc_proxy.save_proxy_settings(cfg, active_host, cwd=data_dir)
            return "Proxies disabled" if ok else f"Err: {msg}"
        elif choice == "w":
            ok, msg = boinc_proxy.save_proxy_settings(cfg, active_host, cwd=data_dir)
            return msg if ok else f"Err: {msg}"
        elif choice.isdigit():
            num = int(choice)
            if 1 <= num <= len(PROXY_FIELDS):
                key, label, ftype, lo, hi = PROXY_FIELDS[num - 1]
                if ftype == "bool":
                    cfg[key] = not bool(cfg.get(key))
                    dirty = True
                elif ftype == "socks_ver":
                    cfg[key] = 4 if int(cfg.get(key, 5)) == 5 else 5
                    dirty = True
                elif ftype == "int":
                    raw = input(f"{WHITE}New port for {CYAN}{label}{WHITE} [{lo}..{hi}]: {RESET}").strip()
                    try:
                        cfg[key] = max(int(lo), min(int(hi), int(raw)))
                        dirty = True
                    except ValueError:
                        pass
                elif ftype == "secret":
                    raw = getpass.getpass(f"New {label} (blank to clear): ")
                    cfg[key] = raw
                    dirty = True
                else:
                    raw = input(f"{WHITE}New value for {CYAN}{label}{WHITE} (blank to clear): {RESET}").strip()
                    cfg[key] = raw
                    dirty = True
