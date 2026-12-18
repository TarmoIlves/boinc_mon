from concurrent.futures import ThreadPoolExecutor
from core import boinc_rpc, sys_info

def _poll_single_host(idx, host_cfg, data_dir, custom_prefixes):
    name = host_cfg.get("name") or host_cfg.get("host") or "Localhost"
    h_addr = host_cfg.get("host")
    h_pass = host_cfg.get("passwd")

    tasks, err = boinc_rpc.get_all_tasks(
        cwd=data_dir, host=h_addr, passwd=h_pass, custom_prefixes=custom_prefixes
    )
    if err or tasks is None:
        return {
            "idx": idx,
            "name": name,
            "host": h_addr or "localhost",
            "online": False,
            "error": err or "Unreachable",
            "running": 0,
            "queued": 0,
            "rac": 0.0,
            "host_credit": 0.0,
            "cpu_mode": "-",
            "gpu_mode": "-",
            "net_mode": "-",
            "cpu_pct": None,
            "mem_pct": None,
            "max_temp": None,
            "gpu_watts": None,
        }

    projects = boinc_rpc.get_projects(cwd=data_dir, host=h_addr, passwd=h_pass)
    cc_status = boinc_rpc.get_cc_status(cwd=data_dir, host=h_addr, passwd=h_pass)

    hw = None
    if host_cfg.get("ssh_enabled", True):
        snap = sys_info.get_system_snapshot(host_cfg)
        if isinstance(snap, dict) and not snap.get("ssh_error"):
            hw = snap

    running = sum(1 for t in tasks if t["state_key"] == "running")
    queued = sum(1 for t in tasks if t["state_key"] == "queued")
    total_rac = sum(p.get("rac_raw", 0.0) for p in projects)
    total_hcred = sum(p.get("host_credit_raw", 0.0) for p in projects)

    cpu_pct = hw.get("cpu_pct") if hw else None
    mem_pct = hw.get("mem_pct") if hw else None

    temps = []
    watts = 0.0
    has_watts = False
    if hw:
        if hw.get("cpu_temp") is not None:
            temps.append(hw["cpu_temp"])
        for g in hw.get("gpus", []):
            if g.get("temp") is not None:
                temps.append(g["temp"])
            if g.get("power_w") is not None:
                watts += g["power_w"]
                has_watts = True

    return {
        "idx": idx,
        "name": name,
        "host": h_addr or "localhost",
        "online": True,
        "error": None,
        "running": running,
        "queued": queued,
        "rac": total_rac,
        "host_credit": total_hcred,
        "cpu_mode": cc_status.get("cpu_mode", "auto"),
        "gpu_mode": cc_status.get("gpu_mode", "auto"),
        "net_mode": cc_status.get("network_mode", "auto"),
        "cpu_pct": cpu_pct,
        "mem_pct": mem_pct,
        "max_temp": max(temps) if temps else None,
        "gpu_watts": watts if has_watts else None,
    }

def poll_fleet(hosts, data_dir=None, custom_prefixes=None):
    """Poll all configured BOINC hosts concurrently and return ordered summaries."""
    if not hosts:
        return []
    workers = min(8, len(hosts))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_poll_single_host, idx, h, data_dir, custom_prefixes)
            for idx, h in enumerate(hosts)
        ]
        return [f.result() for f in futures]

