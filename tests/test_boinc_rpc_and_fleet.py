import time
import unittest
from unittest.mock import patch

from core import boinc_rpc, fleet_poller


class TestBoincRpcAndFleet(unittest.TestCase):
    def test_classify_task_state(self):
        self.assertEqual(boinc_rpc._classify_task_state("EXECUTING", "FILES_DOWNLOADED", "yes", "no"), ("suspended", "Suspended"))
        self.assertEqual(boinc_rpc._classify_task_state("SUSPENDED", "FILES_DOWNLOADED", "no", "no"), ("suspended", "Suspended"))
        self.assertEqual(boinc_rpc._classify_task_state("EXECUTING", "FILES_DOWNLOADED", "no", "no"), ("running", "Running"))
        self.assertEqual(boinc_rpc._classify_task_state("UNINITIALIZED", "FILES_UPLOADED", "no", "yes"), ("ready_to_report", "Ready to Report"))
        self.assertEqual(boinc_rpc._classify_task_state("UNINITIALIZED", "COMPUTE_ERROR", "no", "no"), ("error", "Compute Error"))
        self.assertEqual(boinc_rpc._classify_task_state("UNINITIALIZED", "FILES_DOWNLOADED", "no", "no"), ("queued", "Queued"))

    def test_resolve_app_name_priority(self):
        wu_map = {"wu_1": "Mapped App"}
        ver_map = {("https://p.example/", "702"): "Version App"}
        custom = {"custom_wu": "Custom Friendly"}

        self.assertEqual(
            boinc_rpc.resolve_app_name("t1", "custom_wu_99", "702", "https://p.example/", wu_map, ver_map, custom),
            "Custom Friendly",
        )
        self.assertEqual(
            boinc_rpc.resolve_app_name("t1", "wu_1", "702", "https://p.example/", wu_map, ver_map),
            "Mapped App",
        )
        self.assertEqual(
            boinc_rpc.resolve_app_name("t1", "other_wu", "702", "https://p.example/", wu_map, ver_map),
            "Version App",
        )
        self.assertEqual(
            boinc_rpc.resolve_app_name("t1", "ap27_deadbeef01", "", "https://unknown.example/", {}, {}),
            "ap27",
        )
        self.assertEqual(
            boinc_rpc.resolve_app_name("t1", "plainname", "", "https://unknown.example/", {}, {}),
            "Unknown",
        )

    def test_get_projects_xml_parsing(self):
        future_rpc = time.time() + 125
        reply = f"""<boinc_gui_rpc_reply>
<projects>
  <project>
    <project_name>Einstein@Home</project_name>
    <master_url>https://einstein.phys.uwm.edu/</master_url>
    <user_name>tarmo</user_name>
    <team_name>Estonia</team_name>
    <resource_share>150.0</resource_share>
    <suspended_via_gui>0</suspended_via_gui>
    <dont_request_more_work>1</dont_request_more_work>
    <attached_via_acct_mgr>0</attached_via_acct_mgr>
    <user_total_credit>12345.6</user_total_credit>
    <host_total_credit>2345.1</host_total_credit>
    <user_expavg_credit>890.2</user_expavg_credit>
    <host_expavg_credit>310.4</host_expavg_credit>
    <disk_usage>{10 * 1024 * 1024}</disk_usage>
    <njobs_success>42</njobs_success>
    <njobs_error>1</njobs_error>
    <min_rpc_time>{future_rpc:.2f}</min_rpc_time>
  </project>
</projects>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=reply):
            projs = boinc_rpc.get_projects(host="h1")

        self.assertEqual(len(projs), 1)
        p = projs[0]
        self.assertEqual(p["name"], "Einstein@Home")
        self.assertEqual(p["status_key"], "no_new_tasks")
        self.assertEqual(p["status_label"], "No New Tasks")
        self.assertFalse(p["suspended"])
        self.assertTrue(p["no_new_tasks"])
        self.assertEqual(p["user_credit"], "12,345.6")
        self.assertEqual(p["disk_mb"], "10.0 MB")
        self.assertEqual(p["jobs_ok"], "42")
        self.assertNotEqual(p["backoff"], "Ready")

    def test_get_host_info_xml_parsing(self):
        reply = """<boinc_gui_rpc_reply>
<host_info>
  <domain_name>rig01</domain_name>
  <os_name>Linux</os_name>
  <os_version>6.8.0</os_version>
  <p_vendor>AuthenticAMD</p_vendor>
  <p_model>Ryzen 9 7950X</p_model>
  <p_ncpus>32</p_ncpus>
  <p_fpops>7500000000</p_fpops>
  <p_iops>25000000000</p_iops>
  <m_nbytes>68719476736</m_nbytes>
  <m_swap>8589934592</m_swap>
  <d_total>107374182400</d_total>
  <d_free>53687091200</d_free>
</host_info>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=reply):
            info, err = boinc_rpc.get_host_info(host="h1")

        self.assertIsNone(err)
        self.assertEqual(info["domain"], "rig01")
        self.assertEqual(info["ncpus"], "32")
        self.assertEqual(info["fp_mips"], "7,500 MIPS")
        self.assertEqual(info["int_mips"], "25,000 MIPS")
        self.assertEqual(info["ram_gb"], "64.0 GB")
        self.assertEqual(info["swap_gb"], "8.0 GB")
        self.assertEqual(info["disk_gb"], "50.0 / 100.0 GB free")

    def test_get_all_tasks_and_cc_status(self):
        tasks_out = """======== Tasks ========
1) -----------
   name: task_alpha_0
   WU name: task_alpha
   project URL: https://proj.example/
   app version num: 101
   state: FILES_DOWNLOADED
   active_task_state: EXECUTING
   suspended via GUI: no
   ready to report: no
   elapsed task time: 120.0
   current CPU time: 118.0
   checkpoint CPU time: 100.0
   estimated CPU time remaining: 60.0
   fraction done: 0.65
   slot: 3
   PID: 4242
   report deadline: Sun Dec 20 12:00:00 2026
   working set size: 104857600
   swap size: 209715200
"""
        state_out = """======== Applications ========
1) -----------
   name: alpha_app
   user_friendly_name: Alpha Solver
======== Workunits ========
1) -----------
   name: task_alpha
   app name: alpha_app
   project URL: https://proj.example/
   version_num: 101
"""
        cc_out = """======== CPU status ========
   current mode: always
======== GPU status ========
   current mode: auto
======== Network status ========
   current mode: never
"""

        def fake_boinccmd(args, **_kwargs):
            if args == ["--get_tasks"]:
                return tasks_out
            if args == ["--get_state"]:
                return state_out
            if args == ["--get_cc_status"]:
                return cc_out
            return ""

        with patch("core.boinc_rpc.run_boinccmd", side_effect=fake_boinccmd):
            tasks, err = boinc_rpc.get_all_tasks()
            status = boinc_rpc.get_cc_status()

        self.assertIsNone(err)
        self.assertEqual(len(tasks), 1)
        t = tasks[0]
        self.assertEqual(t["app"], "Alpha Solver")
        self.assertEqual(t["state_key"], "running")
        self.assertAlmostEqual(t["fraction"], 0.65)
        self.assertEqual(t["slot"], "3")
        self.assertEqual(t["pid"], "4242")
        self.assertAlmostEqual(t["wss_mb"], 100.0)
        self.assertEqual(status, {"cpu_mode": "always", "gpu_mode": "auto", "network_mode": "never"})

    def test_get_messages_incremental_cache(self):
        host_key = "unit_test_msg_host"
        boinc_rpc._msg_cache.pop(host_key, None)
        boinc_rpc._last_msg_seq.pop(host_key, None)

        out1 = (
            "1: 18-Dec-2026 12:00:00 (low) [] Starting BOINC client\n"
            "2: 18-Dec-2026 12:00:05 (user notification) [Einstein@Home] Work fetched\n"
        )
        out2 = (
            "2: 18-Dec-2026 12:00:05 (user notification) [Einstein@Home] Work fetched\n"
            "3: 18-Dec-2026 12:01:00 (error) [Einstein@Home] Download failed\n"
        )
        with patch("core.boinc_rpc.run_boinccmd", side_effect=[out1, out2]):
            m1_seqs = [m["seq"] for m in boinc_rpc.get_messages(host=host_key, limit=5)]
            m2 = boinc_rpc.get_messages(host=host_key, limit=5)

        self.assertEqual(m1_seqs, [1, 2])
        self.assertEqual([m["seq"] for m in m2], [1, 2, 3])
        self.assertEqual(m2[0]["project"], "BOINC")
        self.assertEqual(m2[2]["priority"], "2")

    def test_poll_fleet_mixed_online_and_offline(self):
        hosts = [
            {"name": "Local", "host": None, "passwd": None, "ssh_enabled": True},
            {"name": "OfflineRig", "host": "10.0.0.99", "passwd": "x", "ssh_enabled": False},
        ]

        def fake_tasks(cwd=None, host=None, passwd=None, custom_prefixes=None):
            if host == "10.0.0.99":
                return None, "Timed out"
            return [
                {"state_key": "running"},
                {"state_key": "queued"},
                {"state_key": "queued"},
            ], None

        fake_snap = {
            "cpu_pct": 45.0,
            "mem_pct": 60.0,
            "cpu_temp": 68.5,
            "gpus": [
                {"temp": 74.0, "power_w": 180.5},
                {"temp": 71.0, "power_w": 170.0},
            ],
        }

        with patch("core.boinc_rpc.get_all_tasks", side_effect=fake_tasks), \
             patch("core.boinc_rpc.get_projects", return_value=[{"rac_raw": 1500.0, "host_credit_raw": 9000.0}]), \
             patch("core.boinc_rpc.get_cc_status", return_value={"cpu_mode": "always", "gpu_mode": "auto", "network_mode": "auto"}), \
             patch("core.sys_info.get_system_snapshot", return_value=fake_snap):
            rows = fleet_poller.poll_fleet(hosts)

        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0]["online"])
        self.assertEqual(rows[0]["running"], 1)
        self.assertEqual(rows[0]["queued"], 2)
        self.assertEqual(rows[0]["max_temp"], 74.0)
        self.assertAlmostEqual(rows[0]["gpu_watts"], 350.5)
        self.assertEqual(rows[0]["cpu_mode"], "always")
        self.assertFalse(rows[1]["online"])
        self.assertEqual(rows[1]["error"], "Timed out")

    def test_bulk_fleet_action_update_projects_and_online_filter(self):
        hosts = [
            {"name": "RigA", "host": "h1", "passwd": "p1"},
            {"name": "RigB", "host": "h2", "passwd": "p2"},
            {"name": "Offline", "host": "h3", "passwd": "p3"},
        ]

        def fake_projects(cwd=None, host=None, passwd=None):
            if host == "h1":
                return [{"url": "https://a.example/"}, {"url": "https://b.example/"}]
            return []

        def fake_proj_act(url, action, cwd=None, host=None, passwd=None):
            if url == "https://b.example/":
                return False, "RPC busy"
            return True, "OK"

        with patch("core.boinc_rpc.get_projects", side_effect=fake_projects), \
             patch("core.boinc_actions.project_action", side_effect=fake_proj_act) as mock_act:
            res = fleet_poller.bulk_fleet_action(hosts, "update_projects", online_indices={0, 1})

        self.assertEqual(res["total"], 2)
        self.assertEqual(res["ok_count"], 1)
        self.assertEqual(res["fail_count"], 1)
        self.assertFalse(res["results"][0]["ok"])
        self.assertIn("1/2 updated", res["results"][0]["msg"])
        self.assertTrue(res["results"][1]["ok"])
        self.assertEqual(res["results"][1]["msg"], "0 projects")
        self.assertEqual(mock_act.call_count, 2)

    def test_bulk_fleet_action_retry_transfers(self):
        hosts = [
            {"name": "RigA", "host": "h1", "passwd": "p1"},
            {"name": "RigB", "host": "h2", "passwd": "p2"},
        ]

        def fake_xfers(cwd=None, host=None, passwd=None):
            if host == "h1":
                return [{"project_url": "https://a.example/", "name": "f1.dat"}]
            return []

        with patch("core.boinc_rpc.get_file_transfers", side_effect=fake_xfers), \
             patch("core.boinc_actions.retry_transfer", return_value=(True, "OK")) as mock_retry, \
             patch("core.boinc_actions.network_available", return_value=(True, "OK")) as mock_net:
            res = fleet_poller.bulk_fleet_action(hosts, "retry_transfers")

        self.assertEqual(res["total"], 2)
        self.assertEqual(res["ok_count"], 2)
        self.assertEqual(res["fail_count"], 0)
        mock_retry.assert_called_once_with(
            "https://a.example/", "f1.dat", cwd=None, host="h1", passwd="p1"
        )
        self.assertEqual(mock_net.call_count, 2)

    def test_bulk_fleet_action_modes_and_validation(self):
        hosts = [{"name": "Local", "host": None, "passwd": None}]

        with patch("core.boinc_actions.set_run_mode", return_value=(True, "OK")) as m_cpu, \
             patch("core.boinc_actions.set_gpu_mode", return_value=(True, "OK")) as m_gpu, \
             patch("core.boinc_actions.set_network_mode", return_value=(True, "OK")) as m_net:
            r1 = fleet_poller.bulk_fleet_action(hosts, "set_cpu_mode", mode="Always")
            r2 = fleet_poller.bulk_fleet_action(hosts, "set_gpu_mode", mode="auto")
            r3 = fleet_poller.bulk_fleet_action(hosts, "set_net_mode", mode="never")

        self.assertEqual(r1["summary"], "CPU Mode -> Always: 1/1 hosts OK")
        self.assertEqual(r2["ok_count"], 1)
        self.assertEqual(r3["ok_count"], 1)
        m_cpu.assert_called_once_with("always", cwd=None, host=None, passwd=None)
        m_gpu.assert_called_once_with("auto", cwd=None, host=None, passwd=None)
        m_net.assert_called_once_with("never", cwd=None, host=None, passwd=None)

        self.assertIn("Invalid bulk action", fleet_poller.bulk_fleet_action(hosts, "bogus")["summary"])
        self.assertIn("Invalid mode", fleet_poller.bulk_fleet_action(hosts, "set_cpu_mode", mode="turbo")["summary"])
        self.assertEqual(fleet_poller.bulk_fleet_action(hosts, "update_projects", online_indices=set())["summary"], "No online hosts")


if __name__ == "__main__":
    unittest.main()
