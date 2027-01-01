"""Local Completed Task History engine (BoincTasks-style JSONL log, zero pip deps).

Records finished, failed, and aborted BOINC workunits locally before BOINC
discards them upon reporting, with retention pruning, filtering, sorting,
daily/weekly summaries, and CSV/JSON export.
"""

import csv
import datetime
import json
import os
import tempfile
import threading
import time

from core import config_manager
from core.boinc_rpc import compact_resources, fmt_seconds, format_app_label, is_gpu_task, to_float

HISTORY_FILENAME = "task_history.jsonl"

DEFAULT_RETENTION_DAYS = 30
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 365

DEFAULT_MAX_ENTRIES = 5000
MIN_MAX_ENTRIES = 200
MAX_MAX_ENTRIES = 50000

HISTORY_STATUS_FILTERS = ("all", "completed", "error", "aborted")
HISTORY_STATUS_LABELS = {
    "all": "All",
    "completed": "Completed",
    "error": "Error",
    "aborted": "Aborted",
}

HISTORY_SORT_MODES = ("completed", "host", "project", "app", "name", "status", "elapsed", "cpu")
HISTORY_SORT_DEFAULT_DESC = {
    "completed": True,
    "host": False,
    "project": False,
    "app": False,
    "name": False,
    "status": False,
    "elapsed": True,
    "cpu": True,
}

# BOINC exit status codes representing user/server/deadline aborts
_ABORT_EXIT_CODES = {-197, -198, -221, 197, 200, 201, 202}
_ERROR_TASK_STATES = {"COMPUTE_ERROR", "UPLOAD_FAILED", "DOWNLOAD_FAILED"}

_CSV_FIELDS = (
    "completed_iso",
    "host_name",
    "host_addr",
    "project",
    "app_display",
    "name",
    "status",
    "status_label",
    "exit_status",
    "elapsed_sec",
    "elapsed",
    "cpu_sec",
    "cpu",
    "resources",
    "plan_class",
    "project_url",
)

_LOCK = threading.Lock()
_LOADED_PATH = None
_ENTRIES = []        # list of normalized history dicts
_INDEX_BY_ID = {}    # entry_id -> index in _ENTRIES
_SEEN_TASKS = {}     # host_key -> {task_key: task_snapshot}
_TASK_META_CACHE = {}  # host_key -> {task_key: rich_meta_dict}
_MAX_META_PER_HOST = 500
_APPENDS_SINCE_COMPACT = 0
_COMPACT_INTERVAL = 50


def get_history_path(path=None):
    """Return path to the local JSONL history file."""
    if path:
        return path
    return os.path.join(config_manager.CONFIG_DIR, HISTORY_FILENAME)


def clamp_history_settings(retention_days=DEFAULT_RETENTION_DAYS, max_entries=DEFAULT_MAX_ENTRIES):
    try:
        days = int(round(float(retention_days)))
    except (TypeError, ValueError):
        days = DEFAULT_RETENTION_DAYS
    days = max(MIN_RETENTION_DAYS, min(MAX_RETENTION_DAYS, days))

    try:
        cap = int(round(float(max_entries)))
    except (TypeError, ValueError):
        cap = DEFAULT_MAX_ENTRIES
    cap = max(MIN_MAX_ENTRIES, min(MAX_MAX_ENTRIES, cap))
    return days, cap


def _norm_host_key(host_name, host_addr):
    addr = (host_addr or "").strip().lower()
    if addr:
        return addr
    return (host_name or "localhost").strip().lower() or "localhost"


def _make_entry_id(host_key, project_url, task_name):
    return f"{host_key}|{(project_url or '').strip().rstrip('/')}|{(task_name or '').strip()}"


def fmt_completed_short(ts):
    """Format completion epoch into compact local timestamp (e.g. 'Dec 26 22:15')."""
    val = to_float(ts, 0.0)
    if val <= 0:
        return "N/A"
    try:
        return datetime.datetime.fromtimestamp(val).strftime("%b %d %H:%M")
    except (OSError, OverflowError, ValueError):
        return "N/A"


def fmt_completed_full(ts):
    """Format completion epoch into full ISO-like local timestamp."""
    val = to_float(ts, 0.0)
    if val <= 0:
        return "N/A"
    try:
        return datetime.datetime.fromtimestamp(val).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return "N/A"


def _classify_terminal_status(task, vanished=False):
    """Classify a terminal or vanished task into (status, status_label) or (None, None)."""
    state_key = (task.get("state_key") or "").strip().lower()
    task_state = (task.get("task_state") or "").strip().upper()
    state_label = (task.get("state_label") or "").strip()
    try:
        exit_code = int(task.get("exit_status") or 0)
    except (TypeError, ValueError):
        exit_code = 0

    if task_state == "ABORTED" or "abort" in state_label.lower() or exit_code in _ABORT_EXIT_CODES:
        return "aborted", "Aborted"
    if state_key == "error" or task_state in _ERROR_TASK_STATES:
        if exit_code != 0:
            return "error", f"Error ({exit_code})"
        return "error", state_label or "Compute Error"
    if state_key == "ready_to_report":
        if exit_code != 0:
            return "error", f"Error ({exit_code})"
        return "completed", "Completed"
    if task_state == "FILES_UPLOADING":
        if exit_code != 0:
            return "error", f"Error ({exit_code})"
        if vanished:
            return "completed", "Reported"
        return None, None

    if vanished:
        frac = to_float(task.get("fraction"), 0.0)
        elapsed = to_float(task.get("elapsed_sec"), 0.0)
        rem = to_float(task.get("remaining_sec"), 0.0)
        if state_key == "running":
            if frac >= 0.85 or (elapsed > 0 and rem <= 45.0):
                return "completed", "Reported"
            if is_gpu_task(task) and elapsed > 0 and (frac >= 0.50 or rem <= 120.0):
                return "completed", "Reported"
    return None, None


def _classify_old_result_status(old_res):
    """Classify an authoritative BOINC <old_result> entry by exit_status."""
    try:
        exit_code = int(old_res.get("exit_status") or 0)
    except (TypeError, ValueError):
        exit_code = 0
    if exit_code in _ABORT_EXIT_CODES:
        return "aborted", "Aborted"
    if exit_code != 0:
        return "error", f"Error ({exit_code})"
    return "completed", "Completed"


def _stash_task_meta_locked(host_key, t_key, task):
    cache = _TASK_META_CACHE.setdefault(host_key, {})
    if t_key in cache:
        del cache[t_key]
    cache[t_key] = {
        "project": (task.get("project") or "").strip(),
        "app": (task.get("app") or "").strip(),
        "ver_str": (task.get("ver_str") or "").strip(),
        "app_display": (task.get("app_display") or "").strip(),
        "plan_class": (task.get("plan_class") or "").strip(),
        "wu_name": (task.get("wu_name") or "").strip(),
        "resources": (task.get("resources") or "").strip(),
        "resources_short": (task.get("resources_short") or "").strip(),
    }
    while len(cache) > _MAX_META_PER_HOST:
        cache.pop(next(iter(cache)))


def _is_better_project_label(candidate, fallback, proj_url):
    cand = (candidate or "").strip()
    if not cand or cand.lower() == "unknown":
        return False
    norm_u = (proj_url or "").strip().rstrip("/").lower()
    if norm_u and cand.rstrip("/").lower() == norm_u:
        return False
    fb = (fallback or "").strip()
    if not fb or fb.lower() == "unknown" or (norm_u and fb.rstrip("/").lower() == norm_u):
        return True
    return False


def _flush_new_records_locked(hist_path, new_or_updated, retention_days, max_entries, ts_now):
    global _APPENDS_SINCE_COMPACT
    if not new_or_updated:
        return
    from core import demo_data
    if demo_data.is_demo_mode():
        days, cap = clamp_history_settings(retention_days, max_entries)
        _prune_locked(days, cap, now=ts_now)
        return
    _APPENDS_SINCE_COMPACT += len(new_or_updated)
    days, cap = clamp_history_settings(retention_days, max_entries)
    needs_compact = len(_ENTRIES) > cap or _APPENDS_SINCE_COMPACT >= _COMPACT_INTERVAL
    if needs_compact:
        _prune_locked(days, cap, now=ts_now)
        try:
            _write_compacted_locked(hist_path)
            _APPENDS_SINCE_COMPACT = 0
        except OSError:
            pass
    else:
        try:
            _append_records_locked(hist_path, new_or_updated)
        except OSError:
            pass


def _build_record(host_name, host_addr, task, status, status_label, now=None):
    ts_now = time.time() if now is None else float(now)
    comp_ts = to_float(task.get("completed_ts"), 0.0)
    if comp_ts <= 0:
        comp_ts = ts_now
    host_key = _norm_host_key(host_name, host_addr)
    proj_url = (task.get("project_url") or "").strip()
    name = (task.get("name") or "Unknown").strip()
    app = (task.get("app") or "Unknown").strip()
    ver_str = (task.get("ver_str") or "").strip()
    app_display = (task.get("app_display") or "").strip() or format_app_label(app, ver_str)
    resources = (task.get("resources") or "").strip()
    elapsed_sec = max(0.0, to_float(task.get("elapsed_sec"), 0.0))
    cpu_sec = max(0.0, to_float(task.get("cpu_sec"), 0.0))
    try:
        exit_status = int(task.get("exit_status") or 0)
    except (TypeError, ValueError):
        exit_status = 0

    return {
        "id": _make_entry_id(host_key, proj_url, name),
        "host_name": (host_name or host_addr or "Localhost").strip(),
        "host_addr": (host_addr or "localhost").strip(),
        "project": (task.get("project") or "").strip() or proj_url or "Unknown",
        "project_url": proj_url,
        "app": app,
        "ver_str": ver_str,
        "app_display": app_display,
        "plan_class": (task.get("plan_class") or "").strip(),
        "name": name,
        "wu_name": (task.get("wu_name") or "").strip(),
        "resources": resources,
        "resources_short": (task.get("resources_short") or "").strip() or compact_resources(resources),
        "status": status,
        "status_label": status_label,
        "exit_status": exit_status,
        "elapsed_sec": round(elapsed_sec, 2),
        "cpu_sec": round(cpu_sec, 2),
        "completed_ts": round(comp_ts, 2),
    }


def _normalize_loaded_record(raw):
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    host_name = str(raw.get("host_name") or raw.get("host_addr") or "Localhost").strip()
    host_addr = str(raw.get("host_addr") or "localhost").strip()
    proj_url = str(raw.get("project_url") or "").strip()
    entry_id = str(raw.get("id") or _make_entry_id(_norm_host_key(host_name, host_addr), proj_url, name))
    status = str(raw.get("status") or "completed").strip().lower()
    if status not in ("completed", "error", "aborted"):
        status = "completed"
    app = str(raw.get("app") or "Unknown").strip()
    ver_str = str(raw.get("ver_str") or "").strip()
    app_display = str(raw.get("app_display") or "").strip() or format_app_label(app, ver_str)
    resources = str(raw.get("resources") or "").strip()
    try:
        exit_status = int(raw.get("exit_status") or 0)
    except (TypeError, ValueError):
        exit_status = 0
    return {
        "id": entry_id,
        "host_name": host_name,
        "host_addr": host_addr,
        "project": str(raw.get("project") or proj_url or "Unknown").strip(),
        "project_url": proj_url,
        "app": app,
        "ver_str": ver_str,
        "app_display": app_display,
        "plan_class": str(raw.get("plan_class") or "").strip(),
        "name": name,
        "wu_name": str(raw.get("wu_name") or "").strip(),
        "resources": resources,
        "resources_short": str(raw.get("resources_short") or "").strip() or compact_resources(resources),
        "status": status,
        "status_label": str(raw.get("status_label") or HISTORY_STATUS_LABELS.get(status, "Completed")).strip(),
        "exit_status": exit_status,
        "elapsed_sec": max(0.0, to_float(raw.get("elapsed_sec"), 0.0)),
        "cpu_sec": max(0.0, to_float(raw.get("cpu_sec"), 0.0)),
        "completed_ts": max(0.0, to_float(raw.get("completed_ts"), 0.0)),
    }


def _rebuild_index_locked():
    _INDEX_BY_ID.clear()
    for idx, rec in enumerate(_ENTRIES):
        _INDEX_BY_ID[rec["id"]] = idx


def _prune_locked(retention_days, max_entries, now=None):
    """Prune expired and excess entries in-place; return True if any entries were removed."""
    days, cap = clamp_history_settings(retention_days, max_entries)
    ts_now = time.time() if now is None else float(now)
    cutoff = ts_now - (days * 86400.0)
    before = len(_ENTRIES)
    kept = [r for r in _ENTRIES if r["completed_ts"] <= 0 or r["completed_ts"] >= cutoff]
    if len(kept) > cap:
        kept.sort(key=lambda r: r["completed_ts"])
        kept = kept[-cap:]
    changed = len(kept) != before
    if changed:
        _ENTRIES[:] = kept
        _rebuild_index_locked()
    return changed


def _write_compacted_locked(hist_path):
    parent = os.path.dirname(os.path.abspath(hist_path))
    config_manager.ensure_private_dir(parent, secure=not config_manager.is_portable_mode())
    fd, tmp_path = tempfile.mkstemp(prefix=".boinc_hist_", suffix=".jsonl", dir=parent)
    try:
        config_manager._chmod_safe(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for rec in _ENTRIES:
                f.write(json.dumps(rec, separators=(",", ":")) + "\n")
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_path, hist_path)
        config_manager._chmod_safe(hist_path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _append_records_locked(hist_path, records):
    if not records:
        return
    parent = os.path.dirname(os.path.abspath(hist_path))
    config_manager.ensure_private_dir(parent, secure=not config_manager.is_portable_mode())
    with open(hist_path, "a", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")
    config_manager._chmod_safe(hist_path, 0o600)


def _ensure_loaded_locked(hist_path, retention_days=DEFAULT_RETENTION_DAYS, max_entries=DEFAULT_MAX_ENTRIES, now=None):
    global _LOADED_PATH, _APPENDS_SINCE_COMPACT
    from core import demo_data
    if demo_data.is_demo_mode():
        if _LOADED_PATH == "__demo__":
            return
        _ENTRIES.clear()
        _INDEX_BY_ID.clear()
        _APPENDS_SINCE_COMPACT = 0
        _LOADED_PATH = "__demo__"
        for rec in demo_data.get_demo_history_records():
            norm = _normalize_loaded_record(rec)
            if norm is not None:
                _ENTRIES.append(norm)
        _ENTRIES.sort(key=lambda r: r["completed_ts"])
        _rebuild_index_locked()
        return
    norm_path = os.path.abspath(hist_path)
    if _LOADED_PATH == norm_path:
        return
    _ENTRIES.clear()
    _INDEX_BY_ID.clear()
    _APPENDS_SINCE_COMPACT = 0
    _LOADED_PATH = norm_path
    if not os.path.isfile(norm_path):
        return
    dedup = {}
    try:
        with open(norm_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                try:
                    rec = _normalize_loaded_record(json.loads(s))
                except ValueError:
                    continue
                if rec is not None:
                    dedup[rec["id"]] = rec
    except OSError:
        return
    _ENTRIES.extend(dedup.values())
    _ENTRIES.sort(key=lambda r: r["completed_ts"])
    _rebuild_index_locked()
    if _prune_locked(retention_days, max_entries, now=now):
        try:
            _write_compacted_locked(norm_path)
        except OSError:
            pass


def reset_runtime_cache():
    """Clear in-memory cache and seen-task tracking (primarily for unit tests)."""
    global _LOADED_PATH, _APPENDS_SINCE_COMPACT
    with _LOCK:
        _LOADED_PATH = None
        _ENTRIES.clear()
        _INDEX_BY_ID.clear()
        _SEEN_TASKS.clear()
        _TASK_META_CACHE.clear()
        _APPENDS_SINCE_COMPACT = 0


def record_poll(
    host_name,
    host_addr,
    tasks,
    enabled=True,
    retention_days=DEFAULT_RETENTION_DAYS,
    max_entries=DEFAULT_MAX_ENTRIES,
    path=None,
    now=None,
):
    """Ingest a successful poll of tasks for one host and persist newly completed/failed tasks.

    Returns the number of newly recorded or updated history entries.
    """
    if not enabled or tasks is None:
        return 0
    hist_path = get_history_path(path)
    ts_now = time.time() if now is None else float(now)
    host_key = _norm_host_key(host_name, host_addr)

    global _APPENDS_SINCE_COMPACT
    with _LOCK:
        _ensure_loaded_locked(hist_path, retention_days=retention_days, max_entries=max_entries, now=ts_now)
        prev_seen = _SEEN_TASKS.get(host_key, {})
        cur_seen = {}
        new_or_updated = []

        for t in tasks:
            t_key = ((t.get("project_url") or "").strip().rstrip("/"), (t.get("name") or "").strip())
            if not t_key[1]:
                continue
            cur_seen[t_key] = dict(t)
            _stash_task_meta_locked(host_key, t_key, t)
            status, status_label = _classify_terminal_status(t, vanished=False)
            if status:
                rec = _build_record(host_name, host_addr, t, status, status_label, now=ts_now)
                existing_idx = _INDEX_BY_ID.get(rec["id"])
                if existing_idx is None:
                    _INDEX_BY_ID[rec["id"]] = len(_ENTRIES)
                    _ENTRIES.append(rec)
                    new_or_updated.append(rec)
                else:
                    old = _ENTRIES[existing_idx]
                    # Update if status became more specific (e.g. error/aborted) or elapsed grew
                    if (
                        old["status"] != rec["status"]
                        or old["exit_status"] != rec["exit_status"]
                        or rec["elapsed_sec"] > old["elapsed_sec"] + 1.0
                    ):
                        _ENTRIES[existing_idx] = rec
                        new_or_updated.append(rec)

        # Detect tasks that vanished cleanly after finishing/reporting between polls
        for t_key, prev_t in prev_seen.items():
            if t_key in cur_seen:
                continue
            entry_id = _make_entry_id(host_key, t_key[0], t_key[1])
            if entry_id in _INDEX_BY_ID:
                continue
            status, status_label = _classify_terminal_status(prev_t, vanished=True)
            if status:
                rec = _build_record(host_name, host_addr, prev_t, status, status_label, now=ts_now)
                _INDEX_BY_ID[rec["id"]] = len(_ENTRIES)
                _ENTRIES.append(rec)
                new_or_updated.append(rec)

        _SEEN_TASKS[host_key] = cur_seen
        _flush_new_records_locked(hist_path, new_or_updated, retention_days, max_entries, ts_now)
        return len(new_or_updated)


def record_old_results(
    host_name,
    host_addr,
    old_results,
    enabled=True,
    retention_days=DEFAULT_RETENTION_DAYS,
    max_entries=DEFAULT_MAX_ENTRIES,
    path=None,
    now=None,
):
    """Ingest BOINC <get_old_results/> entries for one host, merging with cached task metadata.

    Returns the number of newly recorded or updated history entries.
    """
    if not enabled or not old_results:
        return 0
    hist_path = get_history_path(path)
    ts_now = time.time() if now is None else float(now)
    host_key = _norm_host_key(host_name, host_addr)

    with _LOCK:
        _ensure_loaded_locked(hist_path, retention_days=retention_days, max_entries=max_entries, now=ts_now)
        meta_cache = _TASK_META_CACHE.get(host_key, {})
        new_or_updated = []

        for raw in old_results:
            name = (raw.get("name") or "").strip()
            if not name:
                continue
            proj_url = (raw.get("project_url") or "").strip()
            t_key = (proj_url.rstrip("/"), name)
            entry_id = _make_entry_id(host_key, proj_url, name)
            status, status_label = _classify_old_result_status(raw)

            merged_task = dict(raw)
            existing_idx = _INDEX_BY_ID.get(entry_id)
            sources = []
            if existing_idx is not None:
                sources.append(_ENTRIES[existing_idx])
            cached = meta_cache.get(t_key)
            if cached:
                sources.append(cached)

            for src in sources:
                if _is_better_project_label(src.get("project"), merged_task.get("project"), proj_url):
                    merged_task["project"] = src["project"]
                if src.get("ver_str") and not merged_task.get("ver_str"):
                    merged_task["ver_str"] = src["ver_str"]
                if src.get("app") and (not merged_task.get("app") or merged_task.get("app") == "Unknown"):
                    merged_task["app"] = src["app"]
                if src.get("app_display") and (
                    not merged_task.get("app_display")
                    or (src.get("ver_str") and src["ver_str"] not in (merged_task.get("app_display") or ""))
                ):
                    merged_task["app_display"] = src["app_display"]
                for fld in ("plan_class", "wu_name", "resources", "resources_short"):
                    if src.get(fld) and not merged_task.get(fld):
                        merged_task[fld] = src[fld]

            rec = _build_record(host_name, host_addr, merged_task, status, status_label, now=ts_now)
            if existing_idx is None:
                _INDEX_BY_ID[entry_id] = len(_ENTRIES)
                _ENTRIES.append(rec)
                new_or_updated.append(rec)
            else:
                old = _ENTRIES[existing_idx]
                if rec["elapsed_sec"] <= 0.0 and old["elapsed_sec"] > 0.0:
                    rec["elapsed_sec"] = old["elapsed_sec"]
                if rec["cpu_sec"] <= 0.0 and old["cpu_sec"] > 0.0:
                    rec["cpu_sec"] = old["cpu_sec"]
                if to_float(raw.get("completed_ts"), 0.0) <= 0.0 and old["completed_ts"] > 0.0:
                    rec["completed_ts"] = old["completed_ts"]

                changed = (
                    old["status"] != rec["status"]
                    or old["status_label"] != rec["status_label"]
                    or old["exit_status"] != rec["exit_status"]
                    or abs(rec["elapsed_sec"] - old["elapsed_sec"]) > 1.0
                    or abs(rec["cpu_sec"] - old["cpu_sec"]) > 1.0
                    or (to_float(raw.get("completed_ts"), 0.0) > 0.0 and abs(rec["completed_ts"] - old["completed_ts"]) > 5.0)
                )
                if changed:
                    _ENTRIES[existing_idx] = rec
                    new_or_updated.append(rec)

        _flush_new_records_locked(hist_path, new_or_updated, retention_days, max_entries, ts_now)
        return len(new_or_updated)


def record_fleet_tasks(
    fleet_tasks,
    enabled=True,
    retention_days=DEFAULT_RETENTION_DAYS,
    max_entries=DEFAULT_MAX_ENTRIES,
    path=None,
    now=None,
):
    """Group annotated All-Computers fleet tasks by host and record completions per host."""
    if not enabled or not fleet_tasks:
        return 0
    grouped = {}
    for t in fleet_tasks:
        h_name = t.get("host_name") or t.get("host_addr") or "Localhost"
        h_addr = t.get("host_addr")
        grouped.setdefault((h_name, h_addr), []).append(t)
    total = 0
    for (h_name, h_addr), items in grouped.items():
        total += record_poll(
            h_name,
            h_addr,
            items,
            enabled=enabled,
            retention_days=retention_days,
            max_entries=max_entries,
            path=path,
            now=now,
        )
    return total


def get_history(
    retention_days=DEFAULT_RETENTION_DAYS,
    max_entries=DEFAULT_MAX_ENTRIES,
    path=None,
    now=None,
):
    """Return a copy of all retained local task history records."""
    hist_path = get_history_path(path)
    with _LOCK:
        _ensure_loaded_locked(hist_path, retention_days=retention_days, max_entries=max_entries, now=now)
        return [dict(r) for r in _ENTRIES]


def clear_history(host_name=None, path=None):
    """Clear all history entries (or only those matching host_name) and persist atomically."""
    hist_path = get_history_path(path)
    target = (host_name or "").strip().lower()
    with _LOCK:
        _ensure_loaded_locked(hist_path)
        before = len(_ENTRIES)
        if target and target != "all":
            _ENTRIES[:] = [r for r in _ENTRIES if r["host_name"].lower() != target]
        else:
            _ENTRIES.clear()
        _rebuild_index_locked()
        removed = before - len(_ENTRIES)
        from core import demo_data
        if demo_data.is_demo_mode():
            return removed
        try:
            _write_compacted_locked(hist_path)
        except OSError:
            pass
        return removed


def next_history_sort(cur_key, cur_desc, clicked_key):
    col = (clicked_key or "completed").strip().lower()
    if col not in HISTORY_SORT_MODES:
        return "completed", True
    if col == cur_key:
        return col, not bool(cur_desc)
    return col, bool(HISTORY_SORT_DEFAULT_DESC.get(col, False))


def filter_and_sort_history(
    entries,
    host_filter="all",
    status_filter="all",
    query="",
    sort_key="completed",
    sort_desc=True,
):
    """Filter history entries by host, status, and text query, then sort."""
    out = list(entries or [])
    hf = (host_filter or "all").strip()
    if hf and hf.lower() != "all":
        hf_low = hf.lower()
        out = [
            r for r in out
            if r.get("host_name", "").lower() == hf_low or r.get("host_addr", "").lower() == hf_low
        ]

    sf = (status_filter or "all").strip().lower()
    if sf in HISTORY_STATUS_FILTERS and sf != "all":
        out = [r for r in out if r.get("status") == sf]

    q = (query or "").strip().lower()
    if q:
        filtered = []
        for r in out:
            hay = (
                f"{r.get('host_name', '')} {r.get('host_addr', '')} "
                f"{r.get('project', '')} {r.get('app', '')} {r.get('app_display', '')} "
                f"{r.get('name', '')} {r.get('status_label', '')} {r.get('resources', '')}"
            ).lower()
            if q in hay:
                filtered.append(r)
        out = filtered

    sk = (sort_key or "completed").strip().lower()
    rev = bool(sort_desc)
    if sk == "host":
        out.sort(key=lambda r: (r.get("host_name", "").lower(), r.get("completed_ts", 0.0)), reverse=rev)
    elif sk == "project":
        out.sort(key=lambda r: (r.get("project", "").lower(), r.get("completed_ts", 0.0)), reverse=rev)
    elif sk == "app":
        out.sort(key=lambda r: (r.get("app_display", "").lower(), r.get("completed_ts", 0.0)), reverse=rev)
    elif sk == "name":
        out.sort(key=lambda r: r.get("name", "").lower(), reverse=rev)
    elif sk == "status":
        out.sort(key=lambda r: (r.get("status", ""), r.get("completed_ts", 0.0)), reverse=rev)
    elif sk == "elapsed":
        out.sort(key=lambda r: float(r.get("elapsed_sec") or 0.0), reverse=rev)
    elif sk == "cpu":
        out.sort(key=lambda r: float(r.get("cpu_sec") or 0.0), reverse=rev)
    else:
        out.sort(key=lambda r: float(r.get("completed_ts") or 0.0), reverse=rev)
    return out


def summarize_history(entries, now=None):
    """Compute overall, today (local day), and 7-day completion/error/abort summaries."""
    ts_now = time.time() if now is None else float(now)
    dt_now = datetime.datetime.fromtimestamp(ts_now)
    today_start = dt_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    week_start = ts_now - (7 * 86400.0)

    total = len(entries or [])
    completed = errors = aborted = 0
    today_completed = today_errors = today_aborted = 0
    week_completed = week_errors = week_aborted = 0
    total_elapsed = 0.0
    total_cpu = 0.0

    for r in (entries or []):
        st = r.get("status", "completed")
        cts = to_float(r.get("completed_ts"), 0.0)
        total_elapsed += to_float(r.get("elapsed_sec"), 0.0)
        total_cpu += to_float(r.get("cpu_sec"), 0.0)

        if st == "error":
            errors += 1
        elif st == "aborted":
            aborted += 1
        else:
            completed += 1

        if cts >= today_start:
            if st == "error":
                today_errors += 1
            elif st == "aborted":
                today_aborted += 1
            else:
                today_completed += 1

        if cts >= week_start:
            if st == "error":
                week_errors += 1
            elif st == "aborted":
                week_aborted += 1
            else:
                week_completed += 1

    return {
        "total": total,
        "completed": completed,
        "errors": errors,
        "aborted": aborted,
        "today_completed": today_completed,
        "today_errors": today_errors,
        "today_aborted": today_aborted,
        "week_completed": week_completed,
        "week_errors": week_errors,
        "week_aborted": week_aborted,
        "total_elapsed_sec": total_elapsed,
        "total_cpu_sec": total_cpu,
        "avg_elapsed_sec": (total_elapsed / total) if total > 0 else 0.0,
    }


def export_history_csv(entries, path):
    """Export history entries to a UTF-8 CSV file."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
        writer.writeheader()
        for r in (entries or []):
            writer.writerow({
                "completed_iso": fmt_completed_full(r.get("completed_ts")),
                "host_name": r.get("host_name", ""),
                "host_addr": r.get("host_addr", ""),
                "project": r.get("project", ""),
                "app_display": r.get("app_display", r.get("app", "")),
                "name": r.get("name", ""),
                "status": r.get("status", ""),
                "status_label": r.get("status_label", ""),
                "exit_status": r.get("exit_status", 0),
                "elapsed_sec": r.get("elapsed_sec", 0.0),
                "elapsed": fmt_seconds(r.get("elapsed_sec", 0.0)),
                "cpu_sec": r.get("cpu_sec", 0.0),
                "cpu": fmt_seconds(r.get("cpu_sec", 0.0)),
                "resources": r.get("resources", ""),
                "plan_class": r.get("plan_class", ""),
                "project_url": r.get("project_url", ""),
            })
    return len(entries or [])


def export_history_json(entries, path):
    """Export history entries to a UTF-8 JSON file."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    out = []
    for r in (entries or []):
        item = dict(r)
        item["completed_iso"] = fmt_completed_full(r.get("completed_ts"))
        item["elapsed"] = fmt_seconds(r.get("elapsed_sec", 0.0))
        item["cpu"] = fmt_seconds(r.get("cpu_sec", 0.0))
        out.append(item)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    return len(out)
