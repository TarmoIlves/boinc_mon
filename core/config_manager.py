import json
import os
import sys
import tempfile

PORTABLE_MARKER = "portable.txt"


def _is_dir_writable(path):
    """Accurately check whether a directory is writable (incl. Windows NTFS ACLs)."""
    if not path or not os.path.isdir(path):
        return False
    try:
        with tempfile.NamedTemporaryFile(dir=path, prefix=".boinc_mon_probe_", delete=True):
            pass
        return True
    except OSError:
        return False


def get_config_dir(platform_name=None, env=None, exe_dir=None, is_frozen=None):
    """Return config directory: BOINC_MON_CONFIG_DIR > portable exe dir > OS user profile."""
    plat = platform_name or sys.platform
    environ = os.environ if env is None else env

    override = (environ.get("BOINC_MON_CONFIG_DIR") or "").strip()
    if override:
        return os.path.expanduser(override)

    frozen = getattr(sys, "frozen", False) if is_frozen is None else bool(is_frozen)
    app_dir = exe_dir
    if app_dir is None and frozen:
        app_dir = os.path.dirname(os.path.abspath(sys.executable))
    if app_dir:
        marker = os.path.join(app_dir, PORTABLE_MARKER)
        existing_cfg = os.path.join(app_dir, "config.json")
        if (os.path.isfile(marker) or os.path.isfile(existing_cfg)) and _is_dir_writable(app_dir):
            return app_dir

    if plat == "win32":
        appdata = (environ.get("APPDATA") or "").strip()
        if appdata:
            return os.path.join(appdata, "boinc-mon")
        return os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "boinc-mon")
    return os.path.expanduser("~/.config/boinc-watch")


def is_portable_mode():
    """Return True when active CONFIG_DIR is stored alongside a frozen executable."""
    if not getattr(sys, "frozen", False):
        return False
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    return os.path.normcase(os.path.abspath(CONFIG_DIR)) == os.path.normcase(exe_dir)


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
    try:
        from core import ssh_tunnel
        ssh_tunnel.register_hosts(merged.get("hosts", []))
    except Exception:
        pass
    return merged

def save_config(cfg):
    """Write configuration dictionary cleanly to JSON."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    try:
        from core import ssh_tunnel
        ssh_tunnel.register_hosts((cfg or {}).get("hosts", []))
    except Exception:
        pass

