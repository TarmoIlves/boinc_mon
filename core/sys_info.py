import glob
import os
import re
import shutil
import subprocess
from core.ssh_telemetry import fetch_remote_snapshot, is_local_host

_prev_cpu_times = None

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

            if temp_c is not None or power_w is not None:
                break

        if power_w is None:
            if rocm_power_cache is None:
                rocm_power_cache = _get_rocm_smi_power()
            power_w = rocm_power_cache.get(len(gpus))

        gpus.append({
            "vendor": "AMD",
            "busy": busy_pct,
            "vram_used_gb": (vram_used / (1024 ** 3)) if vram_used is not None else None,
            "vram_total_gb": (vram_total / (1024 ** 3)) if vram_total is not None else None,
            "temp": temp_c,
            "power_w": power_w,
            "power_cap_w": power_cap_w,
        })

    return gpus

def get_nvidia_gpus():
    if not shutil.which("nvidia-smi"):
        return []

    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit",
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
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            continue

        busy = _parse_float(parts[0])
        mem_used_mib = _parse_float(parts[1])
        mem_total_mib = _parse_float(parts[2])
        temp_c = _parse_float(parts[3])
        power_w = _parse_float(parts[4])
        power_cap_w = _parse_float(parts[5])

        gpus.append({
            "vendor": "NVIDIA",
            "busy": busy,
            "vram_used_gb": (mem_used_mib / 1024.0) if mem_used_mib is not None else None,
            "vram_total_gb": (mem_total_mib / 1024.0) if mem_total_mib is not None else None,
            "temp": temp_c,
            "power_w": power_w,
            "power_cap_w": power_cap_w,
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
    return {
        "cpu_pct": cpu_pct,
        "load_str": load_str,
        "mem_pct": mem_pct,
        "mem_used_gb": used_gb,
        "mem_total_gb": total_gb,
        "cpu_temp": temp_c,
        "gpus": get_all_gpus(),
        "source": "local",
        "ssh_error": None,
    }
from core.ssh_telemetry import fetch_remote_snapshot, is_local_host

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
    return {
        "cpu_pct": cpu_pct,
        "load_str": load_str,
        "mem_pct": mem_pct,
        "mem_used_gb": used_gb,
        "mem_total_gb": total_gb,
        "cpu_temp": temp_c,
        "gpus": get_all_gpus(),
        "source": "local",
        "ssh_error": None,
    }

