"""Zero-dependency Automation, Rules & Alerts engine for BOINC Monitor.

Evaluates user-defined rules on BOINC / telemetry poll cycles with hysteresis
and per-target cooldowns so rules never flap or spam RPC actions.
"""

import datetime
import threading
import time
import uuid

from core import boinc_actions
from core.boinc_rpc import to_float

CONDITION_SPECS = {
    "gpu_temp_high": {
        "label": "GPU Temp ≥",
        "unit": "°C",
        "default": 88.0,
        "min": 40.0,
        "max": 115.0,
        "step": 1.0,
        "needs_threshold": True,
    },
    "cpu_temp_high": {
        "label": "CPU Temp ≥",
        "unit": "°C",
        "default": 85.0,
        "min": 40.0,
        "max": 115.0,
        "step": 1.0,
        "needs_threshold": True,
    },
    "task_stalled": {
        "label": "Stalled Task ≥",
        "unit": "min",
        "default": 20.0,
        "min": 1.0,
        "max": 720.0,
        "step": 5.0,
        "needs_threshold": True,
    },
    "deadline_near": {
        "label": "Task Deadline ≤",
        "unit": "h",
        "default": 3.0,
        "min": 0.5,
        "max": 168.0,
        "step": 0.5,
        "needs_threshold": True,
    },
    "error_tasks": {
        "label": "Error Tasks ≥",
        "unit": "tasks",
        "default": 2.0,
        "min": 1.0,
        "max": 100.0,
        "step": 1.0,
        "needs_threshold": True,
    },
    "host_offline": {
        "label": "Host Offline",
        "unit": "",
        "default": 0.0,
        "min": 0.0,
        "max": 0.0,
        "step": 1.0,
        "needs_threshold": False,
    },
}

CONDITION_KEYS = tuple(CONDITION_SPECS.keys())

ACTION_SPECS = {
    "notify": {"label": "Notify & Log Only"},
    "snooze_gpu": {"label": "Snooze GPU (1h)"},
    "snooze_cpu": {"label": "Snooze CPU (1h)"},
    "suspend_gpu": {"label": "Suspend GPU (Never)"},
    "suspend_cpu": {"label": "Suspend CPU (Never)"},
    "suspend_task": {"label": "Suspend Offending Task"},
}

ACTION_KEYS = tuple(ACTION_SPECS.keys())

RULE_PRESETS = (
    {
        "name": "GPU Overheat Snooze",
        "condition": "gpu_temp_high",
        "threshold": 88.0,
        "action": "snooze_gpu",
        "cooldown_min": 60,
        "host": "all",
    },
    {
        "name": "CPU Thermal Guard",
        "condition": "cpu_temp_high",
        "threshold": 85.0,
        "action": "snooze_cpu",
        "cooldown_min": 60,
        "host": "all",
    },
    {
        "name": "Stalled Task Watcher",
        "condition": "task_stalled",
        "threshold": 20.0,
        "action": "notify",
        "cooldown_min": 30,
        "host": "all",
    },
    {
        "name": "Stalled Task Auto-Suspend",
        "condition": "task_stalled",
        "threshold": 30.0,
        "action": "suspend_task",
        "cooldown_min": 60,
        "host": "all",
    },
    {
        "name": "Urgent Deadline Alert",
        "condition": "deadline_near",
        "threshold": 3.0,
        "action": "notify",
        "cooldown_min": 60,
        "host": "all",
    },
    {
        "name": "Repeated Error Alert",
        "condition": "error_tasks",
        "threshold": 2.0,
        "action": "notify",
        "cooldown_min": 30,
        "host": "all",
    },
    {
        "name": "Host Offline Alert",
        "condition": "host_offline",
        "threshold": 0.0,
        "action": "notify",
        "cooldown_min": 15,
        "host": "all",
    },
)

TEMP_HYSTERESIS_C = 3.0
MAX_ACTIVITY_LOG = 200
_MIN_COOLDOWN_MIN = 1
_MAX_COOLDOWN_MIN = 1440


def make_rule(
    name,
    condition="gpu_temp_high",
    threshold=None,
    action="notify",
    host="all",
    cooldown_min=30,
    enabled=True,
    rule_id=None,
):
    """Create a validated, normalized rule dict ready for config.json."""
    cond = condition if condition in CONDITION_SPECS else "gpu_temp_high"
    spec = CONDITION_SPECS[cond]
    act = action if action in ACTION_SPECS else "notify"

    if spec["needs_threshold"]:
        raw_t = spec["default"] if threshold is None else to_float(threshold, spec["default"])
        thr = max(spec["min"], min(spec["max"], raw_t))
        thr = round(thr, 1)
    else:
        thr = 0.0

    try:
        cd = int(round(float(cooldown_min)))
    except (TypeError, ValueError):
        cd = 30
    cd = max(_MIN_COOLDOWN_MIN, min(_MAX_COOLDOWN_MIN, cd))

    clean_name = (name or "").strip() or f"{spec['label']} Rule"
    clean_host = (host or "all").strip() or "all"
    rid = (rule_id or "").strip() or f"rule_{uuid.uuid4().hex[:8]}"

    return {
        "id": rid,
        "name": clean_name,
        "enabled": bool(enabled),
        "host": clean_host,
        "condition": cond,
        "threshold": thr,
        "action": act,
        "cooldown_min": cd,
    }


def normalize_rules(raw_rules):
    """Sanitize a list of raw rule dicts loaded from config.json."""
    out = []
    seen_ids = set()
    for item in (raw_rules or []):
        if not isinstance(item, dict):
            continue
        r = make_rule(
            name=item.get("name"),
            condition=item.get("condition"),
            threshold=item.get("threshold"),
            action=item.get("action"),
            host=item.get("host", "all"),
            cooldown_min=item.get("cooldown_min", 30),
            enabled=item.get("enabled", True),
            rule_id=item.get("id"),
        )
        while r["id"] in seen_ids:
            r["id"] = f"rule_{uuid.uuid4().hex[:8]}"
        seen_ids.add(r["id"])
        out.append(r)
    return out


def format_condition_text(rule):
    cond = rule.get("condition", "")
    spec = CONDITION_SPECS.get(cond)
    if not spec:
        return cond
    if not spec["needs_threshold"]:
        return spec["label"]
    val = to_float(rule.get("threshold"), spec["default"])
    v_str = f"{int(val)}" if val == int(val) else f"{val:.1f}"
    unit = spec["unit"]
    return f"{spec['label']} {v_str}{unit}" if unit == "°C" else f"{spec['label']} {v_str} {unit}"


def format_rule_summary(rule):
    """Format a concise human-readable summary for GTK 4 and TUI lists."""
    cond_txt = format_condition_text(rule)
    act_lbl = ACTION_SPECS.get(rule.get("action", "notify"), {}).get("label", "Notify")
    h_txt = "All Hosts" if (rule.get("host") or "all").lower() == "all" else rule["host"]
    cd = int(rule.get("cooldown_min") or 30)
    return f"IF {cond_txt}  →  {act_lbl}  [{h_txt}, {cd}m cd]"


def _rule_matches_host(rule, host_name, host_addr):
    target = (rule.get("host") or "all").strip().lower()
    if not target or target == "all":
        return True
    return target in {
        (host_name or "").strip().lower(),
        (host_addr or "localhost").strip().lower(),
    }


def _default_execute_action(action, host_cfg, data_dir, target_task=None):
    """Execute a safe BOINC RPC action for a triggered rule; return (ok, detail_msg)."""
    if action == "notify":
        return True, "Alert logged"
    h_addr = host_cfg.get("host") if isinstance(host_cfg, dict) else None
    h_pass = host_cfg.get("passwd") if isinstance(host_cfg, dict) else None

    if action == "snooze_cpu":
        return boinc_actions.snooze_cpu(cwd=data_dir, host=h_addr, passwd=h_pass)
    if action == "snooze_gpu":
        return boinc_actions.snooze_gpu(cwd=data_dir, host=h_addr, passwd=h_pass)
    if action == "suspend_cpu":
        return boinc_actions.set_run_mode("never", cwd=data_dir, host=h_addr, passwd=h_pass)
    if action == "suspend_gpu":
        return boinc_actions.set_gpu_mode("never", cwd=data_dir, host=h_addr, passwd=h_pass)
    if action == "suspend_task":
        if isinstance(target_task, dict) and target_task.get("project_url") and target_task.get("name"):
            return boinc_actions.task_action(
                target_task["project_url"],
                target_task["name"],
                "suspend",
                cwd=data_dir,
                host=h_addr,
                passwd=h_pass,
            )
        return True, "Alert logged (no specific task target)"
    return False, f"Unknown action: {action}"


class RulesEngine:
    """Stateful, thread-safe rule evaluator with progress tracking, hysteresis & cooldowns."""

    def __init__(self, action_executor=None):
        self._lock = threading.Lock()
        self._action_executor = action_executor or _default_execute_action
        self._progress = {}      # (host_key, project_url, task_name) -> (fraction, last_moved_ts)
        self._tripped = {}       # (rule_id, host_key, target_key) -> bool
        self._last_fired = {}    # (rule_id, host_key, target_key) -> float ts
        self._activity = []      # newest-first list of event dicts

    def get_activity_log(self, limit=None):
        with self._lock:
            items = list(self._activity)
        if limit is not None:
            return items[:max(0, int(limit))]
        return items

    def clear_activity_log(self):
        with self._lock:
            n = len(self._activity)
            self._activity.clear()
            return n

    def reset_state(self):
        with self._lock:
            self._progress.clear()
            self._tripped.clear()
            self._last_fired.clear()

    def _update_task_progress_locked(self, host_key, tasks, ts_now):
        """Track fraction_done movement for currently running tasks on host_key."""
        active_keys = set()
        for t in (tasks or []):
            if t.get("state_key") != "running":
                continue
            t_key = (host_key, (t.get("project_url") or "").strip(), (t.get("name") or "").strip())
            if not t_key[2]:
                continue
            active_keys.add(t_key)
            frac = to_float(t.get("fraction"), 0.0)
            prev = self._progress.get(t_key)
            if prev is None or abs(frac - prev[0]) >= 0.0001:
                self._progress[t_key] = (frac, ts_now)
        # Prune tasks no longer running on this host
        stale = [k for k in self._progress if k[0] == host_key and k not in active_keys]
        for k in stale:
            self._progress.pop(k, None)

    def _check_and_arm_locked(self, state_key, condition_met, cleared_for_rearm, cooldown_sec, ts_now):
        """Hysteresis + cooldown gate. Returns True iff rule should fire now."""
        was_tripped = self._tripped.get(state_key, False)
        if not condition_met:
            if cleared_for_rearm:
                self._tripped[state_key] = False
            return False

        last_ts = self._last_fired.get(state_key)
        if was_tripped:
            # Already tripped — only re-fire once cooldown elapses
            if last_ts is not None and (ts_now - last_ts) < cooldown_sec:
                return False
        else:
            if last_ts is not None and (ts_now - last_ts) < cooldown_sec:
                self._tripped[state_key] = True
                return False

        self._tripped[state_key] = True
        self._last_fired[state_key] = ts_now
        return True

    def _evaluate_rule_candidates_locked(self, rule, host_key, host_name, tasks, hw, online, error_msg, ts_now):
        """Return list of (target_key, detail_str, target_task_or_none) that should fire now."""
        cond = rule["condition"]
        thr = to_float(rule.get("threshold"), 0.0)
        cd_sec = max(60.0, float(rule.get("cooldown_min", 30)) * 60.0)
        rid = rule["id"]
        fired = []

        if cond == "host_offline":
            s_key = (rid, host_key, "host")
            met = not bool(online)
            if self._check_and_arm_locked(s_key, met, not met, cd_sec, ts_now):
                detail = f"{host_name} offline" + (f" ({error_msg})" if error_msg else "")
                fired.append(("host", detail, None))
            return fired

        if cond == "cpu_temp_high":
            if isinstance(hw, dict) and hw.get("cpu_temp") is not None:
                temp = float(hw["cpu_temp"])
                s_key = (rid, host_key, "cpu_temp")
                met = temp >= thr
                rearm = temp <= (thr - TEMP_HYSTERESIS_C)
                if self._check_and_arm_locked(s_key, met, rearm, cd_sec, ts_now):
                    fired.append(("cpu_temp", f"CPU temp {temp:.1f}°C ≥ {thr:.0f}°C", None))
            return fired

        if cond == "gpu_temp_high":
            if isinstance(hw, dict):
                for g_idx, g in enumerate(hw.get("gpus") or []):
                    if g.get("temp") is None:
                        continue
                    temp = float(g["temp"])
                    t_id = f"gpu_{g_idx}"
                    s_key = (rid, host_key, t_id)
                    met = temp >= thr
                    rearm = temp <= (thr - TEMP_HYSTERESIS_C)
                    if self._check_and_arm_locked(s_key, met, rearm, cd_sec, ts_now):
                        g_lbl = g.get("name") or f"GPU {g_idx}"
                        fired.append((t_id, f"{g_lbl} temp {temp:.1f}°C ≥ {thr:.0f}°C", None))
            return fired

        if not online or tasks is None:
            return fired

        if cond == "task_stalled":
            stall_sec = max(60.0, thr * 60.0)
            active_targets = set()
            for t in tasks:
                if t.get("state_key") != "running":
                    continue
                p_url = (t.get("project_url") or "").strip()
                t_name = (t.get("name") or "").strip()
                if not t_name:
                    continue
                p_key = (host_key, p_url, t_name)
                prog = self._progress.get(p_key)
                if prog is None:
                    continue
                idle_sec = ts_now - prog[1]
                t_id = f"stall:{p_url}|{t_name}"
                active_targets.add(t_id)
                s_key = (rid, host_key, t_id)
                met = idle_sec >= stall_sec
                if self._check_and_arm_locked(s_key, met, not met, cd_sec, ts_now):
                    mins = int(idle_sec // 60)
                    pct = prog[0] * 100.0
                    fired.append((t_id, f"Task '{t_name[:28]}' stalled at {pct:.1f}% for {mins}m", t))
            # Clear tripped state for tasks that finished or moved
            for k in list(self._tripped.keys()):
                if k[0] == rid and k[1] == host_key and k[2] not in active_targets:
                    self._tripped.pop(k, None)
            return fired

        if cond == "deadline_near":
            lim_sec = max(60.0, thr * 3600.0)
            active_targets = set()
            for t in tasks:
                if t.get("state_key") in ("ready_to_report", "error"):
                    continue
                dl = to_float(t.get("deadline_ts"), 0.0)
                if dl <= 0:
                    continue
                left = dl - ts_now
                t_name = (t.get("name") or "").strip()
                p_url = (t.get("project_url") or "").strip()
                t_id = f"due:{p_url}|{t_name}"
                active_targets.add(t_id)
                s_key = (rid, host_key, t_id)
                met = left <= lim_sec
                if self._check_and_arm_locked(s_key, met, not met, cd_sec, ts_now):
                    if left <= 0:
                        rem_txt = "overdue"
                    else:
                        rem_txt = f"{left / 3600.0:.1f}h left"
                    fired.append((t_id, f"Task '{t_name[:28]}' deadline {rem_txt}", t))
            for k in list(self._tripped.keys()):
                if k[0] == rid and k[1] == host_key and k[2] not in active_targets:
                    self._tripped.pop(k, None)
            return fired

        if cond == "error_tasks":
            err_tasks = [t for t in tasks if t.get("state_key") == "error"]
            cnt = len(err_tasks)
            s_key = (rid, host_key, "err_cnt")
            met = cnt >= int(max(1, round(thr)))
            if self._check_and_arm_locked(s_key, met, not met, cd_sec, ts_now):
                first_t = err_tasks[0] if err_tasks else None
                fired.append(("err_cnt", f"{cnt} failed/error task(s) detected", first_t))
            return fired

        return fired

    def evaluate_host(
        self,
        rules,
        enabled,
        host_cfg,
        tasks=None,
        hw=None,
        online=True,
        error_msg=None,
        data_dir=None,
        execute_actions=True,
        now=None,
    ):
        """Evaluate all enabled rules for one host and optionally execute actions.

        Returns list of triggered activity event dicts from this cycle.
        """
        if not enabled or not rules:
            return []
        norm_rules = normalize_rules(rules)
        h_cfg = host_cfg if isinstance(host_cfg, dict) else {"name": "Localhost", "host": None}
        host_name = (h_cfg.get("name") or h_cfg.get("host") or "Localhost").strip()
        host_addr = h_cfg.get("host")
        host_key = (host_addr or host_name or "localhost").strip().lower()
        ts_now = time.time() if now is None else float(now)

        pending = []
        with self._lock:
            if online and tasks is not None:
                self._update_task_progress_locked(host_key, tasks, ts_now)
            for rule in norm_rules:
                if not rule.get("enabled", True):
                    continue
                if not _rule_matches_host(rule, host_name, host_addr):
                    continue
                matches = self._evaluate_rule_candidates_locked(
                    rule, host_key, host_name, tasks, hw, online, error_msg, ts_now
                )
                for _t_id, detail, target_task in matches:
                    pending.append((rule, detail, target_task))

        events = []
        time_str = datetime.datetime.fromtimestamp(ts_now).strftime("%H:%M:%S")
        for rule, detail, target_task in pending:
            act = rule["action"]
            act_lbl = ACTION_SPECS.get(act, {}).get("label", act)
            if execute_actions:
                try:
                    ok, res_msg = self._action_executor(act, h_cfg, data_dir, target_task)
                except Exception as exc:
                    ok, res_msg = False, str(exc)
            else:
                ok, res_msg = True, "Dry-run"

            ev = {
                "ts": ts_now,
                "time": time_str,
                "rule_id": rule["id"],
                "rule_name": rule["name"],
                "host_name": host_name,
                "condition": rule["condition"],
                "detail": detail,
                "action": act,
                "action_label": act_lbl,
                "ok": bool(ok),
                "result": str(res_msg or ("OK" if ok else "Failed")),
            }
            events.append(ev)

        if events:
            with self._lock:
                for ev in events:
                    self._activity.insert(0, ev)
                if len(self._activity) > MAX_ACTIVITY_LOG:
                    del self._activity[MAX_ACTIVITY_LOG:]
        return events
