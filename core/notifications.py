"""Pure-stdlib stateful tracker for newly arriving BOINC notices and task errors."""


class NotificationTracker:
    """Detect new project notices and newly failing tasks per host without startup spam."""

    def __init__(self):
        self._error_tasks = {}
        self._notice_seq = {}

    def reset_host(self, host_key):
        key = host_key or "localhost"
        self._error_tasks.pop(key, None)
        self._notice_seq.pop(key, None)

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
