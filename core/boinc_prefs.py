import atexit
import hashlib
import os
import socket
import threading
import time
import xml.etree.ElementTree as ET
from core.boinc_rpc import DATA_DIRS, find_local_passwd

DEFAULT_PREFS = {
    "run_on_batteries": False,
    "run_if_user_active": True,
    "run_gpu_if_user_active": True,
    "suspend_cpu_usage": 25.0,
    "max_ncpus_pct": 100.0,
    "cpu_usage_limit": 100.0,
    "ram_max_used_busy_pct": 50.0,
    "ram_max_used_idle_pct": 90.0,
    "disk_min_free_gb": 1.0,
    "disk_max_used_pct": 90.0,
    "work_buf_min_days": 0.1,
    "work_buf_additional_days": 0.5,
    "max_kbps_down": 0.0,
    "max_kbps_up": 0.0,
}

BOOL_KEYS = {"run_on_batteries", "run_if_user_active", "run_gpu_if_user_active"}

def parse_prefs_xml(xml_text):
    prefs = dict(DEFAULT_PREFS)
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
        val = (child.text or "").strip()
        if not val:
            continue
        has_override = True
        if tag in BOOL_KEYS:
            prefs[tag] = val in ("1", "true", "True", "yes")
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
        elif tag in prefs:
            try:
                prefs[tag] = float(val)
            except ValueError:
                pass
    return prefs, has_override

def build_prefs_xml(prefs):
    lines = ["<global_preferences>"]
    for k in (
        "run_on_batteries", "run_if_user_active", "run_gpu_if_user_active",
        "suspend_cpu_usage", "max_ncpus_pct", "cpu_usage_limit",
        "ram_max_used_busy_pct", "ram_max_used_idle_pct",
        "disk_min_free_gb", "disk_max_used_pct",
        "work_buf_min_days", "work_buf_additional_days",
    ):
        v = prefs.get(k, DEFAULT_PREFS[k])
        if k in BOOL_KEYS:
            lines.append(f"   <{k}>{1 if v else 0}</{k}>")
        else:
            lines.append(f"   <{k}>{float(v):.2f}</{k}>")

    down_bps = max(0.0, float(prefs.get("max_kbps_down", 0.0))) * 1024.0
    up_bps = max(0.0, float(prefs.get("max_kbps_up", 0.0))) * 1024.0
    lines.append(f"   <max_bytes_sec_down>{down_bps:.1f}</max_bytes_sec_down>")
    lines.append(f"   <max_bytes_sec_up>{up_bps:.1f}</max_bytes_sec_up>")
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


def _rpc_call(host_cfg, cwd, request_xml, timeout=4.0):
    """Send an authenticated BOINC GUI RPC request over TCP (port 31416) with socket reuse."""
    raw_host = (host_cfg.get("host") if isinstance(host_cfg, dict) else None) or "127.0.0.1"
    passwd = (host_cfg.get("passwd") if isinstance(host_cfg, dict) else None) or cwd or find_local_passwd() or ""

    if ":" in raw_host and not raw_host.startswith("["):
        h_name, p_str = raw_host.rsplit(":", 1)
        port = int(p_str)
    else:
        h_name, port = raw_host, 31416

    key = (h_name, port, passwd)

    pooled = _pop_rpc_socket(key)
    if pooled is not None:
        try:
            pooled.settimeout(timeout)
            reply = _send_recv(pooled, request_xml)
            _put_rpc_socket(key, pooled)
            return reply
        except (OSError, EOFError, ConnectionError):
            _close_socket(pooled)

    sock = _connect_and_auth(h_name, port, passwd, timeout)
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
            return dict(DEFAULT_PREFS), False, None
        prefs, has_ov = parse_prefs_xml(reply)
        return prefs, has_ov, None
    except Exception as e:
        return dict(DEFAULT_PREFS), False, str(e)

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

