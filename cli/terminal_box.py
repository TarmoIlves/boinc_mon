import shutil
import os
import re
import select
import sys
import time
try:
    import msvcrt
except ImportError:
    msvcrt = None
from cli.terminal_theme import (
    BOLD,
    GRAY,
    GREEN,
    PARTIAL_BLOCKS,
    RED,
    RESET,
    YELLOW,
    visible_width,
)

MIN_BOX_WIDTH = 76

def get_target_box_width():
    cols = shutil.get_terminal_size((120, 36)).columns
    return max(76, cols - 4)


def compute_scroll_window(total, selected_row, window_size, scroll_offset=0):
    """Compute a clamped (start, end, selected_row, scroll_offset) list viewport."""
    if total <= 0:
        return 0, 0, 0, 0
    win = max(1, int(window_size))
    sel = max(0, min(int(selected_row), total - 1))
    if total <= win:
        return 0, total, sel, 0
    offset = max(0, min(int(scroll_offset), total - win))
    if sel < offset:
        offset = sel
    elif sel >= offset + win:
        offset = sel - win + 1
    return offset, offset + win, sel, offset
MOUSE_SGR_RE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")

# Clickable regions updated on each render: list of (row_min, row_max, col_start, col_end, action_str)
_hitboxes = []

def set_hitboxes(boxes):
    global _hitboxes
    _hitboxes = boxes

def paint_bg(text, bg):
    return f"{bg}{text.replace(RESET, RESET + bg)}{RESET}"

def truncate(text, max_len):
    return text if len(text) <= max_len else text[: max_len - 3] + "..."

def make_progress_bar(frac, width=22):
    try:
        frac = max(0.0, min(1.0, float(frac)))
    except (ValueError, TypeError):
        return f"{GRAY}{'─' * width}   N/A{RESET}"

    pct = frac * 100
    bar_color = RED if pct < 25 else (YELLOW if pct < 75 else GREEN)

    total_eighths = int(round(frac * width * 8))
    full = total_eighths // 8
    rem = total_eighths % 8

    filled = "█" * full
    partial = PARTIAL_BLOCKS[rem] if full < width else ""
    empty = "─" * (width - full - (1 if partial else 0))

    return f"{bar_color}{filled}{partial}{GRAY}{empty}{RESET} {BOLD}{bar_color}{pct:5.1f}%{RESET}"

def _item_text(item):
    return item[0] if isinstance(item, tuple) else item


def render_box(items, bg_ansi, min_width=MIN_BOX_WIDTH):
    content_widths = [visible_width(_item_text(line)) for line in items if line is not None]
    inner_width = max([min_width] + content_widths)

    lines = [paint_bg(f"{GRAY}╭{'─' * (inner_width + 2)}╮{RESET}", bg_ansi)]
    for item in items:
        if item is None:
            lines.append(paint_bg(f"{GRAY}├{'─' * (inner_width + 2)}┤{RESET}", bg_ansi))
        elif isinstance(item, tuple):
            text, row_bg = item
            pad = max(0, inner_width - visible_width(text))
            eff_bg = row_bg or bg_ansi
            left_b = paint_bg(f"{GRAY}│{RESET}", bg_ansi)
            inner = paint_bg(f" {text}{' ' * pad} ", eff_bg)
            right_b = paint_bg(f"{GRAY}│{RESET}", bg_ansi)
            lines.append(f"{left_b}{inner}{right_b}")
        else:
            pad = max(0, inner_width - visible_width(item))
            lines.append(paint_bg(f"{GRAY}│{RESET} {item}{' ' * pad} {GRAY}│{RESET}", bg_ansi))
    lines.append(paint_bg(f"{GRAY}╰{'─' * (inner_width + 2)}╯{RESET}", bg_ansi))
    return "\n".join(lines)

# Windows console extended scan codes (after '\x00' or '\xe0' from msvcrt.getwch)
_WINDOWS_EXT_KEY_MAP = {
    "H": b"\x1b[A",   # Up
    "P": b"\x1b[B",   # Down
    "K": b"\x1b[D",   # Left
    "M": b"\x1b[C",   # Right
    "I": b"\x1b[5~",  # PageUp
    "Q": b"\x1b[6~",  # PageDown
    "S": b"\x1b[3~",  # Delete
    "R": b"\x1b[2~",  # Insert
    ";": b"\x1bOP",   # F1
}


def enable_windows_vt_mode():
    """Enable UTF-8 and ANSI/VT100 24-bit color processing on Windows 10/11 consoles."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleOutputCP(65001)
        kernel32.SetConsoleCP(65001)
    except Exception:
        pass
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if handle and kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            kernel32.SetConsoleMode(handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING)
            return True
    except Exception:
        pass
    return False


def _translate_windows_key(first_ch, read_next_fn=None, has_more_fn=None):
    """Translate a Windows msvcrt.getwch() character (plus extended/VT tail) to POSIX bytes."""
    if not first_ch:
        return b""
    if first_ch in ("\x00", "\xe0"):
        code = read_next_fn() if callable(read_next_fn) else ""
        return _WINDOWS_EXT_KEY_MAP.get(code, b"")
    if first_ch == "\x1b" and callable(read_next_fn) and callable(has_more_fn):
        buf = [first_ch]
        for _ in range(32):
            if not has_more_fn():
                break
            buf.append(read_next_fn())
        return "".join(buf).encode("utf-8", errors="ignore")
    return first_ch.encode("utf-8", errors="ignore")


def _read_raw_bytes_windows(timeout):
    """Non-blocking console keypress reader on Windows using stdlib msvcrt."""
    if msvcrt is None:
        time.sleep(timeout)
        return b""
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            return _translate_windows_key(ch, msvcrt.getwch, msvcrt.kbhit)
        rem = deadline - time.monotonic()
        if rem <= 0:
            return b""
        time.sleep(min(0.015, rem))


def read_raw_bytes(timeout):
    """Cross-platform non-blocking raw terminal input reader (POSIX select / Windows msvcrt)."""
    if not sys.stdin.isatty():
        time.sleep(timeout)
        return b""
    if sys.platform == "win32":
        return _read_raw_bytes_windows(timeout)
    rlist, _, _ = select.select([sys.stdin], [], [], timeout)
    if not rlist:
        return b""
    return os.read(sys.stdin.fileno(), 64)


def read_input(timeout):
    data = read_raw_bytes(timeout)
    if not data:
        return None

    m = MOUSE_SGR_RE.search(data)
    if m:
        btn = int(m.group(1))
        col = int(m.group(2))
        row = int(m.group(3))
        action = m.group(4)
        if btn == 0 and action == b"M":
            for r_min, r_max, c_min, c_max, act in _hitboxes:
                if r_min <= row <= r_max and c_min <= col <= c_max:
                    return act
        if action == b"M" and btn == 64:
            return "ROW_UP"
        if action == b"M" and btn == 65:
            return "ROW_DOWN"
        return None

    if data in (b"\x03", b"q", b"Q"):
        return "QUIT"
    if data in (b"\x1b[D", b"\x1bOD", b"h"):
        return "PREV_HOST"
    if data == b"H":
        return "SELECT_HOST"
    if data in (b"\x1b[C", b"\x1bOC", b"l"):
        return "NEXT_HOST"
    if data == b"L":
        return "TOGGLE_ALL_HOSTS_LOG"
    if data in (b"\x1b[A", b"\x1bOA", b"k", b"K"):
        return "ROW_UP"
    if data in (b"\x1b[B", b"\x1bOB", b"j", b"J"):
        return "ROW_DOWN"
    if data == b"\x1b[5~":
        return "PAGE_UP"
    if data == b"\x1b[6~":
        return "PAGE_DOWN"
    if data == b" ":
        return "ROW_TOGGLE"
    if data in (b"\r", b"\n", b"v"):
        return "ROW_PROPS"
    if data == b"V":
        return "UPDATE_INFO"
    if data in (b"i", b"I"):
        return "HOST_PROPS"
    if data in (b"x", b"X", b"\x1b[3~"):
        return "ROW_ABORT"
    if data == b"\t":
        return "NEXT_TAB"
    if data == b"1":
        return "TAB_0"
    if data == b"2":
        return "TAB_1"
    if data == b"3":
        return "TAB_2"
    if data == b"4":
        return "TAB_3"
    if data == b"5":
        return "TAB_4"
    if data in (b"u", b"U"):
        return "UPDATE_ALL"
    if data in (b"f", b"F"):
        return "FLEET_BULK"
    if data == b"m":
        return "CYCLE_LOG_FILTER"
    if data == b"M":
        return "LOG_SEARCH"
    if data in (b"e", b"E"):
        return "LOG_EXPORT"
    if data == b"/":
        return "CYCLE_TASK_FILTER"
    if data == b"\\":
        return "TASK_SEARCH"
    if data in (b"+", b"=", b"\x1b[2~"):
        return "TASK_MARK_TOGGLE"
    if data == b"*":
        return "TASK_MARK_ALL"
    if data == b"r":
        return "TASK_BATCH_RESUME"
    if data == b"o":
        return "CYCLE_TASK_SORT"
    if data == b"O":
        return "TOGGLE_TASK_SORT_DIR"
    if data in (b"?", b"\x1bOP", b"\x1b[[A"):
        return "HELP"
    if data == b"z":
        return "SNOOZE_CPU"
    if data == b"Z":
        return "SNOOZE_GPU"
    if data in (b"c", b"C"):
        return "CYCLE_CPU"
    if data == b"g":
        return "CYCLE_GPU"
    if data == b"G":
        return "STATISTICS"
    if data == b"a":
        return "ATTACH_PROJECT"
    if data == b"A":
        return "TOGGLE_ALL_HOSTS_TASKS"
    if data == b"d":
        return "DETACH_PROJECT"
    if data == b"D":
        return "DISK_USAGE"
    if data == b"t":
        return "CYCLE_THEME"
    if data == b"T":
        return "THEME_PICKER"
    if data in (b"s", b"S"):
        return "SSH_AUTH"
    if data == b"p":
        return "COMPUTING_PREFS"
    if data == b"P":
        return "PROJ_PROPS"
    if data == b"n":
        return "CYCLE_NET"
    if data == b"N":
        return "NOTICES"
    if data in (b"b", b"B"):
        return "RUN_BENCH"
    if data == b"R":
        return "READ_CC_CFG"
    if data in (b"y", b"Y"):
        return "PROXY_SETTINGS"
    if data == b"W":
        return "SHUTDOWN_CLIENT"
    if data == b"!":
        return "RULES_MANAGER"
    if data == b"@":
        return "APP_CONFIG"
    if data == b"#":
        return "TASK_COLUMNS"
    return None

