import os
import re
import sys
import unicodedata

from core.themes import APP_HEX_PALETTE, PRESET_THEMES, resolve_theme

RESET = "\033[0m"
BOLD = "\033[1m"

RED = "\033[91m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
BLUE = "\033[94m"
MAGENTA = "\033[95m"
CYAN = "\033[96m"
WHITE = "\033[97m"
GRAY = "\033[90m"

APP_PALETTE = [CYAN, MAGENTA, BLUE, YELLOW, GREEN]
PARTIAL_BLOCKS = ["", "▏", "▎", "▍", "▌", "▋", "▊", "▉"]

ICON_TITLE = "⚡"
ICON_PROJECT = "◈"
ICON_RUNNING = "●"
ICON_QUEUED = "◷"
ICON_SYS = "💻"
ICON_GPU = "📟"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

def hex_to_ansi_bg(hex_color, fallback="\033[48;2;0;27;51m"):
    if not isinstance(hex_color, str):
        return fallback
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return fallback
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return f"\033[48;2;{r};{g};{b}m"
    except ValueError:
        return fallback

def get_app_color(name):
    if name == "BOINC":
        return CYAN
    return APP_PALETTE[sum(ord(c) for c in name) % len(APP_PALETTE)]

def visible_width(text):
    clean = ANSI_RE.sub("", text)
    width = 0
    for ch in clean:
        if unicodedata.combining(ch):
            continue
        eaw = unicodedata.east_asian_width(ch)
        width += 2 if eaw in ("W", "F") else 1
    return width
def supports_truecolor(env=None):
    """Return True on truecolor/24-bit terminals (keeps 16-color tty1 clean)."""
    e = os.environ if env is None else env
    term = (e.get("TERM") or "").strip().lower()
    if term in ("linux", "dumb", "vt100", "vt220"):
        return False
    ct = (e.get("COLORTERM") or "").strip().lower()
    if ct in ("truecolor", "24bit"):
        return True
    if e.get("WT_SESSION") or (e.get("ConEmuANSI") or "").strip().upper() == "ON":
        return True
    if env is None and sys.platform == "win32":
        return True
    return False


def hex_to_ansi_bg_tinted(hex_color, delta=10, fallback=None):
    """Return a slightly lightened 24-bit ANSI background for subtle alternating zebra rows."""
    if not isinstance(hex_color, str):
        return fallback
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return fallback
    try:
        r = min(255, max(0, int(h[0:2], 16) + int(delta)))
        g = min(255, max(0, int(h[2:4], 16) + int(delta)))
        b = min(255, max(0, int(h[4:6], 16) + int(delta)))
        return f"\033[48;2;{r};{g};{b}m"
    except ValueError:
        return fallback


def hex_to_ansi_fg(hex_color, fallback="\033[96m"):
    if not isinstance(hex_color, str):
        return fallback
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return fallback
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return f"\033[38;2;{r};{g};{b}m"
    except ValueError:
        return fallback

