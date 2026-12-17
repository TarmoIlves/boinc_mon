import subprocess
from core.boinc_rpc import run_boinccmd

def _exec_action(args, cwd=None, host=None, passwd=None):
    try:
        run_boinccmd(args, cwd=cwd, host=host, passwd=passwd)
        return True, "OK"
    except subprocess.TimeoutExpired:
        return False, f"Timeout connecting to {host or 'localhost'}"
    except subprocess.CalledProcessError as e:
        err = (e.stderr or e.stdout or str(e)).strip()
        return False, err or "Command failed"
    except OSError as e:
        return False, str(e)

def project_action(project_url, action, cwd=None, host=None, passwd=None):
    valid = {"update", "suspend", "resume", "nomorework", "allowmorework", "reset", "detach"}
    if action not in valid:
        return False, f"Invalid project action: {action}"
    return _exec_action(["--project", project_url, action], cwd=cwd, host=host, passwd=passwd)

def task_action(project_url, task_name, action, cwd=None, host=None, passwd=None):
    valid = {"suspend", "resume", "abort"}
    if action not in valid:
        return False, f"Invalid task action: {action}"
    return _exec_action(["--task", project_url, task_name, action], cwd=cwd, host=host, passwd=passwd)

def retry_transfer(project_url, filename, cwd=None, host=None, passwd=None):
    return _exec_action(
        ["--file_transfer", project_url, filename, "retry"], cwd=cwd, host=host, passwd=passwd
    )

def set_run_mode(mode, duration_sec=0, cwd=None, host=None, passwd=None):
    if mode not in ("always", "auto", "never"):
        return False, f"Invalid run mode: {mode}"
    return _exec_action(["--set_run_mode", mode, str(duration_sec)], cwd=cwd, host=host, passwd=passwd)

def set_gpu_mode(mode, duration_sec=0, cwd=None, host=None, passwd=None):
    if mode not in ("always", "auto", "never"):
        return False, f"Invalid GPU mode: {mode}"
    return _exec_action(["--set_gpu_mode", mode, str(duration_sec)], cwd=cwd, host=host, passwd=passwd)

def set_network_mode(mode, duration_sec=0, cwd=None, host=None, passwd=None):
    if mode not in ("always", "auto", "never"):
        return False, f"Invalid network mode: {mode}"
    return _exec_action(["--set_network_mode", mode, str(duration_sec)], cwd=cwd, host=host, passwd=passwd)

def network_available(cwd=None, host=None, passwd=None):
    return _exec_action(["--network_available"], cwd=cwd, host=host, passwd=passwd)

def run_benchmarks(cwd=None, host=None, passwd=None):
    return _exec_action(["--run_benchmarks"], cwd=cwd, host=host, passwd=passwd)

def read_cc_config(cwd=None, host=None, passwd=None):
    return _exec_action(["--read_cc_config"], cwd=cwd, host=host, passwd=passwd)

def attach_project(project_url, account_key, cwd=None, host=None, passwd=None):
    """Attach a BOINC project using its master URL and 32-char account key."""
    url = (project_url or "").strip()
    key = (account_key or "").strip()
    if not url or not key:
        return False, "Project URL and Account Key are required"
    return _exec_action(["--project_attach", url, key], cwd=cwd, host=host, passwd=passwd)

