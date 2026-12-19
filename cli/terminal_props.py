from cli.terminal_box import make_progress_bar, truncate
from cli.terminal_theme import BOLD, CYAN, GRAY, GREEN, RED, RESET, WHITE, YELLOW, get_app_color
from core import boinc_actions, boinc_rpc
from core.help_text import HELP_SECTIONS

def show_task_properties(task):
    unckpt_sec = max(0.0, task.get("cpu_sec", 0.0) - task.get("ckpt_sec", 0.0))
    rows = [
        ("Application", f"{task.get('app', 'Unknown')} (v{task.get('ver_num', 'N/A')})"),
        ("Task Name", task.get("name", "")),
        ("Workunit Name", task.get("wu_name", "")),
        ("Project URL", task.get("project_url", "")),
        ("State", f"{task.get('state_label', '')} ({task.get('fraction', 0.0) * 100:.2f}%)"),
        ("Elapsed Time", task.get("elapsed", "0:00:00")),
        ("CPU Time", task.get("cpu", "0:00:00")),
        ("Checkpoint CPU Time", f"{task.get('checkpoint', '0:00:00')} (uncheckpointed: {boinc_rpc.fmt_seconds(unckpt_sec)})"),
        ("Remaining Time", task.get("remaining", "0:00:00")),
        ("Report Deadline", task.get("deadline", "N/A")),
        ("Slot / PID", f"Slot {task.get('slot', '-')}  |  PID {task.get('pid', '-')}"),
        ("Memory (RSS / Swap)", f"{task.get('wss_mb', 0.0):.1f} MB  /  {task.get('swap_mb', 0.0):.1f} MB"),
    ]
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}ℹ TASK PROPERTIES{RESET}\n")
    for k, v in rows:
        print(f"  {GRAY}{k + ':':<24}{RESET} {WHITE}{v}{RESET}")
    input(f"\n{CYAN}Press Enter to return...{RESET}")
    return ""

def prompt_project_properties(projects, data_dir=None, host=None, passwd=None, selected_idx=None):
    if not projects:
        return "No projects attached"
    if selected_idx is not None and 0 <= selected_idx < len(projects):
        proj = projects[selected_idx]
    else:
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}ℹ PROJECT PROPERTIES{RESET}\n")
        for idx, p in enumerate(projects, 1):
            print(f"  {CYAN}[{idx}]{RESET} {WHITE}{p['name']}{RESET} ({GRAY}{p['status_label']}{RESET})")
        choice = input(f"\n{WHITE}Select project #[1-{len(projects)}] (blank to cancel): {RESET}").strip()
        if not choice or not choice.isdigit():
            return ""
        num = int(choice)
        if not (1 <= num <= len(projects)):
            return "Invalid selection"
        proj = projects[num - 1]

    rows = [
        ("Project Name", proj.get("name", "")),
        ("Master URL", proj.get("url", "")),
        ("Account / User", proj.get("user_name", "N/A")),
        ("Team", proj.get("team_name", "None")),
        ("Resource Share", proj.get("resource_share", "100")),
        ("Status", proj.get("status_label", "Active")),
        ("Account Manager", "Yes" if proj.get("acct_mgr") else "No"),
        ("User Credit / RAC", f"{proj.get('user_credit', '0.0')}  (RAC: {proj.get('rac', '0.0')})"),
        ("Host Credit / RAC", f"{proj.get('host_credit', '0.0')}  (RAC: {proj.get('host_rac', '0.0')})"),
        ("Disk Usage", proj.get("disk_mb", "0.0 MB")),
        ("Tasks (Succeeded / Failed)", f"{proj.get('jobs_ok', '0')}  /  {proj.get('jobs_err', '0')}"),
        ("Scheduler RPC Status", proj.get("backoff", "Ready")),
    ]
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}ℹ PROJECT PROPERTIES — {proj.get('name', '')}{RESET}\n")
    for k, v in rows:
        print(f"  {GRAY}{k + ':':<28}{RESET} {WHITE}{v}{RESET}")

    sus_lbl = "Resume" if proj.get("suspended") else "Suspend"
    sus_act = "resume" if proj.get("suspended") else "suspend"
    sus_done = "Resumed" if proj.get("suspended") else "Suspended"
    nnt_lbl = "Allow Tasks" if proj.get("no_new_tasks") else "No New Tasks"
    nnt_act = "allowmorework" if proj.get("no_new_tasks") else "nomorework"

    choice = input(
        f"\n{WHITE}{CYAN}[u]{WHITE} Update  │  {YELLOW}[s]{WHITE} {sus_lbl}  │  "
        f"{YELLOW}[n]{WHITE} {nnt_lbl}  │  {RED}[r]{WHITE} Reset  │  {GRAY}[Enter]{WHITE} Return: {RESET}"
    ).strip().lower()

    if choice == "r":
        confirm = input(
            f"{YELLOW}Confirm reset '{proj.get('name', '')}'? Unfinished workunits will be aborted [y/N]: {RESET}"
        ).strip().lower()
        if confirm not in ("y", "yes"):
            return "Cancelled"
        ok, msg = boinc_actions.project_action(proj["url"], "reset", cwd=data_dir, host=host, passwd=passwd)
        return f"Reset {proj.get('name', '')}" if ok else f"Err: {msg}"

    action_map = {
        "u": ("update", f"Updated {proj.get('name', '')}"),
        "s": (sus_act, f"{sus_done} {proj.get('name', '')}"),
        "n": (nnt_act, f"{nnt_lbl}: {proj.get('name', '')}"),
    }
    if choice in action_map:
        act, ok_msg = action_map[choice]
        ok, msg = boinc_actions.project_action(proj["url"], act, cwd=data_dir, host=host, passwd=passwd)
        return ok_msg if ok else f"Err: {msg}"
    return ""

def show_host_properties(active_host, data_dir):
    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    h_addr, h_pass = active_host.get("host"), active_host.get("passwd")
    info, err = boinc_rpc.get_host_info(cwd=data_dir, host=h_addr, passwd=h_pass)

    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}ℹ HOST PROPERTIES — {host_label}{RESET}\n")
    if err or not info:
        print(f"  {RED}Error fetching host info: {err}{RESET}")
        input(f"\n{CYAN}Press Enter to return...{RESET}")
        return ""

    rows = [
        ("Hostname / Domain", info["domain"]),
        ("Operating System", f"{info['os_name']} ({info['os_version']})"),
        ("CPU Model", f"{info['cpu_vendor']} {info['cpu_model']}"),
        ("Logical CPUs", info["ncpus"]),
        ("Floating Point (Whetstone)", info["fp_mips"]),
        ("Integer (Dhrystone)", info["int_mips"]),
        ("Total RAM / Swap", f"{info['ram_gb']}  /  {info['swap_gb']}"),
        ("BOINC Disk Space", info["disk_gb"]),
    ]
    for k, v in rows:
        print(f"  {GRAY}{k + ':':<28}{RESET} {WHITE}{v}{RESET}")

    choice = input(f"\n{WHITE}Press {GREEN}[b]{WHITE} to run CPU benchmarks, or {CYAN}[Enter]{WHITE} to return: {RESET}").strip().lower()
    if choice == "b":
        ok, msg = boinc_actions.run_benchmarks(cwd=data_dir, host=h_addr, passwd=h_pass)
        return "Running CPU benchmarks..." if ok else f"Err: {msg}"
    return ""


def show_disk_usage(active_host, data_dir, projects=None):
    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    h_addr, h_pass = active_host.get("host"), active_host.get("passwd")

    while True:
        data, err = boinc_rpc.get_disk_usage(cwd=data_dir, host=h_addr, passwd=h_pass, projects=projects)
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}💾 DISK USAGE BREAKDOWN — {host_label}{RESET}\n")
        if err or not data:
            print(f"  {RED}Error fetching disk usage: {err or 'Unknown error'}{RESET}")
            input(f"\n{CYAN}Press Enter to return...{RESET}")
            return ""

        tot = data["total_bytes"] or 1.0
        print(f"  {GRAY}{'Used by BOINC:':<18}{RESET} {make_progress_bar(data['boinc_total_bytes'] / tot, width=18)}  {WHITE}{data['boinc_total_str']}{RESET} {GRAY}(projects {boinc_rpc.fmt_bytes(data['projects_bytes'])} + BOINC {data['boinc_other_str']}){RESET}")
        print(f"  {GRAY}{'Used by Others:':<18}{RESET} {make_progress_bar(data['other_bytes'] / tot, width=18)}  {WHITE}{data['other_str']}{RESET}")
        print(f"  {GRAY}{'Free Disk Space:':<18}{RESET} {make_progress_bar(data['free_bytes'] / tot, width=18)}  {WHITE}{data['free_str']}{RESET} {GRAY}/ {data['total_str']}{RESET}")
        print(f"  {GRAY}{'BOINC Budget:':<18}{RESET} {WHITE}Allowed {data['allowed_str']}  │  Available {data['boinc_avail_str']}{RESET}\n")

        print(f"  {BOLD}{WHITE}USAGE BY PROJECT{RESET}")
        print(f"  {GRAY}{'─' * 68}{RESET}")
        if not data["projects"]:
            print(f"  {GRAY}No projects reported disk usage.{RESET}")
        else:
            for p in data["projects"]:
                col = get_app_color(p["name"])
                bar = make_progress_bar(p["share_boinc"], width=16)
                print(f"  {BOLD}{col}{truncate(p['name'], 24):<24}{RESET}  {bar}  {CYAN}{p['size_str']:>10}{RESET}")

        choice = input(f"\n{WHITE}Press {GREEN}[r]{WHITE} to refresh, or {CYAN}[Enter]{WHITE} to return: {RESET}").strip().lower()
        if choice != "r":
            return ""


def show_notices(active_host, data_dir):
    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    h_addr, h_pass = active_host.get("host"), active_host.get("passwd")

    while True:
        notices, err = boinc_rpc.get_notices(cwd=data_dir, host=h_addr, passwd=h_pass)
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}✉ PROJECT NOTICES — {host_label}{RESET}\n")
        if err or notices is None:
            print(f"  {RED}Error fetching notices: {err or 'Unknown error'}{RESET}")
            input(f"\n{CYAN}Press Enter to return...{RESET}")
            return ""

        boinc_rpc.mark_notices_read(h_addr, notices)
        if not notices:
            print(f"  {GRAY}No project or client notices available.{RESET}")
        else:
            for n in notices[:15]:
                p_col = get_app_color(n["project"])
                cat = f" {GRAY}[{n['category']}]{RESET}" if n.get("category") else ""
                print(f"  {BOLD}{p_col}{n['project']}{RESET}{cat}  {GRAY}{n['time_str']}{RESET}")
                if n["title"] and n["title"] != n["project"]:
                    print(f"    {BOLD}{WHITE}{n['title']}{RESET}")
                if n["body"]:
                    for line in n["body"].splitlines():
                        print(f"    {WHITE}{line}{RESET}")
                if n.get("link"):
                    print(f"    {CYAN}{n['link']}{RESET}")
                print(f"  {GRAY}{'─' * 68}{RESET}")
            if len(notices) > 15:
                print(f"  {GRAY}(Showing latest 15 of {len(notices)} notices){RESET}")

        choice = input(f"\n{WHITE}Press {GREEN}[r]{WHITE} to refresh, or {CYAN}[Enter]{WHITE} to return: {RESET}").strip().lower()
        if choice != "r":
            return ""


def _style_help_key(key_txt):
    styles = {
        "[ERR]": f"{BOLD}{RED}",
        "[WRN]": YELLOW,
        "[OK ]": GREEN,
        "info": WHITE,
        "● Online!": f"{BOLD}{RED}",
    }
    if key_txt in styles:
        return f"{styles[key_txt]}{key_txt:<28}{RESET}"
    if "Yellow" in key_txt:
        return f"{BOLD}{YELLOW}{key_txt:<28}{RESET}"
    if "Red" in key_txt:
        return f"{BOLD}{RED}{key_txt:<28}{RESET}"
    return f"{BOLD}{CYAN}{key_txt:<28}{RESET}"


def show_help_screen():
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}? BOINC MONITOR — HELP & SHORTCUTS{RESET}")
    for section_title, items in HELP_SECTIONS:
        print(f"\n{BOLD}{WHITE}{section_title}{RESET}")
        print(f"{GRAY}{'─' * 72}{RESET}")
        for key_txt, desc_txt in items:
            print(f"  {_style_help_key(key_txt)}  {WHITE}{desc_txt}{RESET}")
    input(f"\n{CYAN}Press Enter to return...{RESET}")
    return ""

