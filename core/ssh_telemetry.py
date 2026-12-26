import atexit
import glob
import getpass
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile

_SESSION_SECRETS = {}
_PREV_REMOTE_CPU = {}
_ACTIVE_TARGETS = set()
_WIN_ASKPASS_PATH = None
_LOCAL_NAMES = {"", "localhost", "127.0.0.1", "::1"}
_FORBIDDEN_SSH_CHARS = re.compile(r"[\x00-\x20\x7f;|&$`'\"\\<>]")
_VALID_SSH_HOST_RE = re.compile(r"^[A-Za-z0-9._:\[\]-]+$")
_VALID_SSH_USER_RE = re.compile(r"^[A-Za-z0-9._+-]+$")

_REMOTE_PROBE = r"""
import glob, json, os, re, shutil, subprocess, sys, time
r_int = lambda p: int(open(p).read().strip()) if os.path.isfile(p) else None
def p_flt(v):
    try: return float(v.strip())
    except Exception: return None
out = {"cpu_idle": None, "cpu_total": None, "cpu_pct": None, "load_str": "N/A",
       "cpu_freq_ghz": None, "cpu_cores": None, "cpu_threads": os.cpu_count(), "uptime_sec": None,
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
        bt = subprocess.check_output(["sysctl", "-n", "kern.boottime"], text=True)
        mb = re.search(r"sec\s*=\s*(\d+)", bt)
        if mb: out["uptime_sec"] = max(0.0, time.time() - int(mb.group(1)))
    except Exception: pass
    try:
        hz = int(subprocess.check_output(["sysctl", "-n", "hw.cpufrequency"], text=True).strip())
        if hz > 0: out["cpu_freq_ghz"] = hz / 1e9
    except Exception: pass
    try:
        pc = int(subprocess.check_output(["sysctl", "-n", "hw.physicalcpu"], text=True).strip())
        if pc > 0: out["cpu_cores"] = pc
    except Exception: pass
else:
    try:
        pairs = set()
        for td in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/topology"):
            try:
                pairs.add((open(os.path.join(td, "physical_package_id")).read().strip(),
                           open(os.path.join(td, "core_id")).read().strip()))
            except Exception: pass
        if pairs: out["cpu_cores"] = len(pairs)
    except Exception: pass
    try:
        pts = [int(x) for x in open("/proc/stat").readline().split()[1:]]
        out["cpu_idle"] = pts[3] + (pts[4] if len(pts) > 4 else 0)
        out["cpu_total"] = sum(pts)
    except Exception: pass
    try:
        out["uptime_sec"] = float(open("/proc/uptime").read().split()[0])
    except Exception: pass
    try:
        khz = [v for fp in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq")
               if (v := r_int(fp)) is not None and v > 0]
        if khz:
            out["cpu_freq_ghz"] = (sum(khz) / len(khz)) / 1_000_000.0
        else:
            mhz = [float(m.group(1)) for m in re.finditer(r"^cpu MHz\s*:\s*([\d.]+)", open("/proc/cpuinfo").read(), re.M)]
            if mhz: out["cpu_freq_ghz"] = (sum(mhz) / len(mhz)) / 1000.0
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
        tc = pw = pc = fan = clk = None
        gname = ""
        pnp = os.path.join(dd, "product_name")
        if os.path.isfile(pnp):
            try: gname = open(pnp).read().strip()
            except Exception: pass
        sclk_p = os.path.join(dd, "pp_dpm_sclk")
        if os.path.isfile(sclk_p):
            try:
                for sl in open(sclk_p):
                    if "*" in sl:
                        mc = re.search(r"(\d+)\s*Mhz", sl, re.I)
                        if mc and float(mc.group(1)) > 0: clk = float(mc.group(1))
                        break
            except Exception: pass
        for hw in sorted(glob.glob(os.path.join(dd, "hwmon", "hwmon*"))):
            ts = [v / 1000.0 for tf in sorted(glob.glob(os.path.join(hw, "temp*_input")))
                  if (v := r_int(tf)) is not None and 5000 < v < 130000]
            if ts: tc = ts[0]
            rp = r_int(os.path.join(hw, "power1_average")) or r_int(os.path.join(hw, "power1_input"))
            if rp is not None: pw = rp / 1_000_000.0
            rc = r_int(os.path.join(hw, "power1_cap"))
            if rc is not None and rc > 0: pc = rc / 1_000_000.0
            pwm = r_int(os.path.join(hw, "pwm1"))
            if pwm is not None and 0 <= pwm <= 255:
                fan = (pwm / 255.0) * 100.0
            else:
                fi, fm = r_int(os.path.join(hw, "fan1_input")), r_int(os.path.join(hw, "fan1_max"))
                if fi is not None and fm and fm > 0:
                    fan = min(100.0, (fi / fm) * 100.0)
            if clk is None:
                fhz = r_int(os.path.join(hw, "freq1_input"))
                if fhz is not None and fhz > 0: clk = fhz / 1_000_000.0
            if tc is not None or pw is not None: break
        out["gpus"].append({
            "vendor": "AMD", "name": gname, "busy": r_int(os.path.join(dd, "gpu_busy_percent")),
            "vram_used_gb": vu / (1024**3) if vu is not None else None,
            "vram_total_gb": vt / (1024**3) if vt is not None else None,
            "temp": tc, "power_w": pw, "power_cap_w": pc, "fan_pct": fan, "clock_mhz": clk
        })
if shutil.which("nvidia-smi"):
    try:
        nv = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit,fan.speed,clocks.current.graphics,name",
             "--format=csv,noheader,nounits"], text=True, timeout=1.5)
        for ln in nv.strip().splitlines():
            p = [x.strip() for x in ln.split(",", 8)]
            if len(p) >= 6:
                mu, mt = p_flt(p[1]), p_flt(p[2])
                out["gpus"].append({
                    "vendor": "NVIDIA", "name": p[8] if len(p) > 8 else "",
                    "busy": p_flt(p[0]),
                    "vram_used_gb": mu / 1024.0 if mu is not None else None,
                    "vram_total_gb": mt / 1024.0 if mt is not None else None,
                    "temp": p_flt(p[3]), "power_w": p_flt(p[4]), "power_cap_w": p_flt(p[5]),
                    "fan_pct": p_flt(p[6]) if len(p) > 6 else None,
                    "clock_mhz": p_flt(p[7]) if len(p) > 7 else None,
                })
    except Exception: pass
print(json.dumps(out))
"""


def format_uptime(seconds):
    """Format uptime in seconds into compact human-readable form (e.g. '14d 6h', '5h 22m')."""
    if seconds is None:
        return None
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return None
    if total < 0:
        return None
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return f"{days}d {hours}h"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"

def strip_host_port(host):
    """Strip optional BOINC RPC :port suffix from host strings (IPv4, hostname, or [IPv6]:port)."""
    raw = (host or "").strip()
    if not raw:
        return ""
    if raw.startswith("["):
        end_br = raw.find("]")
        if end_br != -1:
            return raw[1:end_br].strip()
    if raw.count(":") == 1:
        base, p_str = raw.rsplit(":", 1)
        if base and p_str.isdigit():
            return base.strip()
    return raw


def is_local_host(host):
    if not host:
        return True
    h = strip_host_port(host).lower()
    if not h or h in _LOCAL_NAMES:
        return True
    try:
        return h in {socket.gethostname().lower(), socket.getfqdn().lower()}
    except OSError:
        return False

def set_session_secret(host, user, port, secret):
    key = (strip_host_port(host).lower(), user or getpass.getuser(), int(port or 22))
    if secret:
        _SESSION_SECRETS[key] = secret
    else:
        _SESSION_SECRETS.pop(key, None)

def validate_ssh_port(port, label="SSH port"):
    """Validate TCP port integer in 1..65535."""
    try:
        p = int(port)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid {label}: {port!r}")
    if not (1 <= p <= 65535):
        raise ValueError(f"{label} out of range (1-65535): {p}")
    return p


def validate_ssh_host(host, label="SSH host"):
    """Validate hostname/IP against OpenSSH leading-'-' option injection and control chars."""
    clean = strip_host_port(host)
    if not clean:
        raise ValueError(f"Empty {label}")
    if clean.startswith("-"):
        raise ValueError(f"Invalid {label} (cannot start with '-'): {clean!r}")
    if _FORBIDDEN_SSH_CHARS.search(clean) or not _VALID_SSH_HOST_RE.match(clean):
        raise ValueError(f"Invalid characters in {label}: {clean!r}")
    return clean


def validate_ssh_user(user, label="SSH user"):
    """Validate SSH username against option injection and shell/control characters."""
    val = (user or "").strip()
    if not val:
        raise ValueError(f"Empty {label}")
    if val.startswith("-"):
        raise ValueError(f"Invalid {label} (cannot start with '-'): {val!r}")
    if _FORBIDDEN_SSH_CHARS.search(val) or "@" in val or not _VALID_SSH_USER_RE.match(val):
        raise ValueError(f"Invalid characters in {label}: {val!r}")
    return val


def validate_ssh_jump(jump_spec):
    """Validate optional OpenSSH -J ProxyJump spec ('[user@]host[:port][,...]')."""
    raw = (jump_spec or "").strip()
    if not raw:
        return ""
    if raw.startswith("-"):
        raise ValueError(f"Invalid SSH jump host (cannot start with '-'): {raw!r}")
    if _FORBIDDEN_SSH_CHARS.search(raw):
        raise ValueError(f"Invalid characters in SSH jump host: {raw!r}")
    hops = [h.strip() for h in raw.split(",")]
    if not hops or any(not h for h in hops):
        raise ValueError(f"Invalid SSH jump host list: {raw!r}")
    validated_hops = []
    for hop in hops:
        if hop.startswith("-"):
            raise ValueError(f"Invalid SSH jump hop (cannot start with '-'): {hop!r}")
        user = None
        rest = hop
        if "@" in rest:
            user, rest = rest.rsplit("@", 1)
            user = validate_ssh_user(user, label="SSH jump user")
        host = rest
        port = None
        if host.startswith("["):
            end_br = host.find("]")
            if end_br == -1:
                raise ValueError(f"Unclosed IPv6 bracket in SSH jump host: {hop!r}")
            after = host[end_br + 1:]
            host = host[1:end_br]
            if after:
                if not after.startswith(":"):
                    raise ValueError(f"Invalid SSH jump port syntax: {hop!r}")
                port = validate_ssh_port(after[1:], label="SSH jump port")
        elif host.count(":") == 1:
            h_part, p_part = host.rsplit(":", 1)
            host = h_part
            port = validate_ssh_port(p_part, label="SSH jump port")
        clean_h = validate_ssh_host(host, label="SSH jump host")
        host_fmt = f"[{clean_h}]" if ":" in clean_h else clean_h
        rebuilt = f"{user}@{host_fmt}" if user else host_fmt
        if port is not None:
            rebuilt = f"{rebuilt}:{port}"
        validated_hops.append(rebuilt)
    return ",".join(validated_hops)


def get_control_socket_dir(uid=None, env=None, create=True):
    """Return a private 0700 directory for OpenSSH ControlMaster sockets (keeps path <= 100B)."""
    eff_uid = uid if uid is not None else getattr(os, "getuid", lambda: 0)()
    environ = os.environ if env is None else env
    xdg_rt = (environ.get("XDG_RUNTIME_DIR") or "").strip()
    candidates = []
    if xdg_rt and len(xdg_rt) <= 45 and os.path.isdir(xdg_rt) and not os.path.islink(xdg_rt):
        try:
            st = os.stat(xdg_rt)
            if st.st_uid == eff_uid:
                candidates.append(os.path.join(xdg_rt, "boinc-mon"))
        except OSError:
            pass
    candidates.append(os.path.join("/tmp", f"boinc_mon_{eff_uid}"))

    if not create:
        return candidates[0]

    for cand in candidates:
        try:
            if os.path.islink(cand):
                continue
            if not os.path.exists(cand):
                os.makedirs(cand, mode=0o700, exist_ok=True)
            st = os.lstat(cand)
            if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
                continue
            if hasattr(os, "getuid") and st.st_uid != os.getuid():
                continue
            if (st.st_mode & 0o777) != 0o700:
                os.chmod(cand, 0o700)
            return cand
        except OSError:
            continue
    return candidates[-1]


def _ensure_askpass():
    global _WIN_ASKPASS_PATH
    if sys.platform == "win32":
        if _WIN_ASKPASS_PATH and os.path.isfile(_WIN_ASKPASS_PATH):
            return _WIN_ASKPASS_PATH
        path = os.path.join(tempfile.gettempdir(), f"boinc_mon_askpass_{os.getpid()}.cmd")
        try:
            with open(path, "w", encoding="ascii", newline="\r\n") as f:
                f.write(
                    "@echo off\n"
                    "setlocal EnableDelayedExpansion\n"
                    "if defined BOINC_MON_SSH_SECRET echo(!BOINC_MON_SSH_SECRET!\n"
                )
            _WIN_ASKPASS_PATH = path
        except OSError:
            return path
        return path

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ssh_askpass.py")
    try:
        st = os.stat(path)
        if not (st.st_mode & stat.S_IXUSR):
            os.chmod(path, st.st_mode | stat.S_IXUSR)
    except OSError:
        pass
    return path


def build_ssh_command(host, user, port, timeout=4.0, platform_name=None, uid=None, ssh_jump=None, env=None):
    """Build hardened OS-appropriate OpenSSH invocation (ControlMaster on POSIX, direct on Windows)."""
    plat = platform_name or sys.platform
    clean_host = validate_ssh_host(host, label="SSH host")
    clean_user = validate_ssh_user(user, label="SSH user")
    clean_port = validate_ssh_port(port or 22, label="SSH port")
    jump = validate_ssh_jump(ssh_jump)
    cmd = ["ssh"]
    if plat != "win32":
        sock_dir = get_control_socket_dir(uid=uid, env=env, create=(uid is None and env is None))
        cmd.extend([
            "-o", "ControlMaster=auto",
            "-o", f"ControlPath={os.path.join(sock_dir, '%C')}",
            "-o", "ControlPersist=300",
        ])
    if jump:
        cmd.extend(["-J", jump])
    cmd.extend([
        "-o", f"ConnectTimeout={max(2, int(timeout))}",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "NumberOfPasswordPrompts=1",
        "-p", str(clean_port),
        "--",
        f"{clean_user}@{clean_host}",
        "python3", "-",
    ])
    return cmd

def format_cores_threads(cores, threads, compact=False):
    """Format CPU physical cores and logical threads (e.g. '16C / 32T' or '16C/32T')."""
    try:
        c = int(cores) if cores is not None and int(cores) > 0 else None
    except (TypeError, ValueError):
        c = None
    try:
        t = int(threads) if threads is not None and int(threads) > 0 else None
    except (TypeError, ValueError):
        t = None
    if c is not None and t is not None:
        return f"{c}C/{t}T" if compact else f"{c}C / {t}T"
    if t is not None:
        return f"{t}T"
    if c is not None:
        return f"{c}C"
    return None


def _error_snapshot(err_msg):
    return {
        "cpu_pct": None, "load_str": "N/A", "cpu_freq_ghz": None,
        "cpu_cores": None, "cpu_threads": None, "uptime_str": None,
        "mem_pct": None, "mem_used_gb": 0.0, "mem_total_gb": 0.0, "cpu_temp": None,
        "gpus": [], "source": "remote", "ssh_error": err_msg,
    }

def fetch_remote_snapshot(host, ssh_user=None, ssh_port=22, timeout=4.0, ssh_jump=None):
    try:
        clean_host = validate_ssh_host(host, label="SSH host")
        user = validate_ssh_user((ssh_user or "").strip() or getpass.getuser(), label="SSH user")
        port = validate_ssh_port(ssh_port or 22, label="SSH port")
        jump = validate_ssh_jump(ssh_jump) or None
        cmd = build_ssh_command(clean_host, user, port, timeout=timeout, ssh_jump=jump)
    except ValueError as e:
        return _error_snapshot(f"Invalid SSH config: {e}")

    key = (clean_host.lower(), user, port)
    secret = _SESSION_SECRETS.get(key, "")

    env = os.environ.copy()
    env["SSH_ASKPASS"] = _ensure_askpass()
    env["SSH_ASKPASS_REQUIRE"] = "force"
    env["BOINC_MON_SSH_SECRET"] = secret
    env.setdefault("DISPLAY", ":0")

    _ACTIVE_TARGETS.add((clean_host, user, port))
    run_kwargs = {
        "input": _REMOTE_PROBE,
        "capture_output": True,
        "text": True,
        "timeout": timeout + 2.0,
        "env": env,
    }
    if sys.platform == "win32":
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        run_kwargs["start_new_session"] = True
    try:
        res = subprocess.run(cmd, **run_kwargs)
    except subprocess.TimeoutExpired:
        return _error_snapshot("SSH connection timed out")
    except OSError as e:
        return _error_snapshot(f"SSH error: {e}")

    if res.returncode != 0:
        err = (res.stderr or "").strip()
        if secret and len(secret) >= 3:
            err = err.replace(secret, "***REDACTED***")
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
        "cpu_freq_ghz": data.get("cpu_freq_ghz"),
        "cpu_cores": data.get("cpu_cores"),
        "cpu_threads": data.get("cpu_threads"),
        "uptime_str": format_uptime(data.get("uptime_sec")),
        "mem_pct": data.get("mem_pct"), "mem_used_gb": data.get("mem_used_gb", 0.0),
        "mem_total_gb": data.get("mem_total_gb", 0.0), "cpu_temp": data.get("cpu_temp"),
        "gpus": data.get("gpus", []), "source": "remote", "ssh_error": None,
    }

def close_all_sockets():
    """Gracefully stop ControlMaster SSH mux processes, tunnels, and wipe session secrets."""
    global _WIN_ASKPASS_PATH
    try:
        from core import ssh_tunnel
        ssh_tunnel.close_all_tunnels()
    except Exception:
        pass
    _SESSION_SECRETS.clear()
    if sys.platform == "win32":
        _ACTIVE_TARGETS.clear()
        if _WIN_ASKPASS_PATH:
            try:
                os.remove(_WIN_ASKPASS_PATH)
            except OSError:
                pass
            _WIN_ASKPASS_PATH = None
        return

    uid = getattr(os, "getuid", lambda: 0)()
    sock_dir = get_control_socket_dir(uid=uid, create=False)
    ctrl_pat = os.path.join(sock_dir, "%C")
    for host, user, port in list(_ACTIVE_TARGETS):
        try:
            subprocess.run(
                ["ssh", "-o", f"ControlPath={ctrl_pat}", "-O", "exit", "-p", str(port), "--", f"{user}@{host}"],
                capture_output=True,
                timeout=1.5,
            )
        except Exception:
            pass
    _ACTIVE_TARGETS.clear()
    if os.path.isdir(sock_dir) and not os.path.islink(sock_dir):
        for sock in glob.glob(os.path.join(sock_dir, "*")):
            try:
                os.remove(sock)
            except OSError:
                pass
    for sock in glob.glob(f"/tmp/boinc_mon_{uid}_*"):
        try:
            os.remove(sock)
        except OSError:
            pass

atexit.register(close_all_sockets)

