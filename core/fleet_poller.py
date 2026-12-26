from concurrent.futures import ThreadPoolExecutor
from core import boinc_actions, boinc_rpc, sys_info


def _is_gpu_task(task):
    res = (task.get("resources") or "").lower()
    return any(tok in res for tok in ("gpu", "nvidia", "amd", "ati", "opencl", "cuda"))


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
            "running_cpu": 0,
            "running_gpu": 0,
            "queued": 0,
            "suspended": 0,
            "ready": 0,
            "total_tasks": 0,
            "suspend_reason": "",
            "errors": 0,
            "deadline_alerts": 0,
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

    running_tasks = [t for t in tasks if t["state_key"] == "running"]
    running = len(running_tasks)
    running_gpu = sum(1 for t in running_tasks if _is_gpu_task(t))
    running_cpu = running - running_gpu
    queued = sum(1 for t in tasks if t["state_key"] == "queued")
    suspended = sum(1 for t in tasks if t["state_key"] == "suspended")
    ready = sum(1 for t in tasks if t["state_key"] == "ready_to_report")
    suspend_reason = boinc_rpc.summarize_suspend_reasons(cc_status)
    alerts = boinc_rpc.task_alert_summary(tasks)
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
        "running_cpu": running_cpu,
        "running_gpu": running_gpu,
        "queued": queued,
        "suspended": suspended,
        "ready": ready,
        "total_tasks": len(tasks),
        "suspend_reason": suspend_reason,
        "errors": alerts["error"],
        "deadline_alerts": alerts["deadline_crit"] + alerts["deadline_warn"],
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


def poll_fleet_tasks(hosts, data_dir=None, custom_prefixes=None):
    """Aggregate tasks across all configured online hosts concurrently (BoincTasks-style)."""
    if not hosts:
        return [], 0, 0

    def _one(idx, h_cfg):
        h_name = h_cfg.get("name") or h_cfg.get("host") or "Localhost"
        h_addr = h_cfg.get("host")
        h_pass = h_cfg.get("passwd")
        tasks, err = boinc_rpc.get_all_tasks(
            cwd=data_dir, host=h_addr, passwd=h_pass, custom_prefixes=custom_prefixes
        )
        if err or tasks is None:
            return False, []
        annotated = []
        for t in tasks:
            item = dict(t)
            item["host_idx"] = idx
            item["host_name"] = h_name
            item["host_addr"] = h_addr
            item["host_passwd"] = h_pass
            annotated.append(item)
        return True, annotated

    with ThreadPoolExecutor(max_workers=min(8, len(hosts))) as pool:
        futures = [pool.submit(_one, idx, h) for idx, h in enumerate(hosts)]
        combined = []
        online = 0
        for f in futures:
            ok, items = f.result()
            if ok:
                online += 1
                combined.extend(items)
    return combined, online, len(hosts)


def poll_fleet_transfers(hosts, data_dir=None):
    """Aggregate active & pending file transfers across all configured hosts concurrently."""
    if not hosts:
        return [], 0, 0

    def _one(idx, h_cfg):
        h_name = h_cfg.get("name") or h_cfg.get("host") or "Localhost"
        h_addr = h_cfg.get("host")
        h_pass = h_cfg.get("passwd")
        try:
            xfers = boinc_rpc.get_file_transfers(cwd=data_dir, host=h_addr, passwd=h_pass)
        except Exception:
            return False, []
        if xfers is None:
            return False, []
        annotated = []
        for ft in xfers:
            item = dict(ft)
            item["host_idx"] = idx
            item["host_name"] = h_name
            item["host_addr"] = h_addr
            item["host_passwd"] = h_pass
            annotated.append(item)
        return True, annotated

    with ThreadPoolExecutor(max_workers=min(8, len(hosts))) as pool:
        futures = [pool.submit(_one, idx, h) for idx, h in enumerate(hosts)]
        combined = []
        online = 0
        for f in futures:
            ok, items = f.result()
            if ok:
                online += 1
                combined.extend(items)
    return combined, online, len(hosts)


def poll_fleet_messages(hosts, data_dir=None, limit=80):
    """Merge chronological BOINC Event Log messages across all configured hosts."""
    if not hosts:
        return []
    lim = max(10, int(limit or 80))
    per_host = max(25, lim)

    def _one(idx, h_cfg):
        h_name = h_cfg.get("name") or h_cfg.get("host") or "Localhost"
        msgs = boinc_rpc.get_messages(
            cwd=data_dir,
            host=h_cfg.get("host"),
            passwd=h_cfg.get("passwd"),
            limit=per_host,
        )
        out = []
        for m in (msgs or []):
            item = dict(m)
            item["host_idx"] = idx
            item["host_name"] = h_name
            out.append(item)
        return out

    with ThreadPoolExecutor(max_workers=min(8, len(hosts))) as pool:
        futures = [pool.submit(_one, idx, h) for idx, h in enumerate(hosts)]
        merged = []
        for f in futures:
            merged.extend(f.result())

    merged.sort(key=lambda m: (float(m.get("ts") or 0.0), int(m.get("seq") or 0), int(m.get("host_idx") or 0)))
    return merged[-lim:]


def summarize_fleet(fleet_rows):
    """Compute shared Fleet Overview aggregate totals (tasks, RAC, GPU power, RAC/W, alerts)."""
    rows = list(fleet_rows or [])
    online_rows = [r for r in rows if r.get("online")]
    running = sum(int(r.get("running") or 0) for r in rows)
    running_gpu = sum(int(r.get("running_gpu") or 0) for r in rows)
    running_cpu = sum(
        int(r["running_cpu"]) if "running_cpu" in r else max(0, int(r.get("running") or 0) - int(r.get("running_gpu") or 0))
        for r in rows
    )
    queued = sum(int(r.get("queued") or 0) for r in rows)
    suspended = sum(int(r.get("suspended") or 0) for r in rows)
    ready = sum(int(r.get("ready") or 0) for r in rows)
    errors = sum(int(r.get("errors") or 0) for r in online_rows)
    deadline_alerts = sum(int(r.get("deadline_alerts") or 0) for r in online_rows)
    hot_hosts = sum(
        1 for r in online_rows
        if r.get("max_temp") is not None and float(r["max_temp"]) >= 85.0
    )
    total_rac = sum(float(r.get("rac") or 0.0) for r in rows)

    metered_rows = [r for r in online_rows if r.get("gpu_watts") is not None]
    total_gpu_watts = sum(float(r["gpu_watts"]) for r in metered_rows) if metered_rows else None
    metered_rac = sum(float(r.get("rac") or 0.0) for r in metered_rows)
    rac_per_watt = (
        (metered_rac / total_gpu_watts)
        if (total_gpu_watts is not None and total_gpu_watts >= 1.0 and metered_rac > 0.0)
        else None
    )

    return {
        "total_hosts": len(rows),
        "online_count": len(online_rows),
        "running": running,
        "running_cpu": running_cpu,
        "running_gpu": running_gpu,
        "queued": queued,
        "suspended": suspended,
        "ready": ready,
        "errors": errors,
        "deadline_alerts": deadline_alerts,
        "hot_hosts": hot_hosts,
        "total_rac": total_rac,
        "total_gpu_watts": total_gpu_watts,
        "rac_per_watt": rac_per_watt,
    }


VALID_BULK_ACTIONS = (
    "update_projects",
    "retry_transfers",
    "set_cpu_mode",
    "set_gpu_mode",
    "set_net_mode",
)

FLEET_SORT_MODES = ("default", "host", "status", "tasks", "rac", "temp", "power")
FLEET_SORT_DEFAULT_DESC = {
    "default": False,
    "host": False,
    "status": False,
    "tasks": True,
    "rac": True,
    "temp": True,
    "power": True,
}


def next_fleet_sort(cur_key, cur_desc, clicked_key):
    """Toggle sort direction when clicking the active Fleet column, else select column default."""
    col = (clicked_key or "default").strip().lower()
    if col not in FLEET_SORT_MODES or col == "default":
        return "default", False
    if col == cur_key:
        return col, not bool(cur_desc)
    return col, bool(FLEET_SORT_DEFAULT_DESC.get(col, False))


def sort_fleet_rows(fleet_rows, sort_key="default", sort_desc=False):
    """Return a newly sorted copy of Fleet Overview host rows (keeping N/A last for temp/power)."""
    out = list(fleet_rows or [])
    s_mode = (sort_key or "default").strip().lower()
    if s_mode not in FLEET_SORT_MODES or s_mode == "default":
        return out
    rev = bool(sort_desc)
    if s_mode == "host":
        out.sort(
            key=lambda r: ((r.get("name") or "").lower(), (r.get("host") or "").lower()),
            reverse=rev,
        )
    elif s_mode == "status":
        out.sort(
            key=lambda r: (0 if r.get("online") else 1, (r.get("name") or "").lower()),
            reverse=rev,
        )
    elif s_mode == "tasks":
        out.sort(
            key=lambda r: (
                int(r.get("running") or 0),
                int(r.get("suspended") or 0),
                int(r.get("queued") or 0),
            ),
            reverse=rev,
        )
    elif s_mode == "rac":
        out.sort(key=lambda r: float(r.get("rac") or 0.0), reverse=rev)
    elif s_mode == "temp":
        out.sort(
            key=lambda r: (
                (r.get("max_temp") is not None) if rev else (r.get("max_temp") is None),
                float(r["max_temp"]) if r.get("max_temp") is not None else (-1.0 if rev else 9999.0),
            ),
            reverse=rev,
        )
    elif s_mode == "power":
        out.sort(
            key=lambda r: (
                (r.get("gpu_watts") is not None) if rev else (r.get("gpu_watts") is None),
                float(r["gpu_watts"]) if r.get("gpu_watts") is not None else (-1.0 if rev else 99999.0),
            ),
            reverse=rev,
        )
    return out

_BULK_LABELS = {
    "update_projects": "Update Projects",
    "retry_transfers": "Retry Transfers",
    "set_cpu_mode": "CPU Mode",
    "set_gpu_mode": "GPU Mode",
    "set_net_mode": "Net Mode",
}


def _run_single_host_bulk(idx, host_cfg, action, mode, data_dir):
    name = host_cfg.get("name") or host_cfg.get("host") or "Localhost"
    h_addr = host_cfg.get("host")
    h_pass = host_cfg.get("passwd")

    if action == "update_projects":
        projects = boinc_rpc.get_projects(cwd=data_dir, host=h_addr, passwd=h_pass)
        if not projects:
            ok, msg = True, "0 projects"
        else:
            ok_p = 0
            first_err = ""
            for p in projects:
                p_ok, p_msg = boinc_actions.project_action(
                    p["url"], "update", cwd=data_dir, host=h_addr, passwd=h_pass
                )
                if p_ok:
                    ok_p += 1
                elif not first_err:
                    first_err = p_msg
            if ok_p == len(projects):
                ok, msg = True, f"{ok_p} project(s) updated"
            else:
                ok, msg = False, f"{ok_p}/{len(projects)} updated ({first_err})"
    elif action == "retry_transfers":
        transfers = boinc_rpc.get_file_transfers(cwd=data_dir, host=h_addr, passwd=h_pass)
        ok_t = 0
        first_err = ""
        for ft in transfers:
            t_ok, t_msg = boinc_actions.retry_transfer(
                ft["project_url"], ft["name"], cwd=data_dir, host=h_addr, passwd=h_pass
            )
            if t_ok:
                ok_t += 1
            elif not first_err:
                first_err = t_msg
        net_ok, net_msg = boinc_actions.network_available(cwd=data_dir, host=h_addr, passwd=h_pass)
        if not transfers:
            ok = net_ok
            msg = "0 transfers; network retry sent" if net_ok else net_msg
        elif ok_t == len(transfers) and net_ok:
            ok, msg = True, f"{ok_t} transfer(s) retried"
        else:
            err = first_err or net_msg
            ok, msg = False, f"{ok_t}/{len(transfers)} retried ({err})"
    elif action == "set_cpu_mode":
        ok, msg = boinc_actions.set_run_mode(mode, cwd=data_dir, host=h_addr, passwd=h_pass)
    elif action == "set_gpu_mode":
        ok, msg = boinc_actions.set_gpu_mode(mode, cwd=data_dir, host=h_addr, passwd=h_pass)
    elif action == "set_net_mode":
        ok, msg = boinc_actions.set_network_mode(mode, cwd=data_dir, host=h_addr, passwd=h_pass)
    else:
        ok, msg = False, f"Invalid bulk action: {action}"

    return {
        "idx": idx,
        "name": name,
        "host": h_addr or "localhost",
        "ok": ok,
        "msg": msg,
    }


def bulk_fleet_action(hosts, action, mode=None, data_dir=None, online_indices=None):
    """Execute a bulk BOINC action concurrently across online (or all) fleet hosts."""
    if action not in VALID_BULK_ACTIONS:
        return {
            "action": action,
            "mode": mode,
            "total": 0,
            "ok_count": 0,
            "fail_count": 0,
            "results": [],
            "summary": f"Invalid bulk action: {action}",
        }

    norm_mode = (mode or "").strip().lower() or None
    if action.startswith("set_") and norm_mode not in ("auto", "always", "never"):
        return {
            "action": action,
            "mode": norm_mode,
            "total": 0,
            "ok_count": 0,
            "fail_count": 0,
            "results": [],
            "summary": f"Invalid mode: {mode}",
        }

    targets = [
        (idx, h)
        for idx, h in enumerate(hosts or [])
        if online_indices is None or idx in online_indices
    ]
    if not targets:
        return {
            "action": action,
            "mode": norm_mode,
            "total": 0,
            "ok_count": 0,
            "fail_count": 0,
            "results": [],
            "summary": "No online hosts",
        }

    workers = min(8, len(targets))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_run_single_host_bulk, idx, h, action, norm_mode, data_dir)
            for idx, h in targets
        ]
        results = [f.result() for f in futures]

    ok_count = sum(1 for r in results if r["ok"])
    fail_count = len(results) - ok_count
    label = _BULK_LABELS[action]
    if norm_mode:
        label = f"{label} -> {norm_mode.title()}"
    if fail_count == 0:
        summary = f"{label}: {ok_count}/{len(results)} hosts OK"
    else:
        failed = next((r for r in results if not r["ok"]), None)
        detail = f" ({failed['name']}: {failed['msg']})" if failed else ""
        summary = f"{label}: {ok_count}/{len(results)} OK, {fail_count} failed{detail}"

    return {
        "action": action,
        "mode": norm_mode,
        "total": len(results),
        "ok_count": ok_count,
        "fail_count": fail_count,
        "results": results,
        "summary": summary,
    }

