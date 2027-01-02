"""btop-style Terminal TUI Credit Statistics & Charts engine for BOINC Monitor (100% stdlib).

Features:
  - 2x4 Unicode Braille canvas (U+2800..U+28FF) with smooth filled area plots
  - 24-bit RGB vertical color gradients (auto-degrades to 16-color + block chars on TERM=linux)
  - Proportional 1/8-precision horizontal project comparison bars
  - Flicker-free in-place raw-mode viewer with one-key & SGR mouse navigation
"""

import os
import re
import select
import shutil
import sys

try:
    import termios
    import tty
except ImportError:
    termios = None
    tty = None

from cli.terminal_box import MIN_BOX_WIDTH, get_target_box_width, read_raw_bytes, truncate
from cli.terminal_theme import (
    ANSI_RE,
    BOLD,
    CYAN,
    GRAY,
    GREEN,
    MAGENTA,
    RED,
    RESET,
    WHITE,
    YELLOW,
    get_app_color,
    hex_to_ansi_bg,
    hex_to_ansi_fg,
    resolve_theme,
    supports_truecolor,
    visible_width,
)
from core import boinc_rpc

# Braille dot bitmasks indexed by [dy][dx] for dy in 0..3, dx in 0..1
_BRAILLE_BITS = (
    (0x01, 0x08),
    (0x02, 0x10),
    (0x04, 0x20),
    (0x40, 0x80),
)

_VBAR_BLOCKS = " ▁▂▃▄▅▆▇█"
_HBAR_BLOCKS = " ▏▎▍▌▋▊▉█"

# 3-stop RGB vertical gradients (bottom -> mid -> top) matching btop aesthetic
_GRADIENTS = {
    "cyan": ((12, 92, 150), (0, 192, 240), (140, 248, 255)),
    "green": ((14, 108, 66), (36, 206, 118), (152, 255, 190)),
    "amber": ((142, 74, 16), (238, 168, 32), (255, 230, 128)),
    "purple": ((72, 34, 134), (156, 86, 238), (226, 174, 255)),
    "coral": ((136, 44, 78), (228, 96, 140), (255, 182, 204)),
}

_GRADIENT_ORDER = ("cyan", "green", "amber", "purple", "coral")

_ANSI16_FALLBACK = {
    "cyan": (CYAN, CYAN),
    "green": (GREEN, GREEN),
    "amber": (YELLOW, YELLOW),
    "purple": (MAGENTA, WHITE),
    "coral": (MAGENTA, YELLOW),
}

_SGR_MOUSE_RE = re.compile(r"^\x1b\[<(\d+);(\d+);(\d+)([Mm])")


def is_linux_console(env=None):
    e = os.environ if env is None else env
    return (e.get("TERM") or "").strip().lower() == "linux"


def supports_braille(env=None):
    """Return True when terminal supports 2x4 Unicode Braille plots (False on Linux tty1)."""
    return not is_linux_console(env)


def _lerp_rgb(c0, c1, t):
    tt = max(0.0, min(1.0, float(t)))
    return (
        int(round(c0[0] + (c1[0] - c0[0]) * tt)),
        int(round(c0[1] + (c1[1] - c0[1]) * tt)),
        int(round(c0[2] + (c1[2] - c0[2]) * tt)),
    )


def _gradient_fg(name, frac, truecolor=True):
    t = max(0.0, min(1.0, float(frac)))
    if not truecolor:
        lo, hi = _ANSI16_FALLBACK.get(name, (CYAN, CYAN))
        return (BOLD + hi) if t >= 0.55 else lo
    c0, c1, c2 = _GRADIENTS.get(name, _GRADIENTS["cyan"])
    if t < 0.5:
        r, g, b = _lerp_rgb(c0, c1, t * 2.0)
    else:
        r, g, b = _lerp_rgb(c1, c2, (t - 0.5) * 2.0)
    return f"\033[38;2;{r};{g};{b}m"


def _fmt_axis_num(val):
    v = float(val or 0.0)
    av = abs(v)
    if av >= 1_000_000_000:
        return f"{v / 1_000_000_000:.2f}B"
    if av >= 1_000_000:
        return f"{v / 1_000_000:.2f}M"
    if av >= 10_000:
        return f"{v / 1_000:.1f}k"
    if av >= 1000:
        return f"{v / 1_000:.2f}k"
    if av >= 100:
        return f"{v:.0f}"
    if av >= 10:
        return f"{v:.1f}"
    return f"{v:.2f}" if av > 0 else "0"


def _resample_linear(values, target_len):
    n = len(values)
    if target_len <= 0 or n == 0:
        return []
    if n == 1:
        return [float(values[0])] * target_len
    if target_len == 1:
        return [float(values[-1])]
    out = []
    scale = (n - 1) / float(target_len - 1)
    for i in range(target_len):
        pos = i * scale
        lo = int(pos)
        hi = min(n - 1, lo + 1)
        frac = pos - lo
        out.append(float(values[lo]) * (1.0 - frac) + float(values[hi]) * frac)
    return out


def _hbar(frac, width, grad_name="cyan", truecolor=True):
    w = max(1, int(width))
    f = max(0.0, min(1.0, float(frac)))
    total_eighths = int(round(f * w * 8))
    full, rem = divmod(total_eighths, 8)
    parts = []
    fg = _gradient_fg(grad_name, 0.72, truecolor=truecolor)
    if full > 0:
        parts.append(fg + ("█" * full))
    if rem > 0 and full < w:
        parts.append(fg + _HBAR_BLOCKS[rem])
        full += 1
    if full < w:
        parts.append(GRAY + ("─" * (w - full)))
    return "".join(parts) + RESET


def render_area_chart(
    values,
    dates=None,
    width=64,
    height=10,
    gradient="cyan",
    use_braille=True,
    truecolor=True,
    bg_ansi="",
):
    """Render a btop-style filled area plot (2x4 Braille or 1/8 vertical blocks) with Y/X axes."""
    w_chars = max(20, int(width))
    h_rows = max(4, int(height))
    vals = [float(v) for v in (values or [])]
    if not vals:
        return [f"{bg_ansi}{GRAY}  (No data points available){RESET}"]

    v_min = min(vals)
    v_max = max(vals)
    if v_max <= v_min:
        v_min = max(0.0, v_min - 1.0)
        v_max = v_min + 2.0
    span = v_max - v_min

    y_lbl_w = 8
    plot_w = max(12, w_chars - y_lbl_w - 2)

    lines = []
    if use_braille:
        px_w = plot_w * 2
        px_h = h_rows * 4
        sampled = _resample_linear(vals, px_w)
        grid = [[0] * plot_w for _ in range(h_rows)]
        for x, val in enumerate(sampled):
            norm = max(0.0, min(1.0, (val - v_min) / span))
            top_y = int(round((1.0 - norm) * (px_h - 1)))
            cx = x // 2
            dx = x % 2
            for y in range(top_y, px_h):
                cy = y // 4
                dy = y % 4
                grid[cy][cx] |= _BRAILLE_BITS[dy][dx]

        for r in range(h_rows):
            row_frac = 1.0 - (r / float(max(1, h_rows - 1)))
            if r == 0:
                yl = _fmt_axis_num(v_max)
            elif r == h_rows // 2:
                yl = _fmt_axis_num(v_min + span * 0.5)
            elif r == h_rows - 1:
                yl = _fmt_axis_num(v_min)
            else:
                yl = ""
            fg = _gradient_fg(gradient, row_frac, truecolor=truecolor)
            chars = "".join(chr(0x2800 + mask) for mask in grid[r])
            lines.append(f"{bg_ansi}{GRAY}{yl:>{y_lbl_w}} ┤{RESET}{bg_ansi}{fg}{chars}{RESET}{bg_ansi}")
    else:
        sampled = _resample_linear(vals, plot_w)
        for r in range(h_rows):
            row_frac = 1.0 - (r / float(max(1, h_rows - 1)))
            if r == 0:
                yl = _fmt_axis_num(v_max)
            elif r == h_rows // 2:
                yl = _fmt_axis_num(v_min + span * 0.5)
            elif r == h_rows - 1:
                yl = _fmt_axis_num(v_min)
            else:
                yl = ""
            fg = _gradient_fg(gradient, row_frac, truecolor=truecolor)
            row_chars = []
            row_bottom_frac = (h_rows - 1 - r) / float(h_rows)
            row_top_frac = (h_rows - r) / float(h_rows)
            for val in sampled:
                norm = max(0.0, min(1.0, (val - v_min) / span))
                if norm >= row_top_frac:
                    row_chars.append("█")
                elif norm <= row_bottom_frac:
                    row_chars.append(" ")
                else:
                    sub = (norm - row_bottom_frac) / (row_top_frac - row_bottom_frac)
                    idx = max(1, min(8, int(round(sub * 8))))
                    row_chars.append(_VBAR_BLOCKS[idx])
            lines.append(f"{bg_ansi}{GRAY}{yl:>{y_lbl_w}} ┤{RESET}{bg_ansi}{fg}{''.join(row_chars)}{RESET}{bg_ansi}")

    # X axis bar
    lines.append(f"{bg_ansi}{' ' * y_lbl_w} {GRAY}└{'─' * plot_w}{RESET}{bg_ansi}")

    # Date labels along X axis
    d_list = list(dates or [])
    if d_list:
        d_start = str(d_list[0])
        d_mid = str(d_list[len(d_list) // 2]) if len(d_list) >= 3 else ""
        d_end = str(d_list[-1])
        if d_mid and plot_w >= len(d_start) + len(d_mid) + len(d_end) + 6:
            left_gap = max(1, (plot_w - len(d_mid)) // 2 - len(d_start))
            right_gap = max(1, plot_w - len(d_start) - left_gap - len(d_mid) - len(d_end))
            x_lbl = f"{d_start}{' ' * left_gap}{d_mid}{' ' * right_gap}{d_end}"
        else:
            gap = max(1, plot_w - len(d_start) - len(d_end))
            x_lbl = f"{d_start}{' ' * gap}{d_end}"
        x_lbl = x_lbl[:plot_w]
        lines.append(f"{bg_ansi}{' ' * (y_lbl_w + 2)}{GRAY}{x_lbl}{RESET}{bg_ansi}")

    return lines


def _truncate_ansi(text, max_cols):
    """Truncate ANSI-styled text strictly by visible display columns without breaking escapes."""
    if visible_width(text) <= max_cols:
        return text
    if max_cols <= 1:
        return "…"[:max_cols] + RESET
    out = []
    cur = 0
    pos = 0
    limit = max_cols - 1
    for m in ANSI_RE.finditer(text):
        seg = text[pos:m.start()]
        for ch in seg:
            cw = visible_width(ch)
            if cur + cw > limit:
                return "".join(out) + "…" + RESET
            out.append(ch)
            cur += cw
        out.append(m.group(0))
        pos = m.end()
    for ch in text[pos:]:
        cw = visible_width(ch)
        if cur + cw > limit:
            return "".join(out) + "…" + RESET
        out.append(ch)
        cur += cw
    return "".join(out)


def _pad_right(text, width):
    pad = max(0, int(width) - visible_width(text))
    return text + (" " * pad)


def _box_line(content, inner_w, bg_ansi, accent):
    text = _truncate_ansi(content, inner_w)
    padded = _pad_right(text, inner_w)
    # Re-apply background after any inner RESET so dark theme fills the whole row cleanly
    if bg_ansi:
        padded = padded.replace(RESET, RESET + bg_ansi)
    return f"{bg_ansi}{accent}│{RESET}{bg_ansi} {padded} {accent}│{RESET}"


def _box_sep(inner_w, bg_ansi, accent, left="├", right="┤"):
    return f"{bg_ansi}{accent}{left}{'─' * (inner_w + 2)}{right}{RESET}"


def build_statistics_frame(
    active_host,
    cfg,
    stats,
    state,
    width=None,
    height=None,
    use_braille=None,
    truecolor=None,
):
    """Build a complete btop-style framed Credit Statistics TUI screen + mouse hitboxes.

    Returns `(lines, hitboxes)` where every line has identical `visible_width`.
    """
    term_sz = shutil.get_terminal_size((100, 36))
    target_w = max(MIN_BOX_WIDTH, int(width) if width else get_target_box_width())
    target_h = max(24, int(height) if height else term_sz.lines)
    inner_w = target_w - 4  # "│ " + inner_w + " │"

    th = resolve_theme(cfg)
    tc = supports_truecolor() if truecolor is None else bool(truecolor)
    braille = supports_braille() if use_braille is None else bool(use_braille)
    bg_ansi = hex_to_ansi_bg(th["bg_hex"]) if tc else ""
    accent = hex_to_ansi_fg(th["accent_hex"]) if tc else CYAN

    host_label = (active_host or {}).get("name") or (active_host or {}).get("host") or "Localhost"
    proj_idx = int((state or {}).get("proj_idx", 0))
    metric_idx = int((state or {}).get("metric_idx", 0))
    err_msg = (state or {}).get("err") or ""

    metric = boinc_rpc.STATS_METRICS[metric_idx % len(boinc_rpc.STATS_METRICS)]
    metric_lbl = boinc_rpc.STATS_METRIC_LABELS[metric]
    mode_tag = "Braille 2×4" if braille else "Blocks"

    lines = []
    hitboxes = []  # (row_1based, col_start_1based, col_end_1based, action_str)

    # Top border
    lines.append(f"{bg_ansi}{accent}╭{'─' * (inner_w + 2)}╮{RESET}")

    # Header bar
    hdr_left = f"{BOLD}{accent}📈 CREDIT STATISTICS{RESET} {GRAY}—{RESET} {BOLD}{WHITE}{host_label}{RESET}"
    hdr_right = f"{GRAY}[m]{RESET} {BOLD}{WHITE}{metric_lbl}{RESET}  {GRAY}[g]{RESET} {CYAN}{mode_tag}{RESET}"
    gap = max(2, inner_w - visible_width(hdr_left) - visible_width(hdr_right))
    lines.append(_box_line(f"{hdr_left}{' ' * gap}{hdr_right}", inner_w, bg_ansi, accent))

    # Shortcut / clickable controls bar (row 3)
    ctrl_parts = [
        ("PREV_PROJ", f"{CYAN}[◀/p]{WHITE} Prev"),
        ("NEXT_PROJ", f"{CYAN}[▶/n]{WHITE} Next"),
        ("CYCLE_METRIC", f"{GREEN}[m]{WHITE} Metric"),
        ("TOGGLE_BRAILLE", f"{YELLOW}[g]{WHITE} {'Blocks' if braille else 'Braille'}"),
        ("REFRESH", f"{CYAN}[r]{WHITE} Refresh"),
        ("QUIT", f"{RED}[q/Esc]{WHITE} Return"),
    ]
    row_num = len(lines) + 1
    col_cursor = 3  # after "│ "
    ctrl_rendered = []
    for idx_c, (act, lbl) in enumerate(ctrl_parts):
        w_lbl = visible_width(lbl)
        hitboxes.append((row_num, col_cursor, col_cursor + w_lbl - 1, act))
        ctrl_rendered.append(lbl)
        col_cursor += w_lbl + 3  # " │ "
    lines.append(_box_line(f" {GRAY}│{RESET} ".join(ctrl_rendered), inner_w, bg_ansi, accent))
    lines.append(_box_sep(inner_w, bg_ansi, accent))

    if err_msg:
        lines.append(_box_line(f"{RED}Error fetching statistics: {err_msg}{RESET}", inner_w, bg_ansi, accent))
        lines.append(f"{bg_ansi}{accent}╰{'─' * (inner_w + 2)}╯{RESET}")
        return lines, hitboxes

    if not stats:
        lines.append(_box_line(f"{GRAY}No credit statistics reported by this BOINC host yet.{RESET}", inner_w, bg_ansi, accent))
        lines.append(f"{bg_ansi}{accent}╰{'─' * (inner_w + 2)}╯{RESET}")
        return lines, hitboxes

    proj_idx = proj_idx % len(stats)
    proj = stats[proj_idx]
    p_col = get_app_color(proj["name"])
    grad_name = _GRADIENT_ORDER[proj_idx % len(_GRADIENT_ORDER)]
    days = proj.get("days") or []
    summary = boinc_rpc.summarize_statistics_series(days, metric)

    # Project title + KPI summary strip
    sign = "+" if summary["delta"] >= 0 else ""
    d_col = GREEN if summary["delta"] >= 0 else RED
    kpi_top = (
        f"{BOLD}{p_col}◈ {proj['name']}{RESET} {GRAY}({proj_idx + 1}/{len(stats)}){RESET}"
        f"   {GRAY}Latest:{RESET} {BOLD}{CYAN}{boinc_rpc.fmt_credit(summary['latest'])}{RESET}"
        f"   {GRAY}Δ:{RESET} {BOLD}{d_col}{sign}{boinc_rpc.fmt_credit(summary['delta'])}{RESET}"
    )
    lines.append(_box_line(kpi_top, inner_w, bg_ansi, accent))

    kpi_sub = (
        f"{GRAY}Min/Max:{RESET} {WHITE}{boinc_rpc.fmt_credit(summary['min_val'])}{RESET}"
        f"{GRAY}/{RESET}{WHITE}{boinc_rpc.fmt_credit(summary['max_val'])}{RESET}"
        f"   {GRAY}Range:{RESET} {WHITE}{summary['first_date']} → {summary['last_date']}{RESET}"
        f" {GRAY}({summary['count']} pts, {summary['span_days']}d span){RESET}"
    )
    lines.append(_box_line(kpi_sub, inner_w, bg_ansi, accent))
    lines.append(_box_sep(inner_w, bg_ansi, accent))

    # Calculate chart height dynamically so both chart and project list fit inside target_h
    max_proj_rows = min(len(stats), max(3, min(8, target_h // 4)))
    reserved_rows = 11 + max_proj_rows
    chart_h = max(7, min(14, target_h - reserved_rows))

    values = [d.get(metric, 0.0) for d in days]
    x_dates = [d.get("short_date") or d.get("date_str", "") for d in days]
    chart_lines = render_area_chart(
        values,
        dates=x_dates,
        width=inner_w,
        height=chart_h,
        gradient=grad_name,
        use_braille=braille,
        truecolor=tc,
        bg_ansi=bg_ansi,
    )
    for cl in chart_lines:
        lines.append(_box_line(cl, inner_w, bg_ansi, accent))

    # Bottom All-Projects comparison table with proportional 1/8 bars
    lines.append(_box_sep(inner_w, bg_ansi, accent))
    total_metric = sum(max(0.0, float(p["latest"].get(metric, 0.0))) for p in stats)
    max_metric = max((float(p["latest"].get(metric, 0.0)) for p in stats), default=0.0)
    lines.append(
        _box_line(
            f"{BOLD}{WHITE}ALL PROJECTS — {metric_lbl.upper()}{RESET}   "
            f"{GRAY}Total: {boinc_rpc.fmt_credit(total_metric)}  (Click or press 1-{min(9, len(stats))} to inspect){RESET}",
            inner_w,
            bg_ansi,
            accent,
        )
    )

    name_w = min(26, max(16, inner_w // 4))
    bar_w = max(12, inner_w - name_w - 34)
    for idx_p, p in enumerate(stats[:max_proj_rows]):
        is_sel = idx_p == proj_idx
        marker = f"{BOLD}{accent}▸{RESET}" if is_sel else " "
        col = get_app_color(p["name"])
        p_grad = _GRADIENT_ORDER[idx_p % len(_GRADIENT_ORDER)]
        val = float(p["latest"].get(metric, 0.0))
        share = (val / total_metric * 100.0) if total_metric > 0 else 0.0
        bar_frac = (val / max_metric) if max_metric > 0 else 0.0
        bar_s = _hbar(bar_frac, bar_w, grad_name=p_grad, truecolor=tc)
        row_txt = (
            f"{marker} {GRAY}[{idx_p + 1}]{RESET} "
            f"{BOLD if is_sel else ''}{col}{truncate(p['name'], name_w):<{name_w}}{RESET} "
            f"{bar_s} {BOLD if is_sel else ''}{CYAN}{boinc_rpc.fmt_credit(val):>12}{RESET} "
            f"{GRAY}{share:5.1f}%{RESET}"
        )
        r_num = len(lines) + 1
        hitboxes.append((r_num, 2, target_w - 1, f"SELECT_PROJ:{idx_p}"))
        lines.append(_box_line(row_txt, inner_w, bg_ansi, accent))

    lines.append(f"{bg_ansi}{accent}╰{'─' * (inner_w + 2)}╯{RESET}")
    return lines, hitboxes


def _read_chart_input(fd, hitboxes, timeout=0.2):
    """Read a single raw-mode keypress or SGR mouse click for the interactive chart viewer."""
    if sys.platform == "win32":
        data = read_raw_bytes(timeout)
    else:
        rlist, _, _ = select.select([fd], [], [], timeout)
        if not rlist:
            return None
        data = os.read(fd, 64)
    if not data:
        return None
    text = data.decode("utf-8", errors="ignore")

    m = _SGR_MOUSE_RE.match(text)
    if m:
        btn = int(m.group(1))
        col = int(m.group(2))
        row = int(m.group(3))
        ev = m.group(4)
        if ev == "M":
            if btn == 64:
                return "PREV_PROJ"
            if btn == 65:
                return "NEXT_PROJ"
            if btn == 0:
                for r_hb, c1, c2, act in hitboxes:
                    if row == r_hb and c1 <= col <= c2:
                        return act
        return None

    if data in (b"q", b"Q", b"\x1b", b"\r", b"\n", b"\x03"):
        return "QUIT"
    if data in (b"\x1b[D", b"p", b"P", b"-", b"h", b"k", b"\x1b[A"):
        return "PREV_PROJ"
    if data in (b"\x1b[C", b"n", b"N", b"+", b"l", b"j", b"\x1b[B"):
        return "NEXT_PROJ"
    if data in (b"m", b"M", b"\t"):
        return "CYCLE_METRIC"
    if data in (b"g", b"G"):
        return "TOGGLE_BRAILLE"
    if data in (b"r", b"R"):
        return "REFRESH"
    if len(data) == 1 and b"1" <= data <= b"9":
        return f"SELECT_PROJ:{int(data.decode()) - 1}"
    return None


def run_statistics_viewer(active_host, data_dir, cfg=None, projects=None):
    """Run the flicker-free raw-mode btop-style Credit Statistics viewer."""
    host_cfg = active_host or {}
    h_addr, h_pass = host_cfg.get("host"), host_cfg.get("passwd")
    state = {"proj_idx": 0, "metric_idx": 0, "err": ""}
    use_braille = supports_braille()
    tc = supports_truecolor()

    stats, err = boinc_rpc.get_statistics(
        cwd=data_dir, host=h_addr, passwd=h_pass, projects=projects
    )
    if err:
        state["err"] = err
        stats = []

    fd = sys.stdin.fileno()
    old_settings = None
    if termios is not None and tty is not None:
        try:
            old_settings = termios.tcgetattr(fd)
            tty.setraw(fd)
        except Exception:
            old_settings = None

    sys.stdout.write("\033[?25l\033[?1000h\033[?1006h\033[2J\033[H")
    sys.stdout.flush()
    try:
        while True:
            lines, hitboxes = build_statistics_frame(
                host_cfg,
                cfg or {},
                stats,
                state,
                use_braille=use_braille,
                truecolor=tc,
            )
            # In raw mode, emit \r\n and clear trailing screen cleanly
            frame = "\033[H" + "\r\n".join(lines) + "\033[J"
            sys.stdout.write(frame)
            sys.stdout.flush()

            act = _read_chart_input(fd, hitboxes, timeout=0.5)
            if not act:
                continue
            if act == "QUIT":
                return ""
            if act == "PREV_PROJ" and stats:
                state["proj_idx"] = (state["proj_idx"] - 1) % len(stats)
            elif act == "NEXT_PROJ" and stats:
                state["proj_idx"] = (state["proj_idx"] + 1) % len(stats)
            elif act == "CYCLE_METRIC":
                state["metric_idx"] = (state["metric_idx"] + 1) % len(boinc_rpc.STATS_METRICS)
            elif act == "TOGGLE_BRAILLE":
                use_braille = not use_braille
            elif act == "REFRESH":
                stats, err = boinc_rpc.get_statistics(
                    cwd=data_dir, host=h_addr, passwd=h_pass, projects=projects
                )
                state["err"] = err or ""
                stats = stats or []
            elif act.startswith("SELECT_PROJ:") and stats:
                try:
                    idx = int(act.split(":", 1)[1])
                    if 0 <= idx < len(stats):
                        state["proj_idx"] = idx
                except ValueError:
                    pass
    finally:
        if old_settings is not None:
            try:
                termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
            except Exception:
                pass
        sys.stdout.write("\033[?1006l\033[?1000l\033[?25h")
        sys.stdout.flush()
