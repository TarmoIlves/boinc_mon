import shutil
from core.boinc_rpc import (
    LOG_FILTER_LABELS,
    TASK_FILTER_LABELS,
    compact_resources,
    filter_and_sort_tasks,
    filter_messages,
    fmt_credit,
    fmt_credit_compact,
    fmt_snooze,
    format_app_label,
    format_cpu_eff,
    format_deadline_short,
    format_mb_compact,
    resolve_message_severity,
    severity_badge,
    summarize_suspend_reasons,
    task_alert_summary,
    task_deadline_alert,
    task_efficiency_level,
)
from core.fleet_poller import sort_fleet_rows, summarize_fleet
from core.ssh_telemetry import format_cores_threads
from core.task_history import (
    HISTORY_STATUS_LABELS,
    filter_and_sort_history,
    fmt_completed_short,
    summarize_history,
)
from core.version import APP_VERSION
from cli.terminal_box import (
    compute_scroll_window,
    get_target_box_width,
    make_progress_bar,
    render_box,
    set_hitboxes,
    truncate,
)
from cli.terminal_theme import (
    BLUE,
    BOLD,
    CYAN,
    GRAY,
    GREEN,
    ICON_GPU,
    ICON_PROJECT,
    ICON_QUEUED,
    ICON_RUNNING,
    ICON_SYS,
    ICON_TITLE,
    MAGENTA,
    RED,
    RESET,
    WHITE,
    YELLOW,
    get_app_color,
    hex_to_ansi_bg,
    hex_to_ansi_bg_tinted,
    hex_to_ansi_fg,
    resolve_theme,
    supports_truecolor,
    visible_width,
)

TABS = ["1: Running", "2: All Tasks", "3: Transfers", "4: History", "5: Fleet"]

_TUI_OPT_COL_SPECS = (
    ("cpu_eff", "EFF", 6, "eff"),
    ("ckpt_age", "CKPT", 8, "ckpt_age"),
    ("ram", "RAM", 6, "ram"),
    ("swap", "SWAP", 6, "swap"),
    ("priority", "PRIO", 6, "priority"),
)


def _select_tui_opt_cols(cfg, extra_budget):
    """Pick enabled optional task columns that fit within extra_budget without shrinking TASK NAME."""
    tc = cfg.get("task_columns") if isinstance(cfg, dict) else None
    if not isinstance(tc, dict) or extra_budget <= 0:
        return []
    chosen = []
    used = 0
    for key, title, width, skey in _TUI_OPT_COL_SPECS:
        if not tc.get(key):
            continue
        cost = width + 1
        if used + cost <= extra_budget:
            chosen.append((key, title, width, skey))
            used += cost
    return chosen


def _render_tui_opt_cells(task, opt_cols, highlight_eff=True):
    if not opt_cols:
        return ""
    parts = []
    for key, _title, width, _skey in opt_cols:
        if key == "cpu_eff":
            txt = task.get("cpu_eff_str") or format_cpu_eff(task.get("cpu_eff_pct"))
            lvl = task_efficiency_level(task)
            col = GREEN if lvl == "good" else (f"{BOLD}{YELLOW}" if (lvl == "low" and highlight_eff) else GRAY)
        elif key == "ckpt_age":
            txt = task.get("ckpt_age") or "-"
            age_s = task.get("ckpt_age_sec")
            col = f"{BOLD}{YELLOW}" if (age_s is not None and age_s >= 1800.0) else GRAY
        elif key == "ram":
            txt = task.get("ram_str") or format_mb_compact(task.get("wss_mb"))
            col = CYAN if txt != "-" else GRAY
        elif key == "swap":
            txt = task.get("swap_str") or format_mb_compact(task.get("swap_mb"))
            col = GRAY
        else:
            txt = task.get("proj_priority_str") or "-"
            col = GRAY
        parts.append(f" {col}{truncate(txt, width):>{width}}{RESET}")
    return "".join(parts)

def _pad_ansi(colored_str, target_width):
    pad = max(0, target_width - visible_width(colored_str))
    return colored_str + (" " * pad)

def format_hardware_lines(hw, active_host, target_w=None):
    err = hw.get("ssh_error") if isinstance(hw, dict) else "SSH telemetry disabled"
    if hw is None or err:
        reason = "Authentication required (press 's' to enter SSH password/passphrase)" if err == "auth_required" else err
        return [
            f"{BOLD}{CYAN}◈ REMOTE HOST{RESET}   "
            f"{WHITE}Address:{RESET} {CYAN}{active_host.get('host')}{RESET}   "
            f"{GRAY}│{RESET}   {YELLOW}{reason}{RESET}"
        ]

    max_w = target_w if target_w is not None else get_target_box_width()
    COL_TAG = 7
    COL_1 = 23
    COL_2 = 38
    COL_3 = 13
    COL_4 = 17
    COL_5 = 13
    COL_6 = 12
    SEP = f" {GRAY}│{RESET} "
    base_w = COL_TAG + COL_1 + 3 + COL_2 + 3 + COL_3 + 3 + COL_4

    gpus = hw.get("gpus", [])
    has_col5 = hw.get("cpu_freq_ghz") is not None or any(g.get("fan_pct") is not None for g in gpus)
    has_col6 = bool(hw.get("uptime_str")) or any(g.get("clock_mhz") is not None for g in gpus)
    show_col5 = has_col5 and (base_w + 3 + COL_5) <= max_w
    show_col6 = has_col6 and (base_w + (3 + COL_5 if show_col5 else 0) + 3 + COL_6) <= max_w

    sys_tag = _pad_ansi(f"{BOLD}{BLUE}{ICON_SYS} SYS{RESET}", COL_TAG)
    cpu_pct = hw["cpu_pct"]
    if cpu_pct is not None:
        c_bar = make_progress_bar(cpu_pct / 100.0, width=10)
        col1 = _pad_ansi(f"{WHITE}CPU:{RESET}  {c_bar}", COL_1)
    else:
        col1 = _pad_ansi(f"{WHITE}CPU:{RESET}  {GRAY}sampling...{RESET}", COL_1)

    mem_pct = hw["mem_pct"]
    if mem_pct is not None:
        m_bar = make_progress_bar(mem_pct / 100.0, width=10)
        col2 = _pad_ansi(
            f"{WHITE}MEM:{RESET}  {m_bar} {GRAY}({hw['mem_used_gb']:.1f}/{hw['mem_total_gb']:.1f}GB){RESET}",
            COL_2,
        )
    else:
        col2 = _pad_ansi(f"{WHITE}MEM:{RESET}  {GRAY}N/A{RESET}", COL_2)

    temp_c = hw["cpu_temp"]
    if temp_c is not None:
        t_col = RED if temp_c >= 85 else (YELLOW if temp_c >= 70 else GREEN)
        col3 = _pad_ansi(f"{WHITE}TEMP:{RESET} {BOLD}{t_col}{temp_c:5.1f}°C{RESET}", COL_3)
    else:
        col3 = _pad_ansi(f"{WHITE}TEMP:{RESET} {GRAY}N/A{RESET}", COL_3)

    ct_str = format_cores_threads(hw.get("cpu_cores"), hw.get("cpu_threads"), compact=True)
    if ct_str:
        col4 = _pad_ansi(f"{WHITE}CORES:{RESET} {CYAN}{ct_str}{RESET}", COL_4)
    else:
        col4 = _pad_ansi(f"{WHITE}LOAD:{RESET} {GRAY}{truncate(hw['load_str'], COL_4 - 6)}{RESET}", COL_4)

    sys_line = f"{sys_tag}{col1}{SEP}{col2}{SEP}{col3}{SEP}{col4}"
    if show_col5:
        c_freq = hw.get("cpu_freq_ghz")
        c5 = f"{WHITE}FREQ:{RESET} {CYAN}{c_freq:.2f}GHz{RESET}" if c_freq is not None else f"{WHITE}FREQ:{RESET} {GRAY}N/A{RESET}"
        sys_line += f"{SEP}{_pad_ansi(c5, COL_5)}"
    if show_col6:
        up_str = hw.get("uptime_str")
        c6 = f"{WHITE}UP:{RESET}  {GRAY}{up_str}{RESET}" if up_str else f"{WHITE}UP:{RESET}  {GRAY}N/A{RESET}"
        sys_line += f"{SEP}{c6}"
    lines = [sys_line]

    for g in gpus:
        tag_col = GREEN if g["vendor"] == "NVIDIA" else MAGENTA
        gpu_tag = _pad_ansi(f"{BOLD}{tag_col}{ICON_GPU} GPU{RESET}", COL_TAG)

        if g["busy"] is not None:
            g_bar = make_progress_bar(g["busy"] / 100.0, width=10)
            g_col1 = _pad_ansi(f"{WHITE}LOAD:{RESET} {g_bar}", COL_1)
        else:
            g_col1 = _pad_ansi(f"{WHITE}LOAD:{RESET} {GRAY}N/A{RESET}", COL_1)

        if g["vram_used_gb"] is not None and g["vram_total_gb"]:
            v_pct = (g["vram_used_gb"] / g["vram_total_gb"]) * 100.0
            v_bar = make_progress_bar(v_pct / 100.0, width=10)
            g_col2 = _pad_ansi(
                f"{WHITE}VRAM:{RESET} {v_bar} {GRAY}({g['vram_used_gb']:.1f}/{g['vram_total_gb']:.1f}GB){RESET}",
                COL_2,
            )
        else:
            g_col2 = _pad_ansi(f"{WHITE}VRAM:{RESET} {GRAY}N/A{RESET}", COL_2)

        if g["temp"] is not None:
            gt_col = RED if g["temp"] >= 90 else (YELLOW if g["temp"] >= 75 else GREEN)
            g_col3 = _pad_ansi(f"{WHITE}TEMP:{RESET} {BOLD}{gt_col}{g['temp']:5.1f}°C{RESET}", COL_3)
        else:
            g_col3 = _pad_ansi(f"{WHITE}TEMP:{RESET} {GRAY}N/A{RESET}", COL_3)

        if g["power_w"] is not None:
            cap_txt = f"{GRAY}/{g['power_cap_w']:.0f}W{RESET}" if g["power_cap_w"] else ""
            g_col4 = _pad_ansi(f"{WHITE}PWR:{RESET} {BOLD}{CYAN}{g['power_w']:5.1f}W{RESET}{cap_txt}", COL_4)
        else:
            g_col4 = _pad_ansi(f"{WHITE}PWR:{RESET} {GRAY}N/A{RESET}", COL_4)

        gpu_line = f"{gpu_tag}{g_col1}{SEP}{g_col2}{SEP}{g_col3}{SEP}{g_col4}"
        if show_col5:
            fan = g.get("fan_pct")
            g5 = f"{WHITE}FAN:{RESET}  {CYAN}{fan:3.0f}%{RESET}" if fan is not None else f"{WHITE}FAN:{RESET}  {GRAY}N/A{RESET}"
            gpu_line += f"{SEP}{_pad_ansi(g5, COL_5)}"
        if show_col6:
            clk = g.get("clock_mhz")
            g6 = f"{WHITE}CLK:{RESET} {GRAY}{clk:.0f}MHz{RESET}" if clk is not None else f"{WHITE}CLK:{RESET} {GRAY}N/A{RESET}"
            gpu_line += f"{SEP}{g6}"
        lines.append(gpu_line)

    return lines
def _format_mode_badge(label, mode, delay_sec=0.0):
    m = (mode or "auto").lower()
    if m == "never" and (delay_sec or 0.0) > 0:
        return f"{GRAY}[{WHITE}{label}:{RESET} {BOLD}{YELLOW}Zzz {fmt_snooze(delay_sec)}{RESET}{GRAY}]{RESET}"
    col = GREEN if m == "always" else (RED if m == "never" else CYAN)
    return f"{GRAY}[{WHITE}{label}:{RESET} {BOLD}{col}{m.title()}{RESET}{GRAY}]{RESET}"

def _build_sortable_header(cols, sort_key, sort_desc, accent, row_num, hitboxes):
    """Build a fixed-width table header row with ▲/▼ arrows and SORT_<key> hitboxes."""
    parts = []
    cursor = 3
    for title, width, align, s_key in cols:
        active = s_key is not None and s_key == sort_key
        arrow = (" ▼" if sort_desc else " ▲") if active else ""
        text = f"{title}{arrow}"
        if align == "right":
            padded = f"{text:>{width}}"
        else:
            padded = f"{text:<{width}}"
        color = f"{BOLD}{accent}" if active else f"{BOLD}{WHITE}"
        parts.append(f"{color}{padded}{RESET}")
        if s_key:
            hitboxes.append((row_num, row_num, cursor, cursor + width - 1, f"SORT_{s_key}"))
        cursor += width + 1
    return " ".join(parts)


def _zebra_row(text, row_idx, alt_bg):
    if alt_bg and (row_idx % 2 == 1):
        return (text, alt_bg)
    return text


def _row_text(item):
    return item[0] if isinstance(item, tuple) else item


def build_dashboard(all_tasks, projects, transfers, messages, hw, cc_status, active_host, host_idx, host_count, active_tab, cfg, error, status_notice="", selected_row=0, fleet_rows=None, scroll_offset=0, window_size=None, log_filter="all", task_filter="all", task_sort="default", task_sort_desc=False, unread_notices=0, log_query="", task_query="", marked_tasks=None, update_info=None, marked_fleet_hosts=None, fleet_sort="default", fleet_sort_desc=False, all_hosts_tasks=False, all_hosts_log=False, all_hosts_transfers=False, history_entries=None, history_status_filter="all", history_query="", history_all_hosts=True, history_sort="completed", history_sort_desc=True):
    refresh_sec = cfg.get("refresh_seconds", 2)
    th = resolve_theme(cfg)
    target_w = get_target_box_width()
    bg_ansi = hex_to_ansi_bg(th["bg_hex"])
    alt_bg = hex_to_ansi_bg_tinted(th["bg_hex"], delta=9) if supports_truecolor() else None
    accent = hex_to_ansi_fg(th["accent_hex"])

    running_tasks = [t for t in (all_tasks or []) if t["state_key"] == "running"]
    queued_count = len([t for t in (all_tasks or []) if t["state_key"] == "queued"])
    alerts = task_alert_summary(all_tasks) if all_tasks is not None else {"error": 0, "deadline_crit": 0, "deadline_warn": 0}

    rows = []
    hitboxes = []

    from core import demo_data
    ver_tag = f" {GRAY}v{APP_VERSION}{RESET}" if target_w >= 90 else ""
    demo_tag = f" {BOLD}{YELLOW}[DEMO]{RESET}" if demo_data.is_demo_mode() else ""
    title = f"{BOLD}{accent}{ICON_TITLE} BOINC MONITOR{RESET}{ver_tag}{demo_tag}"
    if all_tasks is not None:
        alert_parts = []
        if alerts["error"] > 0:
            alert_parts.append(f"{BOLD}{RED}✕ {alerts['error']} Err{RESET}")
        due_cnt = alerts["deadline_crit"] + alerts["deadline_warn"]
        if due_cnt > 0:
            d_col = RED if alerts["deadline_crit"] > 0 else YELLOW
            alert_parts.append(f"{BOLD}{d_col}! {due_cnt} Due{RESET}")
        if unread_notices > 0:
            alert_parts.append(f"{BOLD}{CYAN}✉ {unread_notices} New{RESET}")
        alert_str = ("  " + "  ".join(alert_parts)) if alert_parts else ""
        stats = (
            f"{GREEN}{ICON_RUNNING} {len(running_tasks)} Running{RESET}  "
            f"{YELLOW}{ICON_QUEUED} {queued_count} Queued{RESET}{alert_str}  "
            f"{GRAY}({refresh_sec}s){RESET}"
        )
    else:
        stats = f"{GRAY}(◀/▶ Host | q Quit){RESET}"

    if status_notice:
        stats += f"  {BOLD}{CYAN}[{status_notice}]{RESET}"
    left_header = f"{title}  {stats}"

    cpu_badge = _format_mode_badge("CPU", cc_status.get("cpu_mode"), cc_status.get("cpu_delay", 0.0))
    gpu_badge = _format_mode_badge("GPU", cc_status.get("gpu_mode"), cc_status.get("gpu_delay", 0.0))
    net_badge = _format_mode_badge("Net", cc_status.get("network_mode"), cc_status.get("net_delay", 0.0))
    modes_str = f"{cpu_badge} {gpu_badge} {net_badge}  " if all_tasks is not None else ""

    host_label = active_host["name"]
    counter = f"{GRAY}[{host_idx + 1}/{host_count}]{RESET} " if host_count > 1 else ""
    arrow_col = accent if host_count > 1 else GRAY
    host_switcher = f"{counter}{BOLD}{arrow_col}◀{RESET} {BOLD}{WHITE}{host_label}{RESET} {BOLD}{arrow_col}▶{RESET}"
    right_header = f"{modes_str}{host_switcher}"

    rows.append("")
    if all_tasks is not None:
        tab_hints = {
            0: "? Help │ ◀/▶ Host │ ↑/↓ Row │ Spc Pause │ x Abort │ Ent Info │ q Quit",
            1: "? Help │ / Filter │ \\ Search │ +/* Mark │ Spc Pause │ x Abort │ q Quit",
            2: "? Help │ ◀/▶ Host │ ↑/↓ Row │ Spc Retry │ x Abort │ 1-5 Tab │ q Quit",
            3: "? Help │ / Status │ \\ Search │ o Sort │ e Export │ x Clear │ q Quit",
            4: "? Help │ ↑/↓ Host │ Ent Open │ f Bulk Actions │ 1-5 Tab │ q Quit",
        }
        help_line = tab_hints.get(active_tab, tab_hints[0])
        hitboxes.append((3, 3, 3, 8, "HELP"))
        rows.append(f"{GRAY}{truncate(help_line, target_w)}{RESET}")
        suspend_txt = summarize_suspend_reasons(cc_status)
        if suspend_txt:
            rows.append(f"{BOLD}{YELLOW}{truncate(f'⏸ {suspend_txt}', target_w)}{RESET}")
    if isinstance(update_info, dict) and update_info.get("update_available"):
        lat_v = update_info.get("latest_version", "")
        cur_v = update_info.get("current_version", "")
        upd_txt = truncate(
            f"⬆ Update v{lat_v} available (current v{cur_v}) — press V for details/dismiss",
            target_w,
        )
        upd_row_num = len(rows) + 2
        hitboxes.append((upd_row_num, upd_row_num, 3, target_w + 2, "UPDATE_INFO"))
        rows.append(f"{BOLD}{accent}{upd_txt}{RESET}")
    rows.append(None)

    if error:
        rows.append(f"{BOLD}{RED}{error}{RESET}")
    else:
        if projects:
            w_name = max([len("PROJECT")] + [visible_width(f"{ICON_PROJECT} {p['name']}") for p in projects])
            w_ucred = max([len("USER CREDIT")] + [len(p["user_credit"]) for p in projects])
            w_hcred = max([len("HOST CREDIT")] + [len(p["host_credit"]) for p in projects])
            w_rac = max([len("RAC")] + [len(p["rac"]) for p in projects])
            w_stat = max([len("STATUS")] + [visible_width(f"{ICON_RUNNING} {p['status_label']}") for p in projects])

            right_block_w = w_ucred + 4 + w_hcred + 4 + w_rac + 4 + w_stat
            name_col_w = max(w_name, target_w - right_block_w)

            rows.append(
                f"{BOLD}{WHITE}{'PROJECT':<{name_col_w}}{'USER CREDIT':>{w_ucred}}    "
                f"{'HOST CREDIT':>{w_hcred}}    {'RAC':>{w_rac}}    {'STATUS':<{w_stat}}{RESET}"
            )
            rows.append(None)

            for p_i, p in enumerate(projects):
                p_color = get_app_color(p["name"])
                st_color = RED if p["status_key"] == "suspended" else (YELLOW if p["status_key"] == "no_new_tasks" else GREEN)
                name_raw = f"{ICON_PROJECT} {p['name']}"
                name_pad = " " * (name_col_w - visible_width(name_raw))
                stat_raw = f"{ICON_RUNNING} {p['status_label']}"
                stat_pad = " " * (w_stat - visible_width(stat_raw))
                p_row_num = len(rows) + 2
                hitboxes.append((p_row_num, p_row_num, 3, target_w + 2, f"PROJ_SEL_{p_i}"))
                rows.append(
                    _zebra_row(
                        f"{BOLD}{p_color}{name_raw}{RESET}{name_pad}"
                        f"{BOLD}{CYAN}{p['user_credit']:>{w_ucred}}{RESET}    "
                        f"{WHITE}{p['host_credit']:>{w_hcred}}{RESET}    "
                        f"{BOLD}{YELLOW}{p['rac']:>{w_rac}}{RESET}    "
                        f"{st_color}{stat_raw}{RESET}{stat_pad}",
                        p_i,
                        alt_bg,
                    )
                )
            rows.append(None)

        tab_row_num = len(rows) + 2
        tab_parts = []
        cursor_col = 3
        for idx, t_label in enumerate(TABS):
            if idx == active_tab:
                styled = f"{BOLD}{accent}[{t_label}]{RESET}"
            else:
                styled = f"{GRAY} {t_label} {RESET}"
            plain_w = len(t_label) + 2
            tab_parts.append(styled)
            hitboxes.append((tab_row_num, tab_row_num, cursor_col, cursor_col + plain_w - 1, f"TAB_{idx}"))
            cursor_col += plain_w + 1

        rows.append(" ".join(tab_parts))
        rows.append(None)
        if active_tab in (0, 1):
            ts_mode = (task_sort or "default").strip().lower()
            marked_set = set(marked_tasks or ())
            show_res_col = target_w >= 110
            if active_tab == 0:
                shown = filter_and_sort_tasks(running_tasks, "all", ts_mode, task_sort_desc)
            else:
                tf_mode = (task_filter or "all").strip().lower()
                if tf_mode not in TASK_FILTER_LABELS:
                    tf_mode = "all"
                clean_tq = (task_query or "").strip()
                shown = filter_and_sort_tasks(all_tasks or [], tf_mode, ts_mode, task_sort_desc, query=clean_tq)
                ctrl_row_num = len(rows) + 2
                f_lbl = f"[ /: Filter: {TASK_FILTER_LABELS[tf_mode]} ]"
                s_lbl = f'[ \\: "{truncate(clean_tq, 10)}" ]' if clean_tq else "[ \\: Search ]"
                scope_lbl = "[ A: All Hosts ]" if all_hosts_tasks else "[ A: Active ]"
                total_all = len(all_tasks or [])
                has_tf = tf_mode != "all" or bool(clean_tq)
                cnt_lbl = f"({len(shown)}/{total_all})" if has_tf else f"({total_all})"
                f_col = CYAN if tf_mode == "all" else YELLOW
                s_col = YELLOW if clean_tq else CYAN
                sc_col = accent if all_hosts_tasks else CYAN
                hitboxes.append((ctrl_row_num, ctrl_row_num, 3, 3 + len(f_lbl) - 1, "CYCLE_TASK_FILTER"))
                c_srch = 3 + len(f_lbl) + 2
                hitboxes.append((ctrl_row_num, ctrl_row_num, c_srch, c_srch + len(s_lbl) - 1, "TASK_SEARCH"))
                if host_count > 1:
                    c_sc = c_srch + len(s_lbl) + 2
                    hitboxes.append((ctrl_row_num, ctrl_row_num, c_sc, c_sc + len(scope_lbl) - 1, "TOGGLE_ALL_HOSTS_TASKS"))
                    rows.append(
                        f"{BOLD}{f_col}{f_lbl}{RESET}  {BOLD}{s_col}{s_lbl}{RESET}  {BOLD}{sc_col}{scope_lbl}{RESET}  {GRAY}{cnt_lbl}{RESET}"
                    )
                else:
                    rows.append(
                        f"{BOLD}{f_col}{f_lbl}{RESET}  {BOLD}{s_col}{s_lbl}{RESET}  {GRAY}{cnt_lbl}{RESET}"
                    )
                if marked_set:
                    b_line = f"Marked {len(marked_set)} task(s): Spc Pause/Resume │ r Resume │ x Abort │ * Clear"
                    rows.append(f"{BOLD}{YELLOW}{truncate(b_line, target_w)}{RESET}")
                rows.append(None)

            if not shown:
                if active_tab == 0:
                    msg = "No tasks currently executing."
                elif all_tasks:
                    q_hint = f" & '{clean_tq}'" if clean_tq else ""
                    msg = f"No tasks matching filter '{TASK_FILTER_LABELS[tf_mode]}'{q_hint} ({len(all_tasks)} total)."
                else:
                    msg = "No tasks in queue."
                rows.append(f"{YELLOW}{msg}{RESET}")
            else:
                if active_tab == 0:
                    win_sz = window_size if window_size is not None else max(1, len(shown))
                    start, end, sel_idx, _ = compute_scroll_window(len(shown), selected_row, win_sz, scroll_offset)
                    res_w = 11 if show_res_col else 0
                    show_dl_col = target_w >= 130
                    dl_w = 12 if show_dl_col else 0
                    base_used = 91 + (res_w + 1 if show_res_col else 0) + (dl_w + 1 if show_dl_col else 0)
                    opt_cols = _select_tui_opt_cols(cfg, target_w - base_used - 16)
                    opt_w = sum(w + 1 for _k, _t, w, _s in opt_cols)
                    name_w = max(14, target_w - base_used - opt_w)
                    hl_eff = bool(cfg.get("highlight_low_efficiency", True))
                    hdr_row_num = len(rows) + 2
                    run_cols = [
                        ("APPLICATION", 24, "left", "app"),
                        ("TASK NAME", name_w, "left", "name"),
                    ]
                    if show_res_col:
                        run_cols.append(("RESOURCES", res_w, "left", None))
                    run_cols.extend([
                        ("PROGRESS", 29, "left", "progress"),
                        ("ELAPSED", 11, "right", "elapsed"),
                        ("CPU TIME", 11, "right", "cpu"),
                        ("REMAINING", 11, "right", "remaining"),
                    ])
                    for _ok, ot, ow, oskey in opt_cols:
                        run_cols.append((ot, ow, "right", oskey))
                    if show_dl_col:
                        run_cols.append(("DEADLINE", dl_w, "right", "deadline"))
                    rows.append(
                        _build_sortable_header(run_cols, ts_mode, task_sort_desc, accent, hdr_row_num, hitboxes)
                    )
                    rows.append(None)
                    for r_i in range(start, end):
                        t = shown[r_i]
                        sel = f"{BOLD}{accent}▸{RESET}" if r_i == sel_idx else " "
                        app_lbl = t.get("app_display") or format_app_label(t["app"], t.get("ver_num"))
                        app_col = f"{BOLD}{get_app_color(t['app'])}{truncate(app_lbl, 22):<23}{RESET}"
                        name_col = f"{WHITE}{truncate(t['name'], name_w - 1):<{name_w}}{RESET}"
                        res_part = ""
                        if show_res_col:
                            r_short = t.get("resources_short") or compact_resources(t.get("resources"))
                            r_col = CYAN if ("nv" in r_short.lower() or "amd" in r_short.lower() or "gpu" in r_short.lower()) else GRAY
                            res_part = f" {r_col}{truncate(r_short, res_w):<{res_w}}{RESET}"
                        bar = make_progress_bar(t["fraction"])
                        r_num = len(rows) + 2
                        hitboxes.append((r_num, r_num, 3, target_w + 2, f"SEL_{r_i}"))
                        dl_alert = task_deadline_alert(t)
                        rem_txt = f"!{t['remaining']}" if dl_alert else t["remaining"]
                        rem_col = f"{BOLD}{RED}" if dl_alert == "critical" else (f"{BOLD}{YELLOW}" if dl_alert == "warn" else CYAN)
                        opt_part = _render_tui_opt_cells(t, opt_cols, highlight_eff=hl_eff)
                        dl_part = ""
                        if show_dl_col:
                            dl_s = t.get("deadline_short") or format_deadline_short(t.get("deadline_ts"))
                            dl_col = f"{BOLD}{RED}" if dl_alert == "critical" else (f"{BOLD}{YELLOW}" if dl_alert == "warn" else GRAY)
                            dl_part = f" {dl_col}{truncate(dl_s, dl_w):>{dl_w}}{RESET}"
                        rows.append(
                            _zebra_row(
                                f"{sel}{app_col} {name_col}{res_part} {bar} "
                                f"{WHITE}{t['elapsed']:>11}{RESET} {GRAY}{t['cpu']:>11}{RESET} {rem_col}{rem_txt:>11}{RESET}{opt_part}{dl_part}",
                                r_i - start,
                                alt_bg,
                            )
                        )
                    if len(shown) > win_sz:
                        info = f"Showing {start + 1}-{end} of {len(shown)}  (↑/↓ or PgUp/PgDn to scroll)"
                        rows.append(f"{GRAY}{truncate(info, target_w)}{RESET}")
                else:
                    win_sz = window_size if window_size is not None else 25
                    start, end, sel_idx, _ = compute_scroll_window(len(shown), selected_row, win_sz, scroll_offset)
                    show_host_col = bool(all_hosts_tasks)
                    host_w = 13 if show_host_col else 0
                    res_w = 11 if show_res_col else 0
                    show_dl_col = target_w >= (136 if show_host_col else 122)
                    dl_w = 12 if show_dl_col else 0
                    base_all_used = 81 + (host_w + 1 if show_host_col else 0) + (res_w + 1 if show_res_col else 0) + (dl_w + 1 if show_dl_col else 0)
                    opt_cols = _select_tui_opt_cols(cfg, target_w - base_all_used - 16)
                    opt_w = sum(w + 1 for _k, _t, w, _s in opt_cols)
                    all_name_w = max(14, target_w - base_all_used - opt_w)
                    hl_eff = bool(cfg.get("highlight_low_efficiency", True))
                    hdr_row_num = len(rows) + 2
                    all_cols = []
                    if show_host_col:
                        all_cols.append(("HOST", host_w, "left", "host"))
                    all_cols.extend([
                        ("APPLICATION", 21, "left", "app"),
                        ("TASK NAME", all_name_w, "left", "name"),
                    ])
                    if show_res_col:
                        all_cols.append(("RESOURCES", res_w, "left", None))
                    all_cols.extend([
                        ("STATE", 16, "left", "state"),
                        ("PROGRESS", 29, "left", "progress"),
                        ("REMAINING", 11, "right", "remaining"),
                    ])
                    for _ok, ot, ow, oskey in opt_cols:
                        all_cols.append((ot, ow, "right", oskey))
                    if show_dl_col:
                        all_cols.append(("DEADLINE", dl_w, "right", "deadline"))
                    rows.append(
                        _build_sortable_header(all_cols, ts_mode, task_sort_desc, accent, hdr_row_num, hitboxes)
                    )
                    rows.append(None)
                    for r_i in range(start, end):
                        t = shown[r_i]
                        t_key = (
                            (t.get("host_idx", 0), t.get("project_url", ""), t.get("name", ""))
                            if show_host_col
                            else (t.get("project_url", ""), t.get("name", ""))
                        )
                        is_marked = t_key in marked_set
                        if is_marked:
                            sel = f"{BOLD}{YELLOW}✓{RESET}"
                        elif r_i == sel_idx:
                            sel = f"{BOLD}{accent}▸{RESET}"
                        else:
                            sel = " "
                        host_part = ""
                        if show_host_col:
                            h_txt = truncate(t.get("host_name") or "Localhost", host_w - 1)
                            host_part = f"{BOLD}{accent}{h_txt:<{host_w - 1}}{RESET} "
                            app_w_inner = 21
                        else:
                            app_w_inner = 20
                        app_lbl = t.get("app_display") or format_app_label(t["app"], t.get("ver_num"))
                        app_col = f"{BOLD}{get_app_color(t['app'])}{truncate(app_lbl, 19):<{app_w_inner}}{RESET}"
                        name_col = f"{WHITE}{truncate(t['name'], all_name_w - 1):<{all_name_w}}{RESET}"
                        res_part = ""
                        if show_res_col:
                            r_short = t.get("resources_short") or compact_resources(t.get("resources"))
                            r_col = CYAN if ("nv" in r_short.lower() or "amd" in r_short.lower() or "gpu" in r_short.lower()) else GRAY
                            res_part = f" {r_col}{truncate(r_short, res_w):<{res_w}}{RESET}"
                        st_col = GREEN if t["state_key"] == "running" else (RED if t["state_key"] == "error" else YELLOW)
                        bar = make_progress_bar(t["fraction"])
                        r_num = len(rows) + 2
                        hitboxes.append((r_num, r_num, 3, target_w + 2, f"SEL_{r_i}"))
                        dl_alert = task_deadline_alert(t)
                        rem_txt = f"!{t['remaining']}" if dl_alert else t["remaining"]
                        rem_col = f"{BOLD}{RED}" if dl_alert == "critical" else (f"{BOLD}{YELLOW}" if dl_alert == "warn" else CYAN)
                        opt_part = _render_tui_opt_cells(t, opt_cols, highlight_eff=hl_eff)
                        dl_part = ""
                        if show_dl_col:
                            dl_s = t.get("deadline_short") or format_deadline_short(t.get("deadline_ts"))
                            dl_col = f"{BOLD}{RED}" if dl_alert == "critical" else (f"{BOLD}{YELLOW}" if dl_alert == "warn" else GRAY)
                            dl_part = f" {dl_col}{truncate(dl_s, dl_w):>{dl_w}}{RESET}"
                        rows.append(
                            _zebra_row(
                                f"{sel}{host_part}{app_col} {name_col}{res_part} {st_col}{t['state_label']:<16}{RESET} "
                                f"{bar} {rem_col}{rem_txt:>11}{RESET}{opt_part}{dl_part}",
                                r_i - start,
                                alt_bg,
                            )
                        )
                    if len(shown) > win_sz:
                        info = f"Showing {start + 1}-{end} of {len(shown)}  (↑/↓ or PgUp/PgDn to scroll)"
                        rows.append(f"{GRAY}{truncate(info, target_w)}{RESET}")
        elif active_tab == 2:
            show_host_xfer = bool(all_hosts_transfers and host_count > 1)
            if host_count > 1:
                ctrl_row_num = len(rows) + 2
                sc_lbl = "[ A: All Computers ]" if show_host_xfer else "[ A: Active Host ]"
                sc_col = accent if show_host_xfer else CYAN
                cnt_lbl = f"({len(transfers or [])})"
                hitboxes.append((ctrl_row_num, ctrl_row_num, 3, 3 + len(sc_lbl) - 1, "TOGGLE_ALL_HOSTS_TRANSFERS"))
                rows.append(f"{BOLD}{sc_col}{sc_lbl}{RESET}  {GRAY}{cnt_lbl}{RESET}")
                rows.append(None)
            if not transfers:
                rows.append(f"{GREEN}No active or pending file transfers.{RESET}")
            else:
                win_sz = window_size if window_size is not None else 20
                start, end, sel_idx, _ = compute_scroll_window(len(transfers), selected_row, win_sz, scroll_offset)
                host_w = 13 if show_host_xfer else 0
                status_w = 18
                fixed_w = (host_w + 1 if show_host_xfer else 0) + 11 + 1 + 10 + 1 + 29 + 1 + status_w
                fname_w = max(14, target_w - fixed_w)
                host_hdr = f"{'HOST':<{host_w}} " if show_host_xfer else ""
                rows.append(
                    f"{BOLD}{WHITE}{host_hdr}{'DIRECTION':<11} {'FILE NAME':<{fname_w}} {'SIZE':>10} {'PROGRESS':<29} {'STATUS':<{status_w}}{RESET}"
                )
                rows.append(None)
                for r_i in range(start, end):
                    ft = transfers[r_i]
                    sel = f"{BOLD}{accent}▸{RESET}" if r_i == sel_idx else " "
                    bar = make_progress_bar(ft["fraction"])
                    r_num = len(rows) + 2
                    hitboxes.append((r_num, r_num, 3, target_w + 2, f"SEL_{r_i}"))
                    host_part = ""
                    if show_host_xfer:
                        h_txt = truncate(ft.get("host_name") or "Localhost", host_w - 1)
                        host_part = f"{BOLD}{accent}{h_txt:<{host_w - 1}}{RESET} "
                        dir_w = 11
                    else:
                        dir_w = 10
                    rows.append(
                        _zebra_row(
                            f"{sel}{host_part}{CYAN}{ft['direction']:<{dir_w}}{RESET} {WHITE}{truncate(ft['name'], fname_w - 1):<{fname_w}}{RESET} "
                            f"{GRAY}{ft['size_mb']:>7.1f} MB{RESET} {bar} {YELLOW}{truncate(ft['status'], status_w)}{RESET}",
                            r_i - start,
                            alt_bg,
                        )
                    )
                if len(transfers) > win_sz:
                    info = f"Showing {start + 1}-{end} of {len(transfers)}  (↑/↓ or PgUp/PgDn to scroll)"
                    rows.append(f"{GRAY}{truncate(info, target_w)}{RESET}")
        elif active_tab == 4:
            if not fleet_rows:
                rows.append(f"{YELLOW}Polling all configured hosts...{RESET}")
            else:
                ordered_fleet = sort_fleet_rows(fleet_rows, fleet_sort, fleet_sort_desc)
                marked_fleet_set = set(marked_fleet_hosts or ())
                agg = summarize_fleet(ordered_fleet)
                run_split = f" ({agg['running_cpu']}C+{agg['running_gpu']}G)" if agg["running_gpu"] > 0 else ""
                sus_part = f"  {YELLOW}⏸ {agg['suspended']} Sus{RESET}" if agg.get("suspended", 0) > 0 else ""
                pwr_parts = []
                if agg["total_gpu_watts"] is not None:
                    eff = f" ({fmt_credit_compact(agg['rac_per_watt'])} RAC/W)" if agg["rac_per_watt"] is not None else ""
                    pwr_parts.append(f"{CYAN}GPU: {agg['total_gpu_watts']:.1f}W{eff}{RESET}")
                f_alerts = []
                if agg["errors"]:
                    f_alerts.append(f"{agg['errors']} Err")
                if agg["deadline_alerts"]:
                    f_alerts.append(f"{agg['deadline_alerts']} Due")
                if agg["hot_hosts"]:
                    f_alerts.append(f"{agg['hot_hosts']} Hot")
                if f_alerts:
                    pwr_parts.append(f"{BOLD}{RED if agg['errors'] else YELLOW}! {', '.join(f_alerts)}{RESET}")

                line_a = (
                    f"{BOLD}{accent}FLEET ({agg['online_count']}/{agg['total_hosts']} Online):{RESET}  "
                    f"{GREEN}{ICON_RUNNING} {agg['running']} Run{run_split}{RESET}  "
                    f"{YELLOW}{ICON_QUEUED} {agg['queued']} Que{RESET}{sus_part}  "
                    f"{WHITE}RAC: {BOLD}{YELLOW}{fmt_credit(agg['total_rac'])}{RESET}"
                )
                extra_str = ("  │  " + "  │  ".join(pwr_parts)) if pwr_parts else ""
                one_line = f"{line_a}{extra_str}  {GRAY}(Enter: open){RESET}"
                if visible_width(one_line) <= target_w:
                    rows.append(one_line)
                else:
                    rows.append(line_a)
                    if pwr_parts:
                        rows.append("  │  ".join(pwr_parts) + f"  {GRAY}(Enter: open host){RESET}")
                act_row_num = len(rows) + 2
                bulk_items = [
                    ("[ f: Bulk Actions ]", "FLEET_BULK", accent),
                    ("[ Update Projects ]", "FLEET_UPDATE_ALL", CYAN),
                    ("[ Retry Transfers ]", "FLEET_RETRY_XFERS", YELLOW),
                ]
                act_parts = []
                act_col = 3
                for b_lbl, b_act, b_col in bulk_items:
                    act_parts.append(f"{BOLD}{b_col}{b_lbl}{RESET}")
                    hitboxes.append((act_row_num, act_row_num, act_col, act_col + len(b_lbl) - 1, b_act))
                    act_col += len(b_lbl) + 2
                scope_lbl = (
                    f"  {BOLD}{YELLOW}Target: {len(marked_fleet_set)} marked (+/*){RESET}"
                    if marked_fleet_set
                    else f"  {GRAY}(+: mark hosts, o/O: sort){RESET}"
                )
                act_line = "  ".join(act_parts) + scope_lbl
                if visible_width(act_line) <= target_w:
                    rows.append(act_line)
                else:
                    rows.append("  ".join(act_parts))
                    if marked_fleet_set:
                        rows.append(f"{BOLD}{YELLOW}Marked {len(marked_fleet_set)} host(s): bulk actions target marked only │ * Clear{RESET}")
                rows.append(None)
                host_w = max(18, target_w - 73)
                hdr_row_num = len(rows) + 2
                fleet_cols = [
                    ("HOST", host_w, "left", "host"),
                    ("STATUS", 10, "left", "status"),
                    ("R/Q/S", 11, "right", "tasks"),
                    ("MODES", 9, "right", None),
                    ("RAC", 11, "right", "rac"),
                    ("CPU/RAM", 9, "right", None),
                    ("TEMP", 8, "right", "temp"),
                    ("GPU PWR", 8, "right", "power"),
                ]
                rows.append(
                    _build_sortable_header(fleet_cols, fleet_sort, fleet_sort_desc, accent, hdr_row_num, hitboxes)
                )
                rows.append(None)
                for r_i, fr in enumerate(ordered_fleet):
                    is_marked = fr["idx"] in marked_fleet_set
                    if is_marked:
                        sel = f"{BOLD}{YELLOW}✓{RESET}"
                    elif r_i == selected_row:
                        sel = f"{BOLD}{accent}▸{RESET}"
                    else:
                        sel = " "
                    cur = "*" if fr["idx"] == host_idx else ""
                    label = truncate(f"{fr['name']} ({fr['host']}){cur}", host_w - 2)
                    h_col = f"{BOLD}{WHITE}{label:<{host_w - 1}}{RESET}"
                    r_num = len(rows) + 2
                    hitboxes.append((r_num, r_num, 3, target_w + 2, f"SEL_{r_i}"))
                    if fr["online"]:
                        has_err = fr.get("errors", 0) > 0
                        has_warn = (
                            fr.get("deadline_alerts", 0) > 0
                            or (fr.get("max_temp") is not None and fr["max_temp"] >= 85)
                            or bool(fr.get("suspend_reason"))
                        )
                        if has_err:
                            st_col = f"{BOLD}{RED}{'● Online!':<10}{RESET}"
                        elif has_warn:
                            st_col = f"{BOLD}{YELLOW}{'● Online!':<10}{RESET}"
                        else:
                            st_col = f"{GREEN}{'● Online':<10}{RESET}"
                        sus_cnt = int(fr.get("suspended") or 0)
                        if sus_cnt > 0:
                            rq_txt = f"{fr['running']}/{fr['queued']}({sus_cnt}s)"
                            rq_c = YELLOW if fr["running"] == 0 else WHITE
                            rq_col = f"{rq_c}{truncate(rq_txt, 11):>11}{RESET}"
                        else:
                            rq_txt = f"{fr['running']}/{fr['queued']}"
                            rq_col = f"{WHITE}{rq_txt:>11}{RESET}"
                        def _m_tag(m):
                            ml = (m or "auto").lower()
                            if ml == "always":
                                return f"{BOLD}{GREEN}Al{RESET}"
                            if ml == "never":
                                return f"{BOLD}{RED}Nv{RESET}"
                            return f"{BOLD}{CYAN}Au{RESET}"

                        m_col = f" {_m_tag(fr['cpu_mode'])}{GRAY}/{RESET}{_m_tag(fr['gpu_mode'])}{GRAY}/{RESET}{_m_tag(fr['net_mode'])}"
                        rac_col = f"{YELLOW}{fmt_credit(fr['rac']):>11}{RESET}"
                        hw_txt = f"{fr['cpu_pct']:.0f}%/{fr['mem_pct']:.0f}%" if (fr["cpu_pct"] is not None and fr["mem_pct"] is not None) else "N/A"
                        hw_col = f"{WHITE}{hw_txt:>9}{RESET}"
                        tv = fr["max_temp"]
                        if tv is not None:
                            tc = RED if tv >= 85 else (YELLOW if tv >= 72 else GREEN)
                            t_txt = f"{tv:.1f}°C"
                            t_col = f"{tc}{t_txt:>8}{RESET}"
                        else:
                            t_col = f"{GRAY}{'N/A':>8}{RESET}"
                        pw = f"{fr['gpu_watts']:.1f}W" if fr["gpu_watts"] is not None else "N/A"
                        p_col = f"{CYAN}{pw:>8}{RESET}"
                    else:
                        st_col = f"{RED}{'✕ Offline':<10}{RESET}"
                        rq_col = f"{GRAY}{'-':>11}{RESET}"
                        m_col = f"{GRAY}{'-':>9}{RESET}"
                        rac_col = f"{GRAY}{'-':>11}{RESET}"
                        hw_col = f"{GRAY}{'-':>9}{RESET}"
                        t_col = f"{GRAY}{'-':>8}{RESET}"
                        p_col = f"{GRAY}{'-':>8}{RESET}"
                    rows.append(
                        _zebra_row(
                            f"{sel}{h_col} {st_col} {rq_col} {m_col} {rac_col} {hw_col} {t_col} {p_col}",
                            r_i,
                            alt_bg,
                        )
                    )
        elif active_tab == 3:
            all_hist = list(history_entries or [])
            hs_mode = (history_status_filter or "all").strip().lower()
            if hs_mode not in HISTORY_STATUS_LABELS:
                hs_mode = "all"
            clean_hq = (history_query or "").strip()
            h_scope = "all" if (history_all_hosts or host_count <= 1) else (active_host.get("name") or active_host.get("host") or "Localhost")
            shown_hist = filter_and_sort_history(
                all_hist,
                host_filter=h_scope,
                status_filter=hs_mode,
                query=clean_hq,
                sort_key=history_sort,
                sort_desc=history_sort_desc,
            )
            h_stats = summarize_history(shown_hist)
            t_err_s = f", {RED}{h_stats['today_errors']} err{RESET}" if h_stats["today_errors"] else ""
            w_err_s = f", {RED}{h_stats['week_errors']} err{RESET}" if h_stats["week_errors"] else ""
            sum_plain_prefix = (
                f"Today: {h_stats['today_completed']} ok"
                + (f", {h_stats['today_errors']} err" if h_stats["today_errors"] else "")
                + f" │ 7d: {h_stats['week_completed']} ok"
                + (f", {h_stats['week_errors']} err" if h_stats["week_errors"] else "")
                + f" │ {len(shown_hist)}/{len(all_hist)}"
            )
            if len(sum_plain_prefix) <= target_w:
                rows.append(
                    f"{BOLD}{WHITE}Today:{RESET} {GREEN}{h_stats['today_completed']} ok{RESET}{t_err_s} "
                    f"{GRAY}│{RESET} {BOLD}{WHITE}7d:{RESET} {GREEN}{h_stats['week_completed']} ok{RESET}{w_err_s} "
                    f"{GRAY}│ {len(shown_hist)}/{len(all_hist)}{RESET}"
                )
            else:
                rows.append(f"{WHITE}{truncate(sum_plain_prefix, target_w)}{RESET}")

            ctrl_row_num = len(rows) + 2
            sf_lbl = f"[/: {HISTORY_STATUS_LABELS[hs_mode]}]"
            sq_lbl = f'[\\: "{truncate(clean_hq, 8)}"]' if clean_hq else "[\\: Search]"
            exp_lbl = "[e: Export]"
            clr_lbl = "[x: Clear]"
            sc_lbl = "[A: All]" if history_all_hosts else "[A: Active]"
            sf_col = CYAN if hs_mode == "all" else YELLOW
            sq_col = YELLOW if clean_hq else CYAN
            sc_col = accent if history_all_hosts else CYAN

            c_pos = 3
            hitboxes.append((ctrl_row_num, ctrl_row_num, c_pos, c_pos + len(sf_lbl) - 1, "CYCLE_TASK_FILTER"))
            c_pos += len(sf_lbl) + 1
            hitboxes.append((ctrl_row_num, ctrl_row_num, c_pos, c_pos + len(sq_lbl) - 1, "TASK_SEARCH"))
            c_pos += len(sq_lbl) + 1
            hitboxes.append((ctrl_row_num, ctrl_row_num, c_pos, c_pos + len(exp_lbl) - 1, "HISTORY_EXPORT"))
            c_pos += len(exp_lbl) + 1
            hitboxes.append((ctrl_row_num, ctrl_row_num, c_pos, c_pos + len(clr_lbl) - 1, "HISTORY_CLEAR"))
            c_pos += len(clr_lbl) + 1
            if host_count > 1:
                hitboxes.append((ctrl_row_num, ctrl_row_num, c_pos, c_pos + len(sc_lbl) - 1, "TOGGLE_ALL_HOSTS_TASKS"))
                rows.append(
                    f"{BOLD}{sf_col}{sf_lbl}{RESET} {BOLD}{sq_col}{sq_lbl}{RESET} "
                    f"{BOLD}{CYAN}{exp_lbl}{RESET} {BOLD}{RED}{clr_lbl}{RESET} {BOLD}{sc_col}{sc_lbl}{RESET}"
                )
            else:
                rows.append(
                    f"{BOLD}{sf_col}{sf_lbl}{RESET} {BOLD}{sq_col}{sq_lbl}{RESET} "
                    f"{BOLD}{CYAN}{exp_lbl}{RESET} {BOLD}{RED}{clr_lbl}{RESET}"
                )
            rows.append(None)

            if not shown_hist:
                msg = (
                    "No completed tasks recorded yet (finished/failed tasks appear automatically)."
                    if not all_hist
                    else "No history entries match the active filter/search."
                )
                rows.append(f"{GRAY}{truncate(msg, target_w)}{RESET}")
            else:
                show_host_col = history_all_hosts and host_count > 1 and target_w >= 96
                show_cpu_col = target_w >= 116
                host_w = 12 if show_host_col else 0
                app_w = 16 if target_w >= 96 else 13
                st_w = 11
                el_w = 9
                cpu_w = 9 if show_cpu_col else 0
                ts_w = 12
                fixed_w = (
                    (host_w + 1 if show_host_col else 0)
                    + app_w + 1
                    + st_w + 1
                    + el_w + 1
                    + (cpu_w + 1 if show_cpu_col else 0)
                    + ts_w + 2
                )
                task_w = max(12, target_w - fixed_w)

                hdr_row_num = len(rows) + 2
                h_cols = []
                if show_host_col:
                    h_cols.append(("HOST", host_w, "left", "host"))
                h_cols.extend([
                    ("APP", app_w, "left", "app"),
                    ("TASK", task_w, "left", "name"),
                    ("STATUS", st_w, "left", "status"),
                    ("ELAPSED", el_w, "right", "elapsed"),
                ])
                if show_cpu_col:
                    h_cols.append(("CPU", cpu_w, "right", "cpu"))
                h_cols.append(("COMPLETED", ts_w, "right", "completed"))
                rows.append(
                    _build_sortable_header(h_cols, history_sort, history_sort_desc, accent, hdr_row_num, hitboxes)
                )
                rows.append(None)

                w_start, w_end, sel_eff, _ = compute_scroll_window(
                    len(shown_hist), selected_row, window_size or len(shown_hist), scroll_offset
                )
                if w_start > 0:
                    rows.append(f"{GRAY}▲ {w_start} newer record(s) above (↑ / PgUp){RESET}")
                from core.boinc_rpc import fmt_seconds
                for r_i in range(w_start, w_end):
                    rec = shown_hist[r_i]
                    sel = f"{BOLD}{accent}▸{RESET}" if r_i == sel_eff else " "
                    r_num = len(rows) + 2
                    hitboxes.append((r_num, r_num, 3, target_w + 2, f"SEL_{r_i}"))

                    parts = []
                    if show_host_col:
                        h_lbl = truncate(rec.get("host_name", "Local"), host_w - 1)
                        parts.append(f"{BOLD}{accent}{h_lbl:<{host_w - 1}}{RESET}")
                        app_cell_w = app_w
                    else:
                        app_cell_w = app_w - 1
                    app_color = get_app_color(rec.get("project") or rec.get("app") or "Unknown")
                    app_lbl = truncate(rec.get("app_display") or rec.get("app") or "Unknown", app_cell_w)
                    parts.append(f"{BOLD}{app_color}{app_lbl:<{app_cell_w}}{RESET}")
                    t_lbl = truncate(rec.get("name", ""), task_w)
                    parts.append(f"{WHITE}{t_lbl:<{task_w}}{RESET}")

                    st_key = rec.get("status", "completed")
                    st_col = RED if st_key == "error" else (YELLOW if st_key == "aborted" else GREEN)
                    st_txt = truncate(rec.get("status_label", "Completed"), st_w)
                    parts.append(f"{st_col}{st_txt:<{st_w}}{RESET}")

                    el_txt = truncate(fmt_seconds(rec.get("elapsed_sec", 0.0)), el_w)
                    parts.append(f"{CYAN}{el_txt:>{el_w}}{RESET}")
                    if show_cpu_col:
                        cpu_txt = truncate(fmt_seconds(rec.get("cpu_sec", 0.0)), cpu_w)
                        parts.append(f"{GRAY}{cpu_txt:>{cpu_w}}{RESET}")
                    ts_txt = truncate(fmt_completed_short(rec.get("completed_ts")), ts_w)
                    parts.append(f"{GRAY}{ts_txt:>{ts_w}}{RESET}")
                    rows.append(_zebra_row(f"{sel}{' '.join(parts)}", r_i, alt_bg))
                if w_end < len(shown_hist):
                    rows.append(f"{GRAY}▼ {len(shown_hist) - w_end} older record(s) below (↓ / PgDn){RESET}")

    rows.append(None)
    rows.extend(format_hardware_lines(hw, active_host, target_w=target_w))

    if messages and int(cfg.get("message_count", 6)) > 0:
        rows.append(None)
        norm_filter = (log_filter or "all").strip().lower()
        if norm_filter not in LOG_FILTER_LABELS:
            norm_filter = "all"
        clean_query = (log_query or "").strip()
        filtered_msgs = filter_messages(messages, norm_filter, clean_query)
        filter_lbl = LOG_FILTER_LABELS[norm_filter]
        hdr_left = "EVENT LOG  "
        btn_txt = f"[ m: {filter_lbl} ]"
        search_txt = f'[ M: "{truncate(clean_query, 10)}" ]' if clean_query else "[ M: Search ]"
        export_txt = "[ e: Export ]"
        log_scope_txt = "[ L: All Hosts ]" if all_hosts_log else "[ L: Active ]"
        has_log_filter = norm_filter != "all" or bool(clean_query)
        cnt_txt = f"({len(filtered_msgs)}/{len(messages)})" if has_log_filter else f"({len(messages)})"
        log_row_num = len(rows) + 2
        c_start = 3 + len(hdr_left)
        hitboxes.append((log_row_num, log_row_num, c_start, c_start + len(btn_txt) - 1, "CYCLE_LOG_FILTER"))
        c_search = c_start + len(btn_txt) + 2
        hitboxes.append((log_row_num, log_row_num, c_search, c_search + len(search_txt) - 1, "LOG_SEARCH"))
        c_export = c_search + len(search_txt) + 2
        hitboxes.append((log_row_num, log_row_num, c_export, c_export + len(export_txt) - 1, "LOG_EXPORT"))
        btn_col = CYAN if norm_filter == "all" else (YELLOW if norm_filter == "warn" else RED)
        s_col = YELLOW if clean_query else CYAN
        if host_count > 1:
            c_lsc = c_export + len(export_txt) + 2
            hitboxes.append((log_row_num, log_row_num, c_lsc, c_lsc + len(log_scope_txt) - 1, "TOGGLE_ALL_HOSTS_LOG"))
            lsc_col = accent if all_hosts_log else CYAN
            rows.append(
                f"{BOLD}{WHITE}{hdr_left}{RESET}{BOLD}{btn_col}{btn_txt}{RESET}  "
                f"{BOLD}{s_col}{search_txt}{RESET}  {BOLD}{CYAN}{export_txt}{RESET}  "
                f"{BOLD}{lsc_col}{log_scope_txt}{RESET}  {GRAY}{cnt_txt}{RESET}"
            )
        else:
            rows.append(
                f"{BOLD}{WHITE}{hdr_left}{RESET}{BOLD}{btn_col}{btn_txt}{RESET}  "
                f"{BOLD}{s_col}{search_txt}{RESET}  {BOLD}{CYAN}{export_txt}{RESET}  {GRAY}{cnt_txt}{RESET}"
            )

        if not filtered_msgs:
            q_hint = f" & '{clean_query}'" if clean_query else ""
            rows.append(f"{GRAY}No messages matching '{filter_lbl}'{q_hint} ({len(messages)} in buffer).{RESET}")
        else:
            min_lines = max(1, int(cfg.get("message_count", 6)))
            term_rows = shutil.get_terminal_size((140, 36)).lines
            avail_msg_rows = max(min_lines, term_rows - len(rows) - 3)
            shown_msgs = filtered_msgs[-avail_msg_rows:]

            box_w = max([target_w] + [visible_width(_row_text(r)) for r in rows if r is not None])
            sev_colors = {
                "error": f"{BOLD}{RED}",
                "warn": YELLOW,
                "ok": GREEN,
                "info": WHITE,
            }
            for m in shown_msgs:
                p_color = get_app_color(m["project"])
                sev = resolve_message_severity(m)
                body_color = sev_colors[sev]
                badge = severity_badge(sev)
                if m.get("host_name"):
                    h_tag = truncate(m["host_name"], 12)
                    proj_tag = truncate(m["project"], 15)
                    prefix = (
                        f"{GRAY}{m['time']}{RESET} {BOLD}{accent}[{h_tag:<12}]{RESET} "
                        f"{BOLD}{p_color}{proj_tag:<15}{RESET} {GRAY}│{RESET} {body_color}{badge}{RESET} "
                    )
                else:
                    proj_tag = truncate(m["project"], 20)
                    prefix = f"{GRAY}{m['time']}{RESET} {BOLD}{p_color}{proj_tag:<20}{RESET} {GRAY}│{RESET} {body_color}{badge}{RESET} "
                avail = max(20, box_w - visible_width(prefix))
                rows.append(f"{prefix}{body_color}{truncate(m['body'], avail)}{RESET}")

    final_w = max(
        [target_w, visible_width(left_header) + 3 + visible_width(right_header)]
        + [visible_width(_row_text(r)) for r in rows if r is not None]
    )
    header_gap = max(2, final_w - visible_width(left_header) - visible_width(right_header))
    rows[0] = f"{left_header}{' ' * header_gap}{right_header}"

    right_origin = 2 + visible_width(left_header) + header_gap + 1
    if modes_str:
        cpu_w = visible_width(cpu_badge)
        gpu_w = visible_width(gpu_badge)
        net_w = visible_width(net_badge)
        hitboxes.append((1, 3, right_origin, right_origin + cpu_w - 1, "CYCLE_CPU"))
        gpu_start = right_origin + cpu_w + 1
        hitboxes.append((1, 3, gpu_start, gpu_start + gpu_w - 1, "CYCLE_GPU"))
        net_start = gpu_start + gpu_w + 1
        hitboxes.append((1, 3, net_start, net_start + net_w - 1, "CYCLE_NET"))

    switcher_start = right_origin + visible_width(modes_str) + visible_width(counter)
    prev_col = switcher_start
    host_start = switcher_start + 2
    host_end = host_start + max(1, visible_width(host_label)) - 1
    next_col = switcher_start + 1 + 1 + visible_width(host_label) + 1
    hitboxes.append((1, 3, prev_col - 1, prev_col + 1, "PREV_HOST"))
    if host_count > 1:
        hitboxes.append((1, 3, host_start, host_end, "SELECT_HOST"))
    hitboxes.append((1, 3, next_col - 1, next_col + 1, "NEXT_HOST"))
    set_hitboxes(hitboxes)

    return render_box(rows, bg_ansi, min_width=final_w)

