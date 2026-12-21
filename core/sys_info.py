import glob
import os
import re
import shutil
import subprocess
from core.ssh_telemetry import fetch_remote_snapshot, format_uptime, is_local_host

_prev_cpu_times = None
_cached_cpu_topology = None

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
    if not shutil.which("nvidia-smi"):
        return []

    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit,fan.speed,clocks.current.graphics,name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=True,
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
    return get_amd_gpus() + get_nvidia_gpus()

def get_system_snapshot(host_cfg=None):
    """Return structured, UI-agnostic hardware telemetry for local or remote hosts."""
    if isinstance(host_cfg, str):
        host, ssh_user, ssh_port = host_cfg, None, 22
    elif isinstance(host_cfg, dict):
        host = host_cfg.get("host", "localhost")
        ssh_user = host_cfg.get("ssh_user")
        ssh_port = host_cfg.get("ssh_port", 22)
    else:
        host, ssh_user, ssh_port = "localhost", None, 22

    if not is_local_host(host):
        return fetch_remote_snapshot(host, ssh_user=ssh_user, ssh_port=ssh_port)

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

