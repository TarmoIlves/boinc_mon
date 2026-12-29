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
from core import boinc_rpc, config_manager, fleet_poller, task_history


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

    def test_get_old_results_xml_parsing_and_name_resolution(self):
        state_xml = """<boinc_gui_rpc_reply>
<client_state>
  <project>
    <master_url>https://sech.me/boinc/Amicable/</master_url>
    <project_name>Amicable Numbers</project_name>
  </project>
  <app>
    <name>amicable_10_21</name>
    <user_friendly_name>Amicable Numbers up to 10^21</user_friendly_name>
  </app>
</client_state>
</boinc_gui_rpc_reply>"""
        old_xml = """<boinc_gui_rpc_reply>
<old_results>
  <old_result>
    <project_url>https://sech.me/boinc/Amicable/</project_url>
    <result_name>amicable_10_21_999_0</result_name>
    <app_name>amicable_10_21</app_name>
    <exit_status>0</exit_status>
    <elapsed_time>42.5</elapsed_time>
    <cpu_time>4.2</cpu_time>
    <completed_time>1735250100.0</completed_time>
    <create_time>1735250105.0</create_time>
  </old_result>
  <old_result>
    <project_url>https://einsteinathome.org/</project_url>
    <result_name>LATeah0099_1</result_name>
    <app_name>hsgamma_FGRPB1G</app_name>
    <exit_status>195</exit_status>
    <elapsed_time>18.0</elapsed_time>
    <cpu_time>1.5</cpu_time>
    <completed_time>0</completed_time>
    <create_time>1735250200.0</create_time>
  </old_result>
</old_results>
</boinc_gui_rpc_reply>"""

        def fake_rpc(_host_cfg, _cwd, req_xml, timeout=4.0):
            if req_xml == "<get_state/>":
                return state_xml
            if req_xml == "<get_old_results/>":
                return old_xml
            return ""

        with patch("core.boinc_prefs._rpc_call", side_effect=fake_rpc):
            _tasks, projects, err = boinc_rpc.get_state_bundle(host="10.0.0.55")
            self.assertIsNone(err)
            old = boinc_rpc.get_old_results(host="10.0.0.55", projects=projects)

        self.assertEqual(len(old), 2)
        self.assertEqual(old[0]["project"], "Amicable Numbers")
        self.assertEqual(old[0]["app"], "Amicable Numbers up to 10^21")
        self.assertAlmostEqual(old[0]["elapsed_sec"], 42.5)
        self.assertAlmostEqual(old[0]["cpu_sec"], 4.2)
        self.assertEqual(old[0]["exit_status"], 0)
        self.assertEqual(old[1]["project"], "Einstein@Home")
        self.assertEqual(old[1]["exit_status"], 195)
        self.assertAlmostEqual(old[1]["completed_ts"], 1735250200.0)

        with patch("core.boinc_prefs._rpc_call", return_value="<boinc_gui_rpc_reply><old_results/></boinc_gui_rpc_reply>"):
            self.assertEqual(boinc_rpc.get_old_results(host="10.0.0.55"), [])

    def test_record_old_results_merges_gpu_metadata_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            h_path = os.path.join(tmp, "task_history.jsonl")
            now = 1735250500.0

            # Poll 1: GPU task seen early in execution (30% done)
            gpu_task = self._make_task(
                "gpu_fast_1",
                state_key="running",
                fraction=0.30,
                elapsed_sec=15.0,
                cpu_sec=2.0,
                remaining_sec=240.0,
            )
            self.assertEqual(task_history.record_poll("GPU-Rig", "10.0.0.77", [gpu_task], path=h_path, now=now), 0)

            # Poll 2: task finished + reported rapidly between polls and disappeared
            self.assertEqual(task_history.record_poll("GPU-Rig", "10.0.0.77", [], path=h_path, now=now + 10), 0)

            # BOINC <get_old_results/> reports exact completion metrics without GPU resource/version metadata
            old_res = [{
                "name": "gpu_fast_1",
                "project": "Einstein@Home",
                "project_url": "https://einsteinathome.org/",
                "app": "hsgamma",
                "app_display": "hsgamma",
                "exit_status": 0,
                "elapsed_sec": 48.2,
                "cpu_sec": 5.4,
                "completed_ts": now + 8.0,
            }]
            added = task_history.record_old_results("GPU-Rig", "10.0.0.77", old_res, path=h_path, now=now + 12)
            self.assertEqual(added, 1)

            # Repeat sweep must be idempotent (0 new writes)
            added_again = task_history.record_old_results("GPU-Rig", "10.0.0.77", old_res, path=h_path, now=now + 40)
            self.assertEqual(added_again, 0)

            entries = task_history.get_history(path=h_path, now=now + 45)
            self.assertEqual(len(entries), 1)
            rec = entries[0]
            self.assertEqual(rec["host_name"], "GPU-Rig")
            self.assertEqual(rec["status"], "completed")
            self.assertEqual(rec["status_label"], "Completed")
            self.assertEqual(rec["resources"], "0.5 CPUs + 1 NVIDIA GPU")
            self.assertEqual(rec["plan_class"], "opencl-nvidia")
            self.assertEqual(rec["ver_str"], "1.05")
            self.assertEqual(rec["app_display"], "BRP7 1.05")
            self.assertAlmostEqual(rec["elapsed_sec"], 48.2)
            self.assertAlmostEqual(rec["cpu_sec"], 5.4)

    def test_vanished_uploading_and_fast_gpu_upgrade_on_old_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            h_path = os.path.join(tmp, "task_history.jsonl")
            now = 1735251000.0

            t_upload = self._make_task(
                "wu_uploading",
                state_key="queued",
                state_label="Queued",
                task_state="FILES_UPLOADING",
                fraction=1.0,
                elapsed_sec=180.0,
                cpu_sec=15.0,
                remaining_sec=0.0,
            )
            t_gpu = self._make_task(
                "wu_gpu_mid",
                state_key="running",
                fraction=0.55,
                elapsed_sec=60.0,
                cpu_sec=6.0,
                remaining_sec=90.0,
            )
            self.assertEqual(task_history.record_poll("GPU-Rig", "10.0.0.88", [t_upload, t_gpu], path=h_path, now=now), 0)
            # Both vanish after reporting
            self.assertEqual(task_history.record_poll("GPU-Rig", "10.0.0.88", [], path=h_path, now=now + 5), 2)

            # Authoritative old_result reveals wu_gpu_mid actually failed with exit 195
            old_res = [{
                "name": "wu_gpu_mid",
                "project": "Einstein@Home",
                "project_url": "https://einsteinathome.org/",
                "app": "BRP7",
                "app_display": "BRP7",
                "exit_status": 195,
                "elapsed_sec": 64.0,
                "cpu_sec": 6.5,
                "completed_ts": now + 3.0,
            }]
            self.assertEqual(task_history.record_old_results("GPU-Rig", "10.0.0.88", old_res, path=h_path, now=now + 6), 1)
            entries = {r["name"]: r for r in task_history.get_history(path=h_path, now=now + 10)}
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries["wu_uploading"]["status"], "completed")
            self.assertEqual(entries["wu_gpu_mid"]["status"], "error")
            self.assertEqual(entries["wu_gpu_mid"]["status_label"], "Error (195)")
            self.assertEqual(entries["wu_gpu_mid"]["exit_status"], 195)

    def test_poll_fleet_history_captures_all_hosts_and_gpu_rigs(self):
        with tempfile.TemporaryDirectory() as tmp:
            h_path = os.path.join(tmp, "task_history.jsonl")
            now = time.time()
            hosts = [
                {"name": "Workstation", "host": None, "passwd": None},
                {"name": "GPU-Rig-1", "host": "10.0.0.20", "passwd": "secret"},
                {"name": "Offline-Rig", "host": "10.0.0.99", "passwd": "secret"},
            ]

            def fake_state_bundle(cwd=None, host=None, passwd=None, custom_prefixes=None):
                if host == "10.0.0.99":
                    return None, [], "Error: timed out"
                if host == "10.0.0.20":
                    return [], [{"name": "Amicable Numbers", "url": "https://sech.me/boinc/Amicable/"}], None
                t_cpu = self._make_task(
                    "cpu_done_1",
                    state_key="ready_to_report",
                    state_label="Ready to Report",
                    task_state="FILES_UPLOADED",
                    completed_ts=now - 20,
                    project="MilkyWay",
                    project_url="https://milkyway.cs.rpi.edu/milkyway/",
                )
                return [t_cpu], [{"name": "MilkyWay", "url": "https://milkyway.cs.rpi.edu/milkyway/"}], None

            def fake_old_results(cwd=None, host=None, passwd=None, projects=None, custom_prefixes=None):
                if host == "10.0.0.20":
                    return [{
                        "name": "amicable_gpu_wu_42",
                        "project": "Amicable Numbers",
                        "project_url": "https://sech.me/boinc/Amicable/",
                        "app": "Amicable Numbers",
                        "app_display": "Amicable Numbers",
                        "exit_status": 0,
                        "elapsed_sec": 35.0,
                        "cpu_sec": 3.0,
                        "completed_ts": now - 15,
                    }]
                return []

            with (
                patch.object(boinc_rpc, "get_state_bundle", side_effect=fake_state_bundle),
                patch.object(boinc_rpc, "get_old_results", side_effect=fake_old_results),
            ):
                total = fleet_poller.poll_fleet_history(hosts, path=h_path)

            self.assertEqual(total, 2)
            entries = task_history.get_history(path=h_path, now=now)
            host_names = {e["host_name"] for e in entries}
            self.assertEqual(host_names, {"Workstation", "GPU-Rig-1"})
            self.assertIn("amicable_gpu_wu_42", {e["name"] for e in entries})


if __name__ == "__main__":
    unittest.main()
