import json
import os
import sys


def get_config_dir(platform_name=None, env=None):
    """Return OS-appropriate config directory (AppData on Windows, ~/.config on POSIX)."""
    plat = platform_name or sys.platform
    environ = os.environ if env is None else env
    if plat == "win32":
        appdata = (environ.get("APPDATA") or "").strip()
        if appdata:
            return os.path.join(appdata, "boinc-mon")
        return os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "boinc-mon")
    return os.path.expanduser("~/.config/boinc-watch")


CONFIG_DIR = get_config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_CONFIG = {
    "refresh_seconds": 2,
    "rpc_timeout_seconds": 4.0,
    "message_count": 6,
    "remember_window_size": False,
    "window_width": 1440,
    "window_height": 820,
    "window_maximized": False,
    "ui_font_scale": 100,
    "log_font_size": 12,
    "tray_enabled": True,
    "minimize_to_tray": False,
    "notify_notices": True,
    "notify_task_errors": True,
    "notify_high_temp": True,
    "notify_host_offline": True,
    "temp_alert_cpu_c": 85,
    "temp_alert_gpu_c": 90,
    "check_updates": True,
    "last_update_check": 0,
    "latest_known_version": "",
    "latest_known_url": "",
    "dismissed_update_version": "",
    "theme": {
        "preset": "Xed Cobalt",
        "bg_hex": "#001b33",
        "accent_hex": "#00d7ff",
    },
    "hosts": [
        {
            "name": "Localhost",
            "host": None,
            "passwd": None,
            "ssh_user": None,
            "ssh_port": 22,
            "ssh_enabled": True,
        }
    ],
    "saved_projects": [],
    "last_attach_email": "",
    "custom_prefixes": {},
}

def load_config():
    """Load config from ~/.config/boinc-watch/config.json with safe defaults."""
    os.makedirs(CONFIG_DIR, exist_ok=True)

    if not os.path.isfile(CONFIG_PATH):
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        save_config(cfg)
        return cfg

    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_cfg = json.load(f)
    except (OSError, json.JSONDecodeError):
        return json.loads(json.dumps(DEFAULT_CONFIG))

    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    merged.update({k: v for k, v in user_cfg.items() if k != "theme"})
    if isinstance(user_cfg.get("theme"), dict):
        merged["theme"].update(user_cfg["theme"])
    if not merged.get("hosts"):
        merged["hosts"] = DEFAULT_CONFIG["hosts"]
    if not isinstance(merged.get("saved_projects"), list):
        merged["saved_projects"] = []
    return merged

def save_config(cfg):
    """Write configuration dictionary cleanly to JSON."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

