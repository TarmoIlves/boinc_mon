import ctypes
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from core.ssh_telemetry import fetch_remote_snapshot, format_uptime, is_local_host

_prev_cpu_times = None
_prev_win_cpu_times = None
_cached_cpu_topology = None
_win_lhm_lock = threading.Lock()
_win_lhm_state = {"temp": None, "ts": 0.0, "available": None, "next_probe": 0.0, "probing": False}


def _subprocess_kwargs():
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _find_nvidia_smi():
    exe = shutil.which("nvidia-smi")
    if exe:
        return exe
    if sys.platform == "win32":
        for cand in (
            r"C:\Windows\System32\nvidia-smi.exe",
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
        ):
            if os.path.isfile(cand):
                return cand
    return None


def _compute_win_cpu_pct(prev_times, idle, kernel, user):
    """Compute Windows CPU % from GetSystemTimes FILETIME deltas (kernel includes idle)."""
    if prev_times is None:
        return None
    d_idle = idle - prev_times[0]
    d_kernel = kernel - prev_times[1]
    d_user = user - prev_times[2]
    d_total = d_kernel + d_user
    if d_total <= 0:
        return None
    busy = max(0, d_total - d_idle)
    return max(0.0, min(100.0, (busy / d_total) * 100.0))


def _get_windows_cpu_usage():
    global _prev_win_cpu_times
    try:
        class _FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

        idle_ft, kern_ft, user_ft = _FILETIME(), _FILETIME(), _FILETIME()
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle_ft), ctypes.byref(kern_ft), ctypes.byref(user_ft)
        )
        if not ok:
            return None, "N/A"
        idle = (idle_ft.dwHighDateTime << 32) | idle_ft.dwLowDateTime
        kernel = (kern_ft.dwHighDateTime << 32) | kern_ft.dwLowDateTime
        user = (user_ft.dwHighDateTime << 32) | user_ft.dwLowDateTime
        pct = _compute_win_cpu_pct(_prev_win_cpu_times, idle, kernel, user)
        _prev_win_cpu_times = (idle, kernel, user)
        return pct, "N/A"
    except Exception:
        return None, "N/A"


def _get_windows_memory_usage():
    try:
        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_uint32),
                ("dwMemoryLoad", ctypes.c_uint32),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        mem = _MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            return None, 0.0, 0.0
        total_b = mem.ullTotalPhys
        avail_b = mem.ullAvailPhys
        used_b = max(0, total_b - avail_b)
        if total_b > 0:
            pct = (used_b / total_b) * 100.0
            return pct, used_b / (1024 ** 3), total_b / (1024 ** 3)
    except Exception:
        pass
    return None, 0.0, 0.0


def _get_windows_uptime_str():
    try:
        fn = ctypes.windll.kernel32.GetTickCount64
        fn.restype = ctypes.c_uint64
        ms = fn()
        return format_uptime(ms / 1000.0)
    except Exception:
        return None


def _get_windows_cpu_freq_ghz():
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        ) as key:
            mhz, _ = winreg.QueryValueEx(key, "~MHz")
            if mhz and float(mhz) > 0:
                return float(mhz) / 1000.0
    except Exception:
        pass
    return None


def _get_windows_cpu_topology():
    global _cached_cpu_topology
    if _cached_cpu_topology is not None:
        return _cached_cpu_topology
    threads = os.cpu_count()
    cores = None
    try:
        # Query RelationProcessorCore (0) via GetLogicalProcessorInformation
        buf_len = ctypes.c_uint32(0)
        ctypes.windll.kernel32.GetLogicalProcessorInformation(None, ctypes.byref(buf_len))
        if buf_len.value > 0:
            class _SLPI(ctypes.Structure):
                _fields_ = [
                    ("ProcessorMask", ctypes.c_size_t),
                    ("Relationship", ctypes.c_uint32),
                    ("Reserved", ctypes.c_uint64 * 2),
                ]

            count = buf_len.value // ctypes.sizeof(_SLPI)
            if count > 0:
                arr = (_SLPI * count)()
                if ctypes.windll.kernel32.GetLogicalProcessorInformation(arr, ctypes.byref(buf_len)):
                    found = sum(1 for item in arr if item.Relationship == 0)
                    if found > 0:
                        cores = found
    except Exception:
        pass
    _cached_cpu_topology = (cores, threads)
    return _cached_cpu_topology

def _read_int(path):
    try:
        with open(path, "r") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None

def _parse_float(val):
    try:
        return float(val.strip())
    except (ValueError, AttributeError):
        return None

def get_cpu_usage():
    if sys.platform == "win32":
        return _get_windows_cpu_usage()
    global _prev_cpu_times
    cpu_pct = None
    try:
        with open("/proc/stat", "r") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        total = sum(parts)

        if _prev_cpu_times is not None:
            prev_idle, prev_total = _prev_cpu_times
            if total - prev_total > 0:
                cpu_pct = (1.0 - ((idle - prev_idle) / (total - prev_total))) * 100.0
        _prev_cpu_times = (idle, total)
    except OSError:
        pass

    try:
        l1, l5, l15 = os.getloadavg()
        load_str = f"{l1:.2f}, {l5:.2f}, {l15:.2f}"
    except OSError:
        load_str = "N/A"

    return cpu_pct, load_str


def get_cpu_freq_ghz():
    """Return average active CPU clock frequency in GHz, or None."""
    khz_vals = []
    for f_path in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq"):
        val = _read_int(f_path)
        if val is not None and val > 0:
            khz_vals.append(val)
    if khz_vals:
        return (sum(khz_vals) / len(khz_vals)) / 1_000_000.0

    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
        mhz_vals = [float(m.group(1)) for m in re.finditer(r"^cpu MHz\s*:\s*([\d.]+)", text, re.MULTILINE)]
        if mhz_vals:
            return (sum(mhz_vals) / len(mhz_vals)) / 1000.0
    except OSError:
        pass
    return None


def get_cpu_topology():
    """Return cached (physical_cores, logical_threads) for the local machine."""
    global _cached_cpu_topology
    if _cached_cpu_topology is not None:
        return _cached_cpu_topology

    threads = os.cpu_count()
    pairs = set()
    for topo_dir in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/topology"):
        try:
            with open(os.path.join(topo_dir, "physical_package_id"), "r", encoding="utf-8") as f_pkg:
                pkg = f_pkg.read().strip()
            with open(os.path.join(topo_dir, "core_id"), "r", encoding="utf-8") as f_cid:
                cid = f_cid.read().strip()
            pairs.add((pkg, cid))
        except OSError:
            pass

    if not pairs:
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
                pkg = cid = None
                for ln in f:
                    if ln.startswith("physical id"):
                        pkg = ln.split(":", 1)[1].strip()
                    elif ln.startswith("core id"):
                        cid = ln.split(":", 1)[1].strip()
                    elif not ln.strip():
                        if pkg is not None and cid is not None:
                            pairs.add((pkg, cid))
                        pkg = cid = None
                if pkg is not None and cid is not None:
                    pairs.add((pkg, cid))
        except OSError:
            pass

    cores = len(pairs) if pairs else None
    _cached_cpu_topology = (cores, threads)
    return _cached_cpu_topology


def get_uptime_str():
    """Return compact local system uptime string (e.g. '14d 6h'), or None."""
    try:
        with open("/proc/uptime", "r", encoding="utf-8") as f:
            secs = float(f.read().split()[0])
        return format_uptime(secs)
    except (OSError, ValueError, IndexError):
        return None

def get_memory_usage():
    meminfo = {}
    try:
        with open("/proc/meminfo", "r") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    meminfo[parts[0].rstrip(":")] = int(parts[1])
        total_kb = meminfo.get("MemTotal", 0)
        avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
        used_kb = max(0, total_kb - avail_kb)
        if total_kb > 0:
            pct = (used_kb / total_kb) * 100.0
            return pct, used_kb / (1024 ** 2), total_kb / (1024 ** 2)
    except OSError:
        pass
    return None, 0.0, 0.0

def get_cpu_temp():
    preferred = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz")
    fallback = None

    for hwmon in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        name_path = os.path.join(hwmon, "name")
        sensor = ""
        if os.path.isfile(name_path):
            try:
                with open(name_path, "r") as f:
                    sensor = f.read().strip().lower()
            except OSError:
                continue

        temps = []
        for t_file in sorted(glob.glob(os.path.join(hwmon, "temp*_input"))):
            val = _read_int(t_file)
            if val is not None and 5000 < val < 130000:
                temps.append(val / 1000.0)

        if temps:
            peak = max(temps)
            if any(p in sensor for p in preferred):
                return peak
            if fallback is None:
                fallback = peak

    if fallback is None:
        for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
            val = _read_int(tz)
            if val is not None and 5000 < val < 130000:
                return val / 1000.0

    return fallback

def _get_rocm_smi_power():
    power_map = {}
    try:
        out = subprocess.run(
            ["rocm-smi", "--showpower"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=True,
        ).stdout
        for m in re.finditer(r"GPU\[(\d+)\].*?Power.*?:\s*([\d.]+)", out):
            power_map[int(m.group(1))] = float(m.group(2))
    except (OSError, subprocess.SubprocessError):
        pass
    return power_map

def get_amd_gpus():
    gpus = []
    rocm_power_cache = None

    for card_dir in sorted(glob.glob("/sys/class/drm/card[0-9]*")):
        dev_dir = os.path.join(card_dir, "device")
        vendor_path = os.path.join(dev_dir, "vendor")
        if not os.path.isfile(vendor_path):
            continue

        try:
            with open(vendor_path, "r") as f:
                vendor = f.read().strip().lower()
        except OSError:
            continue

        if vendor != "0x1002":
            continue

        busy_pct = _read_int(os.path.join(dev_dir, "gpu_busy_percent"))
        vram_used = _read_int(os.path.join(dev_dir, "mem_info_vram_used"))
        vram_total = _read_int(os.path.join(dev_dir, "mem_info_vram_total"))

        temp_c = None
        power_w = None
        power_cap_w = None
        fan_pct = None
        clock_mhz = None
        gpu_name = ""

        p_name_path = os.path.join(dev_dir, "product_name")
        if os.path.isfile(p_name_path):
            try:
                with open(p_name_path, "r", encoding="utf-8", errors="ignore") as f:
                    gpu_name = f.read().strip()
            except OSError:
                pass

        sclk_path = os.path.join(dev_dir, "pp_dpm_sclk")
        if os.path.isfile(sclk_path):
            try:
                with open(sclk_path, "r", encoding="utf-8", errors="ignore") as f:
                    for sl in f:
                        if "*" in sl:
                            mc = re.search(r"(\d+)\s*Mhz", sl, re.IGNORECASE)
                            if mc and float(mc.group(1)) > 0:
                                clock_mhz = float(mc.group(1))
                            break
            except OSError:
                pass

        for hwmon in sorted(glob.glob(os.path.join(dev_dir, "hwmon", "hwmon*"))):
            temps = []
            for t_file in sorted(glob.glob(os.path.join(hwmon, "temp*_input"))):
                val = _read_int(t_file)
                if val is not None and 5000 < val < 130000:
                    temps.append(val / 1000.0)
            if temps:
                temp_c = temps[0]

            raw_pwr = _read_int(os.path.join(hwmon, "power1_average"))
            if raw_pwr is None:
                raw_pwr = _read_int(os.path.join(hwmon, "power1_input"))
            if raw_pwr is not None:
                power_w = raw_pwr / 1_000_000.0

            raw_cap = _read_int(os.path.join(hwmon, "power1_cap"))
            if raw_cap is not None and raw_cap > 0:
                power_cap_w = raw_cap / 1_000_000.0

            pwm = _read_int(os.path.join(hwmon, "pwm1"))
            if pwm is not None and 0 <= pwm <= 255:
                fan_pct = (pwm / 255.0) * 100.0
            else:
                f_in = _read_int(os.path.join(hwmon, "fan1_input"))
                f_max = _read_int(os.path.join(hwmon, "fan1_max"))
                if f_in is not None and f_max and f_max > 0:
                    fan_pct = min(100.0, (f_in / f_max) * 100.0)

            if clock_mhz is None:
                f_hz = _read_int(os.path.join(hwmon, "freq1_input"))
                if f_hz is not None and f_hz > 0:
                    clock_mhz = f_hz / 1_000_000.0

            if temp_c is not None or power_w is not None:
                break

        if power_w is None:
            if rocm_power_cache is None:
                rocm_power_cache = _get_rocm_smi_power()
            power_w = rocm_power_cache.get(len(gpus))

        gpus.append({
            "vendor": "AMD",
            "name": gpu_name,
            "busy": busy_pct,
            "vram_used_gb": (vram_used / (1024 ** 3)) if vram_used is not None else None,
            "vram_total_gb": (vram_total / (1024 ** 3)) if vram_total is not None else None,
            "temp": temp_c,
            "power_w": power_w,
            "power_cap_w": power_cap_w,
            "fan_pct": fan_pct,
            "clock_mhz": clock_mhz,
        })

    return gpus

def get_nvidia_gpus():
    nv_exe = _find_nvidia_smi()
    if not nv_exe:
        return []

    try:
        out = subprocess.run(
            [
                nv_exe,
                "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit,fan.speed,clocks.current.graphics,name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=True,
            **_subprocess_kwargs(),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []

    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",", 8)]
        if len(parts) < 6:
            continue

        busy = _parse_float(parts[0])
        mem_used_mib = _parse_float(parts[1])
        mem_total_mib = _parse_float(parts[2])
        temp_c = _parse_float(parts[3])
        power_w = _parse_float(parts[4])
        power_cap_w = _parse_float(parts[5])
        fan_pct = _parse_float(parts[6]) if len(parts) > 6 else None
        clock_mhz = _parse_float(parts[7]) if len(parts) > 7 else None
        gpu_name = parts[8] if len(parts) > 8 else ""

        gpus.append({
            "vendor": "NVIDIA",
            "name": gpu_name,
            "busy": busy,
            "vram_used_gb": (mem_used_mib / 1024.0) if mem_used_mib is not None else None,
            "vram_total_gb": (mem_total_mib / 1024.0) if mem_total_mib is not None else None,
            "temp": temp_c,
            "power_w": power_w,
            "power_cap_w": power_cap_w,
            "fan_pct": fan_pct,
            "clock_mhz": clock_mhz,
        })

    return gpus

def get_all_gpus():
    if sys.platform == "win32":
        return get_nvidia_gpus()
    return get_amd_gpus() + get_nvidia_gpus()

def _select_win_cpu_temp(sensors):
    """Pick the best CPU package/Tctl/Tdie temperature from LHM/OHM WMI sensor rows.

    Each item is a dict or (name, identifier, value) tuple. Returns float °C or None.
    """
    valid = []
    for item in (sensors or []):
        if isinstance(item, dict):
            name = str(item.get("Name") or item.get("name") or "")
            ident = str(item.get("Identifier") or item.get("identifier") or "")
            raw_v = item.get("Value") if "Value" in item else item.get("value")
        elif isinstance(item, (tuple, list)) and len(item) >= 3:
            name, ident, raw_v = str(item[0] or ""), str(item[1] or ""), item[2]
        else:
            continue
        try:
            val = float(raw_v)
        except (TypeError, ValueError):
            continue
        if not (5.0 < val < 130.0):
            continue
        low_id = ident.lower()
        low_name = name.lower()
        if "cpu" not in low_id and "cpu" not in low_name and "tctl" not in low_name and "tdie" not in low_name and "ccd" not in low_name:
            continue
        valid.append((low_name, low_id, val))

    if not valid:
        return None

    for kw in ("tctl/tdie", "tdie", "tctl", "cpu package", "package", "core max", "core average", "ccd"):
        matches = [v for (nm, _id, v) in valid if kw in nm]
        if matches:
            return max(matches)
    return max(v for (_nm, _id, v) in valid)


def _probe_windows_cpu_temp(ts):
    """Run the PowerShell WMI probe for LibreHardwareMonitor / OpenHardwareMonitor."""
    ps_script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$res=$null;"
        "foreach($ns in 'root\\LibreHardwareMonitor','root\\OpenHardwareMonitor'){"
        "$s=Get-CimInstance -Namespace $ns -ClassName Sensor "
        "-Filter \"SensorType='Temperature' AND Identifier LIKE '%cpu%'\" 2>$null;"
        "if($s){$res=@($s | Select-Object Name,Identifier,Value);break}"
        "}"
        "if($res){$res | ConvertTo-Json -Compress}"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            stderr=subprocess.DEVNULL,
            timeout=2.5,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).strip()
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        with _win_lhm_lock:
            _win_lhm_state.update({"temp": None, "ts": ts, "available": False, "next_probe": ts + 60.0, "probing": False})
        return None

    if not out:
        with _win_lhm_lock:
            _win_lhm_state.update({"temp": None, "ts": ts, "available": False, "next_probe": ts + 60.0, "probing": False})
        return None

    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            parsed = [parsed]
        temp = _select_win_cpu_temp(parsed)
    except (ValueError, TypeError):
        temp = None

    with _win_lhm_lock:
        if temp is not None:
            _win_lhm_state.update({"temp": temp, "ts": ts, "available": True, "next_probe": ts, "probing": False})
        else:
            _win_lhm_state.update({"temp": None, "ts": ts, "available": False, "next_probe": ts + 60.0, "probing": False})
    return temp


def _get_windows_cpu_temp(now=None, async_probe=False):
    """Optionally read CPU temperature on Windows from LibreHardwareMonitor / OpenHardwareMonitor WMI.

    Requires zero bundled drivers: only queries WMI if LHM/OHM is already running,
    caching unavailable status for 60s and readings for 4s to avoid polling overhead.
    When async_probe=True, returns the cached value immediately and runs the PowerShell
    WMI probe on a background thread so UI startup and polling never block for 1.5–2.5s.
    """
    ts = time.monotonic() if now is None else float(now)
    with _win_lhm_lock:
        if _win_lhm_state["available"] is False and ts < _win_lhm_state["next_probe"]:
            return None
        if _win_lhm_state["available"] is True and (ts - _win_lhm_state["ts"]) < 4.0:
            return _win_lhm_state["temp"]
        if async_probe:
            cached_temp = _win_lhm_state["temp"] if _win_lhm_state["available"] is True else None
            if not _win_lhm_state.get("probing"):
                _win_lhm_state["probing"] = True
                threading.Thread(
                    target=_probe_windows_cpu_temp,
                    args=(ts,),
                    name="boinc-mon-win-lhm",
                    daemon=True,
                ).start()
            return cached_temp
    return _probe_windows_cpu_temp(ts)


def get_system_snapshot(host_cfg=None):
    """Return structured, UI-agnostic hardware telemetry for local or remote hosts."""
    from core import demo_data
    if demo_data.is_demo_mode():
        return demo_data.get_demo_system_snapshot(host_cfg)

    if isinstance(host_cfg, str):
        host, ssh_user, ssh_port, ssh_jump = host_cfg, None, 22, None
    elif isinstance(host_cfg, dict):
        host = host_cfg.get("host", "localhost")
        ssh_user = host_cfg.get("ssh_user")
        ssh_port = host_cfg.get("ssh_port", 22)
        ssh_jump = host_cfg.get("ssh_jump")
    else:
        host, ssh_user, ssh_port, ssh_jump = "localhost", None, 22, None

    if not is_local_host(host):
        return fetch_remote_snapshot(host, ssh_user=ssh_user, ssh_port=ssh_port, ssh_jump=ssh_jump)

    if sys.platform == "win32":
        cpu_pct, load_str = _get_windows_cpu_usage()
        mem_pct, used_gb, total_gb = _get_windows_memory_usage()
        cpu_cores, cpu_threads = _get_windows_cpu_topology()
        return {
            "cpu_pct": cpu_pct,
            "load_str": load_str,
            "cpu_freq_ghz": _get_windows_cpu_freq_ghz(),
            "cpu_cores": cpu_cores,
            "cpu_threads": cpu_threads,
            "uptime_str": _get_windows_uptime_str(),
            "mem_pct": mem_pct,
            "mem_used_gb": used_gb,
            "mem_total_gb": total_gb,
            "cpu_temp": _get_windows_cpu_temp(async_probe=True),
            "gpus": get_all_gpus(),
            "source": "local",
            "ssh_error": None,
        }

    cpu_pct, load_str = get_cpu_usage()
    mem_pct, used_gb, total_gb = get_memory_usage()
    temp_c = get_cpu_temp()
    cpu_cores, cpu_threads = get_cpu_topology()
    return {
        "cpu_pct": cpu_pct,
        "load_str": load_str,
        "cpu_freq_ghz": get_cpu_freq_ghz(),
        "cpu_cores": cpu_cores,
        "cpu_threads": cpu_threads,
        "uptime_str": get_uptime_str(),
        "mem_pct": mem_pct,
        "mem_used_gb": used_gb,
        "mem_total_gb": total_gb,
        "cpu_temp": temp_c,
        "gpus": get_all_gpus(),
        "source": "local",
        "ssh_error": None,
    }

