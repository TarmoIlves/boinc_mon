import csv
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from cli import terminal_box, terminal_theme, terminal_views
from core import config_manager, task_history


class TestTaskHistory(unittest.TestCase):
    def setUp(self):
        task_history.reset_runtime_cache()

    def tearDown(self):
        task_history.reset_runtime_cache()

    def _make_task(
        self,
        name,
        state_key="running",
        state_label="Running",
        task_state="FILES_DOWNLOADED",
        exit_status=0,
        fraction=0.5,
        elapsed_sec=120.0,
        cpu_sec=110.0,
        remaining_sec=120.0,
        completed_ts=0.0,
        project="Einstein@Home",
        project_url="https://einsteinathome.org/",
        app="BRP7",
        ver_str="1.05",
    ):
        return {
            "name": name,
            "wu_name": f"{name}_wu",
            "project": project,
            "project_url": project_url,
            "app": app,
            "ver_str": ver_str,
            "app_display": f"{app} {ver_str}",
            "plan_class": "opencl-nvidia",
            "resources": "0.5 CPUs + 1 NVIDIA GPU",
            "resources_short": "0.5C+1NV",
            "state_key": state_key,
            "state_label": state_label,
            "task_state": task_state,
            "exit_status": exit_status,
            "fraction": fraction,
            "elapsed_sec": elapsed_sec,
            "cpu_sec": cpu_sec,
            "remaining_sec": remaining_sec,
            "completed_ts": completed_ts,
        }

    def test_record_terminal_vanished_dedup_and_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            h_path = os.path.join(tmp, "task_history.jsonl")
            now = 1735250000.0

            # Poll 1: 1 running near completion, 1 ready_to_report, 1 compute error, 1 aborted
            poll1 = [
                self._make_task("wu_running_done", state_key="running", fraction=0.95, elapsed_sec=600.0, remaining_sec=15.0),
                self._make_task("wu_ready", state_key="ready_to_report", state_label="Ready to Report", task_state="FILES_UPLOADED", fraction=1.0, elapsed_sec=300.0, completed_ts=now - 60),
                self._make_task("wu_err", state_key="error", state_label="Compute Error", task_state="COMPUTE_ERROR", exit_status=195, elapsed_sec=45.0, completed_ts=now - 30),
                self._make_task("wu_abrt", state_key="error", state_label="Aborted", task_state="ABORTED", exit_status=-197, elapsed_sec=10.0, completed_ts=now - 10),
            ]
            added1 = task_history.record_poll("Rig1", "10.0.0.10", poll1, path=h_path, now=now)
            self.assertEqual(added1, 3)

            # Poll 2: wu_running_done vanished after reporting; wu_ready still visible -> no dup
            poll2 = [poll1[1]]
            added2 = task_history.record_poll("Rig1", "10.0.0.10", poll2, path=h_path, now=now + 5)
            self.assertEqual(added2, 1)

            if sys.platform != "win32":
                self.assertEqual(stat.S_IMODE(os.stat(h_path).st_mode), 0o600)

            # Reload from disk into clean cache
            task_history.reset_runtime_cache()
            loaded = task_history.get_history(path=h_path, now=now + 10)
            self.assertEqual(len(loaded), 4)
            by_name = {r["name"]: r for r in loaded}
            self.assertEqual(by_name["wu_ready"]["status"], "completed")
            self.assertEqual(by_name["wu_running_done"]["status"], "completed")
            self.assertEqual(by_name["wu_running_done"]["status_label"], "Reported")
            self.assertEqual(by_name["wu_err"]["status"], "error")
            self.assertEqual(by_name["wu_err"]["exit_status"], 195)
            self.assertEqual(by_name["wu_abrt"]["status"], "aborted")

    def test_retention_pruning_filter_sort_summary_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            h_path = os.path.join(tmp, "task_history.jsonl")
            now = time.time()

            # Write old (40d ago), 3d ago, and today entries across 2 hosts
            t_old = self._make_task("wu_expired", state_key="ready_to_report", completed_ts=now - 40 * 86400, elapsed_sec=100.0)
            t_week = self._make_task("wu_week", state_key="ready_to_report", completed_ts=now - 3 * 86400, elapsed_sec=400.0, project="MilkyWay")
            t_today_ok = self._make_task("wu_today_ok", state_key="ready_to_report", completed_ts=now - 120, elapsed_sec=250.0, project="Einstein@Home")
            t_today_err = self._make_task("wu_today_err", state_key="error", task_state="COMPUTE_ERROR", exit_status=1, completed_ts=now - 60, elapsed_sec=30.0, project="SRBase")

            task_history.record_poll("RigA", "10.0.0.1", [t_old, t_today_ok], retention_days=30, path=h_path, now=now)
            task_history.record_poll("RigB", "10.0.0.2", [t_week, t_today_err], retention_days=30, path=h_path, now=now)

            # Force reload so retention pruning drops 40d-old record
            task_history.reset_runtime_cache()
            entries = task_history.get_history(retention_days=30, path=h_path, now=now)
            self.assertEqual(len(entries), 3)
            self.assertNotIn("wu_expired", [e["name"] for e in entries])

            # Summary checks
            s = task_history.summarize_history(entries, now=now)
            self.assertEqual(s["today_completed"], 1)
            self.assertEqual(s["today_errors"], 1)
            self.assertEqual(s["week_completed"], 2)
            self.assertEqual(s["week_errors"], 1)

            # Filtering & sorting
            rig_b = task_history.filter_and_sort_history(entries, host_filter="RigB", sort_key="elapsed", sort_desc=True)
            self.assertEqual([r["name"] for r in rig_b], ["wu_week", "wu_today_err"])

            errs = task_history.filter_and_sort_history(entries, status_filter="error")
            self.assertEqual([r["name"] for r in errs], ["wu_today_err"])

            searched = task_history.filter_and_sort_history(entries, query="milky")
            self.assertEqual([r["name"] for r in searched], ["wu_week"])

            # CSV and JSON export
            csv_path = os.path.join(tmp, "out.csv")
            json_path = os.path.join(tmp, "out.json")
            self.assertEqual(task_history.export_history_csv(entries, csv_path), 3)
            self.assertEqual(task_history.export_history_json(entries, json_path), 3)

            with open(csv_path, "r", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 3)
            self.assertIn("elapsed", rows[0])

            with open(json_path, "r", encoding="utf-8") as f:
                jdata = json.load(f)
            self.assertEqual(len(jdata), 3)
            self.assertIn("completed_iso", jdata[0])

            # Clear only RigB, leaving RigA intact
            removed = task_history.clear_history(host_name="RigB", path=h_path)
            self.assertEqual(removed, 2)
            rem = task_history.get_history(path=h_path, now=now)
            self.assertEqual([r["host_name"] for r in rem], ["RigA"])

    def test_tui_history_tab_box_alignment_narrow_and_wide(self):
        now = time.time()
        hist_entries = [
            {
                "id": "10.0.0.1|https://e|wu_1",
                "host_name": "Workstation",
                "host_addr": "10.0.0.1",
                "project": "Einstein@Home",
                "project_url": "https://e",
                "app": "BRP7",
                "ver_str": "1.05",
                "app_display": "BRP7 1.05",
                "plan_class": "opencl-nvidia",
                "name": "LATeah0042L_12345_0",
                "wu_name": "LATeah0042L_12345",
                "resources": "0.5 CPUs + 1 NVIDIA GPU",
                "resources_short": "0.5C+1NV",
                "status": "completed",
                "status_label": "Completed",
                "exit_status": 0,
                "elapsed_sec": 745.0,
                "cpu_sec": 350.0,
                "completed_ts": now - 120,
            },
            {
                "id": "10.0.0.2|https://m|wu_2",
                "host_name": "Server2",
                "host_addr": "10.0.0.2",
                "project": "MilkyWay",
                "project_url": "https://m",
                "app": "nbody",
                "ver_str": "1.82",
                "app_display": "nbody 1.82",
                "plan_class": "mt",
                "name": "de_nbody_09_123_0",
                "wu_name": "de_nbody_09_123",
                "resources": "4 CPUs",
                "resources_short": "4C",
                "status": "error",
                "status_label": "Error (195)",
                "exit_status": 195,
                "elapsed_sec": 32.0,
                "cpu_sec": 28.0,
                "completed_ts": now - 60,
            },
        ]
        cfg = json.loads(json.dumps(config_manager.DEFAULT_CONFIG))
        active = {"name": "Workstation", "host": "10.0.0.1", "ssh_enabled": False}
        cc = {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"}

        for cols in (80, 130):
            with patch.object(terminal_views, "get_target_box_width", return_value=max(76, cols - 4)):
                out = terminal_views.build_dashboard(
                    all_tasks=[],
                    projects=[],
                    transfers=[],
                    messages=[],
                    hw=None,
                    cc_status=cc,
                    active_host=active,
                    host_idx=0,
                    host_count=2,
                    active_tab=3,
                    cfg=cfg,
                    error=None,
                    selected_row=0,
                    history_entries=hist_entries,
                    history_status_filter="all",
                    history_all_hosts=True,
                )
            lines = out.splitlines()
            widths = {terminal_theme.visible_width(ln) for ln in lines}
            self.assertEqual(len(widths), 1, f"Misaligned TUI box at {cols} cols: {widths}")
            self.assertIn("4: History", out)
            self.assertIn("Today:", out)
            self.assertIn("Error (195)", out)
            if cols >= 120:
                self.assertIn("Workstation", out)
                self.assertIn("Server2", out)


if __name__ == "__main__":
    unittest.main()
