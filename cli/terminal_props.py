import datetime
import os
import shutil
from cli.terminal_box import make_progress_bar, truncate
from cli.terminal_theme import (
    BOLD,
    CYAN,
    GRAY,
    GREEN,
    PRESET_THEMES,
    RED,
    RESET,
    WHITE,
    YELLOW,
    get_app_color,
    hex_to_ansi_bg,
    hex_to_ansi_fg,
    resolve_theme,
    supports_truecolor,
)
from core import boinc_actions, boinc_rpc, config_manager, task_history, update_check
from core.help_text import HELP_SECTIONS
from core.version import APP_VERSION, RELEASES_URL, get_about_info, open_url

_VBLOCKS = (" ", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█")

def prompt_select_host(hosts, current_idx=0):
    """Interactive host picker menu (TUI parity for GTK 4 host pull-down)."""
    items = list(hosts or [])
    if len(items) <= 1:
        return current_idx, "Only 1 host configured"
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}🖥 SELECT BOINC HOST{RESET}\n")
    for idx, h in enumerate(items, 1):
        name = h.get("name") or h.get("host") or "Localhost"
        addr = h.get("host") or "localhost"
        cur_tag = f"  {GREEN}[active]{RESET}" if (idx - 1) == current_idx else ""
        print(f"  {CYAN}[{idx:>2}]{RESET} {WHITE}{name:<28}{RESET} {GRAY}({addr}){RESET}{cur_tag}")
    print()
    choice = input(f"{WHITE}Select host #[1-{len(items)}] or name substring (blank to cancel): {RESET}").strip()
    if not choice:
        return current_idx, ""
    if choice.isdigit():
        num = int(choice)
        if 1 <= num <= len(items):
            target = items[num - 1]
            return num - 1, f"Switched to {target.get('name') or target.get('host') or 'Localhost'}"
        return current_idx, "Invalid host number"
    q = choice.lower()
    for idx, h in enumerate(items):
        hay = f"{h.get('name') or ''} {h.get('host') or 'localhost'}".lower()
        if q in hay:
            return idx, f"Switched to {h.get('name') or h.get('host') or 'Localhost'}"
    return current_idx, f"No host matching '{choice}'"


def show_task_properties(task):
    unckpt_sec = max(0.0, task.get("cpu_sec", 0.0) - task.get("ckpt_sec", 0.0))
    ver_s = task.get("ver_str") or boinc_rpc.format_app_version(task.get("ver_num"))
    p_cls = task.get("plan_class") or ""
    app_meta = ", ".join(p for p in (f"v{ver_s}" if ver_s else "", p_cls) if p)
    app_line = f"{task.get('app', 'Unknown')} ({app_meta})" if app_meta else task.get("app", "Unknown")
    rows = []
    if task.get("host_name"):
        rows.append(("Host", f"{task['host_name']} ({task.get('host_addr') or 'localhost'})"))
    rows.extend([
        ("Application", app_line),
        ("Task Name", task.get("name", "")),
        ("Workunit Name", task.get("wu_name", "")),
        ("Project", task.get("project") or task.get("project_url", "")),
        ("Project URL", task.get("project_url", "")),
        ("Resources", task.get("resources") or "1 CPU"),
        ("State", f"{task.get('state_label', '')} ({task.get('fraction', 0.0) * 100:.2f}%)"),
        ("Elapsed Time", task.get("elapsed", "0:00:00")),
        ("CPU Time", task.get("cpu", "0:00:00")),
        ("CPU Efficiency", task.get("cpu_eff_str") or boinc_rpc.format_cpu_eff(task.get("cpu_eff_pct"))),
        ("Checkpoint CPU Time", f"{task.get('checkpoint', '0:00:00')} (uncheckpointed: {boinc_rpc.fmt_seconds(unckpt_sec)})"),
        ("Remaining Time", task.get("remaining", "0:00:00")),
        ("Report Deadline", task.get("deadline", "N/A")),
        ("Slot / PID", f"Slot {task.get('slot', '-')}  |  PID {task.get('pid', '-')}"),
        ("Memory (RSS / Swap)", f"{task.get('wss_mb', 0.0):.1f} MB  /  {task.get('swap_mb', 0.0):.1f} MB"),
        ("Project Priority", task.get("proj_priority_str", "-")),
    ])
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}ℹ TASK PROPERTIES{RESET}\n")
    for k, v in rows:
        print(f"  {GRAY}{k + ':':<24}{RESET} {WHITE}{v}{RESET}")
    input(f"\n{CYAN}Press Enter to return...{RESET}")
    return ""


def show_history_properties(rec):
    """Display full details for a completed/failed/aborted task history record."""
    el = float(rec.get("elapsed_sec") or 0.0)
    cpu = float(rec.get("cpu_sec") or 0.0)
    eff = f"{(cpu / el) * 100.0:.1f}%" if el > 0.5 else "N/A"
    rows = [
        ("Host", f"{rec.get('host_name', 'Localhost')} ({rec.get('host_addr', 'localhost')})"),
        ("Project", rec.get("project") or "Unknown"),
        ("Application", rec.get("app_display") or rec.get("app") or "Unknown"),
        ("Plan Class", rec.get("plan_class") or "-"),
        ("Task Name", rec.get("name") or "Unknown"),
        ("Workunit", rec.get("wu_name") or "-"),
        ("Resources", rec.get("resources") or "1 CPU"),
        ("Status", f"{rec.get('status_label', 'Completed')} (exit {rec.get('exit_status', 0)})"),
        ("Elapsed Time", boinc_rpc.fmt_seconds(el)),
        ("CPU Time", f"{boinc_rpc.fmt_seconds(cpu)}  ({eff} CPU eff.)"),
        ("Completed", task_history.fmt_completed_full(rec.get("completed_ts"))),
    ]
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}ℹ COMPLETED TASK HISTORY DETAILS{RESET}\n")
    for k, v in rows:
        print(f"  {GRAY}{k + ':':<20}{RESET} {WHITE}{v}{RESET}")
    input(f"\n{CYAN}Press Enter to return...{RESET}")
    return ""


def prompt_history_search(current_query=""):
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}🔎 SEARCH TASK HISTORY{RESET}\n")
    if current_query:
        print(f"  {GRAY}Current query:{RESET} {YELLOW}{current_query}{RESET}\n")
    print(f"  {GRAY}Matches host, project, app, task name, status, or resources (blank clears).{RESET}")
    return input(f"  {WHITE}Search text: {RESET}").strip()


def prompt_history_export(filtered_entries, all_entries, has_filter=False):
    if not all_entries:
        return "No task history to export"
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}💾 EXPORT TASK HISTORY{RESET}\n")
    print(f"  {WHITE}Filtered:{RESET} {len(filtered_entries)} record(s)   {GRAY}│   Total:{RESET} {len(all_entries)} record(s)\n")
    fmt_choice = input(f"  {WHITE}Format — [1] CSV (default) / [2] JSON: {RESET}").strip().lower()
    is_json = fmt_choice in ("2", "json", "j")
    ext = "json" if is_json else "csv"

    items = filtered_entries if has_filter else all_entries
    if has_filter:
        scope = input(f"  {WHITE}Export [f]iltered ({len(filtered_entries)}) or [a]ll ({len(all_entries)})? [F/a]: {RESET}").strip().lower()
        if scope == "a":
            items = all_entries

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    default_path = os.path.join(os.path.expanduser("~"), f"boinc-task-history-{stamp}.{ext}")
    path_in = input(f"  {WHITE}Output path [{default_path}]: {RESET}").strip()
    out_path = os.path.expanduser(path_in) if path_in else default_path
    try:
        if is_json or out_path.lower().endswith(".json"):
            cnt = task_history.export_history_json(items, out_path)
        else:
            cnt = task_history.export_history_csv(items, out_path)
        return f"Exported {cnt} history record(s) to {out_path}"
    except OSError as exc:
        return f"Export failed: {exc}"


def prompt_clear_history(total_count, host_scope=None):
    if total_count <= 0:
        return "Task history is already empty"
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{RED}🗑 CLEAR TASK HISTORY{RESET}\n")
    if host_scope:
        print(f"  {WHITE}Clear stored history for host '{host_scope}'?{RESET}")
    else:
        print(f"  {WHITE}Clear all {total_count} stored task history record(s)?{RESET}")
    ans = input(f"\n  {YELLOW}Type 'yes' to confirm (blank cancels): {RESET}").strip().lower()
    if ans != "yes":
        return "Cancelled"
    removed = task_history.clear_history(host_name=host_scope)
    return f"Cleared {removed} history record(s)"


def prompt_task_columns(cfg):
    """Interactive TUI toggle menu for optional task metric columns (1:1 parity with GTK 4)."""
    cols = dict(config_manager.DEFAULT_TASK_COLUMNS)
    if isinstance(cfg.get("task_columns"), dict):
        for k in cols:
            if k in cfg["task_columns"]:
                cols[k] = bool(cfg["task_columns"][k])
    hl_eff = bool(cfg.get("highlight_low_efficiency", True))
    specs = config_manager.OPTIONAL_TASK_COLUMNS
    notice = ""

    while True:
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}📊 CUSTOMIZABLE TASK COLUMNS & EFFICIENCY METRICS{RESET}\n")
        if notice:
            print(f"  {BOLD}{CYAN}[{notice}]{RESET}\n")
            notice = ""
        for idx, (col_k, col_lbl, col_desc) in enumerate(specs, 1):
            st = f"{GREEN}[ON ]{RESET}" if cols[col_k] else f"{GRAY}[OFF]{RESET}"
            print(f"  {CYAN}[{idx}]{RESET} {st} {BOLD}{WHITE}{col_lbl:<12}{RESET}  {GRAY}{col_desc}{RESET}")
        hl_st = f"{GREEN}[ON ]{RESET}" if hl_eff else f"{GRAY}[OFF]{RESET}"
        print(f"\n  {CYAN}[h]{RESET} {hl_st} {WHITE}Highlight low CPU efficiency (<50% on CPU-only tasks ≥ 1m){RESET}")
        ans = input(f"\n  {WHITE}Toggle [1-{len(specs)}], [h], [a]ll ON, [c]lear all, [Enter] Save & Return: {RESET}").strip().lower()
        if not ans or ans == "q":
            cfg["task_columns"] = cols
            cfg["highlight_low_efficiency"] = hl_eff
            config_manager.save_config(cfg)
            on_cnt = sum(1 for v in cols.values() if v)
            return f"Task columns: {on_cnt} optional column(s) enabled"
        if ans == "h":
            hl_eff = not hl_eff
            notice = f"Low-efficiency highlight: {'ON' if hl_eff else 'OFF'}"
        elif ans == "a":
            for k in cols:
                cols[k] = True
            notice = "Enabled all optional columns"
        elif ans == "c":
            for k in cols:
                cols[k] = False
            notice = "Disabled all optional columns"
        elif ans.isdigit() and 1 <= int(ans) <= len(specs):
            ck, cl, _ = specs[int(ans) - 1]
            cols[ck] = not cols[ck]
            notice = f"{cl}: {'ON' if cols[ck] else 'OFF'}"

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
        ("Scheduling Priority / REC", f"{proj.get('sched_priority', '+0.00')}  (REC: {proj.get('rec', '0.0')})"),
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

    links = list(proj.get("gui_urls") or [])
    master_url = (proj.get("url") or "").strip()
    if not links and master_url.lower().startswith(("http://", "https://")):
        links = [{"name": "Project Website", "description": "", "url": master_url}]
    links = links[:9]
    if links:
        print(f"\n  {BOLD}{CYAN}Web Links:{RESET}")
        for l_idx, item in enumerate(links, 1):
            l_name = truncate(item.get("name", "Link"), 24)
            print(f"  {CYAN}[{l_idx}]{RESET} {WHITE}{l_name:<24}{RESET} {GRAY}{item.get('url', '')}{RESET}")

    sus_lbl = "Resume" if proj.get("suspended") else "Suspend"
    sus_act = "resume" if proj.get("suspended") else "suspend"
    sus_done = "Resumed" if proj.get("suspended") else "Suspended"
    nnt_lbl = "Allow Tasks" if proj.get("no_new_tasks") else "No New Tasks"
    nnt_act = "allowmorework" if proj.get("no_new_tasks") else "nomorework"

    link_hint = f"  │  {CYAN}[1-{len(links)}]{WHITE} Open Link" if links else ""
    choice = input(
        f"\n{WHITE}{CYAN}[u]{WHITE} Update  │  {YELLOW}[s]{WHITE} {sus_lbl}  │  "
        f"{YELLOW}[n]{WHITE} {nnt_lbl}  │  {CYAN}[c]{WHITE} app_config  │  {RED}[r]{WHITE} Reset{link_hint}  │  {GRAY}[Enter]{WHITE} Return: {RESET}"
    ).strip().lower()

    if choice == "c":
        from cli.terminal_app_config import prompt_app_config
        h_cfg = {"name": host or "Localhost", "host": host, "passwd": passwd}
        return prompt_app_config(projects, h_cfg, data_dir=data_dir, selected_project=proj)

    if choice.isdigit() and links:
        l_num = int(choice)
        if 1 <= l_num <= len(links):
            target = links[l_num - 1]
            open_url(target["url"])
            return f"Opened {target.get('name', 'link')}"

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


def render_unicode_chart(days, metric="host_total", width=56, height=8, color=CYAN):
    """Render a responsive multi-row Unicode vertical block chart for TUI."""
    s = boinc_rpc.summarize_statistics_series(days, metric)
    if s["count"] == 0:
        return [f"  {GRAY}No daily data points recorded for this project yet.{RESET}"]

    cols = boinc_rpc.resample_series(s["values"], max_width=width)
    chart_w = len(cols)
    y_min = 0.0 if metric in ("host_rac", "user_rac") else s["min_val"]
    y_max = s["max_val"]
    if y_max <= y_min:
        if y_max <= 0.0:
            y_min, y_max = 0.0, 1.0
        else:
            pad = max(1.0, y_max * 0.1)
            y_min = max(0.0, y_min - pad)
            y_max = y_max + pad

    mid_row = height // 2
    lines = []
    for r in range(height - 1, -1, -1):
        if r == height - 1:
            lbl = boinc_rpc.fmt_credit_compact(y_max)
        elif r == mid_row:
            lbl = boinc_rpc.fmt_credit_compact((y_min + y_max) / 2.0)
        elif r == 0:
            lbl = boinc_rpc.fmt_credit_compact(y_min)
        else:
            lbl = ""

        row_chars = []
        for v in cols:
            norm = max(0.0, min(1.0, (v - y_min) / (y_max - y_min)))
            cell = norm * height - r
            if cell >= 1.0:
                row_chars.append("█")
            elif cell <= 0.0:
                row_chars.append(" ")
            else:
                idx = max(1, min(8, int(round(cell * 8))))
                row_chars.append(_VBLOCKS[idx])
        lines.append(f"  {GRAY}{lbl:>8} ┤{RESET}{color}{''.join(row_chars)}{RESET}")

    lines.append(f"  {' ' * 8} {GRAY}└{'─' * chart_w}{RESET}")

    d_start = s["dates"][0] if s["dates"] else ""
    d_end = s["dates"][-1] if len(s["dates"]) >= 2 else ""
    d_mid = s["dates"][len(s["dates"]) // 2] if len(s["dates"]) >= 3 and chart_w >= 26 else ""
    axis_buf = [" "] * max(chart_w, len(d_start))
    for i, ch in enumerate(d_start):
        if i < len(axis_buf):
            axis_buf[i] = ch
    if d_end and len(axis_buf) >= len(d_start) + len(d_end) + 2:
        start_end = len(axis_buf) - len(d_end)
        for i, ch in enumerate(d_end):
            axis_buf[start_end + i] = ch
    if d_mid:
        mid_pos = (len(axis_buf) - len(d_mid)) // 2
        if mid_pos > len(d_start) + 1 and mid_pos + len(d_mid) < len(axis_buf) - len(d_end) - 1:
            for i, ch in enumerate(d_mid):
                axis_buf[mid_pos + i] = ch
    lines.append(f"  {' ' * 10}{GRAY}{''.join(axis_buf).rstrip()}{RESET}")
    return lines


def show_statistics(active_host, data_dir, projects=None, cfg=None):
    import sys

    if (
        getattr(sys.stdin, "isatty", None) and sys.stdin.isatty()
        and getattr(sys.stdout, "isatty", None) and sys.stdout.isatty()
    ):
        from cli.terminal_charts import run_statistics_viewer
        return run_statistics_viewer(active_host, data_dir, cfg=cfg, projects=projects)

    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    h_addr, h_pass = active_host.get("host"), active_host.get("passwd")
    proj_idx = 0
    metric_idx = 0
    stats = None

    while True:
        if stats is None:
            stats, err = boinc_rpc.get_statistics(
                cwd=data_dir, host=h_addr, passwd=h_pass, projects=projects
            )
            if err or stats is None:
                print("\033[2J\033[H", end="")
                print(f"{BOLD}{CYAN}📈 CREDIT STATISTICS — {host_label}{RESET}\n")
                print(f"  {RED}Error fetching statistics: {err or 'Unknown error'}{RESET}")
                input(f"\n{CYAN}Press Enter to return...{RESET}")
                return ""
            if not stats:
                print("\033[2J\033[H", end="")
                print(f"{BOLD}{CYAN}📈 CREDIT STATISTICS — {host_label}{RESET}\n")
                print(f"  {GRAY}No credit statistics reported by this BOINC host yet.{RESET}")
                input(f"\n{CYAN}Press Enter to return...{RESET}")
                return ""

        proj_idx = proj_idx % len(stats)
        metric = boinc_rpc.STATS_METRICS[metric_idx % len(boinc_rpc.STATS_METRICS)]
        metric_lbl = boinc_rpc.STATS_METRIC_LABELS[metric]
        proj = stats[proj_idx]
        p_col = get_app_color(proj["name"])
        s = boinc_rpc.summarize_statistics_series(proj["days"], metric)

        term_cols = shutil.get_terminal_size((100, 36)).columns
        chart_w = max(36, min(62, term_cols - 16))

        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}📈 CREDIT STATISTICS — {host_label}{RESET}\n")
        print(
            f"  {GRAY}Project ({proj_idx + 1}/{len(stats)}):{RESET} {BOLD}{p_col}{proj['name']}{RESET}"
            f"   {GRAY}│   Metric:{RESET} {BOLD}{WHITE}{metric_lbl}{RESET}"
        )

        if s["count"] > 0:
            sign = "+" if s["delta"] >= 0 else ""
            d_col = GREEN if s["delta"] >= 0 else RED
            print(
                f"  {GRAY}Latest:{RESET} {BOLD}{CYAN}{boinc_rpc.fmt_credit(s['latest'])}{RESET}"
                f"   {GRAY}Δ:{RESET} {d_col}{sign}{boinc_rpc.fmt_credit(s['delta'])}{RESET}"
                f"   {GRAY}Min/Max:{RESET} {WHITE}{boinc_rpc.fmt_credit(s['min_val'])}{GRAY}/{WHITE}{boinc_rpc.fmt_credit(s['max_val'])}{RESET}"
            )
            print(
                f"  {GRAY}Range: {s['first_date']} → {s['last_date']} ({s['count']} point(s), {s['span_days']}d span){RESET}"
            )

        print()
        for ln in render_unicode_chart(proj["days"], metric=metric, width=chart_w, height=8, color=p_col):
            print(ln)

        if len(stats) > 1:
            print(f"\n  {BOLD}{WHITE}ALL PROJECTS ({metric_lbl.upper()}){RESET}")
            for i, p in enumerate(stats):
                marker = f"{BOLD}{CYAN}▶{RESET}" if i == proj_idx else " "
                col = get_app_color(p["name"])
                val = boinc_rpc.fmt_credit(p["latest"][metric])
                print(
                    f"  {marker} {GRAY}[{i + 1}]{RESET} {BOLD}{col}{truncate(p['name'], 26):<26}{RESET}"
                    f"  {CYAN}{val:>14}{RESET}  {GRAY}({len(p['days'])}d){RESET}"
                )

        choice = input(
            f"\n{WHITE}[p/n/1-{len(stats)}] Project  {GREEN}[m]{WHITE} Metric  "
            f"{YELLOW}[r]{WHITE} Refresh  {CYAN}[Enter]{WHITE} Return: {RESET}"
        ).strip().lower()
        if choice in ("", "q"):
            return ""
        if choice in ("n", "+"):
            proj_idx = (proj_idx + 1) % len(stats)
        elif choice in ("p", "-"):
            proj_idx = (proj_idx - 1) % len(stats)
        elif choice == "m":
            metric_idx = (metric_idx + 1) % len(boinc_rpc.STATS_METRICS)
        elif choice == "r":
            stats = None
        elif choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(stats):
                proj_idx = idx


def prompt_log_search(current_query=""):
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}🔍 EVENT LOG SEARCH{RESET}\n")
    if current_query:
        print(f"  {GRAY}Current search:{RESET} {YELLOW}{current_query}{RESET}\n")
    q = input(f"{WHITE}Enter search text (blank to clear): {RESET}").strip()
    return q


def prompt_task_search(current_query=""):
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}🔍 ALL TASKS SEARCH{RESET}\n")
    if current_query:
        print(f"  {GRAY}Current search:{RESET} {YELLOW}{current_query}{RESET}\n")
    q = input(f"{WHITE}Search by app, task name, project, or resource (blank to clear): {RESET}").strip()
    return q


def prompt_log_export(messages, log_filter="all", log_query="", active_host=None):
    host_label = (active_host or {}).get("name") or (active_host or {}).get("host") or "Localhost"
    all_msgs = list(messages or [])
    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}💾 EXPORT EVENT LOG — {host_label}{RESET}\n")
    if not all_msgs:
        print(f"  {GRAY}No Event Log messages in buffer.{RESET}")
        input(f"\n{CYAN}Press Enter to return...{RESET}")
        return "No messages to export"

    filtered = boinc_rpc.filter_messages(all_msgs, log_filter, log_query)
    has_filter = (log_filter or "all") != "all" or bool((log_query or "").strip())
    if has_filter:
        print(f"  {WHITE}Filtered/searched messages:{RESET} {YELLOW}{len(filtered)}{RESET}")
        print(f"  {WHITE}All buffered messages:     {RESET} {CYAN}{len(all_msgs)}{RESET}\n")
        scope = input(
            f"{WHITE}Export {YELLOW}[f]{WHITE} filtered ({len(filtered)}) or {CYAN}[a]{WHITE} all ({len(all_msgs)})? [f]: {RESET}"
        ).strip().lower()
        target_msgs = all_msgs if scope == "a" else filtered
    else:
        print(f"  {WHITE}Messages to export:{RESET} {CYAN}{len(all_msgs)}{RESET}\n")
        target_msgs = all_msgs

    default_path = boinc_rpc.default_log_export_path(host_label)
    path_in = input(f"{WHITE}Output file path [{GRAY}{default_path}{WHITE}]: {RESET}").strip()
    out_path = path_in or default_path
    ok, msg = boinc_rpc.export_messages_to_file(target_msgs, out_path)
    if not ok:
        print(f"\n  {RED}Export failed: {msg}{RESET}")
        input(f"\n{CYAN}Press Enter to return...{RESET}")
        return f"Err: {msg}"
    return msg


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
    print(f"{BOLD}{CYAN}? BOINC MONITOR v{APP_VERSION} — HELP & SHORTCUTS{RESET}")
    for section_title, items in HELP_SECTIONS:
        print(f"\n{BOLD}{WHITE}{section_title}{RESET}")
        print(f"{GRAY}{'─' * 72}{RESET}")
        for key_txt, desc_txt in items:
            print(f"  {_style_help_key(key_txt)}  {WHITE}{desc_txt}{RESET}")
    input(f"\n{CYAN}Press Enter to return...{RESET}")
    return ""


def show_update_screen(cfg, cached_info=None):
    """Interactive TUI About, Version & Updates view. Returns (latest_info_dict, status_notice)."""
    info = dict(cached_info) if isinstance(cached_info, dict) else None
    about = get_about_info()
    notice = ""

    while True:
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}⚡ BOINC MONITOR — ABOUT & UPDATES{RESET}\n")
        print(f"  {GRAY}{'Application:':<24}{RESET} {BOLD}{WHITE}{about['app_name']} ({about['slug']}) v{about['version']}{RESET}")
        print(f"  {GRAY}{'Description:':<24}{RESET} {WHITE}{truncate(about['description'], 52)}{RESET}")
        print(f"  {GRAY}{'Author / License:':<24}{RESET} {WHITE}{about['author']}  ({about['license']}){RESET}")
        print(f"  {GRAY}{'Repository:':<24}{RESET} {CYAN}{about['repo_url']}{RESET}")
        print(f"  {GRAY}{'Issues:':<24}{RESET} {CYAN}{about['issues_url']}{RESET}")
        print(f"  {GRAY}{'Runtime:':<24}{RESET} {GRAY}{about['runtime_summary']}{RESET}")
        print(f"\n{GRAY}{'─' * 72}{RESET}\n")
        auto_on = bool(cfg.get("check_updates", True))
        auto_str = f"{GREEN}ON (every 24h){RESET}" if auto_on else f"{YELLOW}OFF{RESET}"
        print(f"  {GRAY}{'Startup update check:':<24}{RESET} {auto_str}")

        if info is None:
            print(f"  {GRAY}{'Update status:':<24}{RESET} {GRAY}Not checked yet in this session{RESET}")
            print(f"  {GRAY}{'Releases page:':<24}{RESET} {CYAN}{RELEASES_URL}{RESET}")
        elif info.get("status") == "error":
            print(f"  {GRAY}{'Update status:':<24}{RESET} {RED}Check failed ({info.get('error') or 'network error'}){RESET}")
            print(f"  {GRAY}{'Releases page:':<24}{RESET} {CYAN}{RELEASES_URL}{RESET}")
        elif info.get("is_newer"):
            lat = info.get("latest_version", "")
            url = info.get("url") or RELEASES_URL
            state_lbl = (
                f"{YELLOW}v{lat} available (dismissed){RESET}"
                if info.get("dismissed")
                else f"{BOLD}{GREEN}v{lat} available!{RESET}"
            )
            print(f"  {GRAY}{'Latest release:':<24}{RESET} {state_lbl}")
            print(f"  {GRAY}{'Release URL:':<24}{RESET} {CYAN}{url}{RESET}")
            print(f"  {GRAY}{'How to update:':<24}{RESET} {WHITE}git pull  (or download from GitHub Releases){RESET}")
            notes = (info.get("notes") or "").strip()
            if notes:
                print(f"\n  {BOLD}{WHITE}Release Notes:{RESET}")
                for ln in notes.splitlines()[:10]:
                    print(f"    {GRAY}{truncate(ln, 70)}{RESET}")
        else:
            lat = info.get("latest_version") or APP_VERSION
            print(f"  {GRAY}{'Latest release:':<24}{RESET} {GREEN}Up to date (v{lat}){RESET}")
            print(f"  {GRAY}{'Releases page:':<24}{RESET} {CYAN}{info.get('url') or RELEASES_URL}{RESET}")

        opts = [f"{CYAN}[c]{WHITE} Check now"]
        if info and info.get("is_newer") and info.get("update_available"):
            opts.append(f"{YELLOW}[d]{WHITE} Dismiss v{info.get('latest_version', '')}")
        opts.append(f"{CYAN}[a]{WHITE} Toggle startup check")
        opts.append(f"{GRAY}[Enter]{WHITE} Return")

        choice = input(f"\n  {'  │  '.join(opts)}: ").strip().lower()
        if choice == "c":
            print(f"\n  {GRAY}Checking GitHub releases...{RESET}")
            info = update_check.check_for_update(cfg, force=True)
            if info.get("config_changed") and info.get("cache_patch"):
                cfg.update(info["cache_patch"])
                config_manager.save_config(cfg)
            notice = (
                f"Update v{info['latest_version']} available"
                if info.get("is_newer")
                else ("Up to date" if info.get("status") == "up_to_date" else "Update check failed")
            )
        elif choice == "d" and info and info.get("is_newer"):
            lat = info.get("latest_version", "")
            update_check.dismiss_update(cfg, lat)
            config_manager.save_config(cfg)
            info["update_available"] = False
            info["dismissed"] = True
            info["status"] = "dismissed"
            return info, f"Dismissed v{lat}"
        elif choice == "a":
            cfg["check_updates"] = not bool(cfg.get("check_updates", True))
            config_manager.save_config(cfg)
            notice = f"Startup update check: {'ON' if cfg['check_updates'] else 'OFF'}"
        else:
            return info, notice


def _is_valid_hex_color(val):
    s = (val or "").strip()
    if len(s) != 7 or not s.startswith("#"):
        return False
    return all(ch in "0123456789abcdefABCDEF" for ch in s[1:])


def prompt_theme_picker(cfg):
    """Interactive TUI color theme picker with live truecolor ANSI preview bars."""
    preset_names = list(PRESET_THEMES.keys())
    cur_theme = cfg.get("theme") if isinstance(cfg.get("theme"), dict) else {}
    cur_preset = cur_theme.get("preset", "Xed Cobalt")
    cur_resolved = resolve_theme(cfg)
    tc = supports_truecolor()

    print("\033[2J\033[H", end="")
    print(f"{BOLD}{CYAN}🎨 COLOR THEME PREVIEW & PICKER{RESET}\n")
    print(f"  {GRAY}Active:{RESET} {BOLD}{WHITE}{cur_preset}{RESET}  {GRAY}({cur_resolved['bg_hex']} / {cur_resolved['accent_hex']}){RESET}\n")

    for idx, name in enumerate(preset_names, 1):
        cols = PRESET_THEMES[name]
        bg_hex = cols["bg_hex"]
        acc_hex = cols["accent_hex"]
        mark = f"{GREEN}*{RESET}" if name == cur_preset else " "
        if tc:
            bg_code = hex_to_ansi_bg(bg_hex)
            fg_code = hex_to_ansi_fg(acc_hex)
            swatch = f"{bg_code}{BOLD}{fg_code} ⚡ BOINC  ████░░ 74% {RESET}"
        else:
            swatch = f"{CYAN}[ ⚡ BOINC  ####-- 74% ]{RESET}"
        print(f"  {mark} {CYAN}[{idx}]{RESET} {WHITE}{name:<14}{RESET} {swatch}  {GRAY}{bg_hex} / {acc_hex}{RESET}")

    custom_mark = f"{GREEN}*{RESET}" if cur_preset == "Custom" else " "
    print(f"  {custom_mark} {CYAN}[c]{RESET} {WHITE}{'Custom Hex':<14}{RESET} {GRAY}Enter custom #RRGGBB background & accent colors{RESET}")
    print()

    choice = input(f"{WHITE}Select theme [1-{len(preset_names)}, c=Custom, Enter=Cancel]: {RESET}").strip().lower()
    if not choice:
        return ""
    if choice.isdigit():
        num = int(choice)
        if 1 <= num <= len(preset_names):
            chosen = preset_names[num - 1]
            theme_cfg = cfg.setdefault("theme", {})
            theme_cfg["preset"] = chosen
            theme_cfg["bg_hex"] = PRESET_THEMES[chosen]["bg_hex"]
            theme_cfg["accent_hex"] = PRESET_THEMES[chosen]["accent_hex"]
            theme_cfg["terminal_style"] = bool(PRESET_THEMES[chosen].get("terminal_style", False))
            config_manager.save_config(cfg)
            return f"Theme: {chosen}"
        return "Invalid theme number"
    if choice == "c":
        bg_in = input(f"{WHITE}Background hex [{cur_resolved['bg_hex']}]: {RESET}").strip() or cur_resolved["bg_hex"]
        if not bg_in.startswith("#"):
            bg_in = "#" + bg_in
        acc_in = input(f"{WHITE}Accent hex [{cur_resolved['accent_hex']}]: {RESET}").strip() or cur_resolved["accent_hex"]
        if not acc_in.startswith("#"):
            acc_in = "#" + acc_in
        if not (_is_valid_hex_color(bg_in) and _is_valid_hex_color(acc_in)):
            return "Invalid hex color (expected #RRGGBB)"
        theme_cfg = cfg.setdefault("theme", {})
        theme_cfg["preset"] = "Custom"
        theme_cfg["bg_hex"] = bg_in.lower()
        theme_cfg["accent_hex"] = acc_in.lower()
        config_manager.save_config(cfg)
        return f"Theme: Custom ({bg_in.lower()} / {acc_in.lower()})"
    return "Invalid theme choice"

