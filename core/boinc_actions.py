import socket
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
from core import boinc_rpc
from core.boinc_prefs import _rpc_call

_PROJECT_RPC_MAP = {
    "update": "project_update",
    "suspend": "project_suspend",
    "resume": "project_resume",
    "nomorework": "project_nomorework",
    "allowmorework": "project_allowmorework",
    "reset": "project_reset",
    "detach": "project_detach",
}

_TASK_RPC_MAP = {
    "suspend": "suspend_result",
    "resume": "resume_result",
    "abort": "abort_result",
}


def _extract_rpc_error(reply):
    if "<error>" not in reply:
        return None
    try:
        root = ET.fromstring(reply)
        err_el = root.find("error")
        if err_el is not None:
            return (err_el.text or "").strip() or "BOINC RPC error"
    except ET.ParseError:
        pass
    return reply.strip() or "BOINC RPC error"


def _exec_rpc(payload, cwd=None, host=None, passwd=None):
    try:
        timeout = getattr(boinc_rpc, "_default_timeout", 4.0)
        reply = _rpc_call({"host": host, "passwd": passwd}, cwd, payload, timeout=timeout)
        err = _extract_rpc_error(reply)
        if err:
            return False, err
        return True, "OK"
    except (socket.timeout, TimeoutError):
        return False, f"Timeout connecting to {host or 'localhost'}"
    except (PermissionError, OSError) as e:
        return False, str(e)


def project_action(project_url, action, cwd=None, host=None, passwd=None):
    rpc_tag = _PROJECT_RPC_MAP.get(action)
    if not rpc_tag:
        return False, f"Invalid project action: {action}"
    url = xml_escape((project_url or "").strip())
    payload = f"<{rpc_tag}>\n<project_url>{url}</project_url>\n</{rpc_tag}>"
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)


def task_action(project_url, task_name, action, cwd=None, host=None, passwd=None):
    rpc_tag = _TASK_RPC_MAP.get(action)
    if not rpc_tag:
        return False, f"Invalid task action: {action}"
    url = xml_escape((project_url or "").strip())
    name = xml_escape((task_name or "").strip())
    payload = f"<{rpc_tag}>\n<project_url>{url}</project_url>\n<name>{name}</name>\n</{rpc_tag}>"
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)


def retry_transfer(project_url, filename, cwd=None, host=None, passwd=None):
    url = xml_escape((project_url or "").strip())
    fname = xml_escape((filename or "").strip())
    payload = (
        f"<retry_file_transfer>\n"
        f"<project_url>{url}</project_url>\n"
        f"<filename>{fname}</filename>\n"
        f"</retry_file_transfer>"
    )
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)


def abort_transfer(project_url, filename, cwd=None, host=None, passwd=None):
    url = xml_escape((project_url or "").strip())
    fname = xml_escape((filename or "").strip())
    payload = (
        f"<abort_file_transfer>\n"
        f"<project_url>{url}</project_url>\n"
        f"<filename>{fname}</filename>\n"
        f"</abort_file_transfer>"
    )
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)


SNOOZE_DURATION_SEC = 3600


def set_run_mode(mode, duration_sec=0, cwd=None, host=None, passwd=None):
    if mode not in ("always", "auto", "never", "restore"):
        return False, f"Invalid run mode: {mode}"
    payload = f"<set_run_mode>\n<{mode}/>\n<duration>{float(duration_sec)}</duration>\n</set_run_mode>"
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)


def set_gpu_mode(mode, duration_sec=0, cwd=None, host=None, passwd=None):
    if mode not in ("always", "auto", "never", "restore"):
        return False, f"Invalid GPU mode: {mode}"
    payload = f"<set_gpu_mode>\n<{mode}/>\n<duration>{float(duration_sec)}</duration>\n</set_gpu_mode>"
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)


def set_network_mode(mode, duration_sec=0, cwd=None, host=None, passwd=None):
    if mode not in ("always", "auto", "never", "restore"):
        return False, f"Invalid network mode: {mode}"
    payload = f"<set_network_mode>\n<{mode}/>\n<duration>{float(duration_sec)}</duration>\n</set_network_mode>"
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)


def snooze_cpu(duration_sec=SNOOZE_DURATION_SEC, cwd=None, host=None, passwd=None):
    return set_run_mode("never", duration_sec=duration_sec, cwd=cwd, host=host, passwd=passwd)


def snooze_gpu(duration_sec=SNOOZE_DURATION_SEC, cwd=None, host=None, passwd=None):
    return set_gpu_mode("never", duration_sec=duration_sec, cwd=cwd, host=host, passwd=passwd)


def cancel_snooze_cpu(cwd=None, host=None, passwd=None):
    return set_run_mode("restore", duration_sec=0, cwd=cwd, host=host, passwd=passwd)


def cancel_snooze_gpu(cwd=None, host=None, passwd=None):
    return set_gpu_mode("restore", duration_sec=0, cwd=cwd, host=host, passwd=passwd)


def network_available(cwd=None, host=None, passwd=None):
    return _exec_rpc("<network_available/>", cwd=cwd, host=host, passwd=passwd)


def run_benchmarks(cwd=None, host=None, passwd=None):
    return _exec_rpc("<run_benchmarks/>", cwd=cwd, host=host, passwd=passwd)


def read_cc_config(cwd=None, host=None, passwd=None):
    return _exec_rpc("<read_cc_config/>", cwd=cwd, host=host, passwd=passwd)


def attach_project(project_url, account_key, cwd=None, host=None, passwd=None):
    """Attach a BOINC project using its master URL and 32-char account key."""
    url = (project_url or "").strip()
    key = (account_key or "").strip()
    if not url or not key:
        return False, "Project URL and Account Key are required"
    payload = (
        f"<project_attach>\n"
        f"<project_url>{xml_escape(url)}</project_url>\n"
        f"<authenticator>{xml_escape(key)}</authenticator>\n"
        f"<project_name></project_name>\n"
        f"</project_attach>"
    )
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)

