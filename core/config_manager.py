import json
import os
import re
import sys
import tempfile

PORTABLE_MARKER = "portable.txt"

_SECRET_PATTERNS = (
    (re.compile(r'("(?:passwd|password|account_key|key|rpcpassword)"\s*:\s*")[^"]*(")', re.I), r'\1***REDACTED***\2'),
    (re.compile(r'(<(?:authenticator|passwd_hash|nonce_hash|password)>)[^<]*(</(?:authenticator|passwd_hash|nonce_hash|password)>)', re.I), r'\1***REDACTED***\2'),
    (re.compile(r'(BOINC_MON_SSH_SECRET=)[^\s\'"]+'), r'\1***REDACTED***'),
)


def redact_secrets(text, extra_secrets=None):
    """Scrub RPC passwords, authenticators, and SSH secrets from log/error strings."""
    if not text:
        return text
    out = str(text)
    secrets = []
    env_secret = os.environ.get("BOINC_MON_SSH_SECRET", "")
    if env_secret:
        secrets.append(env_secret)
    if extra_secrets:
        for s in extra_secrets:
            if s and isinstance(s, str):
                secrets.append(s)
    for secret in sorted(set(secrets), key=len, reverse=True):
        if len(secret) >= 3:
            out = out.replace(secret, "***REDACTED***")
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def _chmod_safe(path, mode):
    """Best-effort POSIX chmod (no-op on Windows or filesystems that reject chmod)."""
    if sys.platform == "win32":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def ensure_private_dir(path, secure=True):
    """Create directory if needed and tighten to 0700 on POSIX when secure=True."""
    if not path:
        return
    if sys.platform != "win32" and secure:
        os.makedirs(path, mode=0o700, exist_ok=True)
        _chmod_safe(path, 0o700)
    else:
        os.makedirs(path, exist_ok=True)


def atomic_write_json(path, data, secure=True, secure_dir=True):
    """Atomically write JSON to disk with 0600 permissions on POSIX."""
    parent = os.path.dirname(os.path.abspath(path))
    ensure_private_dir(parent, secure=secure_dir)
    fd, tmp_path = tempfile.mkstemp(prefix=".boinc_mon_tmp_", suffix=".json", dir=parent)
    try:
        if secure:
            _chmod_safe(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        if secure:
            _chmod_safe(tmp_path, 0o600)
        os.replace(tmp_path, path)
        if secure:
            _chmod_safe(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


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

DEFAULT_WINDOW_WIDTH = 1520
DEFAULT_WINDOW_HEIGHT = 870

OPTIONAL_TASK_COLUMNS = (
    ("cpu_eff", "CPU Eff %", "CPU efficiency percentage (CPU time / elapsed time)"),
    ("ckpt_age", "Ckpt Age", "Uncheckpointed CPU time since last checkpoint"),
    ("ram", "RAM (WSS)", "Working Set Size (physical memory used by task)"),
    ("swap", "Swap", "Virtual / pagefile memory used by task"),
    ("priority", "Priority", "Project scheduling priority / debt"),
)

DEFAULT_TASK_COLUMNS = {key: False for key, _lbl, _desc in OPTIONAL_TASK_COLUMNS}


def normalize_task_columns(raw_cols):
    """Return a clean dict of optional task column booleans keyed by OPTIONAL_TASK_COLUMNS."""
    cols = dict(DEFAULT_TASK_COLUMNS)
    if isinstance(raw_cols, dict):
        for col_key in DEFAULT_TASK_COLUMNS:
            if col_key in raw_cols:
                cols[col_key] = bool(raw_cols[col_key])
    return cols

DEFAULT_CONFIG = {
    "refresh_seconds": 2,
    "rpc_timeout_seconds": 4.0,
    "message_count": 6,
    "remember_window_size": False,
    "window_width": DEFAULT_WINDOW_WIDTH,
    "window_height": DEFAULT_WINDOW_HEIGHT,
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
    "history_enabled": True,
    "history_retention_days": 30,
    "history_max_entries": 5000,
    "automation_enabled": True,
    "automation_rules": [],
    "task_columns": dict(DEFAULT_TASK_COLUMNS),
    "highlight_low_efficiency": True,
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
    from core import demo_data
    if demo_data.is_demo_mode():
        return demo_data.get_demo_config()

    ensure_private_dir(CONFIG_DIR, secure=not is_portable_mode())

    if not os.path.isfile(CONFIG_PATH):
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        save_config(cfg)
        return cfg

    _chmod_safe(CONFIG_PATH, 0o600)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_cfg = json.load(f)
    except (OSError, json.JSONDecodeError):
        return json.loads(json.dumps(DEFAULT_CONFIG))

    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    merged.update({k: v for k, v in user_cfg.items() if k not in ("theme", "task_columns")})
    if isinstance(user_cfg.get("theme"), dict):
        merged["theme"].update(user_cfg["theme"])
    if isinstance(user_cfg.get("task_columns"), dict):
        merged["task_columns"] = normalize_task_columns(user_cfg["task_columns"])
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
    """Write configuration dictionary cleanly and atomically to JSON (0600 on POSIX)."""
    from core import demo_data
    if demo_data.is_demo_mode():
        demo_data.save_demo_config(cfg)
        return

    atomic_write_json(CONFIG_PATH, cfg, secure=True, secure_dir=not is_portable_mode())
    try:
        from core import ssh_tunnel
        ssh_tunnel.register_hosts((cfg or {}).get("hosts", []))
    except Exception:
        pass

