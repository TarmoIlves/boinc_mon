import hashlib
import socket
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
from core import boinc_rpc
from core.boinc_prefs import _rpc_call

_ERR_IN_PROGRESS = -204
_ACCOUNT_ERR_MESSAGES = {
    -136: "Account not found (check email address)",
    -137: "An account with this email already exists",
    -184: "Project server unreachable or invalid URL",
    -189: "Invalid project URL",
    -205: "Invalid email address",
    -206: "Invalid password",
    -207: "Email address is not unique on this project",
    -208: "Account creation is disabled on this project",
}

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


def batch_task_action(tasks, action, cwd=None, host=None, passwd=None):
    """Apply a task action (suspend/resume/abort) to a list of task dicts."""
    if action not in _TASK_RPC_MAP:
        return 0, len(tasks or []), f"Invalid task action: {action}"
    items = list(tasks or [])
    if not items:
        return 0, 0, "No tasks selected"
    ok_cnt = 0
    fail_cnt = 0
    last_err = ""
    for t in items:
        ok, msg = task_action(
            t.get("project_url", ""),
            t.get("name", ""),
            action,
            cwd=cwd,
            host=host,
            passwd=passwd,
        )
        if ok:
            ok_cnt += 1
        else:
            fail_cnt += 1
            last_err = msg
    verb = {"suspend": "Suspended", "resume": "Resumed", "abort": "Aborted"}[action]
    if fail_cnt == 0:
        return ok_cnt, 0, f"{verb} {ok_cnt}/{len(items)} task(s)"
    return ok_cnt, fail_cnt, f"{verb} {ok_cnt}/{len(items)} task(s) ({fail_cnt} failed: {last_err})"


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


def reload_prefs(cwd=None, host=None, passwd=None):
    """Tell BOINC daemon to re-read global_prefs_override.xml from disk."""
    return _exec_rpc("<read_global_prefs_override/>", cwd=cwd, host=host, passwd=passwd)


def quit_client(cwd=None, host=None, passwd=None):
    """Gracefully shut down the connected BOINC client daemon via <quit/> RPC."""
    return _exec_rpc("<quit/>", cwd=cwd, host=host, passwd=passwd)


def attach_project(project_url, account_key, cwd=None, host=None, passwd=None, project_name=""):
    """Attach a BOINC project using its master URL and 32-char account key."""
    url = (project_url or "").strip()
    key = (account_key or "").strip()
    if not url or not key:
        return False, "Project URL and Account Key are required"
    pname = xml_escape((project_name or "").strip())
    payload = (
        f"<project_attach>\n"
        f"<project_url>{xml_escape(url)}</project_url>\n"
        f"<authenticator>{xml_escape(key)}</authenticator>\n"
        f"<project_name>{pname}</project_name>\n"
        f"</project_attach>"
    )
    return _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)


def boinc_passwd_hash(email, password):
    """Compute BOINC account RPC MD5 password hash: md5(password + email.lower())."""
    raw = (password or "") + (email or "").strip().lower()
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _parse_account_out(reply):
    if "<account_out" not in reply:
        err = _extract_rpc_error(reply)
        return -1, err or "Unexpected BOINC RPC reply", ""
    try:
        start = reply.index("<account_out")
        end = reply.index("</account_out>") + len("</account_out>")
        root = ET.fromstring(reply[start:end])
    except (ValueError, ET.ParseError):
        return -1, "Malformed <account_out> XML reply", ""

    err_num_raw = (root.findtext("error_num") or "0").strip()
    try:
        err_num = int(float(err_num_raw))
    except ValueError:
        err_num = -1
    err_msg = (root.findtext("error_msg") or "").strip()
    auth = (root.findtext("authenticator") or "").strip()
    return err_num, err_msg, auth


def _poll_account_rpc(poll_tag, cwd=None, host=None, passwd=None, max_wait_sec=20.0, poll_interval=0.35):
    deadline = time.monotonic() + max(1.0, float(max_wait_sec))
    timeout = getattr(boinc_rpc, "_default_timeout", 4.0)
    while True:
        try:
            reply = _rpc_call({"host": host, "passwd": passwd}, cwd, f"<{poll_tag}/>", timeout=timeout)
        except (socket.timeout, TimeoutError):
            return False, f"Timeout connecting to {host or 'localhost'}"
        except (PermissionError, OSError) as e:
            return False, str(e)

        err_num, err_msg, auth = _parse_account_out(reply)
        if err_num == _ERR_IN_PROGRESS:
            if time.monotonic() >= deadline:
                return False, "Timed out waiting for project server response"
            time.sleep(max(0.05, float(poll_interval)))
            continue
        if err_num == 0 and auth:
            return True, auth
        friendly = err_msg or _ACCOUNT_ERR_MESSAGES.get(err_num) or f"Project account error ({err_num})"
        return False, friendly


def lookup_account(project_url, email, password, cwd=None, host=None, passwd=None, max_wait_sec=20.0, poll_interval=0.35):
    """Sign in to an existing BOINC project account via <lookup_account> RPC and return authenticator."""
    url = (project_url or "").strip()
    addr = (email or "").strip()
    if not url or not addr or not password:
        return False, "Project URL, email, and password are required"
    phash = boinc_passwd_hash(addr, password)
    payload = (
        f"<lookup_account>\n"
        f"<url>{xml_escape(url)}</url>\n"
        f"<email_addr>{xml_escape(addr)}</email_addr>\n"
        f"<passwd_hash>{phash}</passwd_hash>\n"
        f"<ldap_auth>0</ldap_auth>\n"
        f"</lookup_account>"
    )
    ok, msg = _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)
    if not ok:
        return False, msg
    return _poll_account_rpc(
        "lookup_account_poll",
        cwd=cwd,
        host=host,
        passwd=passwd,
        max_wait_sec=max_wait_sec,
        poll_interval=poll_interval,
    )


def create_account(
    project_url,
    email,
    password,
    user_name="",
    team_name="",
    cwd=None,
    host=None,
    passwd=None,
    max_wait_sec=20.0,
    poll_interval=0.35,
):
    """Create a new BOINC project account via <create_account> RPC and return authenticator."""
    url = (project_url or "").strip()
    addr = (email or "").strip()
    if not url or not addr or not password:
        return False, "Project URL, email, and password are required"
    uname = (user_name or "").strip() or addr.split("@")[0]
    tname = (team_name or "").strip()
    phash = boinc_passwd_hash(addr, password)
    payload = (
        f"<create_account>\n"
        f"<url>{xml_escape(url)}</url>\n"
        f"<email_addr>{xml_escape(addr)}</email_addr>\n"
        f"<passwd_hash>{phash}</passwd_hash>\n"
        f"<user_name>{xml_escape(uname)}</user_name>\n"
        f"<team_name>{xml_escape(tname)}</team_name>\n"
        f"</create_account>"
    )
    ok, msg = _exec_rpc(payload, cwd=cwd, host=host, passwd=passwd)
    if not ok:
        return False, msg
    return _poll_account_rpc(
        "create_account_poll",
        cwd=cwd,
        host=host,
        passwd=passwd,
        max_wait_sec=max_wait_sec,
        poll_interval=poll_interval,
    )


def attach_with_credentials(
    project_url,
    email,
    password,
    create=False,
    user_name="",
    project_name="",
    cwd=None,
    host=None,
    passwd=None,
    max_wait_sec=20.0,
    poll_interval=0.35,
):
    """Look up or create a BOINC project account and attach the host using the returned authenticator."""
    if create:
        ok, res = create_account(
            project_url,
            email,
            password,
            user_name=user_name,
            cwd=cwd,
            host=host,
            passwd=passwd,
            max_wait_sec=max_wait_sec,
            poll_interval=poll_interval,
        )
    else:
        ok, res = lookup_account(
            project_url,
            email,
            password,
            cwd=cwd,
            host=host,
            passwd=passwd,
            max_wait_sec=max_wait_sec,
            poll_interval=poll_interval,
        )
    if not ok:
        return False, res, ""
    auth_key = res
    att_ok, att_msg = attach_project(
        project_url,
        auth_key,
        cwd=cwd,
        host=host,
        passwd=passwd,
        project_name=project_name,
    )
    return att_ok, att_msg, auth_key

