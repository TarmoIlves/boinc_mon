from concurrent.futures import ThreadPoolExecutor, wait as wait_futures
from core import boinc_actions, boinc_rpc, sys_info, task_history

_MAX_FLEET_WORKERS = 16


def _default_host_timeout(host_timeout=None):
    if host_timeout is not None:
        return max(0.05, float(host_timeout))
    try:
        rpc_t = float(boinc_rpc.get_rpc_timeout())
    except Exception:
        rpc_t = 4.0
    return max(10.0, rpc_t * 3.0)


def _run_isolated_pool(items, fn, timeout_fn, error_fn, host_timeout=None):
    """Run fn(item) concurrently with hard per-batch deadline so stalled hosts never hang fleet."""
    if not items:
        return []
    workers = min(_MAX_FLEET_WORKERS, len(items))
    eff_timeout = _default_host_timeout(host_timeout)
    pool = ThreadPoolExecutor(max_workers=workers)
    futures = [pool.submit(fn, item) for item in items]
    try:
        wait_futures(futures, timeout=eff_timeout)
        results = []
        for item, fut in zip(items, futures):
            if not fut.done():
                fut.cancel()
                results.append(timeout_fn(item))
                continue
            try:
                results.append(fut.result(timeout=0))
            except Exception as e:
                results.append(error_fn(item, e))
        return results
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _is_gpu_task(task):
    res = (task.get("resources") or "").lower()
    return any(tok in res for tok in ("gpu", "nvidia", "amd", "ati", "opencl", "cuda"))


def _make_offline_row(idx, host_cfg, err_msg="Unreachable"):
    name = host_cfg.get("name") or host_cfg.get("host") or "Localhost"
    h_addr = host_cfg.get("host")
    return {
        "idx": idx,
        "name": name,
        "host": h_addr or "localhost",
        "online": False,
        "error": err_msg or "Unreachable",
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


def _poll_single_host(idx, host_cfg, data_dir, custom_prefixes, history_cfg=None):
    name = host_cfg.get("name") or host_cfg.get("host") or "Localhost"
    h_addr = host_cfg.get("host")
    h_pass = host_cfg.get("passwd")

    try:
        tasks, err = boinc_rpc.get_all_tasks(
            cwd=data_dir, host=h_addr, passwd=h_pass, custom_prefixes=custom_prefixes
        )
    except Exception as e:
        return _make_offline_row(idx, host_cfg, str(e))
    if err or tasks is None:
        return _make_offline_row(idx, host_cfg, err or "Unreachable")

    if isinstance(history_cfg, dict) and history_cfg.get("history_enabled", True):
        task_history.record_poll(
            name,
            h_addr,
            tasks,
            enabled=True,
            retention_days=history_cfg.get("history_retention_days", task_history.DEFAULT_RETENTION_DAYS),
            max_entries=history_cfg.get("history_max_entries", task_history.DEFAULT_MAX_ENTRIES),
        )

    try:
        projects = boinc_rpc.get_projects(cwd=data_dir, host=h_addr, passwd=h_pass) or []
    except Exception:
        projects = []
    try:
        cc_status = boinc_rpc.get_cc_status(cwd=data_dir, host=h_addr, passwd=h_pass) or {}
    except Exception:
        cc_status = {}

    hw = None
    if host_cfg.get("ssh_enabled", True):
        try:
            snap = sys_info.get_system_snapshot(host_cfg)
            if isinstance(snap, dict) and not snap.get("ssh_error"):
                hw = snap
        except Exception:
            hw = None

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

def poll_fleet(hosts, data_dir=None, custom_prefixes=None, host_timeout=None, history_cfg=None):
    """Poll all configured BOINC hosts concurrently with per-host timeout isolation."""
    if not hosts:
        return []
    indexed = list(enumerate(hosts))
    return _run_isolated_pool(
        indexed,
        fn=lambda pair: _poll_single_host(pair[0], pair[1], data_dir, custom_prefixes, history_cfg=history_cfg),
        timeout_fn=lambda pair: _make_offline_row(pair[0], pair[1], "Poll timed out"),
        error_fn=lambda pair, exc: _make_offline_row(pair[0], pair[1], str(exc)),
        host_timeout=host_timeout,
    )


def poll_fleet_history(
    hosts,
    data_dir=None,
    custom_prefixes=None,
    retention_days=task_history.DEFAULT_RETENTION_DAYS,
    max_entries=task_history.DEFAULT_MAX_ENTRIES,
    skip_hosts=None,
    host_timeout=None,
    path=None,
):
    """Concurrently sweep all configured hosts (state + <get_old_results/>) into task_history.

    Captures completed/failed/aborted workunits across non-active hosts (e.g. GPU rigs)
    and recovers fast tasks reported within BOINC's 1-hour old_results window.
    Returns total newly recorded or updated history entries.
    """
    if not hosts:
        return 0
    skip_norm = {(s or "").strip().lower() for s in (skip_hosts or ())}
    targets = []
    for h_cfg in hosts:
        h_addr = h_cfg.get("host")
        addr_key = (h_addr or "").strip().lower()
        if skip_hosts is not None and addr_key in skip_norm:
            continue
        targets.append(h_cfg)
    if not targets:
        return 0

    def _one(h_cfg):
        h_name = h_cfg.get("name") or h_cfg.get("host") or "Localhost"
        h_addr = h_cfg.get("host")
        h_pass = h_cfg.get("passwd")
        tasks, projects, err = boinc_rpc.get_state_bundle(
            cwd=data_dir, host=h_addr, passwd=h_pass, custom_prefixes=custom_prefixes
        )
        if err or tasks is None:
            return 0
        added = task_history.record_poll(
            h_name,
            h_addr,
            tasks,
            enabled=True,
            retention_days=retention_days,
            max_entries=max_entries,
            path=path,
        )
        old_res = boinc_rpc.get_old_results(
            cwd=data_dir,
            host=h_addr,
            passwd=h_pass,
            projects=projects,
            custom_prefixes=custom_prefixes,
        )
        if old_res:
            added += task_history.record_old_results(
                h_name,
                h_addr,
                old_res,
                enabled=True,
                retention_days=retention_days,
                max_entries=max_entries,
                path=path,
            )
        return added

    counts = _run_isolated_pool(
        targets,
        fn=_one,
        timeout_fn=lambda _h: 0,
        error_fn=lambda _h, _exc: 0,
        host_timeout=host_timeout,
    )
    return sum(int(c or 0) for c in counts)


def poll_fleet_tasks(hosts, data_dir=None, custom_prefixes=None, host_timeout=None):
    """Aggregate tasks across all configured online hosts concurrently (BoincTasks-style)."""
    if not hosts:
        return [], 0, 0

    def _one(pair):
        idx, h_cfg = pair
        h_name = h_cfg.get("name") or h_cfg.get("host") or "Localhost"
        h_addr = h_cfg.get("host")
        h_pass = h_cfg.get("passwd")
        try:
            tasks, err = boinc_rpc.get_all_tasks(
                cwd=data_dir, host=h_addr, passwd=h_pass, custom_prefixes=custom_prefixes
            )
        except Exception:
            return False, []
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

    rows = _run_isolated_pool(
        list(enumerate(hosts)),
        fn=_one,
        timeout_fn=lambda _pair: (False, []),
        error_fn=lambda _pair, _exc: (False, []),
        host_timeout=host_timeout,
    )
    combined = []
    online = 0
    for ok, items in rows:
        if ok:
            online += 1
            combined.extend(items)
    return combined, online, len(hosts)


def poll_fleet_transfers(hosts, data_dir=None, host_timeout=None):
    """Aggregate active & pending file transfers across all configured hosts concurrently."""
    if not hosts:
        return [], 0, 0

    def _one(pair):
        idx, h_cfg = pair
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

    rows = _run_isolated_pool(
        list(enumerate(hosts)),
        fn=_one,
        timeout_fn=lambda _pair: (False, []),
        error_fn=lambda _pair, _exc: (False, []),
        host_timeout=host_timeout,
    )
    combined = []
    online = 0
    for ok, items in rows:
        if ok:
            online += 1
            combined.extend(items)
    return combined, online, len(hosts)


def poll_fleet_messages(hosts, data_dir=None, limit=80, host_timeout=None):
    """Merge chronological BOINC Event Log messages across all configured hosts."""
    if not hosts:
        return []
    lim = max(10, int(limit or 80))
    per_host = max(25, lim)

    def _one(pair):
        idx, h_cfg = pair
        h_name = h_cfg.get("name") or h_cfg.get("host") or "Localhost"
        try:
            msgs = boinc_rpc.get_messages(
                cwd=data_dir,
                host=h_cfg.get("host"),
                passwd=h_cfg.get("passwd"),
                limit=per_host,
            )
        except Exception:
            return []
        out = []
        for m in (msgs or []):
            item = dict(m)
            item["host_idx"] = idx
            item["host_name"] = h_name
            out.append(item)
        return out

    rows = _run_isolated_pool(
        list(enumerate(hosts)),
        fn=_one,
        timeout_fn=lambda _pair: [],
        error_fn=lambda _pair, _exc: [],
        host_timeout=host_timeout,
    )
    merged = []
    for chunk in rows:
        merged.extend(chunk)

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


def bulk_fleet_action(hosts, action, mode=None, data_dir=None, online_indices=None, host_timeout=None):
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

    def _fail_row(pair, msg):
        idx, h = pair
        return {
            "idx": idx,
            "name": h.get("name") or h.get("host") or "Localhost",
            "host": h.get("host") or "localhost",
            "ok": False,
            "msg": msg,
        }

    results = _run_isolated_pool(
        targets,
        fn=lambda pair: _run_single_host_bulk(pair[0], pair[1], action, norm_mode, data_dir),
        timeout_fn=lambda pair: _fail_row(pair, "Timed out"),
        error_fn=lambda pair, exc: _fail_row(pair, str(exc)),
        host_timeout=host_timeout,
    )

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

