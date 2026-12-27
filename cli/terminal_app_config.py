"""Interactive TUI per-project app_config.xml editor (1:1 parity with GTK 4)."""

from cli.terminal_theme import BOLD, CYAN, GRAY, GREEN, RED, RESET, WHITE, YELLOW
from core import boinc_actions, boinc_app_config


def _opt_float_prompt(prompt_text, cur_val=None, allow_zero=True):
    cur_s = "" if cur_val is None else (str(int(cur_val)) if float(cur_val) == int(cur_val) else f"{float(cur_val):g}")
    raw = input(f"  {WHITE}{prompt_text} [{cur_s or 'none'}] ('-' clears): {RESET}").strip()
    if not raw:
        return cur_val
    if raw == "-":
        return None
    v = float(raw)
    if v < 0.0 or (not allow_zero and v <= 0.0):
        raise ValueError(f"Value must be {'>= 0' if allow_zero else '> 0'}")
    return v


def prompt_app_config(projects, active_host, data_dir=None, hosts=None, selected_project=None):
    """Cooked-mode editor for per-project app_config.xml via direct BOINC TCP GUI RPC."""
    proj = selected_project
    if proj is None:
        if not projects:
            return "No projects attached"
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}🧩 EDIT PROJECT app_config.xml{RESET}\n")
        for idx, p in enumerate(projects, 1):
            print(f"  {CYAN}[{idx}]{RESET} {WHITE}{p.get('name', p.get('url', ''))}{RESET}  {GRAY}({p.get('url', '')}){RESET}")
        pick = input(f"\n  {WHITE}Select project #[1-{len(projects)}] (blank cancels): {RESET}").strip()
        if not pick or not pick.isdigit() or not (1 <= int(pick) <= len(projects)):
            return "Cancelled"
        proj = projects[int(pick) - 1]

    p_url = proj.get("url", "")
    p_name = proj.get("name", p_url)
    data, base_xml, has_ex, err = boinc_app_config.load_app_config(p_url, host_cfg=active_host, cwd=data_dir)
    if err:
        return f"Load app_config failed: {err}"
    known_apps, known_plans = boinc_app_config.get_project_known_apps(p_url, host_cfg=active_host, cwd=data_dir)

    notice = (
        f"Loaded existing app_config.xml for {p_name}"
        if has_ex
        else f"No existing app_config.xml for {p_name} (new)"
    )

    while True:
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}🧩 app_config.xml — {p_name}{RESET}  {GRAY}({active_host.get('name', 'Localhost')}){RESET}\n")
        if notice:
            print(f"  {BOLD}{CYAN}[{notice}]{RESET}\n")
            notice = ""

        pmc = int(data.get("project_max_concurrent", 0))
        rri = bool(data.get("report_results_immediately", False))
        print(f"  {WHITE}[m]{RESET} Project Max Concurrent : {BOLD}{CYAN}{pmc if pmc > 0 else 'Unlimited (0)'}{RESET}")
        print(f"  {WHITE}[i]{RESET} Report Immediately     : {GREEN + 'ON' if rri else GRAY + 'OFF'}{RESET}")

        apps = data.get("apps", [])
        print(f"\n  {BOLD}{WHITE}Per-Application Rules (<app>):{RESET}")
        if not apps:
            print(f"    {GRAY}(none){RESET}")
        else:
            for idx, a in enumerate(apps, 1):
                mc_s = f"max={a['max_concurrent']}" if a.get("max_concurrent") else "max=unlim"
                gu_s = f" gpu={a['gpu_usage']:g}" if a.get("gpu_usage") is not None else ""
                cu_s = f" cpu={a['cpu_usage']:g}" if a.get("cpu_usage") is not None else ""
                ex_s = " exact%" if a.get("fraction_done_exact") else ""
                print(f"    {CYAN}[A{idx}]{RESET} {WHITE}{a['name']}{RESET}  {GRAY}({mc_s}{gu_s}{cu_s}{ex_s}){RESET}")

        avs = data.get("app_versions", [])
        print(f"\n  {BOLD}{WHITE}App Version Overrides (<app_version>):{RESET}")
        if not avs:
            print(f"    {GRAY}(none){RESET}")
        else:
            for idx, av in enumerate(avs, 1):
                pc_s = f" [{av['plan_class']}]" if av.get("plan_class") else ""
                nc_s = f" cpus={av['avg_ncpus']:g}" if av.get("avg_ncpus") is not None else ""
                ng_s = f" gpus={av['ngpus']:g}" if av.get("ngpus") is not None else ""
                cmd_s = f" cmd='{av['cmdline']}'" if av.get("cmdline") else ""
                print(f"    {CYAN}[V{idx}]{RESET} {WHITE}{av['app_name']}{pc_s}{RESET}  {GRAY}({(nc_s + ng_s + cmd_s).strip() or 'default'}){RESET}")

        if known_apps:
            print(f"\n  {GRAY}Discovered apps: {', '.join(known_apps[:8])}{RESET}")

        print(
            f"\n  {WHITE}[a]{RESET} Add/Edit <app>   {WHITE}[v]{RESET} Add/Edit <app_version>   "
            f"{WHITE}[d]{RESET} Delete Rule   {WHITE}[x]{RESET} View XML"
        )
        print(
            f"  {WHITE}[r]{RESET} Reset/Clear      {GREEN}[s]{RESET} Save & Reload   {GRAY}[q]{RESET} Cancel"
        )
        cmd = input(f"\n  {CYAN}Choice: {RESET}").strip().lower()

        if not cmd or cmd == "q":
            return "Cancelled"
        if cmd == "m":
            raw = input(f"  {WHITE}project_max_concurrent (0 = unlimited) [{pmc}]: {RESET}").strip()
            if raw:
                try:
                    data["project_max_concurrent"] = max(0, int(raw))
                except ValueError:
                    notice = "Invalid integer"
        elif cmd == "i":
            data["report_results_immediately"] = not rri
        elif cmd == "a":
            if known_apps:
                print(f"\n  {GRAY}Discovered apps:{RESET}")
                for idx, ka in enumerate(known_apps, 1):
                    print(f"    {CYAN}[{idx}]{RESET} {ka}")
            raw_n = input(f"  {WHITE}App name or #[1-{len(known_apps)}] (blank cancels): {RESET}").strip()
            if not raw_n:
                continue
            if raw_n.isdigit() and 1 <= int(raw_n) <= len(known_apps):
                aname = known_apps[int(raw_n) - 1]
            else:
                aname = raw_n
            existing = next((a for a in apps if a["name"] == aname), None)
            cur_mc = existing.get("max_concurrent", 0) if existing else 0
            try:
                mc_in = input(f"  {WHITE}max_concurrent (0=unlim) [{cur_mc}]: {RESET}").strip()
                mc_val = max(0, int(mc_in)) if mc_in else cur_mc
                gpu_u = _opt_float_prompt("gpu_usage (e.g. 0.5)", existing.get("gpu_usage") if existing else None, allow_zero=False)
                cpu_u = _opt_float_prompt("cpu_usage (e.g. 0.5)", existing.get("cpu_usage") if existing else None, allow_zero=True)
                cur_ex = existing.get("fraction_done_exact", False) if existing else False
                ex_in = input(f"  {WHITE}fraction_done_exact [y/n, cur={'y' if cur_ex else 'n'}]: {RESET}").strip().lower()
                ex_val = (ex_in == "y") if ex_in in ("y", "n") else cur_ex
            except ValueError as exc:
                notice = f"Invalid input: {exc}"
                continue
            rec = {
                "name": aname,
                "max_concurrent": mc_val,
                "gpu_usage": gpu_u,
                "cpu_usage": cpu_u,
                "fraction_done_exact": ex_val,
            }
            if existing is not None:
                existing.update(rec)
            else:
                apps.append(rec)
            notice = f"Updated <app> '{aname}'"
        elif cmd == "v":
            aname = input(f"  {WHITE}app_name (blank cancels): {RESET}").strip()
            if not aname:
                continue
            plans = known_plans.get(aname, [])
            p_hint = f" (known: {', '.join(plans)})" if plans else ""
            pcls = input(f"  {WHITE}plan_class{p_hint} [optional]: {RESET}").strip()
            existing = next((av for av in avs if av["app_name"] == aname and av.get("plan_class", "") == pcls), None)
            try:
                avg_c = _opt_float_prompt("avg_ncpus", existing.get("avg_ncpus") if existing else None, allow_zero=True)
                ngpus = _opt_float_prompt("ngpus", existing.get("ngpus") if existing else None, allow_zero=True)
            except ValueError as exc:
                notice = f"Invalid input: {exc}"
                continue
            cur_cmd = existing.get("cmdline", "") if existing else ""
            cmd_in = input(f"  {WHITE}cmdline [{cur_cmd or 'none'}] ('-' clears): {RESET}").strip()
            cmdline = "" if cmd_in == "-" else (cmd_in if cmd_in else cur_cmd)
            rec = {
                "app_name": aname,
                "plan_class": pcls,
                "avg_ncpus": avg_c,
                "ngpus": ngpus,
                "cmdline": cmdline,
            }
            if existing is not None:
                existing.update(rec)
            else:
                avs.append(rec)
            notice = f"Updated <app_version> '{aname}'"
        elif cmd == "d":
            key_in = input(f"  {WHITE}Delete code (e.g. A1 or V1, blank cancels): {RESET}").strip().upper()
            if key_in.startswith("A") and key_in[1:].isdigit():
                i = int(key_in[1:]) - 1
                if 0 <= i < len(apps):
                    removed = apps.pop(i)
                    notice = f"Removed <app> '{removed['name']}'"
            elif key_in.startswith("V") and key_in[1:].isdigit():
                i = int(key_in[1:]) - 1
                if 0 <= i < len(avs):
                    removed = avs.pop(i)
                    notice = f"Removed <app_version> '{removed['app_name']}'"
        elif cmd == "x":
            merged = boinc_app_config.merge_app_config_xml(base_xml, data)
            print("\033[2J\033[H", end="")
            print(f"{BOLD}{CYAN}📄 GENERATED app_config.xml — {p_name}{RESET}\n")
            print(merged)
            input(f"{CYAN}Press Enter to return...{RESET}")
        elif cmd == "r":
            base_xml = boinc_app_config.BASE_APP_CONFIG_XML
            data = boinc_app_config.default_app_config()
            notice = "Cleared to empty <app_config/> (press [s] to apply)"
        elif cmd == "s":
            merged = boinc_app_config.merge_app_config_xml(base_xml, data)
            ok_v, clean_or_err = boinc_app_config.validate_app_config_xml(merged)
            if not ok_v:
                notice = clean_or_err
                continue
            target_hosts = [active_host]
            all_hosts = list(hosts or [])
            if len(all_hosts) > 1:
                print(f"\n  {BOLD}{WHITE}Apply to Hosts:{RESET}")
                act_idx = 0
                for idx, h in enumerate(all_hosts, 1):
                    is_a = (h.get("name") == active_host.get("name") and h.get("host") == active_host.get("host"))
                    if is_a:
                        act_idx = idx - 1
                    mark = f" {GREEN}[active]{RESET}" if is_a else ""
                    print(f"    {CYAN}[{idx}]{RESET} {h.get('name') or h.get('host') or 'Localhost'}{mark}")
                sel_in = input(
                    f"  {WHITE}Hosts — Enter=active, 'all', or comma numbers (e.g. 1,2): {RESET}"
                ).strip()
                if sel_in:
                    indices, err_s = boinc_actions.parse_host_selection(sel_in, len(all_hosts), default_idx=act_idx)
                    if err_s:
                        notice = err_s
                        continue
                    target_hosts = [all_hosts[i] for i in indices]
            res = boinc_app_config.save_app_config_multi_host(p_url, clean_or_err, target_hosts, cwd=data_dir)
            return res["summary"]
