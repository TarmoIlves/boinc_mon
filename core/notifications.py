"""Pure-stdlib stateful tracker for BOINC notices, task errors, temperatures, and offline hosts."""

import time


class NotificationTracker:
    """Detect new notices, task errors, host drops, and high temps without spam."""

    def __init__(self):
        self._error_tasks = {}
        self._notice_seq = {}
        self._host_online = {}
        # (host_key, sensor_id) -> {"hot": bool, "last_alert": float}
        self._temp_state = {}

    def reset_host(self, host_key):
        key = host_key or "localhost"
        self._error_tasks.pop(key, None)
        self._notice_seq.pop(key, None)
        self._host_online.pop(key, None)
        for k in [sk for sk in self._temp_state if sk[0] == key]:
            self._temp_state.pop(k, None)

    def check_tasks(self, host_key, host_name, tasks):
        """Return (title, body) if new error tasks appeared since the previous poll, else None."""
        key = host_key or "localhost"
        cur_errors = {
            t.get("name", "")
            for t in (tasks or [])
            if t.get("state_key") == "error" and t.get("name")
        }
        if key not in self._error_tasks:
            self._error_tasks[key] = cur_errors
            return None

        new_errs = sorted(cur_errors - self._error_tasks[key])
        self._error_tasks[key] = cur_errors
        if not new_errs:
            return None

        label = host_name or key
        if len(new_errs) == 1:
            return (f"BOINC Task Error — {label}", f"Task failed: {new_errs[0]}")
        preview = ", ".join(new_errs[:2])
        more = f" (+{len(new_errs) - 2} more)" if len(new_errs) > 2 else ""
        return (f"BOINC Task Errors ({len(new_errs)}) — {label}", f"Failed: {preview}{more}")

    def check_notices(self, host_key, host_name, notices):
        """Return (title, body) if newer BOINC notices arrived since the baseline poll, else None."""
        key = host_key or "localhost"
        items = list(notices or [])
        max_seq = max((int(n.get("seq", 0)) for n in items), default=0)
        if key not in self._notice_seq:
            self._notice_seq[key] = max_seq
            return None

        prev_seq = self._notice_seq[key]
        if max_seq <= prev_seq:
            return None

        new_items = [n for n in items if int(n.get("seq", 0)) > prev_seq]
        self._notice_seq[key] = max_seq
        if not new_items:
            return None

        label = host_name or key
        newest = new_items[0]
        if len(new_items) == 1:
            proj = newest.get("project") or "BOINC"
            title_txt = newest.get("title") or newest.get("body") or "New notice"
            return (f"BOINC Notice ({proj}) — {label}", title_txt[:180])
        return (
            f"{len(new_items)} New BOINC Notices — {label}",
            f"{newest.get('project', 'BOINC')}: {(newest.get('title') or '')[:140]}",
        )

    def check_host_online(self, host_key, host_name, online, error_msg=None):
        """Return (title, body) when a host transitions from online to offline."""
        key = host_key or "localhost"
        is_up = bool(online)
        if key not in self._host_online:
            self._host_online[key] = is_up
            return None

        was_up = self._host_online[key]
        self._host_online[key] = is_up
        if was_up and not is_up:
            label = host_name or key
            reason = (error_msg or "BOINC client unreachable").strip()
            return (f"BOINC Host Offline — {label}", reason[:180])
        return None

    def _eval_sensor(self, host_key, sensor_id, temp_c, limit_c, hysteresis, cooldown_sec, now_ts):
        if temp_c is None:
            return False
        try:
            t_val = float(temp_c)
            lim = float(limit_c)
        except (TypeError, ValueError):
            return False

        s_key = (host_key, sensor_id)
        st = self._temp_state.get(s_key, {"hot": False, "last_alert": 0.0})

        if t_val >= lim:
            should_fire = (not st["hot"]) or (
                cooldown_sec > 0 and (now_ts - st["last_alert"]) >= cooldown_sec
            )
            if should_fire:
                self._temp_state[s_key] = {"hot": True, "last_alert": now_ts}
                return True
            self._temp_state[s_key] = st
            return False

        if st["hot"] and t_val <= (lim - max(0.0, float(hysteresis))):
            self._temp_state[s_key] = {"hot": False, "last_alert": st["last_alert"]}
        return False

    def check_temperatures(
        self,
        host_key,
        host_name,
        hw,
        cpu_limit=85.0,
        gpu_limit=90.0,
        hysteresis=3.0,
        cooldown_sec=300.0,
        now=None,
    ):
        """Return (title, body) if CPU or GPU temp exceeds limits (with hysteresis & cooldown)."""
        if not isinstance(hw, dict) or hw.get("ssh_error"):
            return None
        key = host_key or "localhost"
        now_ts = float(time.monotonic() if now is None else now)

        triggered = []
        cpu_t = hw.get("cpu_temp")
        if self._eval_sensor(key, "cpu", cpu_t, cpu_limit, hysteresis, cooldown_sec, now_ts):
            triggered.append(f"CPU: {float(cpu_t):.1f}°C (limit {float(cpu_limit):.0f}°C)")

        for idx, g in enumerate(hw.get("gpus") or []):
            gt = g.get("temp")
            if self._eval_sensor(key, f"gpu_{idx}", gt, gpu_limit, hysteresis, cooldown_sec, now_ts):
                vendor = g.get("vendor") or f"GPU {idx}"
                triggered.append(f"{vendor}: {float(gt):.1f}°C (limit {float(gpu_limit):.0f}°C)")

        if not triggered:
            return None
        label = host_name or key
        return (f"BOINC High Temperature — {label}", ", ".join(triggered))

    def check_fleet_max_temp(
        self,
        host_key,
        host_name,
        max_temp,
        limit=85.0,
        hysteresis=3.0,
        cooldown_sec=300.0,
        now=None,
    ):
        """Return (title, body) if a Fleet row's max_temp exceeds limit (with hysteresis & cooldown)."""
        if max_temp is None:
            return None
        key = host_key or "localhost"
        now_ts = float(time.monotonic() if now is None else now)
        if not self._eval_sensor(key, "fleet_max", max_temp, limit, hysteresis, cooldown_sec, now_ts):
            return None
        label = host_name or key
        return (
            f"BOINC High Temperature — {label}",
            f"Max sensor temp: {float(max_temp):.1f}°C (limit {float(limit):.0f}°C)",
        )
