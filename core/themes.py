PRESET_THEMES = {
    "Xed Cobalt": {"bg_hex": "#001b33", "accent_hex": "#00d7ff"},
    "Gridcoin": {"bg_hex": "#160d29", "accent_hex": "#b08cff"},
    "Dracula": {"bg_hex": "#282a36", "accent_hex": "#ff79c6"},
    "Nord": {"bg_hex": "#2e3440", "accent_hex": "#88c0d0"},
    "Gruvbox Dark": {"bg_hex": "#282828", "accent_hex": "#fabd2f"},
    "Matrix": {"bg_hex": "#0d1117", "accent_hex": "#3fb950"},
    "Matrix CRT": {
        "bg_hex": "#030a04",
        "accent_hex": "#00ff41",
        "text_hex": "#b7ffc7",
        "terminal_style": True,
    },
}

DEFAULT_TEXT_HEX = "#f0f4f8"

APP_HEX_PALETTE = [
    "#00d7ff",  # Cyan
    "#ff79c6",  # Magenta
    "#60a5fa",  # Blue
    "#facc15",  # Yellow
    "#4ade80",  # Green
]


def resolve_theme(cfg):
    """Return active theme dict, falling back safely to Xed Cobalt."""
    th = cfg.get("theme", {}) if isinstance(cfg, dict) else {}
    preset = th.get("preset", "Xed Cobalt")
    if preset in PRESET_THEMES:
        base = dict(PRESET_THEMES[preset])
    elif preset == "Custom" and th.get("bg_hex"):
        base = {
            "bg_hex": th.get("bg_hex", "#001b33"),
            "accent_hex": th.get("accent_hex", "#00d7ff"),
        }
        if th.get("text_hex"):
            base["text_hex"] = th["text_hex"]
    else:
        base = dict(PRESET_THEMES["Xed Cobalt"])

    if "terminal_style" in th and th["terminal_style"] is not None:
        if th["terminal_style"] or "terminal_style" in base:
            base["terminal_style"] = bool(th["terminal_style"])
    return base


def get_project_hex(name):
    """Return a consistent hex color for a project/app name across CLI and GTK."""
    if name == "BOINC":
        return "#00d7ff"
    return APP_HEX_PALETTE[sum(ord(c) for c in name) % len(APP_HEX_PALETTE)]


def hex_to_rgb(hex_color, fallback=(0, 27, 51)):
    if not isinstance(hex_color, str):
        return fallback
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return fallback
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return fallback
