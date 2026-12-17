import atexit
import glob
import getpass
import json
import os
import socket
import stat
import subprocess

_SESSION_SECRETS = {}
_PREV_REMOTE_CPU = {}
_ACTIVE_TARGETS = set()
_LOCAL_NAMES = {"", "localhost", "127.0.0.1", "::1"}

_REMOTE_PROBE = r"""
import glob, json, os, re, shutil, subprocess, sys
r_int = lambda p: int(open(p).read().strip()) if os.path.isfile(p) else None
def p_flt(v):
    try: return float(v.strip())
    except Exception: return None
out = {"cpu_idle": None, "cpu_total": None, "cpu_pct": None, "load_str": "N/A",
       "mem_pct": None, "mem_used_gb": 0.0, "mem_total_gb": 0.0, "cpu_temp": None, "gpus": []}
try:
    l1, l5, l15 = os.getloadavg()
    out["load_str"] = f"{l1:.2f}, {l5:.2f}, {l15:.2f}"
except Exception: pass
if sys.platform == "darwin":
    try:
        tb = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
        vm = subprocess.check_output(["vm_stat"], text=True)
        pg = int((re.search(r"page size of (\d+) bytes", vm) or [0, 4096])[1])
        vs = {k: int(v) for k, v in re.findall(r"Pages\s+([^:]+):\s+(\d+)\.", vm)}
        ub = (vs.get("active", 0) + vs.get("wired down", 0) + vs.get("occupied by compressor", 0)) * pg
        if tb > 0:
            out["mem_total_gb"], out["mem_used_gb"] = tb / (1024**3), min(ub, tb) / (1024**3)
            out["mem_pct"] = (out["mem_used_gb"] / out["mem_total_gb"]) * 100.0
        tp = subprocess.check_output(["top", "-l", "1", "-n", "0"], text=True, timeout=2)
        m = re.search(r"CPU usage:\s*([\d.]+)%\s*user,\s*([\d.]+)%\s*sys", tp)
        if m: out["cpu_pct"] = float(m.group(1)) + float(m.group(2))
    except Exception: pass
else:
    try:
        pts = [int(x) for x in open("/proc/stat").readline().split()[1:]]
        out["cpu_idle"] = pts[3] + (pts[4] if len(pts) > 4 else 0)
        out["cpu_total"] = sum(pts)
    except Exception: pass
    try:
        mi = {p[0].rstrip(":"): int(p[1]) for line in open("/proc/meminfo") if len(p := line.split()) >= 2}
        tk, ak = mi.get("MemTotal", 0), mi.get("MemAvailable", mi.get("MemFree", 0))
        uk = max(0, tk - ak)
        if tk > 0:
            out["mem_pct"], out["mem_used_gb"], out["mem_total_gb"] = (uk / tk) * 100.0, uk / (1024**2), tk / (1024**2)
    except Exception: pass
    pref, fb = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"), None
    for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        np = os.path.join(hw, "name")
        if not os.path.isfile(np): continue
        sn = open(np).read().strip().lower()
        ts = [v / 1000.0 for tf in sorted(glob.glob(os.path.join(hw, "temp*_input")))
              if (v := r_int(tf)) is not None and 5000 < v < 130000]
        if ts:
            pk = max(ts)
            if any(p in sn for p in pref): out["cpu_temp"] = pk; break
            if fb is None: fb = pk
    if out["cpu_temp"] is None: out["cpu_temp"] = fb
    for cd in sorted(glob.glob("/sys/class/drm/card[0-9]*")):
        dd = os.path.join(cd, "device")
        vp = os.path.join(dd, "vendor")
        if not os.path.isfile(vp) or open(vp).read().strip().lower() != "0x1002": continue
        vu, vt = r_int(os.path.join(dd, "mem_info_vram_used")), r_int(os.path.join(dd, "mem_info_vram_total"))
        tc = pw = pc = None
        for hw in sorted(glob.glob(os.path.join(dd, "hwmon", "hwmon*"))):
            ts = [v / 1000.0 for tf in sorted(glob.glob(os.path.join(hw, "temp*_input")))
                  if (v := r_int(tf)) is not None and 5000 < v < 130000]
            if ts: tc = ts[0]
            rp = r_int(os.path.join(hw, "power1_average")) or r_int(os.path.join(hw, "power1_input"))
            if rp is not None: pw = rp / 1_000_000.0
            rc = r_int(os.path.join(hw, "power1_cap"))
            if rc is not None and rc > 0: pc = rc / 1_000_000.0
            if tc is not None or pw is not None: break
        out["gpus"].append({
            "vendor": "AMD", "busy": r_int(os.path.join(dd, "gpu_busy_percent")),
            "vram_used_gb": vu / (1024**3) if vu is not None else None,
            "vram_total_gb": vt / (1024**3) if vt is not None else None,
            "temp": tc, "power_w": pw, "power_cap_w": pc
        })
if shutil.which("nvidia-smi"):
    try:
        nv = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit",
             "--format=csv,noheader,nounits"], text=True, timeout=1.5)
        for ln in nv.strip().splitlines():
            p = [x.strip() for x in ln.split(",")]
            if len(p) >= 6:
                mu, mt = p_flt(p[1]), p_flt(p[2])
                out["gpus"].append({
                    "vendor": "NVIDIA", "busy": p_flt(p[0]),
                    "vram_used_gb": mu / 1024.0 if mu is not None else None,
                    "vram_total_gb": mt / 1024.0 if mt is not None else None,
                    "temp": p_flt(p[3]), "power_w": p_flt(p[4]), "power_cap_w": p_flt(p[5])
                })
    except Exception: pass
print(json.dumps(out))
"""

def is_local_host(host):
    if not host:
        return True
    h = host.strip().lower()
    if h in _LOCAL_NAMES:
        return True
    try:
        return h in {socket.gethostname().lower(), socket.getfqdn().lower()}
    except OSError:
        return False

def set_session_secret(host, user, port, secret):
    key = (host.strip().lower(), user or getpass.getuser(), int(port or 22))
    if secret:
        _SESSION_SECRETS[key] = secret
    else:
        _SESSION_SECRETS.pop(key, None)

def _ensure_askpass():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ssh_askpass.py")
    try:
        st = os.stat(path)
        if not (st.st_mode & stat.S_IXUSR):
            os.chmod(path, st.st_mode | stat.S_IXUSR)
    except OSError:
        pass
    return path

def _error_snapshot(err_msg):
    return {
        "cpu_pct": None, "load_str": "N/A", "mem_pct": None,
        "mem_used_gb": 0.0, "mem_total_gb": 0.0, "cpu_temp": None,
        "gpus": [], "source": "remote", "ssh_error": err_msg,
    }

def fetch_remote_snapshot(host, ssh_user=None, ssh_port=22, timeout=4.0):
    user = (ssh_user or "").strip() or getpass.getuser()
    port = int(ssh_port or 22)
    key = (host.strip().lower(), user, port)

    env = os.environ.copy()
    env["SSH_ASKPASS"] = _ensure_askpass()
    env["SSH_ASKPASS_REQUIRE"] = "force"
    env["BOINC_MON_SSH_SECRET"] = _SESSION_SECRETS.get(key, "")
    env.setdefault("DISPLAY", ":0")

    _ACTIVE_TARGETS.add((host.strip(), user, port))
    cmd = [
        "ssh", "-o", "ControlMaster=auto",
        "-o", f"ControlPath=/tmp/boinc_mon_{os.getuid()}_%C",
        "-o", "ControlPersist=300",
        "-o", f"ConnectTimeout={max(2, int(timeout))}",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "NumberOfPasswordPrompts=1",
        "-p", str(port), f"{user}@{host}", "python3", "-",
    ]
    try:
        res = subprocess.run(
            cmd, input=_REMOTE_PROBE, capture_output=True, text=True,
            timeout=timeout + 2.0, start_new_session=True, env=env,
        )
    except subprocess.TimeoutExpired:
        return _error_snapshot("SSH connection timed out")
    except OSError as e:
        return _error_snapshot(f"SSH error: {e}")

    if res.returncode != 0:
        err = (res.stderr or "").strip()
        low = err.lower()
        if any(t in low for t in ("permission denied", "passphrase", "password", "authentication failed")):
            _SESSION_SECRETS.pop(key, None)
            return _error_snapshot("auth_required")
        msg = err.splitlines()[-1] if err else f"SSH exited ({res.returncode})"
        return _error_snapshot(msg)

    try:
        data = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return _error_snapshot("Invalid telemetry payload")

    cpu_pct = data.get("cpu_pct")
    idle, total = data.get("cpu_idle"), data.get("cpu_total")
    if cpu_pct is None and idle is not None and total is not None:
        prev = _PREV_REMOTE_CPU.get(key)
        if prev is not None and (total - prev[1]) > 0:
            cpu_pct = (1.0 - ((idle - prev[0]) / (total - prev[1]))) * 100.0
        _PREV_REMOTE_CPU[key] = (idle, total)

    return {
        "cpu_pct": cpu_pct, "load_str": data.get("load_str", "N/A"),
        "mem_pct": data.get("mem_pct"), "mem_used_gb": data.get("mem_used_gb", 0.0),
        "mem_total_gb": data.get("mem_total_gb", 0.0), "cpu_temp": data.get("cpu_temp"),
        "gpus": data.get("gpus", []), "source": "remote", "ssh_error": None,
    }

def close_all_sockets():
    """Gracefully stop ControlMaster SSH mux processes and wipe session secrets."""
    _SESSION_SECRETS.clear()
    ctrl_pat = f"/tmp/boinc_mon_{os.getuid()}_%C"
    for host, user, port in list(_ACTIVE_TARGETS):
        try:
            subprocess.run(
                ["ssh", "-o", f"ControlPath={ctrl_pat}", "-O", "exit", "-p", str(port), f"{user}@{host}"],
                capture_output=True,
                timeout=1.5,
            )
        except Exception:
            pass
    _ACTIVE_TARGETS.clear()
    for sock in glob.glob(f"/tmp/boinc_mon_{os.getuid()}_*"):
        try:
            os.remove(sock)
        except OSError:
            pass

atexit.register(close_all_sockets)

