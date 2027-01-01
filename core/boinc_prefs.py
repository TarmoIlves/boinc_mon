import atexit
import copy
import hashlib
import os
import socket
import threading
import time
import xml.etree.ElementTree as ET
from core import ssh_tunnel
from core.boinc_rpc import DATA_DIRS, find_local_passwd

DAY_NAMES = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")

DEFAULT_PREFS = {
    "run_on_batteries": False,
    "run_if_user_active": True,
    "run_gpu_if_user_active": True,
    "leave_apps_in_memory": False,
    "suspend_cpu_usage": 25.0,
    "idle_time_to_run": 3.0,
    "cpu_scheduling_period_minutes": 60.0,
    "disk_interval": 60.0,
    "max_ncpus_pct": 100.0,
    "cpu_usage_limit": 100.0,
    "ram_max_used_busy_pct": 50.0,
    "ram_max_used_idle_pct": 90.0,
    "vm_max_used_pct": 75.0,
    "disk_min_free_gb": 1.0,
    "disk_max_used_pct": 90.0,
    "disk_max_used_gb": 0.0,
    "work_buf_min_days": 0.1,
    "work_buf_additional_days": 0.5,
    "max_kbps_down": 0.0,
    "max_kbps_up": 0.0,
    "daily_xfer_limit_mb": 0.0,
    "daily_xfer_period_days": 0,
    "start_hour": 0.0,
    "end_hour": 0.0,
    "net_start_hour": 0.0,
    "net_end_hour": 0.0,
    "day_prefs": {},
}

BOOL_KEYS = {
    "run_on_batteries",
    "run_if_user_active",
    "run_gpu_if_user_active",
    "leave_apps_in_memory",
}
INT_KEYS = {"daily_xfer_period_days"}
HOUR_KEYS = {"start_hour", "end_hour", "net_start_hour", "net_end_hour"}


def default_prefs():
    return copy.deepcopy(DEFAULT_PREFS)


def fmt_hour(val):
    """Format a BOINC fractional hour (0.0..24.0) as HH:MM."""
    try:
        h = max(0.0, min(24.0, float(val)))
    except (ValueError, TypeError):
        h = 0.0
    total_mins = int(round(h * 60.0))
    if total_mins >= 24 * 60:
        return "24:00"
    hh, mm = divmod(total_mins, 60)
    return f"{hh:02d}:{mm:02d}"


def parse_hour(raw, default=0.0):
    """Parse HH:MM or decimal hour string into clamped float [0.0, 24.0]."""
    txt = str(raw if raw is not None else "").strip()
    if not txt:
        return max(0.0, min(24.0, float(default)))
    if ":" in txt:
        parts = txt.split(":", 1)
        try:
            hh = int(parts[0].strip())
            mm = int(parts[1].strip())
        except ValueError:
            raise ValueError(f"Invalid time '{txt}'")
        if hh < 0 or hh > 24 or mm < 0 or mm >= 60 or (hh == 24 and mm > 0):
            raise ValueError(f"Time out of range '{txt}'")
        return round(hh + mm / 60.0, 4)
    val = float(txt)
    if val < 0.0 or val > 24.0:
        raise ValueError(f"Hour out of range '{txt}'")
    return round(val, 4)


def parse_prefs_xml(xml_text):
    prefs = default_prefs()
    if not xml_text or "<global_preferences" not in xml_text:
        return prefs, False
    try:
        start = xml_text.index("<global_preferences")
        end = xml_text.index("</global_preferences>") + len("</global_preferences>")
        root = ET.fromstring(xml_text[start:end])
    except (ValueError, ET.ParseError):
        return prefs, False

    has_override = False
    for child in root:
        tag = child.tag.strip()
        if tag == "day_prefs":
            dow_raw = (child.findtext("day_of_week") or "").strip()
            try:
                dow = int(float(dow_raw))
            except ValueError:
                continue
            if 0 <= dow <= 6:
                entry = {
                    "start_hour": 0.0,
                    "end_hour": 0.0,
                    "net_start_hour": 0.0,
                    "net_end_hour": 0.0,
                }
                for hk in HOUR_KEYS:
                    hv = (child.findtext(hk) or "").strip()
                    if hv:
                        try:
                            entry[hk] = max(0.0, min(24.0, float(hv)))
                        except ValueError:
                            pass
                if entry["start_hour"] != entry["end_hour"] or entry["net_start_hour"] != entry["net_end_hour"]:
                    prefs["day_prefs"][dow] = entry
                    has_override = True
            continue

        val = (child.text or "").strip()
        if not val:
            continue
        has_override = True
        if tag in BOOL_KEYS:
            prefs[tag] = val in ("1", "true", "True", "yes")
        elif tag in INT_KEYS:
            try:
                prefs[tag] = max(0, int(round(float(val))))
            except ValueError:
                pass
        elif tag in HOUR_KEYS:
            try:
                prefs[tag] = max(0.0, min(24.0, float(val)))
            except ValueError:
                pass
        elif tag == "max_bytes_sec_down":
            try:
                prefs["max_kbps_down"] = round(float(val) / 1024.0, 1)
            except ValueError:
                pass
        elif tag == "max_bytes_sec_up":
            try:
                prefs["max_kbps_up"] = round(float(val) / 1024.0, 1)
            except ValueError:
                pass
        elif tag in prefs and tag != "day_prefs":
            try:
                prefs[tag] = float(val)
            except ValueError:
                pass
    return prefs, has_override


def build_prefs_xml(prefs):
    lines = ["<global_preferences>"]
    for k in (
        "run_on_batteries", "run_if_user_active", "run_gpu_if_user_active",
        "leave_apps_in_memory",
        "suspend_cpu_usage", "idle_time_to_run",
        "cpu_scheduling_period_minutes", "disk_interval",
        "max_ncpus_pct", "cpu_usage_limit",
        "ram_max_used_busy_pct", "ram_max_used_idle_pct", "vm_max_used_pct",
        "disk_min_free_gb", "disk_max_used_pct", "disk_max_used_gb",
        "work_buf_min_days", "work_buf_additional_days",
        "daily_xfer_limit_mb", "daily_xfer_period_days",
        "start_hour", "end_hour", "net_start_hour", "net_end_hour",
    ):
        v = prefs.get(k, DEFAULT_PREFS[k])
        if k in BOOL_KEYS:
            lines.append(f"   <{k}>{1 if v else 0}</{k}>")
        elif k in INT_KEYS:
            lines.append(f"   <{k}>{max(0, int(round(float(v))))}</{k}>")
        elif k in HOUR_KEYS:
            lines.append(f"   <{k}>{max(0.0, min(24.0, float(v))):.2f}</{k}>")
        else:
            lines.append(f"   <{k}>{float(v):.2f}</{k}>")

    down_bps = max(0.0, float(prefs.get("max_kbps_down", 0.0))) * 1024.0
    up_bps = max(0.0, float(prefs.get("max_kbps_up", 0.0))) * 1024.0
    lines.append(f"   <max_bytes_sec_down>{down_bps:.1f}</max_bytes_sec_down>")
    lines.append(f"   <max_bytes_sec_up>{up_bps:.1f}</max_bytes_sec_up>")

    day_prefs = prefs.get("day_prefs") or {}
    for dow in range(7):
        entry = day_prefs.get(dow)
        if not isinstance(entry, dict):
            continue
        sh = max(0.0, min(24.0, float(entry.get("start_hour", 0.0))))
        eh = max(0.0, min(24.0, float(entry.get("end_hour", 0.0))))
        nsh = max(0.0, min(24.0, float(entry.get("net_start_hour", 0.0))))
        neh = max(0.0, min(24.0, float(entry.get("net_end_hour", 0.0))))
        if sh == eh and nsh == neh:
            continue
        lines.append("   <day_prefs>")
        lines.append(f"      <day_of_week>{dow}</day_of_week>")
        if sh != eh:
            lines.append(f"      <start_hour>{sh:.2f}</start_hour>")
            lines.append(f"      <end_hour>{eh:.2f}</end_hour>")
        if nsh != neh:
            lines.append(f"      <net_start_hour>{nsh:.2f}</net_start_hour>")
            lines.append(f"      <net_end_hour>{neh:.2f}</net_end_hour>")
        lines.append("   </day_prefs>")

    lines.append("</global_preferences>\n")
    return "\n".join(lines)

_RPC_POOL = {}
_RPC_POOL_LOCK = threading.Lock()
_MAX_IDLE_PER_HOST = 4
_MAX_IDLE_AGE_SEC = 60.0


def _close_socket(sock):
    try:
        sock.close()
    except OSError:
        pass


def close_all_rpc_sockets():
    """Close and clear all pooled persistent BOINC GUI RPC sockets."""
    with _RPC_POOL_LOCK:
        for entries in _RPC_POOL.values():
            for sock, _ts in entries:
                _close_socket(sock)
        _RPC_POOL.clear()


atexit.register(close_all_rpc_sockets)


def _pop_rpc_socket(key):
    now = time.monotonic()
    stale = []
    chosen = None
    with _RPC_POOL_LOCK:
        entries = _RPC_POOL.get(key)
        while entries:
            sock, ts = entries.pop()
            if (now - ts) <= _MAX_IDLE_AGE_SEC:
                chosen = sock
                break
            stale.append(sock)
        if entries is not None and not entries:
            _RPC_POOL.pop(key, None)
    for sock in stale:
        _close_socket(sock)
    return chosen


def _put_rpc_socket(key, sock):
    overflow = None
    with _RPC_POOL_LOCK:
        entries = _RPC_POOL.setdefault(key, [])
        if len(entries) >= _MAX_IDLE_PER_HOST:
            overflow = sock
        else:
            entries.append((sock, time.monotonic()))
    if overflow is not None:
        _close_socket(overflow)


def _send_recv(sock, payload):
    msg = f"<boinc_gui_rpc_request>\n{payload}\n</boinc_gui_rpc_request>\n\x03".encode("utf-8")
    sock.sendall(msg)
    chunks = []
    while True:
        buf = sock.recv(4096)
        if not buf:
            break
        chunks.append(buf)
        if b"\x03" in buf:
            break
    if not chunks:
        raise ConnectionError("BOINC RPC connection closed")
    return b"".join(chunks).replace(b"\x03", b"").decode("utf-8", errors="replace")


def _connect_and_auth(h_name, port, passwd, timeout):
    sock = socket.create_connection((h_name, port), timeout=timeout)
    try:
        sock.settimeout(timeout)
        if passwd:
            r1 = _send_recv(sock, "<auth1/>")
            m_start = r1.find("<nonce>")
            m_end = r1.find("</nonce>")
            if m_start != -1 and m_end != -1:
                nonce = r1[m_start + 7:m_end].strip()
                nonce_hash = hashlib.md5((nonce + passwd).encode("utf-8")).hexdigest()
                r2 = _send_recv(sock, f"<auth2>\n<nonce_hash>{nonce_hash}</nonce_hash>\n</auth2>")
                if "<unauthorized/>" in r2:
                    raise PermissionError("BOINC RPC unauthorized (check RPC password)")
        return sock
    except Exception:
        _close_socket(sock)
        raise


def parse_rpc_host_port(raw_host, default_port=31416):
    """Parse 'host', 'host:port', '[ipv6]', or '[ipv6]:port' into (host, port)."""
    s = (raw_host or "").strip() or "127.0.0.1"
    if s.startswith("["):
        end_br = s.find("]")
        if end_br != -1:
            h_name = s[1:end_br].strip() or "127.0.0.1"
            rest = s[end_br + 1:].strip()
            if rest.startswith(":") and rest[1:].isdigit():
                return h_name, int(rest[1:])
            return h_name, default_port
    if s.count(":") == 1:
        h_name, p_str = s.rsplit(":", 1)
        if h_name and p_str.isdigit():
            return h_name.strip(), int(p_str)
    return s, default_port


def _rpc_call(host_cfg, cwd, request_xml, timeout=4.0):
    """Send an authenticated BOINC GUI RPC request over TCP (port 31416) with socket reuse."""
    from core import demo_data
    if demo_data.is_demo_mode():
        return demo_data.handle_demo_rpc(host_cfg, request_xml)

    raw_host = (host_cfg.get("host") if isinstance(host_cfg, dict) else None) or "127.0.0.1"
    passwd = (host_cfg.get("passwd") if isinstance(host_cfg, dict) else None) or cwd or find_local_passwd() or ""
    h_name, port = parse_rpc_host_port(raw_host)
    conn_host, conn_port = ssh_tunnel.resolve_rpc_endpoint(h_name, port, host_cfg=host_cfg, timeout=timeout)

    key = (conn_host, conn_port, passwd)

    pooled = _pop_rpc_socket(key)
    if pooled is not None:
        try:
            pooled.settimeout(timeout)
            reply = _send_recv(pooled, request_xml)
            _put_rpc_socket(key, pooled)
            return reply
        except (OSError, EOFError, ConnectionError):
            _close_socket(pooled)

    sock = _connect_and_auth(conn_host, conn_port, passwd, timeout)
    try:
        reply = _send_recv(sock, request_xml)
    except Exception:
        _close_socket(sock)
        raise
    _put_rpc_socket(key, sock)
    return reply

def load_computing_prefs(host_cfg=None, cwd=None):
    """Fetch active global_prefs_override.xml directly from the BOINC daemon via GUI RPC."""
    try:
        reply = _rpc_call(host_cfg, cwd, "<get_global_prefs_override/>")
        if "<error>" in reply and "<global_preferences" not in reply:
            # BOINC returns <error>-108</error> when no override file exists yet
            return default_prefs(), False, None
        prefs, has_ov = parse_prefs_xml(reply)
        return prefs, has_ov, None
    except Exception as e:
        return default_prefs(), False, str(e)

def save_computing_prefs(prefs, host_cfg=None, cwd=None, clear=False):
    """Set or clear global_prefs_override.xml via BOINC GUI RPC and reload immediately."""
    payload = "<set_global_prefs_override>\n</set_global_prefs_override>" if clear else (
        f"<set_global_prefs_override>\n{build_prefs_xml(prefs)}</set_global_prefs_override>"
    )

    try:
        reply = _rpc_call(host_cfg, cwd, payload)
        if "<error>" in reply:
            return False, f"BOINC RPC rejected override: {reply.strip()}"
        reload_reply = _rpc_call(host_cfg, cwd, "<read_global_prefs_override/>")
        if "<error>" in reload_reply:
            return False, f"BOINC RPC reload failed: {reload_reply.strip()}"
        return True, "Cleared preference overrides" if clear else "Computing preferences applied"
    except Exception as e:
        return False, str(e)

