import os
import re
import subprocess
from datetime import timedelta
from core.prefixes import KNOWN_PREFIXES, PROJECT_URL_NAMES

DATA_DIRS = [
    "/etc/boinc-client",
    "/var/lib/boinc-client",
    "/var/lib/boinc",
    os.path.expanduser("~/boinc-data"),
]

_MSG_LINE_RE = re.compile(
    r"^(?P<seq>\d+):\s+\S+\s+(?P<clock>\d{2}:\d{2}:\d{2})\s+\((?P<prio>[^)]+)\)\s+\[(?P<proj>[^\]]*)\]\s+(?P<body>.+)$"
)
_msg_cache = {}
_last_msg_seq = {}
_default_timeout = 4.0

def set_rpc_timeout(sec):
    global _default_timeout
    try:
        _default_timeout = max(1.0, float(sec))
    except (ValueError, TypeError):
        _default_timeout = 4.0

def find_local_passwd():
    env_dir = os.environ.get("BOINC_DATA_DIR")
    dirs = ([env_dir] if env_dir else []) + DATA_DIRS
    for path in dirs:
        cfg_file = os.path.join(path, "gui_rpc_auth.cfg")
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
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

def fmt_credit(val_val):
    try:
        return f"{float(val_val):,.1f}"
    except (ValueError, TypeError):
        return "0.0"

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

def get_projects(cwd=None, host=None, passwd=None):
    import time
    import xml.etree.ElementTree as ET
    from core.boinc_prefs import _rpc_call

    try:
        reply = _rpc_call({"host": host, "passwd": passwd}, cwd, "<get_project_status/>", timeout=_default_timeout)
        start = reply.index("<projects>")
        end = reply.index("</projects>") + len("</projects>")
        root = ET.fromstring(reply[start:end])
    except Exception:
        return []

    now = time.time()
    projects = []
    for p_el in root.findall("project"):
        def tag(name, default=""):
            val = (p_el.findtext(name) or "").strip()
            return val if val else default

        def flag(name):
            el = p_el.find(name)
            if el is None:
                return False
            txt = (el.text or "").strip().lower()
            return txt not in ("0", "false", "no")

        name = tag("project_name")
        url = tag("master_url")
        if not name and not url:
            continue

        suspended = flag("suspended_via_gui")
        no_new = flag("dont_request_more_work")
        status_key = "suspended" if suspended else ("no_new_tasks" if no_new else "active")
        status_label = "Suspended" if suspended else ("No New Tasks" if no_new else "Active")

        u_cred = to_float(tag("user_total_credit", "0"))
        h_cred = to_float(tag("host_total_credit", "0"))
        rac = to_float(tag("user_expavg_credit", "0"))
        host_rac = to_float(tag("host_expavg_credit", "0"))
        disk_b = to_float(tag("disk_usage", "0"))
        min_rpc = to_float(tag("min_rpc_time", "0"))
        defer_sec = max(0.0, min_rpc - now)

        projects.append({
            "name": name or url,
            "url": url,
            "user_name": tag("user_name", "N/A"),
            "team_name": tag("team_name", "None"),
            "resource_share": f"{to_float(tag('resource_share', '100')):.0f}",
            "suspended": suspended,
            "no_new_tasks": no_new,
            "acct_mgr": flag("attached_via_acct_mgr"),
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
            "status_key": status_key,
            "status_label": status_label,
        })
    return projects

def get_wu_to_app_map(cwd=None, host=None, passwd=None):
    try:
        state_out = run_boinccmd(["--get_state"], cwd=cwd, host=host, passwd=passwd)
    except subprocess.SubprocessError:
        return {}, {}

    app_friendly = {}
    wu_to_app = {}
    proj_ver_to_app = {}

    for block in re.split(r"-{5,}", state_out):
        m_name = re.search(r"^\s*name:\s*(.+)$", block, re.M)
        m_friendly = re.search(r"^\s*user_friendly_name:\s*(.+)$", block, re.M)
        m_proj = re.search(r"^\s*project(?: URL)?:\s*(.+)$", block, re.M)
        proj_url = m_proj.group(1).strip() if m_proj else ""

        if m_name and m_friendly:
            raw = m_name.group(1).strip()
            friendly = m_friendly.group(1).strip()
            app_friendly[(proj_url, raw)] = friendly
            app_friendly[("", raw)] = friendly
            continue

        m_app = re.search(r"^\s*app(?: name)?:\s*(.+)$", block, re.M)
        if m_app:
            raw_app = m_app.group(1).strip()
            if m_name:
                wu_to_app[m_name.group(1).strip()] = (proj_url, raw_app)
            m_ver = re.search(r"^\s*version_num:\s*(\d+)", block, re.M)
            if m_ver:
                proj_ver_to_app[(proj_url, m_ver.group(1).strip())] = raw_app

    resolved_wu = {
        wu: app_friendly.get((p_url, raw), app_friendly.get(("", raw), raw))
        for wu, (p_url, raw) in wu_to_app.items()
    }
    resolved_ver = {
        (p_url, ver): app_friendly.get((p_url, raw), app_friendly.get(("", raw), raw))
        for (p_url, ver), raw in proj_ver_to_app.items()
    }
    return resolved_wu, resolved_ver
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

def get_all_tasks(cwd=None, host=None, passwd=None, custom_prefixes=None):
    try:
        tasks_out = run_boinccmd(["--get_tasks"], cwd=cwd, host=host, passwd=passwd)
    except FileNotFoundError:
        return None, "Error: 'boinccmd' not found. Is boinc-client installed?"
    except subprocess.TimeoutExpired:
        return None, f"Error: Connection to {host or 'localhost'} timed out."
    except subprocess.CalledProcessError as e:
        return None, f"Error running boinccmd: {(e.stderr or e.stdout).strip()}"

    wu_to_app, ver_to_app = get_wu_to_app_map(cwd=cwd, host=host, passwd=passwd)
    all_tasks = []

    for block in re.split(r"-{5,}", tasks_out):
        if "WU name:" not in block:
            continue

        def extract(pattern, default=None):
            m = re.search(pattern, block, re.M)
            return m.group(1).strip() if m else default

        name = extract(r"^\s*name:\s*(.+)$", "Unknown")
        wu_name = extract(r"^\s*WU name:\s*(.+)$", "")
        ver_num = extract(r"^\s*app version num:\s*(\d+)", "")
        project_url = extract(r"^\s*project URL:\s*(.+)$", "")

        active_state = extract(r"^\s*active_task_state:\s*(\w+)", "")
        task_state = extract(r"^\s*state:\s*(\w+)", "")
        suspended_gui = extract(r"^\s*suspended via GUI:\s*(\w+)", "no").lower()
        ready_report = extract(r"^\s*ready to report:\s*(\w+)", "no").lower()

        state_key, state_label = _classify_task_state(
            active_state, task_state, suspended_gui, ready_report
        )

        elapsed_raw = extract(r"^\s*elapsed(?: task)? time:\s*([\d.]+)")
        cpu_sec = to_float(extract(r"^\s*current CPU time:\s*([\d.]+)", "0"))
        ckpt_sec = to_float(extract(r"^\s*checkpoint CPU time:\s*([\d.]+)", "0"))
        elapsed_sec = to_float(elapsed_raw) if elapsed_raw is not None else cpu_sec
        rem_sec = to_float(extract(r"^\s*estimated CPU time remaining:\s*([\d.]+)", "0"))
        frac = max(0.0, min(1.0, to_float(extract(r"^\s*fraction done:\s*([\d.]+)", "0"))))
        slot_num = extract(r"^\s*slot:\s*(\d+)", "-")
        pid_num = extract(r"^\s*PID:\s*(\d+)", "-")
        deadline = extract(r"^\s*report deadline:\s*(.+)$", "N/A")
        wss_bytes = to_float(extract(r"^\s*working set size:\s*([\d.]+)", "0"))
        swap_bytes = to_float(extract(r"^\s*swap size:\s*([\d.]+)", "0"))

        all_tasks.append({
            "app": resolve_app_name(
                name, wu_name, ver_num, project_url, wu_to_app, ver_to_app, custom_prefixes
            ),
            "name": name,
            "wu_name": wu_name,
            "ver_num": ver_num or "N/A",
            "project_url": project_url,
            "state_key": state_key,
            "state_label": state_label,
            "suspended": state_key == "suspended",
            "fraction": frac,
            "elapsed_sec": elapsed_sec,
            "cpu_sec": cpu_sec,
            "ckpt_sec": ckpt_sec,
            "remaining_sec": rem_sec,
            "elapsed": fmt_seconds(elapsed_sec),
            "cpu": fmt_seconds(cpu_sec),
            "checkpoint": fmt_seconds(ckpt_sec),
            "remaining": fmt_seconds(rem_sec),
            "slot": slot_num,
            "pid": pid_num,
            "deadline": deadline,
            "wss_mb": wss_bytes / (1024 ** 2),
            "swap_mb": swap_bytes / (1024 ** 2),
        })

    return all_tasks, None

def get_file_transfers(cwd=None, host=None, passwd=None):
    try:
        ft_out = run_boinccmd(["--get_file_transfers"], cwd=cwd, host=host, passwd=passwd)
    except subprocess.SubprocessError:
        return []

    transfers = []
    for block in re.split(r"-{5,}", ft_out):
        if "name:" not in block:
            continue

        def extract(pattern, default=""):
            m = re.search(pattern, block, re.M)
            return m.group(1).strip() if m else default

        name = extract(r"^\s*name:\s*(.+)$")
        url = extract(r"^\s*project URL:\s*(.+)$")
        direction = "Upload" if extract(r"^\s*direction:\s*(\w+)") == "upload" else "Download"
        size_bytes = to_float(extract(r"^\s*nbytes:\s*([\d.]+)", "0"))
        xfer_bytes = to_float(extract(r"^\s*bytes_xferred:\s*([\d.]+)", "0"))
        status = extract(r"^\s*status:\s*(.+)$", "Pending")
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

    args = ["--get_messages"] + ([str(last_seq)] if last_seq > 0 else [])
    try:
        msg_out = run_boinccmd(args, cwd=cwd, host=host, passwd=passwd)
    except subprocess.SubprocessError:
        return cache[-limit:]

    for line in msg_out.splitlines():
        m = _MSG_LINE_RE.match(line.strip())
        if not m:
            continue

        seq = int(m.group("seq"))
        if seq <= last_seq:
            continue
        last_seq = seq

        prio_raw = m.group("prio").strip().lower()
        priority = "2" if "error" in prio_raw or "high" in prio_raw else ("3" if "warn" in prio_raw else "1")
        project = m.group("proj").strip() or "BOINC"

        cache.append({
            "seq": seq,
            "time": m.group("clock"),
            "project": project,
            "priority": priority,
            "body": m.group("body").strip(),
        })

    _last_msg_seq[key] = last_seq
    if len(cache) > limit:
        _msg_cache[key] = cache[-limit:]

    return _msg_cache[key]

def get_cc_status(cwd=None, host=None, passwd=None):
    try:
        out = run_boinccmd(["--get_cc_status"], cwd=cwd, host=host, passwd=passwd)
    except subprocess.SubprocessError:
        return {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"}

    m_cpu = re.search(r"CPU status.*?current mode:\s*(\w+)", out, re.S | re.I)
    m_gpu = re.search(r"GPU status.*?current mode:\s*(\w+)", out, re.S | re.I)
    m_net = re.search(r"Network status.*?current mode:\s*(\w+)", out, re.S | re.I)

    cpu_mode = m_cpu.group(1).strip().lower() if m_cpu else "auto"
    gpu_mode = m_gpu.group(1).strip().lower() if m_gpu else "auto"
    net_mode = m_net.group(1).strip().lower() if m_net else "auto"

    if cpu_mode not in ("always", "auto", "never"):
        cpu_mode = "auto"
    if gpu_mode not in ("always", "auto", "never"):
        gpu_mode = "auto"
    if net_mode not in ("always", "auto", "never"):
        net_mode = "auto"

    return {"cpu_mode": cpu_mode, "gpu_mode": gpu_mode, "network_mode": net_mode}

def get_host_info(cwd=None, host=None, passwd=None):
    """Fetch BOINC host specs, benchmark scores, and detected coprocessors via GUI RPC XML."""
    import xml.etree.ElementTree as ET
    from core.boinc_prefs import _rpc_call

    try:
        reply = _rpc_call({"host": host, "passwd": passwd}, cwd, "<get_host_info/>", timeout=_default_timeout)
        start = reply.index("<host_info>")
        end = reply.index("</host_info>") + len("</host_info>")
        root = ET.fromstring(reply[start:end])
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

