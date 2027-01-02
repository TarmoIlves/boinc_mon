#!/usr/bin/env python3
import getpass
import os
import shutil
import sys
import threading
import time
try:
    import termios
    import tty
except ImportError:
    termios = None
    tty = None
from cli.terminal_box import compute_scroll_window, enable_windows_vt_mode, read_input
from cli.terminal_theme import BOLD, CYAN, GRAY, GREEN, PRESET_THEMES, RED, RESET, WHITE, YELLOW
from cli.terminal_app_config import prompt_app_config
from cli.terminal_prefs import prompt_cc_config, prompt_computing_prefs, prompt_proxy_settings
from cli.terminal_rules import prompt_rules_manager
from cli.terminal_props import (
    prompt_clear_history,
    prompt_history_export,
    prompt_history_search,
    prompt_log_export,
    prompt_log_search,
    prompt_project_properties,
    prompt_select_host,
    prompt_task_columns,
    prompt_task_search,
    prompt_theme_picker,
    show_disk_usage,
    show_help_screen,
    show_history_properties,
    show_host_properties,
    show_notices,
    show_statistics,
    show_task_properties,
    show_update_screen,
)
from cli.terminal_views import TABS, build_dashboard
from core import boinc_actions, boinc_prefs, boinc_rpc, config_manager, fleet_poller, ssh_telemetry, ssh_tunnel, sys_info, task_history, update_check
from core.prefixes import get_official_boinc_projects
from core.rules_engine import RulesEngine

MODE_CYCLE = ["auto", "always", "never"]


def _cycle_theme(cfg):
    names = list(PRESET_THEMES.keys())
    current = cfg.get("theme", {}).get("preset", "Xed Cobalt")
    idx = names.index(current) if current in names else -1
    nxt = names[(idx + 1) % len(names)]
    cfg["theme"]["preset"] = nxt
    cfg["theme"]["bg_hex"] = PRESET_THEMES[nxt]["bg_hex"]
    cfg["theme"]["accent_hex"] = PRESET_THEMES[nxt]["accent_hex"]
    cfg["theme"]["terminal_style"] = bool(PRESET_THEMES[nxt].get("terminal_style", False))
    config_manager.save_config(cfg)
    return nxt

def _next_mode(current):
    cur = (current or "auto").lower()
    idx = MODE_CYCLE.index(cur) if cur in MODE_CYCLE else 0
    return MODE_CYCLE[(idx + 1) % len(MODE_CYCLE)]

def _cooked_input(fd, old_settings, prompt_fn):
    """Temporarily restore normal terminal input for interactive prompts."""
    if old_settings is not None and termios is not None:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    sys.stdout.write("\033[?1006l\033[?1000l\033[?25h\033[2J\033[H")
    sys.stdout.flush()
    try:
        return prompt_fn()
    finally:
        sys.stdout.write("\033[?25l\033[?1000h\033[?1006h")
        sys.stdout.flush()
        if fd is not None and tty is not None:
            tty.setcbreak(fd)

def parse_host_selection(choice, host_count, active_idx=0):
    """Parse TUI target-host selection ('', 'all', '*', or '1,3') into ordered 0-based indices."""
    if host_count <= 0:
        return []
    raw = (choice or "").strip().lower()
    if not raw:
        return [active_idx % host_count]
    if raw in ("all", "*"):
        return list(range(host_count))
    picked = []
    seen = set()
    for tok in raw.replace(",", " ").split():
        if not tok.isdigit():
            return None
        num = int(tok)
        if not (1 <= num <= host_count):
            return None
        idx = num - 1
        if idx not in seen:
            seen.add(idx)
            picked.append(idx)
    return picked or None


def _prompt_attach(cfg, data_dir, h_addr, h_pass, active_idx=0):
    print(f"{BOLD}{CYAN}⚡ ATTACH BOINC PROJECT{RESET}\n")
    saved = cfg.get("saved_projects", [])
    if saved:
        print(f"{BOLD}{WHITE}Saved Project Keys:{RESET}")
        for idx, s in enumerate(saved, 1):
            print(f"  {CYAN}[s{idx}]{RESET} {s['name']} ({GRAY}{s['url']}{RESET})")
        print()

    directory = get_official_boinc_projects()
    if directory:
        print(f"{BOLD}{WHITE}Official BOINC Directory (or paste any custom URL):{RESET}")
        cols = 3
        for idx, p in enumerate(directory, 1):
            entry = f"{GRAY}{idx:>2}.{RESET} {p['name'][:28]:<28}"
            print(entry, end="\n" if idx % cols == 0 else "  ")
        if len(directory) % cols != 0:
            print()
        print()

    saved_hint = f"s1-s{len(saved)}, " if saved else ""
    dir_hint = f"1-{len(directory)}, " if directory else ""
    choice = input(f"{WHITE}Enter {saved_hint}{dir_hint}or full URL (blank to cancel): {RESET}").strip()
    if not choice:
        return "Cancelled"

    url = ""
    key = ""
    proj_name = ""

    low = choice.lower()
    if low.startswith("s") and low[1:].isdigit():
        num = int(low[1:])
        if 1 <= num <= len(saved):
            url = saved[num - 1]["url"]
            key = saved[num - 1]["key"]
            proj_name = saved[num - 1]["name"]
    elif choice.isdigit():
        num = int(choice)
        if 1 <= num <= len(directory):
            url = directory[num - 1]["url"]
            proj_name = directory[num - 1]["name"]
        elif 1 <= num <= len(saved):
            url = saved[num - 1]["url"]
            key = saved[num - 1]["key"]
            proj_name = saved[num - 1]["name"]
    else:
        url = choice
        proj_name = choice

    if not url:
        return "Invalid selection"

    hosts = list(cfg.get("hosts") or [{"name": "Localhost", "host": h_addr, "passwd": h_pass}])
    target_hosts = [hosts[active_idx % len(hosts)]]
    if len(hosts) > 1:
        print(f"\n{BOLD}{WHITE}Target Hosts:{RESET}")
        for h_i, h in enumerate(hosts, 1):
            cur_tag = f" {GREEN}[active]{RESET}" if (h_i - 1) == (active_idx % len(hosts)) else ""
            print(f"  {CYAN}[{h_i}]{RESET} {WHITE}{h.get('name') or h.get('host') or 'Localhost'}{RESET}{cur_tag}")
        t_choice = input(
            f"{WHITE}Attach to hosts ([Enter]=active, 'all', or e.g. 1,3): {RESET}"
        ).strip()
        picked = parse_host_selection(t_choice, len(hosts), active_idx=active_idx)
        if not picked:
            return "Invalid host selection"
        target_hosts = [hosts[i] for i in picked]

    def _print_multi_results(res):
        if len(target_hosts) > 1 and res.get("results"):
            print()
            for r in res["results"]:
                tag = f"{CYAN}SKIP{RESET}" if r["already"] else (f"{GREEN}OK  {RESET}" if r["ok"] else f"{RED}ERR {RESET}")
                print(f"  [{tag}] {r['name']}: {r['msg']}")
            input(f"\n{BOLD}{res['summary']}{RESET}\n{GRAY}Press Enter to return...{RESET}")

    def _maybe_save_key(auth_key):
        if not auth_key:
            return
        save_ans = input(f"{WHITE}Save account key to config.json for future hosts? [Y/n]: {RESET}").strip().lower()
        if save_ans in ("", "y", "yes"):
            updated = [s for s in saved if s.get("url") != url]
            updated.append({"name": proj_name, "url": url, "key": auth_key})
            cfg["saved_projects"] = updated
            config_manager.save_config(cfg)

    if key:
        res = boinc_actions.attach_project_multi(
            target_hosts, url, key, cwd=data_dir, project_name=proj_name
        )
        _print_multi_results(res)
        return res["summary"] if len(target_hosts) > 1 else (f"Attached {proj_name}" if res["fail_count"] == 0 else f"Err: {res['results'][0]['msg']}")

    print(f"\n{BOLD}{WHITE}Authentication for {CYAN}{proj_name}{RESET}:")
    print(f"  {CYAN}[1]{RESET} Sign In (Email & Password)")
    print(f"  {CYAN}[2]{RESET} Create New Account (Email & Password)")
    print(f"  {CYAN}[3]{RESET} Account Key (32-char Authenticator)")
    mode = input(f"\n{WHITE}Choose [1/2/3] (default 1, q to cancel): {RESET}").strip().lower()
    if mode == "q":
        return "Cancelled"

    if mode == "3":
        key = input(f"{WHITE}Account Key for {CYAN}{proj_name}{WHITE}: {RESET}").strip()
        if not key:
            return "Cancelled"
        res = boinc_actions.attach_project_multi(
            target_hosts, url, key, cwd=data_dir, project_name=proj_name
        )
        if res["ok_count"] > 0 or res["already_count"] > 0:
            _maybe_save_key(key)
        _print_multi_results(res)
        return res["summary"] if len(target_hosts) > 1 else (f"Attached {proj_name}" if res["fail_count"] == 0 else f"Err: {res['results'][0]['msg']}")

    if mode not in ("", "1", "2"):
        return "Invalid selection"

    is_create = mode == "2"
    last_email = str(cfg.get("last_attach_email") or "").strip()
    if last_email:
        email_in = input(f"{WHITE}Email address [{CYAN}{last_email}{WHITE}]: {RESET}").strip()
        email = email_in or last_email
    else:
        email = input(f"{WHITE}Email address: {RESET}").strip()
    if not email:
        return "Cancelled"
    pw = getpass.getpass("Password: ")
    if not pw:
        return "Cancelled"
    uname = input(f"{WHITE}Username (blank = email prefix): {RESET}").strip() if is_create else ""

    print(f"\n{GRAY}{'Creating account & attaching' if is_create else 'Signing in & attaching'} ({len(target_hosts)} host(s))...{RESET}")
    ok, msg, auth_key, res = boinc_actions.attach_with_credentials_multi(
        target_hosts,
        url,
        email,
        pw,
        create=is_create,
        user_name=uname,
        project_name=proj_name,
        cwd=data_dir,
    )
    if not auth_key:
        print(f"  {RED}Attach failed: {msg}{RESET}")
        input(f"\n{CYAN}Press Enter to return...{RESET}")
        return f"Err: {msg}"

    if cfg.get("last_attach_email") != email:
        cfg["last_attach_email"] = email
        config_manager.save_config(cfg)
    _maybe_save_key(auth_key)
    _print_multi_results(res)
    if len(target_hosts) > 1:
        return res["summary"]
    return f"Attached {proj_name}" if ok else f"Err: {msg}"

def _prompt_abort_task(task, data_dir, h_addr, h_pass):
    print(f"{BOLD}{RED}✕ ABORT WORKUNIT{RESET}\n")
    confirm = input(f"{YELLOW}Abort task '{task['name']}'? Progress will be lost [y/N]: {RESET}").strip().lower()
    if confirm not in ("y", "yes"):
        return "Cancelled"
    ok, msg = boinc_actions.task_action(task["project_url"], task["name"], "abort", cwd=data_dir, host=h_addr, passwd=h_pass)
    return f"Aborted {task['name'][:28]}" if ok else f"Err: {msg}"


def _prompt_abort_tasks_batch(tasks, data_dir, h_addr, h_pass):
    items = list(tasks or [])
    if not items:
        return "No tasks marked"
    print(f"{BOLD}{RED}✕ ABORT {len(items)} MARKED WORKUNIT(S){RESET}\n")
    for t in items[:8]:
        h_pfx = f"[{t['host_name']}] " if t.get("host_name") else ""
        print(f"  {GRAY}•{RESET} {WHITE}{h_pfx}{t['name']}{RESET}")
    if len(items) > 8:
        print(f"  {GRAY}... and {len(items) - 8} more{RESET}")
    confirm = input(f"\n{YELLOW}Abort all {len(items)} marked task(s)? Progress will be lost [y/N]: {RESET}").strip().lower()
    if confirm not in ("y", "yes"):
        return "Cancelled"
    grouped = {}
    for t in items:
        ta = t["host_addr"] if "host_addr" in t else h_addr
        tp = t["host_passwd"] if "host_passwd" in t else h_pass
        grouped.setdefault((ta, tp), []).append(t)
    tot_ok = 0
    tot_fail = 0
    last_summary = ""
    for (ta, tp), h_items in grouped.items():
        ok_c, fail_c, summary = boinc_actions.batch_task_action(
            h_items, "abort", cwd=data_dir, host=ta, passwd=tp
        )
        tot_ok += ok_c
        tot_fail += fail_c
        last_summary = summary
    return last_summary if len(grouped) == 1 else f"Abort: {tot_ok} OK, {tot_fail} failed across {len(grouped)} host(s)"

def _prompt_abort_transfer(ft, data_dir, h_addr, h_pass):
    print(f"{BOLD}{RED}✕ ABORT FILE TRANSFER{RESET}\n")
    confirm = input(
        f"{YELLOW}Abort {ft['direction'].lower()} '{ft['name']}' ({ft['size_mb']:.1f} MB)? [y/N]: {RESET}"
    ).strip().lower()
    if confirm not in ("y", "yes"):
        return "Cancelled"
    ok, msg = boinc_actions.abort_transfer(ft["project_url"], ft["name"], cwd=data_dir, host=h_addr, passwd=h_pass)
    return f"Aborted {ft['name'][:28]}" if ok else f"Err: {msg}"


def _prompt_shutdown_client(active_host, data_dir):
    host_label = active_host.get("name") or active_host.get("host") or "Localhost"
    print(f"{BOLD}{RED}⏻ SHUT DOWN CONNECTED BOINC CLIENT{RESET}\n")
    print(f"  {WHITE}Target host: {BOLD}{CYAN}{host_label}{RESET}")
    print(f"  {GRAY}Running tasks will checkpoint/exit and the host will disconnect until BOINC restarts.{RESET}\n")
    confirm = input(f"{YELLOW}Shut down BOINC daemon on '{host_label}'? [y/N]: {RESET}").strip().lower()
    if confirm not in ("y", "yes"):
        return "Cancelled"
    ok, msg = boinc_actions.quit_client(
        cwd=data_dir, host=active_host.get("host"), passwd=active_host.get("passwd")
    )
    return f"Shutting down BOINC on {host_label}" if ok else f"Err: {msg}"

def _prompt_detach(projects, data_dir, h_addr, h_pass):
    if not projects:
        return "No projects to detach"
    print(f"{BOLD}{RED}✕ DETACH BOINC PROJECT{RESET}\n")
    for idx, p in enumerate(projects, 1):
        print(f"  {CYAN}[{idx}]{RESET} {p['name']} ({GRAY}{p['url']}{RESET})")
    print()

    choice = input(f"{WHITE}Select project #[1-{len(projects)}] to detach (blank to cancel): {RESET}").strip()
    if not choice or not choice.isdigit():
        return "Cancelled"
    num = int(choice)
    if not (1 <= num <= len(projects)):
        return "Invalid selection"

    target = projects[num - 1]
    confirm = input(f"{YELLOW}Confirm detach '{target['name']}'? All unfinished workunits will abort [y/N]: {RESET}").strip().lower()
    if confirm not in ("y", "yes"):
        return "Cancelled"

    ok, msg = boinc_actions.project_action(target["url"], "detach", cwd=data_dir, host=h_addr, passwd=h_pass)
    return f"Detached {target['name']}" if ok else f"Err: {msg}"

def _prompt_ssh_cli(host_cfg):
    bastion_only = bool(host_cfg.get("ssh_jump")) and not bool(host_cfg.get("ssh_enabled", True))
    if bastion_only:
        j_user, j_host, j_port = ssh_tunnel.parse_jump_spec(host_cfg.get("ssh_jump"))
        host = j_host
        user = j_user or host_cfg.get("ssh_user") or ""
        port = int(j_port or host_cfg.get("ssh_port") or 22)
    else:
        host = ssh_telemetry.strip_host_port(host_cfg.get("host") or "")
        user = host_cfg.get("ssh_user") or ""
        port = int(host_cfg.get("ssh_port") or 22)
    target = f"{user}@{host}" if user else host
    print(f"{BOLD}{CYAN}🔑 SSH AUTHENTICATION REQUIRED{RESET}\n")
    sec = getpass.getpass(f"{WHITE}Password or key passphrase for {CYAN}{target}{WHITE} (blank to skip): {RESET}")
    if sec:
        ssh_telemetry.set_session_secret(host, user, port, sec)
        return f"Authenticating SSH to {target}..."
    return "SSH telemetry skipped"

def _prompt_fleet_bulk(hosts, data_dir, fleet_rows, custom_prefixes=None, selected_indices=None):
    print(f"{BOLD}{CYAN}⚡ FLEET BULK ACTIONS{RESET}\n")
    if not fleet_rows:
        print(f"{GRAY}Polling configured hosts...{RESET}")
        fleet_rows = fleet_poller.poll_fleet(hosts, data_dir=data_dir, custom_prefixes=custom_prefixes)
    sel_set = set(selected_indices or ())
    if sel_set:
        online = [r for r in fleet_rows if r["online"] and r["idx"] in sel_set]
        if not online:
            input(f"{YELLOW}No online hosts among marked hosts. Press Enter to return...{RESET}")
            return "No marked online hosts"
    else:
        online = [r for r in fleet_rows if r["online"]]
        if not online:
            input(f"{YELLOW}No online hosts available. Press Enter to return...{RESET}")
            return "No online hosts"

    online_names = ", ".join(r["name"] for r in online)
    scope_lbl = "Target marked online hosts" if sel_set else "Target online hosts"
    print(f"{WHITE}{scope_lbl} ({len(online)}/{len(fleet_rows)}):{RESET} {GREEN}{online_names}{RESET}\n")
    print(f"  {CYAN}[1]{RESET} Update all projects")
    print(f"  {CYAN}[2]{RESET} Retry all file transfers (+ network retry)")
    print(f"  {CYAN}[3]{RESET} Set CPU mode (auto / always / never)")
    print(f"  {CYAN}[4]{RESET} Set GPU mode (auto / always / never)")
    print(f"  {CYAN}[5]{RESET} Set Network mode (auto / always / never)")
    print()

    choice = input(f"{WHITE}Select action [1-5] (blank to cancel): {RESET}").strip()
    action_map = {
        "1": "update_projects",
        "2": "retry_transfers",
        "3": "set_cpu_mode",
        "4": "set_gpu_mode",
        "5": "set_net_mode",
    }
    action = action_map.get(choice)
    if not action:
        return "Cancelled"

    mode = None
    if action.startswith("set_"):
        m_choice = input(f"{WHITE}Mode ([1] auto, [2] always, [3] never): {RESET}").strip().lower()
        mode_map = {"1": "auto", "2": "always", "3": "never", "auto": "auto", "always": "always", "never": "never"}
        mode = mode_map.get(m_choice)
        if not mode:
            return "Cancelled"

    print(f"\n{GRAY}Running action across {len(online)} host(s)...{RESET}")
    online_indices = {r["idx"] for r in online}
    res = fleet_poller.bulk_fleet_action(
        hosts, action, mode=mode, data_dir=data_dir, online_indices=online_indices
    )
    print()
    for r in res["results"]:
        tag = f"{GREEN}OK {RESET}" if r["ok"] else f"{RED}ERR{RESET}"
        print(f"  [{tag}] {r['name']}: {r['msg']}")
    print()
    input(f"{BOLD}{res['summary']}{RESET}\n{GRAY}Press Enter to return...{RESET}")
    return res["summary"]

def main():
    enable_windows_vt_mode()
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        from core.version import APP_NAME, APP_VERSION
        sys.stdout.write(
            f"{APP_NAME} (Terminal TUI) v{APP_VERSION}\n\n"
            "Usage: boinc-watch [--demo] [-V|--version] [-h|--help]\n\n"
            "Options:\n"
            "  --demo        Run offline with synthetic demo fleet data (no network/RPC)\n"
            "  --smoke-test  Render one offline demo frame and exit (for packaging checks)\n"
            "  -V, --version Show version and exit\n"
            "  -h, --help    Show this help message and exit\n"
        )
        return 0

    if any(a in ("-V", "--version") for a in sys.argv[1:]):
        from core.version import APP_NAME, APP_VERSION
        sys.stdout.write(f"{APP_NAME} (Terminal TUI) {APP_VERSION}\n")
        return 0

    if "--smoke-test" in sys.argv[1:]:
        from core import demo_data
        demo_data.enable_demo_mode()
        cfg = config_manager.load_config()
        hosts = cfg.get("hosts") or [{"name": "Localhost", "host": None, "passwd": None}]
        active = hosts[0]
        tasks, projects, err = boinc_rpc.get_state_bundle(host=active.get("host"))
        cc_st = boinc_rpc.get_cc_status(host=active.get("host"))
        hw = sys_info.get_system_snapshot(active.get("host"))
        frame = build_dashboard(tasks, projects, [], [], hw, cc_st, active, 0, len(hosts), 0, cfg, err)
        sys.stdout.write(frame + "\n")
        sys.stdout.flush()
        return 0

    if "--demo" in sys.argv[1:]:
        from core import demo_data
        demo_data.enable_demo_mode()

    data_dir = boinc_rpc.find_data_dir()
    host_idx = 0
    active_tab = 0
    selected_row = 0
    scroll_offset = 0
    log_filter_idx = 0
    log_query = ""
    task_filter_idx = 0
    task_query = ""
    marked_tasks = set()
    marked_fleet_hosts = set()
    all_hosts_tasks = False
    all_hosts_transfers = False
    all_hosts_log = False
    history_status_idx = 0
    history_query = ""
    history_all_hosts = True
    history_sort = ("completed", True)
    rules_engine = RulesEngine()
    fleet_sort = ("default", False)
    task_sorts = {0: ("default", False), 1: ("default", False)}
    tab_sort_cols = {
        0: ("default", "app", "name", "progress", "elapsed", "cpu", "remaining", "deadline"),
        1: ("default", "host", "app", "name", "state", "progress", "remaining", "deadline"),
    }
    notice = ""
    prompted_ssh_hosts = set()
    cached_notices = {}
    last_notice_poll = {}
    update_state = {"result": None, "saved_patch": False}
    hw_lock = threading.Lock()
    hw_cache = {}
    hw_inflight = set()
    hist_lock = threading.Lock()
    hist_state = {"inflight": False, "last_sweep": 0.0}
    last_old_results_poll = {}
    last_seen_task_keys = {}
    first_frame = True

    def _trigger_history_sweep(hosts_snap, cfg_snap, min_interval=30.0):
        if not hosts_snap or not cfg_snap.get("history_enabled", True):
            return
        now_m = time.monotonic()
        with hist_lock:
            if hist_state["inflight"]:
                return
            if min_interval > 0.0 and (now_m - hist_state["last_sweep"]) < min_interval:
                return
            hist_state["inflight"] = True
            hist_state["last_sweep"] = now_m
        h_list = [dict(h) for h in hosts_snap]
        c_pfx = cfg_snap.get("custom_prefixes")
        h_days = cfg_snap.get("history_retention_days", task_history.DEFAULT_RETENTION_DAYS)
        h_max = cfg_snap.get("history_max_entries", task_history.DEFAULT_MAX_ENTRIES)

        def _hist_worker():
            try:
                fleet_poller.poll_fleet_history(
                    h_list,
                    data_dir=data_dir,
                    custom_prefixes=c_pfx,
                    retention_days=h_days,
                    max_entries=h_max,
                )
            except Exception:
                pass
            finally:
                with hist_lock:
                    hist_state["inflight"] = False

        threading.Thread(target=_hist_worker, name="boinc-watch-history", daemon=True).start()

    def _trigger_hw_poll(host_cfg):
        hk = host_cfg.get("host") or "localhost"
        with hw_lock:
            if hk in hw_inflight:
                return
            hw_inflight.add(hk)
        snap_cfg = dict(host_cfg)

        def _hw_worker():
            try:
                res = sys_info.get_system_snapshot(snap_cfg)
            except Exception:
                res = None
            with hw_lock:
                hw_cache[hk] = res
                hw_inflight.discard(hk)

        threading.Thread(target=_hw_worker, name="boinc-watch-hw", daemon=True).start()

    cfg = config_manager.load_config()
    try:
        st_cfg = os.stat(config_manager.CONFIG_PATH)
        cfg_sig = (st_cfg.st_mtime_ns, st_cfg.st_size)
    except OSError:
        cfg_sig = None

    if cfg.get("check_updates", True):
        def _bg_update_check(cfg_snap):
            update_state["result"] = update_check.check_for_update(cfg_snap, force=False)

        threading.Thread(target=_bg_update_check, args=(dict(cfg),), daemon=True).start()

    sys_info.get_cpu_usage()

    fd = sys.stdin.fileno() if sys.stdin.isatty() else None
    old_settings = (
        termios.tcgetattr(fd) if (fd is not None and termios is not None) else None
    )

    sys.stdout.write("\033[?25l\033[?1000h\033[?1006h")
    try:
        if fd is not None and tty is not None:
            tty.setcbreak(fd)

        while True:
            try:
                st_now = os.stat(config_manager.CONFIG_PATH)
                cur_sig = (st_now.st_mtime_ns, st_now.st_size)
            except OSError:
                cur_sig = None
            if cur_sig != cfg_sig:
                cfg = config_manager.load_config()
                cfg_sig = cur_sig
            upd_res = update_state["result"]
            if upd_res and upd_res.get("config_changed") and not update_state["saved_patch"]:
                update_state["saved_patch"] = True
                if upd_res.get("cache_patch"):
                    cfg.update(upd_res["cache_patch"])
                    config_manager.save_config(cfg)
            hosts = cfg.get("hosts") or [{"name": "Localhost", "host": None, "passwd": None}]
            host_idx = host_idx % len(hosts)

            active = hosts[host_idx]
            h_addr = active.get("host")
            h_pass = active.get("passwd")
            boinc_rpc.set_rpc_timeout(cfg.get("rpc_timeout_seconds", 4.0))
            custom_pfx = cfg.get("custom_prefixes")
            msg_limit = max(int(cfg.get("message_count", 6)), 60)

            h_key = h_addr or "localhost"
            if active.get("ssh_enabled", True):
                _trigger_hw_poll(active)

            all_tasks, projects, err = boinc_rpc.get_state_bundle(
                cwd=data_dir, host=h_addr, passwd=h_pass, custom_prefixes=custom_pfx
            )
            hist_enabled = bool(cfg.get("history_enabled", True))
            hist_days = cfg.get("history_retention_days", 30)
            hist_max = cfg.get("history_max_entries", 5000)
            if not err and all_tasks is not None:
                task_history.record_poll(
                    active.get("name") or h_addr or "Localhost",
                    h_addr,
                    all_tasks,
                    enabled=hist_enabled,
                    retention_days=hist_days,
                    max_entries=hist_max,
                )
                cur_tkeys = {
                    ((t.get("project_url") or "").rstrip("/"), t.get("name") or "")
                    for t in all_tasks
                }
                prev_tkeys = last_seen_task_keys.get(h_key)
                vanished_any = bool(prev_tkeys and (prev_tkeys - cur_tkeys))
                last_seen_task_keys[h_key] = cur_tkeys
                now_h_mono = time.monotonic()
                if hist_enabled and (
                    h_key not in last_old_results_poll
                    or vanished_any
                    or active_tab == 3
                    or (now_h_mono - last_old_results_poll.get(h_key, 0.0)) >= 20.0
                ):
                    old_res = boinc_rpc.get_old_results(
                        cwd=data_dir,
                        host=h_addr,
                        passwd=h_pass,
                        projects=projects,
                        custom_prefixes=custom_pfx,
                    )
                    last_old_results_poll[h_key] = now_h_mono
                    if old_res:
                        task_history.record_old_results(
                            active.get("name") or h_addr or "Localhost",
                            h_addr,
                            old_res,
                            enabled=hist_enabled,
                            retention_days=hist_days,
                            max_entries=hist_max,
                        )
            if not first_frame:
                _trigger_history_sweep(hosts, cfg, min_interval=8.0 if active_tab == 3 else 30.0)
            cc_status = (
                boinc_rpc.get_cc_status(cwd=data_dir, host=h_addr, passwd=h_pass)
                if not err
                else {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"}
            )
            if len(hosts) <= 1:
                all_hosts_tasks = False
                all_hosts_transfers = False
                all_hosts_log = False
            if active_tab == 2:
                if all_hosts_transfers and len(hosts) > 1:
                    transfers, _x_on, _x_tot = fleet_poller.poll_fleet_transfers(hosts, data_dir=data_dir)
                elif not err:
                    transfers = boinc_rpc.get_file_transfers(cwd=data_dir, host=h_addr, passwd=h_pass)
                else:
                    transfers = []
            else:
                transfers = []
            if all_hosts_log and len(hosts) > 1:
                messages = fleet_poller.poll_fleet_messages(
                    hosts, data_dir=data_dir, limit=max(msg_limit, 100)
                )
            else:
                messages = (
                    boinc_rpc.get_messages(cwd=data_dir, host=h_addr, passwd=h_pass, limit=msg_limit)
                    if not err
                    else []
                )
            now_mono = time.monotonic()
            if not err and not first_frame and (now_mono - last_notice_poll.get(h_key, 0.0)) >= 30.0:
                notices, n_err = boinc_rpc.get_notices(cwd=data_dir, host=h_addr, passwd=h_pass)
                if not n_err and notices is not None:
                    cached_notices[h_key] = notices
                last_notice_poll[h_key] = now_mono
            first_frame = False
            unread_notices = boinc_rpc.get_unread_notice_count(h_addr, cached_notices.get(h_key, []))
            if active.get("ssh_enabled", True):
                with hw_lock:
                    has_hw = h_key in hw_cache
                    hw = hw_cache.get(h_key)
                if not has_hw:
                    hw = {"ssh_error": "Sampling hardware telemetry..."}
            else:
                hw = None

            rule_events = rules_engine.evaluate_host(
                cfg.get("automation_rules", []),
                bool(cfg.get("automation_enabled", True)),
                active,
                tasks=all_tasks if not err else None,
                hw=hw if isinstance(hw, dict) and not hw.get("ssh_error") else None,
                online=not bool(err),
                error_msg=err,
                data_dir=data_dir,
            )
            if rule_events and not notice:
                last_ev = rule_events[-1]
                notice = f"Rule: {last_ev['rule_name']} — {last_ev['detail']}"

            fleet_rows = (
                fleet_poller.poll_fleet(
                    hosts,
                    data_dir=data_dir,
                    custom_prefixes=cfg.get("custom_prefixes"),
                    history_cfg=cfg,
                )
                if active_tab == 4
                else None
            )
            if fleet_rows is not None:
                valid_fids = {r["idx"] for r in fleet_rows}
                marked_fleet_hosts.intersection_update(valid_fids)
            if all_hosts_tasks and active_tab == 1 and len(hosts) > 1:
                disp_all_tasks, _on_c, _tot_c = fleet_poller.poll_fleet_tasks(
                    hosts, data_dir=data_dir, custom_prefixes=custom_pfx
                )
                if disp_all_tasks:
                    task_history.record_fleet_tasks(
                        disp_all_tasks,
                        enabled=hist_enabled,
                        retention_days=hist_days,
                        max_entries=hist_max,
                    )
            else:
                disp_all_tasks = all_tasks or []

            all_history = (
                task_history.get_history(retention_days=hist_days, max_entries=hist_max)
                if active_tab == 3
                else []
            )
            hs_mode = task_history.HISTORY_STATUS_FILTERS[history_status_idx]
            h_scope = "all" if (history_all_hosts or len(hosts) <= 1) else (active.get("name") or h_addr or "Localhost")
            filtered_history = (
                task_history.filter_and_sort_history(
                    all_history,
                    host_filter=h_scope,
                    status_filter=hs_mode,
                    query=history_query,
                    sort_key=history_sort[0],
                    sort_desc=history_sort[1],
                )
                if active_tab == 3
                else []
            )

            def _tkey(t):
                if all_hosts_tasks and active_tab == 1:
                    return (t.get("host_idx", 0), t.get("project_url", ""), t.get("name", ""))
                return (t.get("project_url", ""), t.get("name", ""))

            running_tasks = [t for t in (all_tasks or []) if t["state_key"] == "running"]
            valid_task_keys = {_tkey(t) for t in disp_all_tasks}
            marked_tasks.intersection_update(valid_task_keys)
            tf_mode = boinc_rpc.TASK_FILTER_MODES[task_filter_idx]
            ts_mode, ts_desc = task_sorts.get(active_tab, ("default", False))
            if active_tab == 0:
                tab_items = boinc_rpc.filter_and_sort_tasks(running_tasks, "all", ts_mode, ts_desc)
            elif active_tab == 1:
                tab_items = boinc_rpc.filter_and_sort_tasks(disp_all_tasks, tf_mode, ts_mode, ts_desc, query=task_query)
            elif active_tab == 2:
                tab_items = transfers
            elif active_tab == 3:
                tab_items = filtered_history
            else:
                tab_items = fleet_poller.sort_fleet_rows(fleet_rows or [], fleet_sort[0], fleet_sort[1])

            term_rows = shutil.get_terminal_size((120, 36)).lines
            window_size = max(8, min(30, term_rows - 20)) if active_tab in (0, 1, 2, 3) else None
            if window_size is not None:
                _, _, selected_row, scroll_offset = compute_scroll_window(
                    len(tab_items), selected_row, window_size, scroll_offset
                )
            else:
                selected_row = max(0, min(selected_row, len(tab_items) - 1)) if tab_items else 0
                scroll_offset = 0

            sys.stdout.write("\033[2J\033[H")
            print(
                build_dashboard(
                    disp_all_tasks if (active_tab == 1 and all_hosts_tasks) else all_tasks,
                    projects, transfers, messages, hw, cc_status,
                    active, host_idx, len(hosts), active_tab, cfg, err, notice,
                    selected_row, fleet_rows, scroll_offset=scroll_offset, window_size=window_size,
                    log_filter=boinc_rpc.LOG_FILTER_MODES[log_filter_idx],
                    log_query=log_query,
                    task_filter=tf_mode,
                    task_query=task_query,
                    marked_tasks=marked_tasks,
                    task_sort=ts_mode,
                    task_sort_desc=ts_desc,
                    unread_notices=unread_notices,
                    update_info=update_state["result"],
                    marked_fleet_hosts=marked_fleet_hosts,
                    fleet_sort=fleet_sort[0],
                    fleet_sort_desc=fleet_sort[1],
                    all_hosts_tasks=(all_hosts_tasks and len(hosts) > 1),
                    all_hosts_log=(all_hosts_log and len(hosts) > 1),
                    all_hosts_transfers=(all_hosts_transfers and len(hosts) > 1),
                    history_entries=all_history,
                    history_status_filter=hs_mode,
                    history_query=history_query,
                    history_all_hosts=history_all_hosts,
                    history_sort=history_sort[0],
                    history_sort_desc=history_sort[1],
                )
            )
            sys.stdout.flush()
            notice = ""

            if isinstance(hw, dict) and hw.get("ssh_error") == "auth_required":
                h_key = (ssh_telemetry.strip_host_port(active.get("host")), active.get("ssh_user"), active.get("ssh_port", 22))
                if h_key not in prompted_ssh_hosts:
                    prompted_ssh_hosts.add(h_key)
                    notice = _cooked_input(fd, old_settings, lambda: _prompt_ssh_cli(active))
                    continue
            if err and active.get("ssh_tunnel") and "ssh authentication required" in str(err).lower():
                t_key = (ssh_telemetry.strip_host_port(active.get("host")), active.get("ssh_user"), active.get("ssh_port", 22), active.get("ssh_jump"))
                if t_key not in prompted_ssh_hosts:
                    prompted_ssh_hosts.add(t_key)
                    notice = _cooked_input(fd, old_settings, lambda: _prompt_ssh_cli(active))
                    continue

            action = read_input(cfg.get("refresh_seconds", 2))
            if action == "QUIT":
                break
            elif action == "PREV_HOST" and len(hosts) > 1:
                host_idx = (host_idx - 1) % len(hosts)
                selected_row = 0
                scroll_offset = 0
                marked_tasks.clear()
                prompted_ssh_hosts.clear()
            elif action == "NEXT_HOST" and len(hosts) > 1:
                host_idx = (host_idx + 1) % len(hosts)
                selected_row = 0
                scroll_offset = 0
                marked_tasks.clear()
                prompted_ssh_hosts.clear()
            elif action == "SELECT_HOST" and len(hosts) > 1:
                new_idx, notice = _cooked_input(fd, old_settings, lambda: prompt_select_host(hosts, host_idx))
                if new_idx != host_idx:
                    host_idx = new_idx
                    selected_row = 0
                    scroll_offset = 0
                    marked_tasks.clear()
                    prompted_ssh_hosts.clear()
            elif action == "NEXT_TAB":
                active_tab = (active_tab + 1) % len(TABS)
                selected_row = 0
                scroll_offset = 0
            elif action and action.startswith("TAB_"):
                active_tab = int(action.split("_")[1])
                selected_row = 0
                scroll_offset = 0
            elif action and action.startswith("SEL_"):
                selected_row = int(action.split("_")[1])
            elif action and action.startswith("PROJ_SEL_") and projects and not err:
                p_idx = int(action.split("_")[2])
                notice = _cooked_input(
                    fd,
                    old_settings,
                    lambda: prompt_project_properties(projects, data_dir=data_dir, host=h_addr, passwd=h_pass, selected_idx=p_idx),
                )
            elif action == "ROW_UP" and tab_items:
                selected_row = (selected_row - 1) % len(tab_items)
            elif action == "ROW_DOWN" and tab_items:
                selected_row = (selected_row + 1) % len(tab_items)
            elif action == "PAGE_UP" and tab_items:
                step = window_size or 10
                selected_row = max(0, selected_row - step)
            elif action == "PAGE_DOWN" and tab_items:
                step = window_size or 10
                selected_row = min(len(tab_items) - 1, selected_row + step)
            elif action == "TASK_SEARCH" and active_tab == 1:
                task_query = _cooked_input(fd, old_settings, lambda: prompt_task_search(task_query))
                selected_row = 0
                scroll_offset = 0
                notice = f"Task search: '{task_query}'" if task_query else "Task search cleared"
            elif action == "TASK_SEARCH" and active_tab == 3:
                history_query = _cooked_input(fd, old_settings, lambda: prompt_history_search(history_query))
                selected_row = 0
                scroll_offset = 0
                notice = f"History search: '{history_query}'" if history_query else "History search cleared"
            elif action == "TOGGLE_ALL_HOSTS_TRANSFERS" and len(hosts) > 1:
                all_hosts_transfers = not all_hosts_transfers
                active_tab = 2
                selected_row = 0
                scroll_offset = 0
                notice = "File Transfers: All Computers" if all_hosts_transfers else "File Transfers: Active Host"
            elif action == "TOGGLE_ALL_HOSTS_TASKS" and len(hosts) > 1:
                if active_tab == 2:
                    all_hosts_transfers = not all_hosts_transfers
                    selected_row = 0
                    scroll_offset = 0
                    notice = "File Transfers: All Computers" if all_hosts_transfers else "File Transfers: Active Host"
                elif active_tab == 3:
                    history_all_hosts = not history_all_hosts
                    selected_row = 0
                    scroll_offset = 0
                    notice = "History: All Hosts" if history_all_hosts else f"History: {active.get('name') or 'Active Host'}"
                else:
                    all_hosts_tasks = not all_hosts_tasks
                    if all_hosts_tasks:
                        active_tab = 1
                    selected_row = 0
                    scroll_offset = 0
                    marked_tasks.clear()
                    notice = "All Tasks: All Computers" if all_hosts_tasks else "All Tasks: Active Host"
            elif action == "TOGGLE_ALL_HOSTS_LOG" and len(hosts) > 1:
                all_hosts_log = not all_hosts_log
                notice = "Event Log: All Hosts" if all_hosts_log else "Event Log: Active Host"
            elif action == "TASK_MARK_TOGGLE" and active_tab == 1 and tab_items:
                item = tab_items[selected_row]
                t_key = _tkey(item)
                if t_key in marked_tasks:
                    marked_tasks.remove(t_key)
                else:
                    marked_tasks.add(t_key)
                if selected_row + 1 < len(tab_items):
                    selected_row += 1
            elif action == "TASK_MARK_ALL" and active_tab == 1 and tab_items:
                if marked_tasks:
                    marked_tasks.clear()
                    notice = "Cleared task marks"
                else:
                    for it in tab_items:
                        marked_tasks.add(_tkey(it))
                    notice = f"Marked {len(marked_tasks)} task(s)"
            elif action == "TASK_MARK_TOGGLE" and active_tab == 4 and tab_items:
                h_id = tab_items[selected_row]["idx"]
                if h_id in marked_fleet_hosts:
                    marked_fleet_hosts.remove(h_id)
                else:
                    marked_fleet_hosts.add(h_id)
                if selected_row + 1 < len(tab_items):
                    selected_row += 1
            elif action == "TASK_MARK_ALL" and active_tab == 4 and tab_items:
                if marked_fleet_hosts:
                    marked_fleet_hosts.clear()
                    notice = "Cleared fleet host marks"
                else:
                    for it in tab_items:
                        marked_fleet_hosts.add(it["idx"])
                    notice = f"Marked {len(marked_fleet_hosts)} host(s)"
            elif action == "TASK_BATCH_RESUME" and active_tab == 1 and marked_tasks and (not err or all_hosts_tasks):
                chosen = [t for t in disp_all_tasks if _tkey(t) in marked_tasks]
                grouped = {}
                for t in chosen:
                    ta = t["host_addr"] if "host_addr" in t else h_addr
                    tp = t["host_passwd"] if "host_passwd" in t else h_pass
                    grouped.setdefault((ta, tp), []).append(t)
                tot_ok = tot_fail = 0
                last_msg = ""
                for (ta, tp), h_items in grouped.items():
                    ok_c, fail_c, last_msg = boinc_actions.batch_task_action(
                        h_items, "resume", cwd=data_dir, host=ta, passwd=tp
                    )
                    tot_ok += ok_c
                    tot_fail += fail_c
                notice = last_msg if len(grouped) == 1 else f"Resume: {tot_ok} OK, {tot_fail} failed across {len(grouped)} host(s)"
                marked_tasks.clear()
            elif action == "ROW_TOGGLE" and tab_items and (not err or (active_tab == 1 and all_hosts_tasks) or (active_tab == 2 and all_hosts_transfers) or active_tab == 4):
                item = tab_items[selected_row]
                if active_tab == 1 and marked_tasks:
                    chosen = [t for t in disp_all_tasks if _tkey(t) in marked_tasks]
                    batch_act = "resume" if chosen and all(t.get("suspended") for t in chosen) else "suspend"
                    grouped = {}
                    for t in chosen:
                        ta = t["host_addr"] if "host_addr" in t else h_addr
                        tp = t["host_passwd"] if "host_passwd" in t else h_pass
                        grouped.setdefault((ta, tp), []).append(t)
                    tot_ok = tot_fail = 0
                    last_msg = ""
                    for (ta, tp), h_items in grouped.items():
                        ok_c, fail_c, last_msg = boinc_actions.batch_task_action(
                            h_items, batch_act, cwd=data_dir, host=ta, passwd=tp
                        )
                        tot_ok += ok_c
                        tot_fail += fail_c
                    notice = last_msg if len(grouped) == 1 else f"{batch_act.title()}: {tot_ok} OK, {tot_fail} failed across {len(grouped)} host(s)"
                    marked_tasks.clear()
                elif active_tab in (0, 1):
                    act = "resume" if item.get("suspended") else "suspend"
                    ta = item["host_addr"] if "host_addr" in item else h_addr
                    tp = item["host_passwd"] if "host_passwd" in item else h_pass
                    ok, msg = boinc_actions.task_action(item["project_url"], item["name"], act, cwd=data_dir, host=ta, passwd=tp)
                    notice = f"{act.title()}d {item['name'][:24]}" if ok else f"Err: {msg}"
                elif active_tab == 2:
                    ta = item["host_addr"] if "host_addr" in item else h_addr
                    tp = item["host_passwd"] if "host_passwd" in item else h_pass
                    ok, msg = boinc_actions.retry_transfer(item["project_url"], item["name"], cwd=data_dir, host=ta, passwd=tp)
                    notice = f"Retried {item['name'][:24]}" if ok else f"Err: {msg}"
                elif active_tab == 4:
                    host_idx = item["idx"]
                    active_tab = 0
                    selected_row = 0
                    marked_tasks.clear()
                    prompted_ssh_hosts.clear()
            elif action == "ROW_ABORT" and tab_items and active_tab in (0, 1) and (not err or (active_tab == 1 and all_hosts_tasks)):
                if active_tab == 1 and marked_tasks:
                    chosen = [t for t in disp_all_tasks if _tkey(t) in marked_tasks]
                    notice = _cooked_input(fd, old_settings, lambda: _prompt_abort_tasks_batch(chosen, data_dir, h_addr, h_pass))
                    if notice != "Cancelled":
                        marked_tasks.clear()
                else:
                    item = tab_items[selected_row]
                    ta = item["host_addr"] if "host_addr" in item else h_addr
                    tp = item["host_passwd"] if "host_passwd" in item else h_pass
                    notice = _cooked_input(fd, old_settings, lambda: _prompt_abort_task(item, data_dir, ta, tp))
            elif action == "ROW_ABORT" and tab_items and active_tab == 2 and (not err or all_hosts_transfers):
                item = tab_items[selected_row]
                ta = item["host_addr"] if "host_addr" in item else h_addr
                tp = item["host_passwd"] if "host_passwd" in item else h_pass
                notice = _cooked_input(fd, old_settings, lambda: _prompt_abort_transfer(item, data_dir, ta, tp))
            elif action == "ROW_PROPS" and tab_items and active_tab in (0, 1) and (not err or (active_tab == 1 and all_hosts_tasks)):
                item = tab_items[selected_row]
                notice = _cooked_input(fd, old_settings, lambda: show_task_properties(item))
            elif action == "ROW_PROPS" and tab_items and active_tab == 4:
                host_idx = tab_items[selected_row]["idx"]
                active_tab = 0
                selected_row = 0
                prompted_ssh_hosts.clear()
            elif action == "ROW_PROPS" and tab_items and active_tab == 3:
                item = tab_items[selected_row]
                notice = _cooked_input(fd, old_settings, lambda: show_history_properties(item))
            elif action in ("HISTORY_CLEAR", "ROW_ABORT") and active_tab == 3:
                clear_scope = None if (history_all_hosts or len(hosts) <= 1) else (active.get("name") or h_addr or "Localhost")
                notice = _cooked_input(
                    fd,
                    old_settings,
                    lambda: prompt_clear_history(len(all_history), host_scope=clear_scope),
                )
                selected_row = 0
                scroll_offset = 0
            elif action == "HISTORY_EXPORT" or (action == "LOG_EXPORT" and active_tab == 3):
                has_hf = (hs_mode != "all") or bool(history_query) or (not history_all_hosts and len(hosts) > 1)
                notice = _cooked_input(
                    fd,
                    old_settings,
                    lambda: prompt_history_export(filtered_history, all_history, has_filter=has_hf),
                )
            elif action == "HOST_PROPS" and not err:
                notice = _cooked_input(fd, old_settings, lambda: show_host_properties(active, data_dir))
            elif action == "DISK_USAGE" and not err:
                notice = _cooked_input(fd, old_settings, lambda: show_disk_usage(active, data_dir, projects))
            elif action == "STATISTICS" and not err:
                notice = _cooked_input(fd, old_settings, lambda: show_statistics(active, data_dir, projects, cfg=cfg))
            elif action == "NOTICES" and not err:
                notice = _cooked_input(fd, old_settings, lambda: show_notices(active, data_dir))
                last_notice_poll[h_addr or "localhost"] = 0.0
            elif action == "PROJ_PROPS" and not err:
                notice = _cooked_input(
                    fd,
                    old_settings,
                    lambda: prompt_project_properties(projects, data_dir=data_dir, host=h_addr, passwd=h_pass),
                )
            elif action == "UPDATE_ALL" and projects:
                for p in projects:
                    boinc_actions.project_action(p["url"], "update", cwd=data_dir, host=h_addr, passwd=h_pass)
                notice = "Updated all projects"
            elif action == "CYCLE_CPU" and not err:
                nxt = _next_mode(cc_status.get("cpu_mode"))
                ok, msg = boinc_actions.set_run_mode(nxt, cwd=data_dir, host=h_addr, passwd=h_pass)
                notice = f"CPU: {nxt.title()}" if ok else f"Err: {msg}"
            elif action == "CYCLE_GPU" and not err:
                nxt = _next_mode(cc_status.get("gpu_mode"))
                ok, msg = boinc_actions.set_gpu_mode(nxt, cwd=data_dir, host=h_addr, passwd=h_pass)
                notice = f"GPU: {nxt.title()}" if ok else f"Err: {msg}"
            elif action == "CYCLE_NET" and not err:
                nxt = _next_mode(cc_status.get("network_mode"))
                ok, msg = boinc_actions.set_network_mode(nxt, cwd=data_dir, host=h_addr, passwd=h_pass)
                notice = f"Net: {nxt.title()}" if ok else f"Err: {msg}"
            elif action == "SNOOZE_CPU" and not err:
                if cc_status.get("cpu_snoozed"):
                    ok, msg = boinc_actions.cancel_snooze_cpu(cwd=data_dir, host=h_addr, passwd=h_pass)
                    notice = "CPU Snooze cancelled" if ok else f"Err: {msg}"
                else:
                    ok, msg = boinc_actions.snooze_cpu(cwd=data_dir, host=h_addr, passwd=h_pass)
                    notice = "CPU Snoozed (1h)" if ok else f"Err: {msg}"
            elif action == "SNOOZE_GPU" and not err:
                if cc_status.get("gpu_snoozed"):
                    ok, msg = boinc_actions.cancel_snooze_gpu(cwd=data_dir, host=h_addr, passwd=h_pass)
                    notice = "GPU Snooze cancelled" if ok else f"Err: {msg}"
                else:
                    ok, msg = boinc_actions.snooze_gpu(cwd=data_dir, host=h_addr, passwd=h_pass)
                    notice = "GPU Snoozed (1h)" if ok else f"Err: {msg}"
            elif action == "RUN_BENCH" and not err:
                ok, msg = boinc_actions.run_benchmarks(cwd=data_dir, host=h_addr, passwd=h_pass)
                notice = "Running CPU benchmarks..." if ok else f"Err: {msg}"
            elif action == "READ_CC_CFG" and not err:
                notice = _cooked_input(fd, old_settings, lambda: prompt_cc_config(active, data_dir))
            elif action == "ATTACH_PROJECT" and not err:
                notice = _cooked_input(fd, old_settings, lambda: _prompt_attach(cfg, data_dir, h_addr, h_pass, active_idx=host_idx))
            elif action == "DETACH_PROJECT" and not err:
                notice = _cooked_input(fd, old_settings, lambda: _prompt_detach(projects, data_dir, h_addr, h_pass))
            elif action == "CYCLE_THEME":
                notice = f"Theme: {_cycle_theme(cfg)}"
            elif action == "THEME_PICKER":
                notice = _cooked_input(fd, old_settings, lambda: prompt_theme_picker(cfg))
            elif action == "HELP":
                notice = _cooked_input(fd, old_settings, show_help_screen)
            elif action == "UPDATE_INFO":
                upd_new, notice = _cooked_input(
                    fd,
                    old_settings,
                    lambda: show_update_screen(cfg, update_state["result"]),
                )
                update_state["result"] = upd_new
                update_state["saved_patch"] = True
            elif action == "CYCLE_LOG_FILTER":
                log_filter_idx = (log_filter_idx + 1) % len(boinc_rpc.LOG_FILTER_MODES)
                lf_mode = boinc_rpc.LOG_FILTER_MODES[log_filter_idx]
                notice = f"Log filter: {boinc_rpc.LOG_FILTER_LABELS[lf_mode]}"
            elif action == "LOG_SEARCH":
                log_query = _cooked_input(fd, old_settings, lambda: prompt_log_search(log_query))
                notice = f"Log search: '{log_query}'" if log_query else "Log search cleared"
            elif action == "LOG_EXPORT":
                lf_mode = boinc_rpc.LOG_FILTER_MODES[log_filter_idx]
                notice = _cooked_input(
                    fd,
                    old_settings,
                    lambda: prompt_log_export(messages, lf_mode, log_query, active),
                )
            elif action == "CYCLE_TASK_FILTER":
                if active_tab == 3:
                    history_status_idx = (history_status_idx + 1) % len(task_history.HISTORY_STATUS_FILTERS)
                    selected_row = 0
                    scroll_offset = 0
                    nxt_h = task_history.HISTORY_STATUS_FILTERS[history_status_idx]
                    notice = f"History status: {task_history.HISTORY_STATUS_LABELS[nxt_h]}"
                else:
                    task_filter_idx = (task_filter_idx + 1) % len(boinc_rpc.TASK_FILTER_MODES)
                    selected_row = 0
                    scroll_offset = 0
                    notice = f"Task filter: {boinc_rpc.TASK_FILTER_LABELS[boinc_rpc.TASK_FILTER_MODES[task_filter_idx]]}"
            elif action and action.startswith("SORT_") and active_tab in (0, 1):
                col = action[5:]
                cur_k, cur_d = task_sorts[active_tab]
                nk, nd = boinc_rpc.next_task_sort(cur_k, cur_d, col)
                task_sorts[active_tab] = (nk, nd)
                selected_row = 0
                scroll_offset = 0
                arrow = "▼" if nd else "▲"
                notice = f"Sort: {nk.title()} {arrow}" if nk != "default" else "Sort: Default"
            elif action == "CYCLE_TASK_SORT" and active_tab in (0, 1):
                cols = tab_sort_cols[active_tab]
                cur_k, _ = task_sorts[active_tab]
                idx = (cols.index(cur_k) + 1) % len(cols) if cur_k in cols else 1
                nk, nd = boinc_rpc.next_task_sort("default", False, cols[idx])
                task_sorts[active_tab] = (nk, nd)
                selected_row = 0
                scroll_offset = 0
                arrow = "▼" if nd else "▲"
                notice = f"Sort: {nk.title()} {arrow}" if nk != "default" else "Sort: Default"
            elif action == "TOGGLE_TASK_SORT_DIR" and active_tab in (0, 1):
                cur_k, cur_d = task_sorts[active_tab]
                if cur_k != "default":
                    nd = not cur_d
                    task_sorts[active_tab] = (cur_k, nd)
                    selected_row = 0
                    scroll_offset = 0
                    notice = f"Sort: {cur_k.title()} {'▼' if nd else '▲'}"
            elif action and action.startswith("SORT_") and active_tab == 4:
                col = action[5:]
                nk, nd = fleet_poller.next_fleet_sort(fleet_sort[0], fleet_sort[1], col)
                fleet_sort = (nk, nd)
                selected_row = 0
                arrow = "▼" if nd else "▲"
                notice = f"Fleet sort: {nk.title()} {arrow}" if nk != "default" else "Fleet sort: Default"
            elif action == "CYCLE_TASK_SORT" and active_tab == 4:
                cols = fleet_poller.FLEET_SORT_MODES
                cur_k = fleet_sort[0]
                idx = (cols.index(cur_k) + 1) % len(cols) if cur_k in cols else 1
                nk, nd = fleet_poller.next_fleet_sort("default", False, cols[idx])
                fleet_sort = (nk, nd)
                selected_row = 0
                arrow = "▼" if nd else "▲"
                notice = f"Fleet sort: {nk.title()} {arrow}" if nk != "default" else "Fleet sort: Default"
            elif action == "TOGGLE_TASK_SORT_DIR" and active_tab == 4:
                cur_k, cur_d = fleet_sort
                if cur_k != "default":
                    nd = not cur_d
                    fleet_sort = (cur_k, nd)
                    selected_row = 0
                    notice = f"Fleet sort: {cur_k.title()} {'▼' if nd else '▲'}"
            elif action and action.startswith("SORT_") and active_tab == 3:
                col = action[5:]
                nk, nd = task_history.next_history_sort(history_sort[0], history_sort[1], col)
                history_sort = (nk, nd)
                selected_row = 0
                scroll_offset = 0
                notice = f"History sort: {nk.title()} {'▼' if nd else '▲'}"
            elif action == "CYCLE_TASK_SORT" and active_tab == 3:
                cols = task_history.HISTORY_SORT_MODES
                cur_k = history_sort[0]
                idx = (cols.index(cur_k) + 1) % len(cols) if cur_k in cols else 0
                nk, nd = task_history.next_history_sort("__none__", False, cols[idx])
                history_sort = (nk, nd)
                selected_row = 0
                scroll_offset = 0
                notice = f"History sort: {nk.title()} {'▼' if nd else '▲'}"
            elif action == "TOGGLE_TASK_SORT_DIR" and active_tab == 3:
                cur_k, cur_d = history_sort
                nd = not cur_d
                history_sort = (cur_k, nd)
                selected_row = 0
                scroll_offset = 0
                notice = f"History sort: {cur_k.title()} {'▼' if nd else '▲'}"
            elif action == "SSH_AUTH" and h_addr:
                notice = _cooked_input(fd, old_settings, lambda: _prompt_ssh_cli(active))
            elif action == "COMPUTING_PREFS":
                notice = _cooked_input(fd, old_settings, lambda: prompt_computing_prefs(active, data_dir))
            elif action == "PROXY_SETTINGS" and not err:
                notice = _cooked_input(fd, old_settings, lambda: prompt_proxy_settings(active, data_dir))
            elif action == "RULES_MANAGER":
                notice = _cooked_input(fd, old_settings, lambda: prompt_rules_manager(cfg, rules_engine))
            elif action == "APP_CONFIG" and not err:
                notice = _cooked_input(
                    fd,
                    old_settings,
                    lambda: prompt_app_config(projects, active, data_dir=data_dir, hosts=hosts),
                )
            elif action == "TASK_COLUMNS":
                notice = _cooked_input(fd, old_settings, lambda: prompt_task_columns(cfg))
            elif action == "SHUTDOWN_CLIENT" and not err:
                notice = _cooked_input(fd, old_settings, lambda: _prompt_shutdown_client(active, data_dir))
            elif action == "FLEET_BULK":
                notice = _cooked_input(
                    fd,
                    old_settings,
                    lambda: _prompt_fleet_bulk(
                        hosts,
                        data_dir,
                        fleet_rows,
                        custom_prefixes=custom_pfx,
                        selected_indices=marked_fleet_hosts if marked_fleet_hosts else None,
                    ),
                )
            elif action in ("FLEET_UPDATE_ALL", "FLEET_RETRY_XFERS") and fleet_rows:
                online_all = {r["idx"] for r in fleet_rows if r["online"]}
                target_indices = (online_all & marked_fleet_hosts) if marked_fleet_hosts else online_all
                if not target_indices:
                    notice = "No online hosts among marked hosts"
                else:
                    bulk_act = "update_projects" if action == "FLEET_UPDATE_ALL" else "retry_transfers"
                    res = fleet_poller.bulk_fleet_action(
                        hosts, bulk_act, data_dir=data_dir, online_indices=target_indices
                    )
                    notice = res["summary"]

    except KeyboardInterrupt:
        pass
    finally:
        boinc_prefs.close_all_rpc_sockets()
        ssh_telemetry.close_all_sockets()
        if old_settings is not None and termios is not None:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write("\033[?1006l\033[?1000l\033[?25h")
        sys.stdout.flush()
        print(f"\n{CYAN}Exited.{RESET}")

if __name__ == "__main__":
    main()

