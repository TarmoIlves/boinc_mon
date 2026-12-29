import html
import os
import re
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from core.prefixes import KNOWN_PREFIXES, PROJECT_URL_NAMES

DATA_DIRS = [
    "/etc/boinc-client",
    "/var/lib/boinc-client",
    "/var/lib/boinc",
    os.path.expanduser("~/boinc-data"),
]

_msg_cache = {}
_last_msg_seq = {}
_seen_notice_seq = {}
_default_timeout = 4.0

_META_LOCK = threading.Lock()
_host_proj_names = {}
_global_proj_names = {}
_host_app_friendly = {}
_global_app_friendly = {}

_HTML_BR_RE = re.compile(r"<\s*(?:br\s*/?|/p|/div|/li)\s*>", re.I)
_HTML_TAG_RE = re.compile(r"<[^>]+>")

_RUN_MODE_MAP = {
    "1": "always",
    "2": "auto",
    "3": "never",
    "always": "always",
    "auto": "auto",
    "never": "never",
}

_RESULT_STATE_MAP = {
    "0": "NEW",
    "1": "FILES_DOWNLOADING",
    "2": "FILES_DOWNLOADED",
    "3": "COMPUTE_ERROR",
    "4": "FILES_UPLOADING",
    "5": "FILES_UPLOADED",
    "6": "ABORTED",
    "7": "UPLOAD_FAILED",
}

_ACTIVE_TASK_STATE_MAP = {
    "0": "UNINITIALIZED",
    "1": "EXECUTING",
    "5": "ABORT_PENDING",
    "6": "QUIT_PENDING",
    "8": "COPY_PENDING",
    "9": "SUSPENDED",
}

LOG_FILTER_MODES = ("all", "warn", "error")
LOG_FILTER_LABELS = {
    "all": "All",
    "warn": "Warn+Err",
    "error": "Error",
}

TASK_FILTER_MODES = ("all", "running", "queued", "suspended", "ready_to_report", "error")
TASK_FILTER_LABELS = {
    "all": "All",
    "running": "Running",
    "queued": "Queued",
    "suspended": "Suspended",
    "ready_to_report": "Ready",
    "error": "Error",
}

TASK_SORT_MODES = (
    "default", "host", "app", "name", "state", "progress",
    "elapsed", "cpu", "remaining", "deadline",
    "eff", "ckpt_age", "ram", "swap", "priority",
)
TASK_SORT_DEFAULT_DESC = {
    "progress": True,
    "elapsed": True,
    "cpu": True,
    "eff": True,
    "ckpt_age": True,
    "ram": True,
    "swap": True,
    "priority": True,
}

STATS_METRICS = ("host_total", "host_rac", "user_total", "user_rac")
STATS_METRIC_LABELS = {
    "host_total": "Host Total Credit",
    "host_rac": "Host Avg (RAC)",
    "user_total": "User Total Credit",
    "user_rac": "User Avg (RAC)",
}

_STATE_SORT_RANK = {
    "running": 0,
    "suspended": 1,
    "ready_to_report": 2,
    "error": 3,
    "queued": 4,
}

DEADLINE_WARN_SEC = 12 * 3600
DEADLINE_CRIT_SEC = 3 * 3600

# BOINC lib/common_defs.h SUSPEND_REASON_* codes
SUSPEND_REASON_LABELS = {
    1: "On batteries",
    2: "Computer in use",
    4: "User request",
    8: "Time of day",
    16: "Running benchmarks",
    32: "Disk space limit",
    64: "CPU throttle",
    128: "No recent input",
    256: "Initial delay",
    512: "Exclusive app running",
    1024: "High non-BOINC CPU load",
    2048: "Daily transfer limit",
    4096: "OS requested",
    4097: "Wi-Fi not connected",
    4098: "Battery charging",
    4099: "Battery overheated",
    4100: "No GUI keepalive",
}


def format_suspend_reason(code):
    """Map a BOINC suspend_reason integer code to a concise human-readable label."""
    try:
        val = int(code)
    except (TypeError, ValueError):
        return ""
    if val <= 0:
        return ""
    if val in SUSPEND_REASON_LABELS:
        return SUSPEND_REASON_LABELS[val]
    if val < 4096:
        parts = [lbl for bit, lbl in SUSPEND_REASON_LABELS.items() if bit < 4096 and (val & bit)]
        if parts:
            return ", ".join(parts)
    return f"Suspended ({val})"


def summarize_suspend_reasons(cc_status):
    """Build a concise banner string explaining active automatic pause reasons.

    Skips redundant 'User request' (code 4) when the subsystem is explicitly set
    to 'never' or snoozed (already indicated by the mode/snooze badges).
    """
    if not isinstance(cc_status, dict):
        return ""

    entries = []
    specs = (
        ("CPU", cc_status.get("cpu_mode"), cc_status.get("cpu_suspend_code", 0), cc_status.get("cpu_suspend_reason", ""), cc_status.get("cpu_snoozed", False)),
        ("GPU", cc_status.get("gpu_mode"), cc_status.get("gpu_suspend_code", 0), cc_status.get("gpu_suspend_reason", ""), cc_status.get("gpu_snoozed", False)),
        ("Net", cc_status.get("network_mode"), cc_status.get("net_suspend_code", 0), cc_status.get("net_suspend_reason", ""), False),
    )
    for tag, mode, code, label, snoozed in specs:
        reason = label or format_suspend_reason(code)
        if not reason:
            continue
        if snoozed:
            continue
        if (mode or "").lower() == "never" and int(code or 0) == 4:
            continue
        entries.append((tag, reason))

    if not entries:
        return ""

    grouped = []
    by_reason = {}
    for tag, reason in entries:
        if reason not in by_reason:
            by_reason[reason] = [tag]
            grouped.append(reason)
        else:
            by_reason[reason].append(tag)

    parts = []
    for reason in grouped:
        tags = by_reason[reason]
        if tags == ["CPU", "GPU", "Net"] or tags == ["CPU", "GPU"]:
            parts.append(f"Paused: {reason}")
        else:
            parts.append(f"{'/'.join(tags)} paused: {reason}")
    return " │ ".join(parts)


def task_deadline_alert(task, now=None):
    """Return 'critical' (<=3h/overdue), 'warn' (<=12h), or None for a task's deadline."""
    if not task or task.get("state_key") in ("ready_to_report", "error"):
        return None
    dl = to_float(task.get("deadline_ts"), 0.0)
    if dl <= 0:
        return None
    left = dl - (time.time() if now is None else now)
    if left <= DEADLINE_CRIT_SEC:
        return "critical"
    if left <= DEADLINE_WARN_SEC:
        return "warn"
    return None


def task_alert_summary(tasks, now=None):
    """Count error tasks and approaching deadlines across a task list."""
    ts = time.time() if now is None else now
    err_cnt = 0
    crit_cnt = 0
    warn_cnt = 0
    for t in (tasks or []):
        if t.get("state_key") == "error":
            err_cnt += 1
        alert = task_deadline_alert(t, now=ts)
        if alert == "critical":
            crit_cnt += 1
        elif alert == "warn":
            warn_cnt += 1
    return {
        "error": err_cnt,
        "deadline_crit": crit_cnt,
        "deadline_warn": warn_cnt,
    }


def next_task_sort(cur_key, cur_desc, clicked_key):
    """Toggle sort direction when clicking the active column, else select column default."""
    col = (clicked_key or "default").strip().lower()
    if col not in TASK_SORT_MODES or col == "default":
        return "default", False
    if col == cur_key:
        return col, not bool(cur_desc)
    return col, bool(TASK_SORT_DEFAULT_DESC.get(col, False))


def format_app_version(ver_num):
    """Format BOINC <version_num> (e.g. '802' -> '8.02', '145' -> '1.45')."""
    raw = str(ver_num if ver_num is not None else "").strip()
    if not raw or raw.upper() == "N/A":
        return ""
    if "." in raw:
        return raw
    try:
        val = int(raw)
    except ValueError:
        return raw
    if val <= 0:
        return ""
    return f"{val // 100}.{val % 100:02d}"


def format_app_label(app_name, ver_num=None):
    """Return display label combining application name and formatted BOINC version."""
    base = (app_name or "Unknown").strip() or "Unknown"
    ver = format_app_version(ver_num)
    if ver and ver not in base:
        return f"{base} {ver}"
    return base


def format_deadline_short(deadline_ts):
    """Format a BOINC report_deadline epoch into a compact table label (e.g. 'Dec 24 18:30')."""
    return _format_epoch(deadline_ts, "%b %d %H:%M")


def compact_resources(res_str):
    """Shorten BOINC <resources> text for narrow tables (e.g. '0.5 CPUs + 1 NVIDIA GPU' -> '0.5C+1NV')."""
    raw = (res_str or "").strip()
    if not raw:
        return "1 CPU"
    s = raw
    s = re.sub(r"\s*NVIDIA\s+GPUs?\b", "NV", s, flags=re.I)
    s = re.sub(r"\s*AMD/ATI\s+GPUs?\b", "AMD", s, flags=re.I)
    s = re.sub(r"\s*Intel\s+GPUs?\b", "iGPU", s, flags=re.I)
    s = re.sub(r"\s*Apple\s+GPUs?\b", "GPU", s, flags=re.I)
    s = re.sub(r"\s*GPUs?\b", "GPU", s, flags=re.I)
    s = re.sub(r"\s*CPUs?\b", "C", s, flags=re.I)
    s = re.sub(r"\s*\+\s*", "+", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def filter_and_sort_tasks(tasks, state_filter="all", sort_key="default", sort_desc=False, query=""):
    """Filter tasks by state_key + optional text/project query, and sort by column + direction."""
    if not tasks:
        return []
    f_mode = (state_filter or "all").strip().lower()
    if f_mode in TASK_FILTER_MODES and f_mode != "all":
        out = [t for t in tasks if t.get("state_key") == f_mode]
    else:
        out = list(tasks)

    q = (query or "").strip().lower()
    if q:
        filtered = []
        for t in out:
            hay = (
                f"{t.get('host_name', '')} {t.get('host_addr', '')} "
                f"{t.get('app', '')} {t.get('ver_str', '')} {t.get('plan_class', '')} "
                f"{t.get('name', '')} {t.get('wu_name', '')} "
                f"{t.get('project', '')} {t.get('project_url', '')} "
                f"{t.get('state_label', '')} {t.get('resources', '')}"
            ).lower()
            if q in hay:
                filtered.append(t)
        out = filtered

    s_mode = (sort_key or "default").strip().lower()
    rev = bool(sort_desc)
    if s_mode == "host":
        out.sort(key=lambda t: ((t.get("host_name") or "").lower(), (t.get("app") or "").lower(), (t.get("name") or "").lower()), reverse=rev)
    elif s_mode == "app":
        out.sort(key=lambda t: ((t.get("app") or "").lower(), (t.get("name") or "").lower()), reverse=rev)
    elif s_mode == "name":
        out.sort(key=lambda t: (t.get("name") or "").lower(), reverse=rev)
    elif s_mode == "state":
        out.sort(key=lambda t: (_STATE_SORT_RANK.get(t.get("state_key"), 9), (t.get("name") or "").lower()), reverse=rev)
    elif s_mode == "progress":
        out.sort(key=lambda t: float(t.get("fraction", 0.0)), reverse=rev)
    elif s_mode == "elapsed":
        out.sort(key=lambda t: float(t.get("elapsed_sec", 0.0)), reverse=rev)
    elif s_mode == "cpu":
        out.sort(key=lambda t: float(t.get("cpu_sec", 0.0)), reverse=rev)
    elif s_mode == "remaining":
        out.sort(key=lambda t: float(t.get("remaining_sec", 0.0)), reverse=rev)
    elif s_mode == "deadline":
        out.sort(
            key=lambda t: float(t.get("deadline_ts") or 0.0) if float(t.get("deadline_ts") or 0.0) > 0 else float("inf"),
            reverse=rev,
        )
    elif s_mode == "eff":
        out.sort(
            key=lambda t: float(t["cpu_eff_pct"]) if t.get("cpu_eff_pct") is not None else (-1.0 if rev else 99999.0),
            reverse=rev,
        )
    elif s_mode == "ckpt_age":
        out.sort(
            key=lambda t: float(t["ckpt_age_sec"]) if t.get("ckpt_age_sec") is not None else (-1.0 if rev else 99999999.0),
            reverse=rev,
        )
    elif s_mode == "ram":
        out.sort(key=lambda t: float(t.get("wss_mb") or 0.0), reverse=rev)
    elif s_mode == "swap":
        out.sort(key=lambda t: float(t.get("swap_mb") or 0.0), reverse=rev)
    elif s_mode == "priority":
        out.sort(
            key=lambda t: float(t["proj_priority_raw"]) if t.get("proj_priority_raw") is not None else (-99999.0 if rev else 99999.0),
            reverse=rev,
        )
    return out


def format_mb_compact(mb_val):
    """Format memory size in MB into compact table string ('245M', '1.4G', or '-')."""
    v = to_float(mb_val, 0.0)
    if v <= 0.05:
        return "-"
    if v >= 1024.0:
        return f"{v / 1024.0:.1f}G"
    return f"{v:.0f}M"


def format_cpu_eff(eff_pct):
    """Format CPU efficiency % into compact string ('98.4%', '385%', or '-')."""
    if eff_pct is None:
        return "-"
    v = max(0.0, float(eff_pct))
    if v >= 100.0:
        return f"{v:.0f}%"
    return f"{v:.1f}%"


def is_gpu_task(task):
    res = (task.get("resources") or "").lower() if isinstance(task, dict) else ""
    return any(tok in res for tok in ("gpu", "nvidia", "amd", "ati", "opencl", "cuda"))


def task_efficiency_level(task):
    """Return 'good' (>=85% CPU), 'low' (<50% CPU on non-GPU task >=60s), or 'neutral'."""
    if not isinstance(task, dict) or is_gpu_task(task):
        return "neutral"
    eff = task.get("cpu_eff_pct")
    if eff is None:
        return "neutral"
    if eff >= 85.0:
        return "good"
    if eff < 50.0 and to_float(task.get("elapsed_sec"), 0.0) >= 60.0:
        return "low"
    return "neutral"

_MSG_ERR_RE = re.compile(
    r"\b(?:failed|failure|error|errors|aborted|aborting|cannot|couldn't|checksum|absent|missing|corrupt|denied|unauthorized|unrecoverable|panic|sigsegv)\b"
    r"|http\s+[45]\d\d",
    re.I,
)
_MSG_WARN_RE = re.compile(
    r"\b(?:warn|warning|backoff|deferring|deferred|suspending|suspended|no tasks|no work|temporarily|timed out|timeout|retry|retrying|not responding|unreachable|disabled|postponed|throttl\w*|won't finish in time|disk space|low memory|waiting)\b",
    re.I,
)
_MSG_OK_RE = re.compile(
    r"\b(?:finished|completed|started|starting task|resuming|reported|got \d+ new tasks?|fetched|attached|benchmark results|cpu benchmarks completed)\b",
    re.I,
)


def classify_message_severity(pri_raw, body=""):
    """Classify a BOINC event log entry into error, warn, ok, or info."""
    pri = str(pri_raw if pri_raw is not None else "1").strip()
    if pri in ("2", "3"):
        return "error"
    text = body or ""
    if _MSG_ERR_RE.search(text):
        return "error"
    if pri == "4":
        return "warn"
    if _MSG_WARN_RE.search(text):
        return "warn"
    if _MSG_OK_RE.search(text):
        return "ok"
    return "info"


def severity_badge(severity):
    return {
        "error": "[ERR]",
        "warn": "[WRN]",
        "ok": "[OK ]",
    }.get(severity, "     ")


def resolve_message_severity(msg):
    """Return severity for a message dict (using stored severity or fallback classification)."""
    sev = msg.get("severity")
    if sev in ("error", "warn", "ok", "info"):
        return sev
    prio = str(msg.get("priority", "1"))
    if prio == "2":
        return "error"
    if prio == "3":
        return "warn"
    return classify_message_severity("1", msg.get("body", ""))


def filter_messages(messages, mode="all", query=""):
    """Return messages matching severity filter and optional text query in original order."""
    if not messages:
        return []
    norm = (mode or "all").strip().lower()
    q = (query or "").strip().lower()
    if norm not in ("warn", "error") and not q:
        return list(messages)
    out = []
    for m in messages:
        sev = resolve_message_severity(m)
        if norm == "error" and sev != "error":
            continue
        if norm == "warn" and sev not in ("error", "warn"):
            continue
        if q:
            haystack = (
                f"{m.get('host_name', '')} {m.get('time', '')} {m.get('project', '')} "
                f"{severity_badge(sev)} {m.get('body', '')}"
            ).lower()
            if q not in haystack:
                continue
        out.append(m)
    return out


def format_messages_text(messages):
    """Format Event Log message dicts into clean plain-text lines for copy/export."""
    lines = []
    for m in (messages or []):
        sev = resolve_message_severity(m)
        badge = severity_badge(sev)
        ts = m.get("time") or "--:--:--"
        proj = (m.get("project") or "BOINC")[:24]
        body = m.get("body") or ""
        h_name = (m.get("host_name") or "").strip()
        if h_name:
            lines.append(f"{ts} [{h_name[:14]:<14}] {proj:<20} | {badge} {body}")
        else:
            lines.append(f"{ts} {proj:<24} | {badge} {body}")
    return ("\n".join(lines) + "\n") if lines else ""


def default_log_export_path(host_label="localhost"):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", (host_label or "localhost").strip()).strip("_") or "localhost"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(os.path.expanduser("~"), f"boinc_log_{safe}_{stamp}.txt")


def export_messages_to_file(messages, filepath):
    """Write formatted Event Log messages to a UTF-8 file."""
    target = os.path.expanduser((filepath or "").strip())
    if not target:
        return False, "No file path specified"
    try:
        parent = os.path.dirname(os.path.abspath(target))
        if parent:
            os.makedirs(parent, exist_ok=True)
        text = format_messages_text(messages)
        with open(target, "w", encoding="utf-8") as f:
            f.write(text)
        return True, f"Saved {len(messages or [])} line(s) to {target}"
    except OSError as e:
        return False, str(e)


def _call_rpc(host, passwd, cwd, request_xml):
    from core.boinc_prefs import _rpc_call

    return _rpc_call({"host": host, "passwd": passwd}, cwd, request_xml, timeout=_default_timeout)


def _extract_xml_section(reply, tag):
    open_tag = f"<{tag}>"
    close_tag = f"</{tag}>"
    start = reply.index(open_tag)
    end = reply.index(close_tag, start) + len(close_tag)
    return ET.fromstring(reply[start:end])


def _xml_flag(el, name):
    child = el.find(name)
    if child is None:
        return False
    txt = (child.text or "").strip().lower()
    return txt not in ("0", "false", "no")


def _parse_client_state_app_maps(root):
    app_friendly = {}
    wu_to_app = {}
    proj_ver_to_app = {}
    cur_proj_url = ""

    for child in root:
        if child.tag == "project":
            cur_proj_url = (child.findtext("master_url") or "").strip()
        elif child.tag == "app":
            raw = (child.findtext("name") or "").strip()
            friendly = (child.findtext("user_friendly_name") or "").strip()
            proj_url = (child.findtext("project_url") or cur_proj_url).strip()
            if raw and friendly:
                app_friendly[(proj_url, raw)] = friendly
                app_friendly[("", raw)] = friendly
        elif child.tag == "workunit":
            wu_name = (child.findtext("name") or "").strip()
            raw_app = (child.findtext("app_name") or "").strip()
            ver_num = (child.findtext("version_num") or "").strip()
            proj_url = (child.findtext("project_url") or cur_proj_url).strip()
            if raw_app:
                if wu_name:
                    wu_to_app[wu_name] = (proj_url, raw_app)
                if ver_num:
                    proj_ver_to_app[(proj_url, ver_num)] = raw_app

    resolved_wu = {
        wu: app_friendly.get((p_url, raw), app_friendly.get(("", raw), raw))
        for wu, (p_url, raw) in wu_to_app.items()
    }
    resolved_ver = {
        (p_url, ver): app_friendly.get((p_url, raw), app_friendly.get(("", raw), raw))
        for (p_url, ver), raw in proj_ver_to_app.items()
    }
    return resolved_wu, resolved_ver


def _format_epoch(epoch_val, fmt):
    sec = to_float(epoch_val, 0.0)
    if sec <= 0:
        return "N/A"
    try:
        return datetime.fromtimestamp(sec).strftime(fmt)
    except (OSError, OverflowError, ValueError):
        return "N/A"

def set_rpc_timeout(sec):
    global _default_timeout
    try:
        _default_timeout = max(1.0, float(sec))
    except (ValueError, TypeError):
        _default_timeout = 4.0

def _read_windows_boinc_datadir():
    """Read BOINC Setup DATADIR from Windows Registry, or return None."""
    if sys.platform != "win32":
        return None
    try:
        import winreg
    except ImportError:
        return None
    subkeys = (
        r"SOFTWARE\Space Sciences Laboratory, U.C. Berkeley\BOINC Setup",
        r"SOFTWARE\WOW6432Node\Space Sciences Laboratory, U.C. Berkeley\BOINC Setup",
    )
    for subkey in subkeys:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey) as key:
                val, _ = winreg.QueryValueEx(key, "DATADIR")
                if isinstance(val, str) and val.strip():
                    return val.strip().rstrip("\\/")
        except OSError:
            continue
    return None


def get_boinc_data_dirs(platform_name=None, env=None, reg_datadir=None):
    """Return prioritized candidate BOINC data directories for the active platform."""
    plat = platform_name or sys.platform
    environ = os.environ if env is None else env
    raw_dirs = []
    env_dir = (environ.get("BOINC_DATA_DIR") or "").strip()
    if env_dir:
        raw_dirs.append(env_dir)

    if plat == "win32":
        reg_dir = reg_datadir if reg_datadir is not None else _read_windows_boinc_datadir()
        if reg_dir:
            raw_dirs.append(reg_dir)
        prog_data = (environ.get("PROGRAMDATA") or r"C:\ProgramData").strip()
        if prog_data:
            raw_dirs.append(os.path.join(prog_data, "BOINC"))
        raw_dirs.append(r"C:\ProgramData\BOINC")
        all_users = (environ.get("ALLUSERSPROFILE") or "").strip()
        if all_users:
            raw_dirs.append(os.path.join(all_users, "Application Data", "BOINC"))
        raw_dirs.append(os.path.join(os.path.expanduser("~"), "boinc-data"))
    else:
        raw_dirs.extend(DATA_DIRS)

    seen = set()
    ordered = []
    for d in raw_dirs:
        norm = os.path.normcase(os.path.normpath(d))
        if d and norm not in seen:
            seen.add(norm)
            ordered.append(d)
    return ordered


def find_local_passwd():
    for path in get_boinc_data_dirs():
        cfg_file = os.path.join(path, "gui_rpc_auth.cfg")
        try:
            with open(cfg_file, "r", encoding="utf-8-sig") as f:
                return f.read().strip()
        except OSError:
            continue
    return None

def find_data_dir():
    return find_local_passwd()

def to_float(val_str, default=0.0):
    try:
        return float(val_str)
    except (ValueError, TypeError):
        return default

def fmt_seconds(sec_val):
    try:
        return str(timedelta(seconds=int(float(sec_val))))
    except (ValueError, TypeError):
        return "0:00:00"


def fmt_snooze(sec_val):
    total = max(0, int(to_float(sec_val, 0.0)))
    if total >= 3600:
        return str(timedelta(seconds=total))
    mins, secs = divmod(total, 60)
    return f"{mins:02d}:{secs:02d}"

def fmt_credit(val_val):
    try:
        return f"{float(val_val):,.1f}"
    except (ValueError, TypeError):
        return "0.0"


def fmt_credit_compact(val):
    v = to_float(val, 0.0)
    sign = "-" if v < 0 else ""
    av = abs(v)
    if av >= 1e9:
        return f"{sign}{av / 1e9:.2f}B"
    if av >= 1e6:
        return f"{sign}{av / 1e6:.2f}M"
    if av >= 1e4:
        return f"{sign}{av / 1e3:.1f}k"
    if av >= 1e3:
        return f"{sign}{av / 1e3:.2f}k"
    return f"{sign}{av:.0f}" if av >= 10 or av == int(av) else f"{sign}{av:.1f}"


def fmt_bytes(byte_val):
    val = max(0.0, to_float(byte_val, 0.0))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.0f} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return "0 B"

def run_boinccmd(args, cwd=None, host=None, passwd=None):
    cmd = ["boinccmd"]
    if host:
        cmd.extend(["--host", host])
        if passwd:
            cmd.extend(["--passwd", passwd])
    else:
        local_pw = passwd or cwd or find_local_passwd()
        if local_pw:
            cmd.extend(["--host", "127.0.0.1", "--passwd", local_pw])
    cmd.extend(args)

    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=_default_timeout,
        check=True,
    ).stdout

def _parse_projects_from_root(root):
    """Parse <project> elements from either <get_project_status/> or <get_state/> XML."""
    now = time.time()
    projects = []
    for p_el in root.findall("project"):
        def tag(name, default=""):
            val = (p_el.findtext(name) or "").strip()
            return val if val else default

        name = tag("project_name")
        url = tag("master_url")
        if not name and not url:
            continue

        suspended = _xml_flag(p_el, "suspended_via_gui")
        no_new = _xml_flag(p_el, "dont_request_more_work")
        status_key = "suspended" if suspended else ("no_new_tasks" if no_new else "active")
        status_label = "Suspended" if suspended else ("No New Tasks" if no_new else "Active")

        u_cred = to_float(tag("user_total_credit", "0"))
        h_cred = to_float(tag("host_total_credit", "0"))
        rac = to_float(tag("user_expavg_credit", "0"))
        host_rac = to_float(tag("host_expavg_credit", "0"))
        disk_b = to_float(tag("disk_usage", "0"))
        min_rpc = to_float(tag("min_rpc_time", "0"))
        defer_sec = max(0.0, min_rpc - now)
        sched_prio_raw = to_float(tag("sched_priority", "0"))
        rec_raw = to_float(tag("rec", "0"))

        gui_urls = []
        seen_urls = set()
        gui_urls_el = p_el.find("gui_urls")
        if gui_urls_el is not None:
            for gu in gui_urls_el.iter("gui_url"):
                g_name = (gu.findtext("name") or "").strip()
                g_desc = (gu.findtext("description") or "").strip()
                g_url = (gu.findtext("url") or "").strip()
                if not g_url or not g_url.lower().startswith(("http://", "https://")):
                    continue
                key_u = (g_name or g_url, g_url)
                if key_u in seen_urls:
                    continue
                seen_urls.add(key_u)
                gui_urls.append({
                    "name": g_name or g_url,
                    "description": g_desc,
                    "url": g_url,
                })

        if url and url.lower().startswith(("http://", "https://")):
            has_status = any(
                "server_status" in g["url"].lower() or "server status" in g["name"].lower()
                for g in gui_urls
            )
            if not has_status:
                gui_urls.append({
                    "name": "Server status",
                    "description": "BOINC project server status & available work",
                    "url": f"{url.rstrip('/')}/server_status.php",
                })

        projects.append({
            "name": name or url,
            "url": url,
            "user_name": tag("user_name", "N/A"),
            "team_name": tag("team_name", "None"),
            "resource_share": f"{to_float(tag('resource_share', '100')):.0f}",
            "suspended": suspended,
            "no_new_tasks": no_new,
            "acct_mgr": _xml_flag(p_el, "attached_via_acct_mgr"),
            "user_credit_raw": u_cred,
            "host_credit_raw": h_cred,
            "rac_raw": rac,
            "user_credit": fmt_credit(u_cred),
            "host_credit": fmt_credit(h_cred),
            "rac": fmt_credit(rac),
            "host_rac": fmt_credit(host_rac),
            "disk_mb": f"{disk_b / (1024 ** 2):.1f} MB",
            "jobs_ok": tag("njobs_success", "0"),
            "jobs_err": tag("njobs_error", "0"),
            "backoff": fmt_seconds(defer_sec) if defer_sec > 1 else "Ready",
            "sched_priority_raw": sched_prio_raw,
            "sched_priority": f"{sched_prio_raw:+.2f}",
            "rec_raw": rec_raw,
            "rec": fmt_credit(rec_raw),
            "status_key": status_key,
            "status_label": status_label,
            "gui_urls": gui_urls,
        })
    return projects


def _norm_rpc_host_key(host):
    return (host or "localhost").strip().lower() or "localhost"


def _cache_project_names(host, projects):
    if not projects:
        return
    h_key = _norm_rpc_host_key(host)
    with _META_LOCK:
        h_map = _host_proj_names.setdefault(h_key, {})
        for p in projects:
            p_url = (p.get("url") or "").strip().rstrip("/")
            p_name = (p.get("name") or "").strip()
            if p_url and p_name and p_name != p_url:
                h_map[p_url] = p_name
                _global_proj_names[p_url] = p_name


def _cache_client_state_meta(host, root):
    if root is None:
        return
    h_key = _norm_rpc_host_key(host)
    proj_updates = {}
    app_updates = {}
    cur_proj_url = ""
    for child in root:
        if child.tag == "project":
            p_url = (child.findtext("master_url") or "").strip().rstrip("/")
            p_name = (child.findtext("project_name") or "").strip()
            cur_proj_url = p_url
            if p_url and p_name:
                proj_updates[p_url] = p_name
        elif child.tag == "app":
            raw = (child.findtext("name") or "").strip()
            friendly = (child.findtext("user_friendly_name") or "").strip()
            p_url = (child.findtext("project_url") or cur_proj_url).strip().rstrip("/")
            if raw and friendly:
                if p_url:
                    app_updates[(p_url, raw)] = friendly
                app_updates[("", raw)] = friendly
    if not proj_updates and not app_updates:
        return
    with _META_LOCK:
        if proj_updates:
            _host_proj_names.setdefault(h_key, {}).update(proj_updates)
            _global_proj_names.update(proj_updates)
        if app_updates:
            _host_app_friendly.setdefault(h_key, {}).update(app_updates)
            _global_app_friendly.update(app_updates)


def _resolve_old_result_project(project_url, host=None, projects=None):
    raw_url = (project_url or "").strip()
    norm_url = raw_url.rstrip("/")
    if projects and norm_url:
        for p in projects:
            if (p.get("url") or "").strip().rstrip("/") == norm_url:
                pn = (p.get("name") or "").strip()
                if pn:
                    return pn
    if norm_url:
        h_key = _norm_rpc_host_key(host)
        with _META_LOCK:
            pn = _host_proj_names.get(h_key, {}).get(norm_url) or _global_proj_names.get(norm_url)
        if pn:
            return pn
    url_low = raw_url.lower()
    for domain, proj_name in PROJECT_URL_NAMES.items():
        if domain in url_low:
            return proj_name
    if raw_url:
        try:
            host_part = (urlparse(raw_url).hostname or "").strip()
            if host_part.lower().startswith("www."):
                host_part = host_part[4:]
            if host_part:
                return host_part
        except ValueError:
            pass
        return raw_url
    return "Unknown"


def _resolve_old_result_app(result_name, raw_app, project_url, host=None, custom_prefixes=None):
    norm_url = (project_url or "").strip().rstrip("/")
    r_app = (raw_app or "").strip()
    lower_name = (result_name or "").lower()
    if custom_prefixes:
        for prefix, friendly in custom_prefixes.items():
            p_low = prefix.lower()
            if lower_name.startswith(p_low) or (r_app and r_app.lower().startswith(p_low)):
                return friendly
    if r_app:
        h_key = _norm_rpc_host_key(host)
        with _META_LOCK:
            h_apps = _host_app_friendly.get(h_key, {})
            friendly = (
                h_apps.get((norm_url, r_app))
                or h_apps.get(("", r_app))
                or _global_app_friendly.get((norm_url, r_app))
                or _global_app_friendly.get(("", r_app))
            )
        if friendly:
            return friendly
        r_low = r_app.lower()
        for prefix, friendly in KNOWN_PREFIXES.items():
            if r_low.startswith(prefix) or lower_name.startswith(prefix):
                return friendly
        return r_app
    return resolve_app_name(result_name, "", "", project_url, {}, {}, custom_prefixes)


def get_projects(cwd=None, host=None, passwd=None):
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_project_status/>")
        root = _extract_xml_section(reply, "projects")
    except Exception:
        return []
    projects = _parse_projects_from_root(root)
    _cache_project_names(host, projects)
    return projects

def get_wu_to_app_map(cwd=None, host=None, passwd=None):
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_state/>")
        root = _extract_xml_section(reply, "client_state")
    except Exception:
        return {}, {}
    return _parse_client_state_app_maps(root)
def resolve_app_name(task_name, wu_name, ver_num, project_url, wu_to_app, ver_to_app, custom_prefixes=None):
    lower = (wu_name or task_name).lower()
    if custom_prefixes:
        for prefix, friendly in custom_prefixes.items():
            if lower.startswith(prefix.lower()):
                return friendly

    if wu_name in wu_to_app:
        return wu_to_app[wu_name]
    if task_name in wu_to_app:
        return wu_to_app[task_name]
    if (project_url, ver_num) in ver_to_app:
        return ver_to_app[(project_url, ver_num)]

    for prefix, friendly in KNOWN_PREFIXES.items():
        if lower.startswith(prefix):
            return friendly

    base = wu_name or task_name
    m_prefix = re.match(r"^([a-zA-Z][a-zA-Z0-9-]{1,18})_[0-9a-fA-F]{4,}", base)
    if m_prefix:
        return m_prefix.group(1)

    url_low = project_url.lower()
    for domain, proj_name in PROJECT_URL_NAMES.items():
        if domain in url_low:
            return proj_name

    return "Unknown"

def _classify_task_state(active_state, task_state, suspended_gui, ready_report):
    if suspended_gui == "yes" or active_state == "SUSPENDED":
        return "suspended", "Suspended"
    if active_state == "EXECUTING":
        return "running", "Running"
    if ready_report == "yes" or task_state in ("FILES_UPLOADED", "COMPUTE_DONE"):
        return "ready_to_report", "Ready to Report"
    if task_state in ("ABORTED", "COMPUTE_ERROR", "UPLOAD_FAILED", "DOWNLOAD_FAILED"):
        return "error", task_state.replace("_", " ").title()
    return "queued", "Queued"

def _parse_tasks_from_root(root, custom_prefixes=None):
    wu_to_app, ver_to_app = _parse_client_state_app_maps(root)
    proj_names = {}
    proj_priorities = {}
    for p_el in root.findall("project"):
        p_url = (p_el.findtext("master_url") or "").strip()
        p_name = (p_el.findtext("project_name") or "").strip()
        if p_url:
            norm_u = p_url.rstrip("/")
            if p_name:
                proj_names[norm_u] = p_name
            sp_txt = (p_el.findtext("sched_priority") or "").strip()
            if sp_txt:
                proj_priorities[norm_u] = to_float(sp_txt, 0.0)
    all_tasks = []

    for r_el in root.findall("result"):
        def rtag(name, default=""):
            val = (r_el.findtext(name) or "").strip()
            return val if val else default

        name = rtag("name", "Unknown")
        wu_name = rtag("wu_name")
        ver_num = rtag("version_num")
        ver_str = format_app_version(ver_num)
        plan_class = rtag("plan_class")
        project_url = rtag("project_url")
        resources_raw = rtag("resources")
        proj_name = proj_names.get(project_url.rstrip("/"), "")

        raw_state = rtag("state")
        task_state = _RESULT_STATE_MAP.get(raw_state, raw_state.upper())
        suspended_gui = "yes" if _xml_flag(r_el, "suspended_via_gui") else "no"
        ready_report = "yes" if _xml_flag(r_el, "ready_to_report") else "no"

        at_el = r_el.find("active_task")
        if at_el is not None:
            def atag(name, default=""):
                val = (at_el.findtext(name) or "").strip()
                return val if val else default

            raw_at_state = atag("active_task_state")
            active_state = _ACTIVE_TASK_STATE_MAP.get(raw_at_state, raw_at_state.upper())
            cpu_sec = to_float(atag("current_cpu_time", "0"))
            ckpt_sec = to_float(atag("checkpoint_cpu_time", "0"))
            elapsed_raw = atag("elapsed_time", "")
            elapsed_sec = to_float(elapsed_raw) if elapsed_raw else cpu_sec
            frac = to_float(atag("fraction_done", "0"))
            slot_num = atag("slot", "-")
            pid_num = atag("pid", "-")
            wss_bytes = to_float(atag("working_set_size_smoothed") or atag("working_set_size", "0"))
            swap_bytes = to_float(atag("swap_size", "0"))
        else:
            active_state = ""
            cpu_sec = to_float(rtag("final_cpu_time", "0"))
            ckpt_sec = 0.0
            elapsed_sec = to_float(rtag("final_elapsed_time", "0")) or cpu_sec
            frac = 1.0 if (ready_report == "yes" or task_state in ("FILES_UPLOADED", "COMPUTE_DONE")) else 0.0
            slot_num = "-"
            pid_num = "-"
            wss_bytes = 0.0
            swap_bytes = 0.0

        state_key, state_label = _classify_task_state(
            active_state, task_state, suspended_gui, ready_report
        )
        try:
            exit_status = int(float(rtag("exit_status", "0")))
        except ValueError:
            exit_status = 0
        completed_ts = to_float(rtag("completed_time", "0"), 0.0)
        rem_sec = to_float(rtag("estimated_cpu_time_remaining", "0"))
        deadline_raw = rtag("report_deadline")
        deadline_ts = to_float(deadline_raw, 0.0)
        deadline = _format_epoch(deadline_raw, "%a %b %d %H:%M:%S %Y")
        deadline_short = format_deadline_short(deadline_ts)
        app_resolved = resolve_app_name(
            name, wu_name, ver_num, project_url, wu_to_app, ver_to_app, custom_prefixes
        )

        wss_mb = wss_bytes / (1024 ** 2)
        swap_mb = swap_bytes / (1024 ** 2)
        ckpt_age_sec = max(0.0, cpu_sec - ckpt_sec) if at_el is not None else None
        cpu_eff_pct = ((cpu_sec / elapsed_sec) * 100.0) if elapsed_sec >= 5.0 else None
        p_prio = proj_priorities.get(project_url.rstrip("/"))

        all_tasks.append({
            "app": app_resolved,
            "app_display": format_app_label(app_resolved, ver_num),
            "name": name,
            "wu_name": wu_name,
            "ver_num": ver_num or "N/A",
            "ver_str": ver_str,
            "plan_class": plan_class,
            "project": proj_name,
            "project_url": project_url,
            "resources": resources_raw,
            "resources_short": compact_resources(resources_raw),
            "state_key": state_key,
            "state_label": state_label,
            "task_state": task_state,
            "exit_status": exit_status,
            "completed_ts": completed_ts,
            "suspended": state_key == "suspended",
            "fraction": max(0.0, min(1.0, frac)),
            "elapsed_sec": elapsed_sec,
            "cpu_sec": cpu_sec,
            "ckpt_sec": ckpt_sec,
            "ckpt_age_sec": ckpt_age_sec,
            "ckpt_age": fmt_seconds(ckpt_age_sec) if ckpt_age_sec is not None else "-",
            "cpu_eff_pct": round(cpu_eff_pct, 1) if cpu_eff_pct is not None else None,
            "cpu_eff_str": format_cpu_eff(cpu_eff_pct),
            "proj_priority_raw": p_prio,
            "proj_priority_str": f"{p_prio:+.2f}" if p_prio is not None else "-",
            "remaining_sec": rem_sec,
            "elapsed": fmt_seconds(elapsed_sec),
            "cpu": fmt_seconds(cpu_sec),
            "checkpoint": fmt_seconds(ckpt_sec),
            "remaining": fmt_seconds(rem_sec),
            "slot": slot_num,
            "pid": pid_num,
            "deadline": deadline,
            "deadline_short": deadline_short,
            "deadline_ts": deadline_ts,
            "wss_mb": wss_mb,
            "swap_mb": swap_mb,
            "ram_str": format_mb_compact(wss_mb),
            "swap_str": format_mb_compact(swap_mb),
        })

    return all_tasks


def get_state_bundle(cwd=None, host=None, passwd=None, custom_prefixes=None):
    """Fetch both all_tasks and projects in a single <get_state/> RPC round-trip."""
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_state/>")
        if "<error>" in reply and "<client_state>" not in reply:
            return None, [], f"Error from BOINC RPC: {reply.strip()}"
        root = _extract_xml_section(reply, "client_state")
    except (socket.timeout, TimeoutError):
        return None, [], f"Error: Connection to {host or 'localhost'} timed out."
    except PermissionError as e:
        return None, [], f"Error: {e}"
    except (ET.ParseError, ValueError) as e:
        return None, [], f"Error parsing BOINC RPC state: {e}"
    except OSError as e:
        return None, [], f"Error connecting to {host or 'localhost'}: {e}"

    _cache_client_state_meta(host, root)
    return _parse_tasks_from_root(root, custom_prefixes=custom_prefixes), _parse_projects_from_root(root), None


def _parse_old_results_from_root(root, host=None, projects=None, custom_prefixes=None):
    """Parse <old_result> elements from a BOINC <get_old_results/> XML reply."""
    results = []
    for el in root.findall("old_result"):
        def otag(name, default=""):
            val = (el.findtext(name) or "").strip()
            return val if val else default

        name = otag("result_name")
        if not name:
            continue
        project_url = otag("project_url")
        raw_app = otag("app_name")
        try:
            exit_status = int(float(otag("exit_status", "0")))
        except ValueError:
            exit_status = 0
        elapsed_sec = max(0.0, to_float(otag("elapsed_time", "0"), 0.0))
        cpu_sec = max(0.0, to_float(otag("cpu_time", "0"), 0.0))
        completed_ts = to_float(otag("completed_time", "0"), 0.0)
        create_ts = to_float(otag("create_time", "0"), 0.0)
        if completed_ts <= 0.0 and create_ts > 0.0:
            completed_ts = create_ts

        project_name = _resolve_old_result_project(project_url, host=host, projects=projects)
        app_resolved = _resolve_old_result_app(
            name, raw_app, project_url, host=host, custom_prefixes=custom_prefixes
        )
        results.append({
            "name": name,
            "wu_name": "",
            "project": project_name,
            "project_url": project_url,
            "app": app_resolved,
            "app_raw": raw_app,
            "ver_str": "",
            "app_display": format_app_label(app_resolved, ""),
            "plan_class": "",
            "resources": "",
            "resources_short": "",
            "exit_status": exit_status,
            "elapsed_sec": elapsed_sec,
            "cpu_sec": cpu_sec,
            "completed_ts": completed_ts,
            "create_ts": create_ts,
            "from_old_results": True,
        })
    return results


def get_old_results(cwd=None, host=None, passwd=None, projects=None, custom_prefixes=None):
    """Fetch recently completed & reported tasks via BOINC <get_old_results/> XML RPC.

    BOINC keeps reported results in memory for ~1 hour, allowing recovery of fast
    CPU/GPU tasks that finish and report between polls or before boinc_mon started.
    Returns [] cleanly if unsupported or unreachable.
    """
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_old_results/>")
        if "<old_results/>" in reply or "<old_results />" in reply or "<old_results>" not in reply:
            return []
        root = _extract_xml_section(reply, "old_results")
    except Exception:
        return []
    return _parse_old_results_from_root(
        root, host=host, projects=projects, custom_prefixes=custom_prefixes
    )


def get_all_tasks(cwd=None, host=None, passwd=None, custom_prefixes=None):
    all_tasks, _projects, err = get_state_bundle(
        cwd=cwd, host=host, passwd=passwd, custom_prefixes=custom_prefixes
    )
    return all_tasks, err

def get_file_transfers(cwd=None, host=None, passwd=None):
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_file_transfers/>")
        root = _extract_xml_section(reply, "file_transfers")
    except Exception:
        return []

    now = time.time()
    transfers = []
    for ft_el in root.findall("file_transfer"):
        name = (ft_el.findtext("name") or "").strip()
        if not name:
            continue
        url = (ft_el.findtext("project_url") or "").strip()
        size_bytes = to_float(ft_el.findtext("nbytes"), 0.0)
        raw_status = (ft_el.findtext("status") or "").strip()

        pfx_el = ft_el.find("persistent_file_xfer")
        fx_el = ft_el.find("file_xfer")

        is_upload = _xml_flag(pfx_el, "is_upload") if pfx_el is not None else False
        direction = "Upload" if is_upload else "Download"

        if fx_el is not None:
            xfer_bytes = to_float(fx_el.findtext("bytes_xferred"), 0.0)
            speed = to_float(fx_el.findtext("xfer_speed"), 0.0)
            status = f"Active ({speed / 1024:.0f} KB/s)" if speed > 0 else "Active"
        else:
            xfer_bytes = to_float(ft_el.findtext("bytes_xferred"), 0.0)
            next_req = to_float(pfx_el.findtext("next_request_time"), 0.0) if pfx_el is not None else 0.0
            defer_sec = max(0.0, next_req - now)
            if defer_sec > 1:
                status = f"Retry in {fmt_seconds(defer_sec)}"
            elif raw_status in ("", "0"):
                status = "Pending"
            else:
                status = f"Status {raw_status}"

        frac = (xfer_bytes / size_bytes) if size_bytes > 0 else 0.0
        transfers.append({
            "name": name,
            "project_url": url,
            "direction": direction,
            "size_mb": size_bytes / (1024 ** 2),
            "fraction": max(0.0, min(1.0, frac)),
            "status": status,
        })

    return transfers

def get_messages(cwd=None, host=None, passwd=None, limit=6):
    key = host or "localhost"
    cache = _msg_cache.setdefault(key, [])
    last_seq = _last_msg_seq.get(key, 0)

    req = f"<get_messages>\n<seqno>{last_seq}</seqno>\n</get_messages>" if last_seq > 0 else "<get_messages/>"
    try:
        reply = _call_rpc(host, passwd, cwd, req)
        root = _extract_xml_section(reply, "msgs")
    except Exception:
        return cache[-limit:]

    for msg_el in root.findall("msg"):
        seq_str = (msg_el.findtext("seqno") or "").strip()
        if not seq_str.isdigit():
            continue
        seq = int(seq_str)
        if seq <= last_seq:
            continue
        last_seq = seq

        pri_raw = (msg_el.findtext("pri") or "1").strip()
        priority = "2" if pri_raw in ("2", "3") else ("3" if pri_raw == "4" else "1")
        project = (msg_el.findtext("project") or "").strip() or "BOINC"
        body = (msg_el.findtext("body") or "").strip()
        severity = classify_message_severity(pri_raw, body)
        ts_raw = to_float(msg_el.findtext("time"), 0.0)
        ts_str = _format_epoch(ts_raw, "%H:%M:%S")

        cache.append({
            "seq": seq,
            "ts": ts_raw,
            "time": ts_str if ts_str != "N/A" else "--:--:--",
            "project": project,
            "priority": priority,
            "severity": severity,
            "body": body,
        })

    _last_msg_seq[key] = last_seq
    if len(cache) > limit:
        _msg_cache[key] = cache[-limit:]

    return _msg_cache[key]

def get_cc_status(cwd=None, host=None, passwd=None):
    default_status = {
        "cpu_mode": "auto",
        "gpu_mode": "auto",
        "network_mode": "auto",
        "cpu_delay": 0.0,
        "gpu_delay": 0.0,
        "net_delay": 0.0,
        "cpu_snoozed": False,
        "gpu_snoozed": False,
        "cpu_suspend_code": 0,
        "gpu_suspend_code": 0,
        "net_suspend_code": 0,
        "cpu_suspend_reason": "",
        "gpu_suspend_reason": "",
        "net_suspend_reason": "",
    }
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_cc_status/>")
        root = _extract_xml_section(reply, "cc_status")
    except Exception:
        return default_status

    def mode(tag_name):
        raw = (root.findtext(tag_name) or "").strip().lower()
        return _RUN_MODE_MAP.get(raw, "auto")

    def reason_code(tag_name):
        try:
            return max(0, int(float((root.findtext(tag_name) or "0").strip())))
        except (TypeError, ValueError):
            return 0

    cpu_mode = mode("task_mode")
    gpu_mode = mode("gpu_mode")
    net_mode = mode("network_mode")
    cpu_delay = max(0.0, to_float(root.findtext("task_mode_delay"), 0.0))
    gpu_delay = max(0.0, to_float(root.findtext("gpu_mode_delay"), 0.0))
    net_delay = max(0.0, to_float(root.findtext("network_mode_delay"), 0.0))
    cpu_sc = reason_code("task_suspend_reason")
    gpu_sc = reason_code("gpu_suspend_reason")
    net_sc = reason_code("network_suspend_reason")

    return {
        "cpu_mode": cpu_mode,
        "gpu_mode": gpu_mode,
        "network_mode": net_mode,
        "cpu_delay": cpu_delay,
        "gpu_delay": gpu_delay,
        "net_delay": net_delay,
        "cpu_snoozed": cpu_mode == "never" and cpu_delay > 0.0,
        "gpu_snoozed": gpu_mode == "never" and gpu_delay > 0.0,
        "cpu_suspend_code": cpu_sc,
        "gpu_suspend_code": gpu_sc,
        "net_suspend_code": net_sc,
        "cpu_suspend_reason": format_suspend_reason(cpu_sc),
        "gpu_suspend_reason": format_suspend_reason(gpu_sc),
        "net_suspend_reason": format_suspend_reason(net_sc),
    }

def get_host_info(cwd=None, host=None, passwd=None):
    """Fetch BOINC host specs, benchmark scores, and detected coprocessors via GUI RPC XML."""
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_host_info/>")
        root = _extract_xml_section(reply, "host_info")
    except Exception as e:
        return None, str(e)

    def tag(name, default="N/A"):
        val = (root.findtext(name) or "").strip()
        return val if val else default

    fp_ops = to_float(tag("p_fpops", "0"))
    i_ops = to_float(tag("p_iops", "0"))
    mem_b = to_float(tag("m_nbytes", "0"))
    swap_b = to_float(tag("m_swap", "0"))
    d_tot = to_float(tag("d_total", "0"))
    d_free = to_float(tag("d_free", "0"))

    return {
        "domain": tag("domain_name"),
        "os_name": tag("os_name"),
        "os_version": tag("os_version"),
        "cpu_vendor": tag("p_vendor"),
        "cpu_model": tag("p_model"),
        "ncpus": tag("p_ncpus"),
        "fp_mips": f"{fp_ops / 1e6:,.0f} MIPS" if fp_ops > 0 else "N/A",
        "int_mips": f"{i_ops / 1e6:,.0f} MIPS" if i_ops > 0 else "N/A",
        "ram_gb": f"{mem_b / (1024 ** 3):.1f} GB" if mem_b > 0 else "N/A",
        "swap_gb": f"{swap_b / (1024 ** 3):.1f} GB" if swap_b > 0 else "N/A",
        "disk_gb": f"{d_free / (1024 ** 3):.1f} / {d_tot / (1024 ** 3):.1f} GB free" if d_tot > 0 else "N/A",
    }, None


def get_disk_usage(cwd=None, host=None, passwd=None, projects=None):
    """Fetch partition and per-project BOINC disk usage via <get_disk_usage/> XML RPC."""
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_disk_usage/>")
        if "<error>" in reply and "<disk_usage_summary>" not in reply:
            return None, f"Error from BOINC RPC: {reply.strip()}"
        root = _extract_xml_section(reply, "disk_usage_summary")
    except Exception as e:
        return None, str(e)

    url_to_name = {}
    for p in (projects or []):
        if p.get("url") and p.get("name"):
            url_to_name[p["url"].rstrip("/")] = p["name"]

    d_total = max(0.0, to_float(root.findtext("d_total"), 0.0))
    d_free = max(0.0, to_float(root.findtext("d_free"), 0.0))
    d_boinc_other = max(0.0, to_float(root.findtext("d_boinc"), 0.0))
    d_allowed = max(0.0, to_float(root.findtext("d_allowed"), 0.0))

    proj_items = []
    for p_el in root.findall("project"):
        url = (p_el.findtext("master_url") or "").strip()
        used = max(0.0, to_float(p_el.findtext("disk_usage"), 0.0))
        if not url:
            continue
        name = url_to_name.get(url.rstrip("/"))
        if not name:
            url_low = url.lower()
            for domain, friendly in PROJECT_URL_NAMES.items():
                if domain in url_low:
                    name = friendly
                    break
        proj_items.append({
            "name": name or url,
            "url": url,
            "bytes": used,
            "size_str": fmt_bytes(used),
        })

    proj_items.sort(key=lambda x: -x["bytes"])
    proj_total = sum(p["bytes"] for p in proj_items)
    boinc_total = proj_total + d_boinc_other
    other_bytes = max(0.0, d_total - d_free - boinc_total) if d_total > 0 else 0.0
    boinc_avail = max(0.0, min(d_free, d_allowed - boinc_total)) if d_allowed > 0 else d_free

    for p in proj_items:
        p["share_boinc"] = (p["bytes"] / boinc_total) if boinc_total > 0 else 0.0

    return {
        "total_bytes": d_total,
        "free_bytes": d_free,
        "boinc_other_bytes": d_boinc_other,
        "projects_bytes": proj_total,
        "boinc_total_bytes": boinc_total,
        "other_bytes": other_bytes,
        "allowed_bytes": d_allowed,
        "boinc_avail_bytes": boinc_avail,
        "total_str": fmt_bytes(d_total),
        "free_str": fmt_bytes(d_free),
        "boinc_other_str": fmt_bytes(d_boinc_other),
        "boinc_total_str": fmt_bytes(boinc_total),
        "other_str": fmt_bytes(other_bytes),
        "allowed_str": fmt_bytes(d_allowed) if d_allowed > 0 else "Unlimited",
        "boinc_avail_str": fmt_bytes(boinc_avail),
        "projects": proj_items,
    }, None


def _clean_notice_html(raw_text):
    if not raw_text:
        return ""
    text = _HTML_BR_RE.sub("\n", raw_text)
    text = _HTML_TAG_RE.sub("", text)
    text = html.unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    cleaned = []
    for ln in lines:
        if ln or (cleaned and cleaned[-1] != ""):
            cleaned.append(ln)
    return "\n".join(cleaned).strip()


def get_notices(cwd=None, host=None, passwd=None, seqno=0):
    """Fetch BOINC client/project notices via <get_notices> XML RPC (newest first)."""
    req = f"<get_notices>\n<seqno>{int(seqno)}</seqno>\n</get_notices>"
    try:
        reply = _call_rpc(host, passwd, cwd, req)
        if "<error>" in reply and "<notices>" not in reply:
            return None, f"Error from BOINC RPC: {reply.strip()}"
        root = _extract_xml_section(reply, "notices")
    except Exception as e:
        return None, str(e)

    notices = []
    for n_el in root.findall("notice"):
        seq = int(to_float(n_el.findtext("seqno"), 0))
        title = html.unescape((n_el.findtext("title") or "").strip())
        body = _clean_notice_html(n_el.findtext("description") or "")
        if seq <= 0 or (not title and not body):
            continue
        ts = to_float(n_el.findtext("create_time"), 0.0) or to_float(n_el.findtext("arrival_time"), 0.0)
        proj = (n_el.findtext("project_name") or "").strip() or "BOINC"
        cat = (n_el.findtext("category") or "").strip()
        link = (n_el.findtext("link") or "").strip()
        notices.append({
            "seq": seq,
            "title": title or proj,
            "body": body,
            "project": proj,
            "category": cat,
            "link": link,
            "time_ts": ts,
            "time_str": _format_epoch(ts, "%Y-%m-%d %H:%M"),
        })

    notices.sort(key=lambda x: (-x["time_ts"], -x["seq"]))
    return notices, None


def get_unread_notice_count(host, notices):
    if not notices:
        return 0
    key = host or "localhost"
    seen = _seen_notice_seq.get(key, 0)
    return sum(1 for n in notices if n.get("seq", 0) > seen)


def mark_notices_read(host, notices):
    if not notices:
        return
    key = host or "localhost"
    max_seq = max(n.get("seq", 0) for n in notices)
    if max_seq > _seen_notice_seq.get(key, 0):
        _seen_notice_seq[key] = max_seq


def _norm_project_url(url):
    clean = (url or "").strip().rstrip("/").lower()
    if clean.startswith("https://"):
        clean = clean[8:]
    elif clean.startswith("http://"):
        clean = clean[7:]
    return clean


def _resolve_project_name(url, url_to_name=None):
    clean = (url or "").rstrip("/")
    if url_to_name:
        if clean in url_to_name:
            return url_to_name[clean]
        norm = _norm_project_url(url)
        if norm in url_to_name:
            return url_to_name[norm]
    url_low = (url or "").lower()
    for domain, friendly in PROJECT_URL_NAMES.items():
        if domain in url_low:
            return friendly
    return url or "Unknown Project"


def get_statistics(cwd=None, host=None, passwd=None, projects=None):
    """Fetch per-project daily credit history via <get_statistics/> XML RPC."""
    try:
        reply = _call_rpc(host, passwd, cwd, "<get_statistics/>")
        if "<error>" in reply and "<statistics>" not in reply:
            return None, f"Error from BOINC RPC: {reply.strip()}"
        root = _extract_xml_section(reply, "statistics")
    except Exception as e:
        return None, str(e)

    url_to_name = {}
    for p in (projects or []):
        if p.get("url") and p.get("name"):
            url_to_name[p["url"].rstrip("/")] = p["name"]
            url_to_name[_norm_project_url(p["url"])] = p["name"]

    project_stats = []
    for ps_el in root.findall("project_statistics"):
        url = (ps_el.findtext("master_url") or "").strip()
        if not url:
            continue
        by_day = {}
        for ds in ps_el.findall("daily_statistics"):
            day_ts = to_float(ds.findtext("day"), 0.0)
            if day_ts <= 0:
                continue
            by_day[int(day_ts)] = {
                "day_ts": day_ts,
                "date_str": _format_epoch(day_ts, "%Y-%m-%d"),
                "short_date": _format_epoch(day_ts, "%b %d"),
                "host_total": max(0.0, to_float(ds.findtext("host_total_credit"), 0.0)),
                "host_rac": max(0.0, to_float(ds.findtext("host_expavg_credit"), 0.0)),
                "user_total": max(0.0, to_float(ds.findtext("user_total_credit"), 0.0)),
                "user_rac": max(0.0, to_float(ds.findtext("user_expavg_credit"), 0.0)),
            }

        days = [by_day[k] for k in sorted(by_day)]
        latest = (
            {m: days[-1][m] for m in STATS_METRICS}
            if days
            else {m: 0.0 for m in STATS_METRICS}
        )
        project_stats.append({
            "name": _resolve_project_name(url, url_to_name),
            "url": url,
            "days": days,
            "latest": latest,
        })

    project_stats.sort(
        key=lambda p: (
            0 if p["days"] else 1,
            -p["latest"]["host_total"],
            -p["latest"]["user_total"],
            p["name"].lower(),
        )
    )
    return project_stats, None


def summarize_statistics_series(days, metric="host_total"):
    """Compute summary stats for a project's daily statistics list."""
    key = metric if metric in STATS_METRICS else "host_total"
    if not days:
        return {
            "values": [],
            "dates": [],
            "count": 0,
            "first": 0.0,
            "latest": 0.0,
            "delta": 0.0,
            "min_val": 0.0,
            "max_val": 0.0,
            "span_days": 0,
            "first_date": "N/A",
            "last_date": "N/A",
        }
    values = [to_float(d.get(key), 0.0) for d in days]
    dates = [d.get("short_date", "") for d in days]
    span = int(round((days[-1]["day_ts"] - days[0]["day_ts"]) / 86400.0)) if len(days) >= 2 else 0
    return {
        "values": values,
        "dates": dates,
        "count": len(values),
        "first": values[0],
        "latest": values[-1],
        "delta": values[-1] - values[0],
        "min_val": min(values),
        "max_val": max(values),
        "span_days": max(0, span),
        "first_date": days[0].get("date_str", "N/A"),
        "last_date": days[-1].get("date_str", "N/A"),
    }


def resample_series(values, max_width=56):
    """Fit a numeric series cleanly into <= max_width columns for terminal charts."""
    if not values or max_width <= 0:
        return []
    n = len(values)
    if n <= max_width:
        rep = min(3, max(1, max_width // n))
        out = []
        for v in values:
            out.extend([v] * rep)
        return out
    out = []
    for col in range(max_width):
        start = int(col * n / max_width)
        end = max(start + 1, int((col + 1) * n / max_width))
        chunk = values[start:end]
        out.append(sum(chunk) / len(chunk))
    return out

