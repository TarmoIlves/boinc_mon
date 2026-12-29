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
        state_xml = """<boinc_gui_rpc_reply>
<client_state>
  <project>
    <master_url>https://proj.example/</master_url>
  </project>
  <app>
    <name>alpha_app</name>
    <user_friendly_name>Alpha Solver</user_friendly_name>
  </app>
  <workunit>
    <name>task_alpha</name>
    <app_name>alpha_app</app_name>
    <version_num>101</version_num>
  </workunit>
  <result>
    <name>task_alpha_0</name>
    <wu_name>task_alpha</wu_name>
    <project_url>https://proj.example/</project_url>
    <version_num>101</version_num>
    <state>2</state>
    <report_deadline>1797768000.0</report_deadline>
    <estimated_cpu_time_remaining>60.0</estimated_cpu_time_remaining>
    <active_task>
      <active_task_state>1</active_task_state>
      <elapsed_time>120.0</elapsed_time>
      <current_cpu_time>118.0</current_cpu_time>
      <checkpoint_cpu_time>100.0</checkpoint_cpu_time>
      <fraction_done>0.65</fraction_done>
      <slot>3</slot>
      <pid>4242</pid>
      <working_set_size_smoothed>104857600</working_set_size_smoothed>
      <swap_size>209715200</swap_size>
    </active_task>
  </result>
  <result>
    <name>task_done_1</name>
    <wu_name>task_alpha</wu_name>
    <project_url>https://proj.example/</project_url>
    <version_num>101</version_num>
    <state>5</state>
    <ready_to_report/>
    <final_cpu_time>300.0</final_cpu_time>
    <final_elapsed_time>310.0</final_elapsed_time>
  </result>
</client_state>
</boinc_gui_rpc_reply>"""
        cc_xml = """<boinc_gui_rpc_reply>
<cc_status>
  <task_mode>1</task_mode>
  <gpu_mode>2</gpu_mode>
  <network_mode>3</network_mode>
</cc_status>
</boinc_gui_rpc_reply>"""

        def fake_rpc(_host_cfg, _cwd, req, timeout=4.0):
            if req == "<get_state/>":
                return state_xml
            if req == "<get_cc_status/>":
                return cc_xml
            return ""

        with patch("core.boinc_prefs._rpc_call", side_effect=fake_rpc) as mock_rpc:
            tasks, err = boinc_rpc.get_all_tasks()
            wu_map, ver_map = boinc_rpc.get_wu_to_app_map()
            status = boinc_rpc.get_cc_status()

        self.assertIsNone(err)
        self.assertEqual(len(tasks), 2)
        t = tasks[0]
        self.assertEqual(t["app"], "Alpha Solver")
        self.assertEqual(t["state_key"], "running")
        self.assertAlmostEqual(t["fraction"], 0.65)
        self.assertEqual(t["slot"], "3")
        self.assertEqual(t["pid"], "4242")
        self.assertAlmostEqual(t["wss_mb"], 100.0)
        self.assertAlmostEqual(t["swap_mb"], 200.0)
        self.assertNotEqual(t["deadline"], "N/A")

        t_done = tasks[1]
        self.assertEqual(t_done["state_key"], "ready_to_report")
        self.assertAlmostEqual(t_done["fraction"], 1.0)
        self.assertEqual(t_done["cpu_sec"], 300.0)
        self.assertEqual(wu_map["task_alpha"], "Alpha Solver")
        self.assertEqual(ver_map[("https://proj.example/", "101")], "Alpha Solver")
        self.assertEqual(status["cpu_mode"], "always")
        self.assertEqual(status["gpu_mode"], "auto")
        self.assertEqual(status["network_mode"], "never")
        self.assertFalse(status["cpu_snoozed"])
        self.assertFalse(status["gpu_snoozed"])
        # get_all_tasks uses a single <get_state/> RPC (no separate call)
        self.assertEqual(mock_rpc.call_count, 3)

    def test_get_state_bundle_parses_tasks_and_projects_in_one_rpc(self):
        state_xml = """<boinc_gui_rpc_reply>
<client_state>
  <project>
    <master_url>https://proj.example/</master_url>
    <project_name>ExampleProj</project_name>
    <user_total_credit>12345.5</user_total_credit>
    <host_total_credit>678.0</host_total_credit>
    <user_expavg_credit>420.2</user_expavg_credit>
    <sched_priority>-1.5</sched_priority>
  </project>
  <app><name>alpha</name><user_friendly_name>Alpha Solver</user_friendly_name></app>
  <workunit><name>wu_1</name><app_name>alpha</app_name></workunit>
  <result>
    <name>res_1</name>
    <wu_name>wu_1</wu_name>
    <version_num>101</version_num>
    <project_url>https://proj.example/</project_url>
    <state>2</state>
    <active_task>
      <active_task_state>1</active_task_state>
      <fraction_done>0.5</fraction_done>
      <current_cpu_time>100</current_cpu_time>
      <elapsed_time>105</elapsed_time>
    </active_task>
  </result>
</client_state>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=state_xml) as mock_rpc:
            tasks, projects, err = boinc_rpc.get_state_bundle(host="h1")

        self.assertIsNone(err)
        self.assertEqual(mock_rpc.call_count, 1)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["app"], "Alpha Solver")
        self.assertEqual(len(projects), 1)
        self.assertEqual(projects[0]["name"], "ExampleProj")
        self.assertAlmostEqual(projects[0]["rac_raw"], 420.2)

    def test_get_cc_status_snooze_countdown(self):
        cc_xml = """<boinc_gui_rpc_reply>
<cc_status>
  <task_mode>3</task_mode>
  <task_mode_delay>3542.5</task_mode_delay>
  <gpu_mode>3</gpu_mode>
  <gpu_mode_delay>120.0</gpu_mode_delay>
  <network_mode>2</network_mode>
  <network_mode_delay>0.0</network_mode_delay>
</cc_status>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=cc_xml):
            st = boinc_rpc.get_cc_status(host="h1")

        self.assertTrue(st["cpu_snoozed"])
        self.assertTrue(st["gpu_snoozed"])
        self.assertAlmostEqual(st["cpu_delay"], 3542.5)
        self.assertEqual(boinc_rpc.fmt_snooze(st["cpu_delay"]), "59:02")
        self.assertEqual(boinc_rpc.fmt_snooze(3600), "1:00:00")

    def test_get_file_transfers_xml_parsing(self):
        future_retry = time.time() + 65
        xfers_xml = f"""<boinc_gui_rpc_reply>
<file_transfers>
  <file_transfer>
    <project_url>https://proj.example/</project_url>
    <name>dl_active.dat</name>
    <nbytes>1048576</nbytes>
    <status>0</status>
    <persistent_file_xfer>
      <num_retries>0</num_retries>
    </persistent_file_xfer>
    <file_xfer>
      <bytes_xferred>524288</bytes_xferred>
      <xfer_speed>204800</xfer_speed>
    </file_xfer>
  </file_transfer>
  <file_transfer>
    <project_url>https://proj.example/</project_url>
    <name>ul_retry.dat</name>
    <nbytes>2097152</nbytes>
    <status>0</status>
    <persistent_file_xfer>
      <is_upload/>
      <next_request_time>{future_retry:.2f}</next_request_time>
    </persistent_file_xfer>
  </file_transfer>
</file_transfers>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=xfers_xml):
            xfers = boinc_rpc.get_file_transfers(host="h1")

        self.assertEqual(len(xfers), 2)
        self.assertEqual(xfers[0]["direction"], "Download")
        self.assertAlmostEqual(xfers[0]["size_mb"], 1.0)
        self.assertAlmostEqual(xfers[0]["fraction"], 0.5)
        self.assertIn("200 KB/s", xfers[0]["status"])
        self.assertEqual(xfers[1]["direction"], "Upload")
        self.assertTrue(xfers[1]["status"].startswith("Retry in "))

    def test_get_all_tasks_timeout_and_rpc_error(self):
        with patch("core.boinc_prefs._rpc_call", side_effect=TimeoutError("timed out")):
            tasks, err = boinc_rpc.get_all_tasks(host="rig02")
        self.assertIsNone(tasks)
        self.assertIn("timed out", err)

        with patch("core.boinc_prefs._rpc_call", return_value="<boinc_gui_rpc_reply><error>-155</error></boinc_gui_rpc_reply>"):
            tasks2, err2 = boinc_rpc.get_all_tasks(host="rig02")
        self.assertIsNone(tasks2)
        self.assertIn("BOINC RPC", err2)

    def test_get_messages_incremental_cache(self):
        host_key = "unit_test_msg_host"
        boinc_rpc._msg_cache.pop(host_key, None)
        boinc_rpc._last_msg_seq.pop(host_key, None)

        xml1 = """<boinc_gui_rpc_reply>
<msgs>
  <msg><seqno>1</seqno><pri>1</pri><project></project><time>1797595200</time><body><![CDATA[Starting BOINC client]]></body></msg>
  <msg><seqno>2</seqno><pri>4</pri><project>Einstein@Home</project><time>1797595205</time><body><![CDATA[Scheduler backoff]]></body></msg>
</msgs>
</boinc_gui_rpc_reply>"""
        xml2 = """<boinc_gui_rpc_reply>
<msgs>
  <msg><seqno>2</seqno><pri>4</pri><project>Einstein@Home</project><time>1797595205</time><body><![CDATA[Scheduler backoff]]></body></msg>
  <msg><seqno>3</seqno><pri>2</pri><project>Einstein@Home</project><time>1797595260</time><body><![CDATA[Download failed & retrying]]></body></msg>
</msgs>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", side_effect=[xml1, xml2]) as mock_rpc:
            m1_seqs = [m["seq"] for m in boinc_rpc.get_messages(host=host_key, limit=5)]
            m2 = boinc_rpc.get_messages(host=host_key, limit=5)

        self.assertEqual(mock_rpc.call_args_list[0][0][2], "<get_messages/>")
        self.assertIn("<seqno>2</seqno>", mock_rpc.call_args_list[1][0][2])
        self.assertEqual(m1_seqs, [1, 2])
        self.assertEqual([m["seq"] for m in m2], [1, 2, 3])
        self.assertEqual(m2[0]["project"], "BOINC")
        self.assertEqual(m2[0]["severity"], "info")
        self.assertEqual(m2[1]["priority"], "3")
        self.assertEqual(m2[1]["severity"], "warn")
        self.assertEqual(m2[2]["priority"], "2")
        self.assertEqual(m2[2]["severity"], "error")
        self.assertEqual(m2[2]["body"], "Download failed & retrying")

    def test_classify_message_severity_and_filter(self):
        self.assertEqual(boinc_rpc.classify_message_severity("2", "Finished download"), "error")
        self.assertEqual(boinc_rpc.classify_message_severity("3", "Everything fine"), "error")
        self.assertEqual(boinc_rpc.classify_message_severity("1", "Download failed for task x"), "error")
        self.assertEqual(boinc_rpc.classify_message_severity("1", "Scheduler request failed: HTTP 500"), "error")
        self.assertEqual(boinc_rpc.classify_message_severity("4", "Work fetch notice"), "warn")
        self.assertEqual(boinc_rpc.classify_message_severity("1", "Deferring communication for 00:02:00"), "warn")
        self.assertEqual(boinc_rpc.classify_message_severity("1", "Project has no tasks available"), "warn")
        self.assertEqual(boinc_rpc.classify_message_severity("1", "Computation for task abc finished"), "ok")
        self.assertEqual(boinc_rpc.classify_message_severity("1", "Starting task abc_0"), "ok")
        self.assertEqual(boinc_rpc.classify_message_severity("1", "General prefs: from project"), "info")

        # Legacy dict without explicit severity preserves priority 3 = warn
        self.assertEqual(
            boinc_rpc.resolve_message_severity({"priority": "3", "body": "notice"}),
            "warn",
        )
        for sev in ("error", "warn", "ok", "info"):
            self.assertEqual(len(boinc_rpc.severity_badge(sev)), 5)

        msgs = [
            {"seq": 1, "priority": "1", "severity": "info", "body": "General prefs"},
            {"seq": 2, "priority": "1", "severity": "ok", "body": "Finished download"},
            {"seq": 3, "priority": "3", "severity": "warn", "body": "Scheduler backoff"},
            {"seq": 4, "priority": "2", "severity": "error", "body": "Download failed"},
        ]
        self.assertEqual([m["seq"] for m in boinc_rpc.filter_messages(msgs, "all")], [1, 2, 3, 4])
        self.assertEqual([m["seq"] for m in boinc_rpc.filter_messages(msgs, "warn")], [3, 4])
        self.assertEqual([m["seq"] for m in boinc_rpc.filter_messages(msgs, "error")], [4])

    def test_filter_and_sort_tasks(self):
        tasks = [
            {"name": "t1", "app": "Beta", "state_key": "queued", "remaining_sec": 300.0, "elapsed_sec": 10.0, "cpu_sec": 9.0, "fraction": 0.1, "deadline_ts": 5000.0},
            {"name": "t2", "app": "Alpha", "state_key": "running", "remaining_sec": 120.0, "elapsed_sec": 80.0, "cpu_sec": 75.0, "fraction": 0.8, "deadline_ts": 2000.0},
            {"name": "t3", "app": "Gamma", "state_key": "error", "remaining_sec": 60.0, "elapsed_sec": 30.0, "cpu_sec": 25.0, "fraction": 0.5, "deadline_ts": 0.0},
            {"name": "t4", "app": "alpha", "state_key": "suspended", "remaining_sec": 200.0, "elapsed_sec": 50.0, "cpu_sec": 45.0, "fraction": 0.4, "deadline_ts": 1000.0},
        ]
        self.assertEqual(boinc_rpc.next_task_sort("default", False, "progress"), ("progress", True))
        self.assertEqual(boinc_rpc.next_task_sort("progress", True, "progress"), ("progress", False))
        self.assertEqual(boinc_rpc.next_task_sort("progress", False, "remaining"), ("remaining", False))
        self.assertEqual(boinc_rpc.next_task_sort("remaining", False, "remaining"), ("remaining", True))
        self.assertEqual(boinc_rpc.next_task_sort("default", False, "app"), ("app", False))

        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "running")], ["t2"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "error")], ["t3"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "default")], ["t1", "t2", "t3", "t4"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "remaining", False)], ["t3", "t2", "t4", "t1"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "remaining", True)], ["t1", "t4", "t2", "t3"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "progress", True)], ["t2", "t3", "t4", "t1"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "progress", False)], ["t1", "t4", "t3", "t2"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "elapsed", True)], ["t2", "t4", "t3", "t1"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "cpu", True)], ["t2", "t4", "t3", "t1"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "name", True)], ["t4", "t3", "t2", "t1"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "state", False)], ["t2", "t4", "t3", "t1"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "app", False)], ["t2", "t4", "t1", "t3"])
        self.assertEqual([t["name"] for t in boinc_rpc.filter_and_sort_tasks(tasks, "all", "deadline", False)], ["t4", "t2", "t1", "t3"])

    def test_task_deadline_alert_and_summary(self):
        now = 1_000_000.0
        tasks = [
            {"state_key": "running", "deadline_ts": now + 3600},       # critical (1h)
            {"state_key": "queued", "deadline_ts": now - 60},          # critical (overdue)
            {"state_key": "queued", "deadline_ts": now + 6 * 3600},    # warn (6h)
            {"state_key": "queued", "deadline_ts": now + 48 * 3600},   # ok
            {"state_key": "ready_to_report", "deadline_ts": now - 10}, # ignored (done)
            {"state_key": "error", "deadline_ts": now - 10},           # error only
        ]
        self.assertEqual(boinc_rpc.task_deadline_alert(tasks[0], now=now), "critical")
        self.assertEqual(boinc_rpc.task_deadline_alert(tasks[1], now=now), "critical")
        self.assertEqual(boinc_rpc.task_deadline_alert(tasks[2], now=now), "warn")
        self.assertIsNone(boinc_rpc.task_deadline_alert(tasks[3], now=now))
        self.assertIsNone(boinc_rpc.task_deadline_alert(tasks[4], now=now))
        self.assertIsNone(boinc_rpc.task_deadline_alert(tasks[5], now=now))
        self.assertEqual(
            boinc_rpc.task_alert_summary(tasks, now=now),
            {"error": 1, "deadline_crit": 2, "deadline_warn": 1},
        )

    def test_get_disk_usage_xml_parsing(self):
        gb = 1024 ** 3
        mb = 1024 ** 2
        disk_xml = f"""<boinc_gui_rpc_reply>
<disk_usage_summary>
  <project>
    <master_url>https://small.example/</master_url>
    <disk_usage>{50 * mb}</disk_usage>
  </project>
  <project>
    <master_url>https://big.example/</master_url>
    <disk_usage>{450 * mb}</disk_usage>
  </project>
  <d_total>{100 * gb}</d_total>
  <d_free>{40 * gb}</d_free>
  <d_boinc>{500 * mb}</d_boinc>
  <d_allowed>{20 * gb}</d_allowed>
</disk_usage_summary>
</boinc_gui_rpc_reply>"""
        projects = [
            {"url": "https://big.example/", "name": "Big Project"},
            {"url": "https://small.example/", "name": "Small Project"},
        ]
        with patch("core.boinc_prefs._rpc_call", return_value=disk_xml):
            data, err = boinc_rpc.get_disk_usage(host="h1", projects=projects)

        self.assertIsNone(err)
        self.assertEqual(data["total_str"], "100.0 GB")
        self.assertEqual(data["free_str"], "40.0 GB")
        self.assertEqual(data["allowed_str"], "20.0 GB")
        # Projects sorted largest-first and total BOINC = 50 + 450 + 500 = 1000 MB
        self.assertEqual([p["name"] for p in data["projects"]], ["Big Project", "Small Project"])
        self.assertEqual(data["projects"][0]["size_str"], "450.0 MB")
        self.assertAlmostEqual(data["projects"][0]["share_boinc"], 0.45, places=2)
        self.assertEqual(data["boinc_total_str"], "1000.0 MB")
        self.assertGreater(data["other_bytes"], 58 * gb)

    def test_get_notices_html_cleanup_and_unread_tracking(self):
        host_key = "unit_test_notice_host"
        boinc_rpc._seen_notice_seq.pop(host_key, None)
        notices_xml = """<boinc_gui_rpc_reply>
<notices>
  <notice>
    <seqno>-1</seqno>
  </notice>
  <notice>
    <seqno>5</seqno>
    <title>Old news &amp; info</title>
    <description><![CDATA[<p>Line 1<br/><b>Line 2</b></p>]]></description>
    <create_time>1700000000.0</create_time>
    <project_name>Einstein@Home</project_name>
    <category>scheduler</category>
    <link>https://einsteinathome.org/</link>
  </notice>
  <notice>
    <seqno>9</seqno>
    <title>Maintenance window</title>
    <description><![CDATA[Server restart at 02:00 UTC]]></description>
    <create_time>1700100000.0</create_time>
    <project_name></project_name>
    <category>client</category>
  </notice>
</notices>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=notices_xml):
            notices, err = boinc_rpc.get_notices(host=host_key)

        self.assertIsNone(err)
        self.assertEqual(len(notices), 2)
        # Newest first
        self.assertEqual(notices[0]["seq"], 9)
        self.assertEqual(notices[0]["project"], "BOINC")
        self.assertEqual(notices[1]["seq"], 5)
        self.assertEqual(notices[1]["title"], "Old news & info")
        self.assertEqual(notices[1]["body"], "Line 1\nLine 2")
        self.assertEqual(boinc_rpc.get_unread_notice_count(host_key, notices), 2)
        boinc_rpc.mark_notices_read(host_key, notices)
        self.assertEqual(boinc_rpc.get_unread_notice_count(host_key, notices), 0)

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

    def test_get_statistics_xml_parsing_and_helpers(self):
        stats_xml = """<boinc_gui_rpc_reply>
<statistics>
  <project_statistics>
    <master_url>https://small.example/</master_url>
    <daily_statistics>
      <day>1700092800.0</day>
      <user_total_credit>500.0</user_total_credit>
      <user_expavg_credit>50.0</user_expavg_credit>
      <host_total_credit>200.0</host_total_credit>
      <host_expavg_credit>25.0</host_expavg_credit>
    </daily_statistics>
  </project_statistics>
  <project_statistics>
    <master_url>https://einsteinathome.org/</master_url>
    <daily_statistics>
      <day>1700179200.0</day>
      <user_total_credit>20000.0</user_total_credit>
      <user_expavg_credit>1800.0</user_expavg_credit>
      <host_total_credit>15000.0</host_total_credit>
      <host_expavg_credit>1200.0</host_expavg_credit>
    </daily_statistics>
    <daily_statistics>
      <day>1700006400.0</day>
      <user_total_credit>16000.0</user_total_credit>
      <user_expavg_credit>1500.0</user_expavg_credit>
      <host_total_credit>10000.0</host_total_credit>
      <host_expavg_credit>900.0</host_expavg_credit>
    </daily_statistics>
  </project_statistics>
</statistics>
</boinc_gui_rpc_reply>"""
        projects = [
            {"url": "https://small.example/", "name": "Small Proj"},
            {"url": "http://einsteinathome.org/", "name": "Einstein@Home"},
        ]
        with patch("core.boinc_prefs._rpc_call", return_value=stats_xml):
            stats, err = boinc_rpc.get_statistics(host="h1", projects=projects)

        self.assertIsNone(err)
        self.assertEqual([p["name"] for p in stats], ["Einstein@Home", "Small Proj"])
        self.assertEqual([d["host_total"] for d in stats[0]["days"]], [10000.0, 15000.0])

        summary = boinc_rpc.summarize_statistics_series(stats[0]["days"], "host_total")
        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["first"], 10000.0)
        self.assertEqual(summary["latest"], 15000.0)
        self.assertEqual(summary["delta"], 5000.0)
        self.assertEqual(summary["span_days"], 2)

        self.assertEqual(boinc_rpc.fmt_credit_compact(1_500_000), "1.50M")
        self.assertEqual(boinc_rpc.fmt_credit_compact(42_500), "42.5k")
        self.assertEqual(boinc_rpc.fmt_credit_compact(850), "850")
        self.assertEqual(len(boinc_rpc.resample_series(list(range(120)), max_width=40)), 40)
        self.assertEqual(len(boinc_rpc.resample_series([1.0, 2.0, 3.0], max_width=40)), 9)

        with patch("core.boinc_prefs._rpc_call", return_value="<boinc_gui_rpc_reply><error>-1</error></boinc_gui_rpc_reply>"):
            s_err, msg = boinc_rpc.get_statistics(host="h1")
        self.assertIsNone(s_err)
        self.assertIn("BOINC RPC", msg)

    def test_filter_messages_query_and_export(self):
        import os
        import tempfile

        msgs = [
            {"seq": 1, "time": "10:00:00", "project": "BOINC", "priority": "1", "severity": "info", "body": "General prefs updated"},
            {"seq": 2, "time": "10:00:01", "project": "Einstein@Home", "priority": "1", "severity": "ok", "body": "Finished download"},
            {"seq": 3, "time": "10:00:02", "project": "Einstein@Home", "priority": "3", "severity": "warn", "body": "Scheduler backoff"},
            {"seq": 4, "time": "10:00:03", "project": "PrimeGrid", "priority": "2", "severity": "error", "body": "Download failed HTTP 500"},
        ]
        self.assertEqual([m["seq"] for m in boinc_rpc.filter_messages(msgs, "all", "einstein")], [2, 3])
        self.assertEqual([m["seq"] for m in boinc_rpc.filter_messages(msgs, "warn", "download")], [4])
        self.assertEqual([m["seq"] for m in boinc_rpc.filter_messages(msgs, "all", "http 500")], [4])
        self.assertEqual(boinc_rpc.filter_messages(msgs, "error", "backoff"), [])

        txt = boinc_rpc.format_messages_text([msgs[3]])
        self.assertIn("10:00:03 PrimeGrid", txt)
        self.assertIn("[ERR] Download failed HTTP 500", txt)
        self.assertTrue(boinc_rpc.default_log_export_path("Rig 01/GPU").endswith(".txt"))

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "sub", "log.txt")
            ok, res = boinc_rpc.export_messages_to_file([msgs[2], msgs[3]], out_path)
            self.assertTrue(ok)
            self.assertIn("Saved 2 line(s)", res)
            with open(out_path, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("[WRN] Scheduler backoff", content)
            self.assertIn("[ERR] Download failed HTTP 500", content)

        ok_empty, _ = boinc_rpc.export_messages_to_file(msgs, "   ")
        self.assertFalse(ok_empty)

    def test_resources_parsing_and_task_text_search(self):
        self.assertEqual(boinc_rpc.compact_resources(""), "1 CPU")
        self.assertEqual(boinc_rpc.compact_resources("0.5 CPUs + 1 NVIDIA GPU"), "0.5C+1NV")
        self.assertEqual(boinc_rpc.compact_resources("0.25 CPUs + 1 AMD/ATI GPU"), "0.25C+1AMD")

        state_xml = """<boinc_gui_rpc_reply>
<client_state>
  <project>
    <master_url>https://einstein.example/</master_url>
    <project_name>Einstein@Home</project_name>
  </project>
  <app>
    <name>gw_gpu</name>
    <user_friendly_name>Gravitational Wave GPU</user_friendly_name>
  </app>
  <workunit>
    <name>wu_gpu_1</name>
    <app_name>gw_gpu</app_name>
  </workunit>
  <result>
    <name>wu_gpu_1_0</name>
    <wu_name>wu_gpu_1</wu_name>
    <project_url>https://einstein.example/</project_url>
    <state>2</state>
    <resources>0.5 CPUs + 1 NVIDIA GPU</resources>
  </result>
</client_state>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=state_xml):
            tasks, err = boinc_rpc.get_all_tasks(host="h1")
        self.assertIsNone(err)
        self.assertEqual(tasks[0]["project"], "Einstein@Home")
        self.assertEqual(tasks[0]["resources"], "0.5 CPUs + 1 NVIDIA GPU")
        self.assertEqual(tasks[0]["resources_short"], "0.5C+1NV")

        self.assertEqual(len(boinc_rpc.filter_and_sort_tasks(tasks, "all", "default", False, query="nvidia")), 1)
        self.assertEqual(len(boinc_rpc.filter_and_sort_tasks(tasks, "all", "default", False, query="einstein")), 1)
        self.assertEqual(len(boinc_rpc.filter_and_sort_tasks(tasks, "all", "default", False, query="primegrid")), 0)

    def test_get_cc_status_suspend_reasons_and_summary(self):
        self.assertEqual(boinc_rpc.format_suspend_reason(0), "")
        self.assertEqual(boinc_rpc.format_suspend_reason(512), "Exclusive app running")
        self.assertEqual(boinc_rpc.format_suspend_reason(4097), "Wi-Fi not connected")
        self.assertEqual(boinc_rpc.format_suspend_reason(1024), "High non-BOINC CPU load")

        xml_reply = """<boinc_gui_rpc_reply>
<cc_status>
  <task_mode>2</task_mode>
  <task_suspend_reason>512</task_suspend_reason>
  <gpu_mode>2</gpu_mode>
  <gpu_suspend_reason>512</gpu_suspend_reason>
  <network_mode>2</network_mode>
  <network_suspend_reason>8</network_suspend_reason>
</cc_status>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=xml_reply):
            st = boinc_rpc.get_cc_status(host="h1")
        self.assertEqual(st["cpu_suspend_code"], 512)
        self.assertEqual(st["cpu_suspend_reason"], "Exclusive app running")
        self.assertEqual(st["gpu_suspend_reason"], "Exclusive app running")
        self.assertEqual(st["net_suspend_reason"], "Time of day")
        summary = boinc_rpc.summarize_suspend_reasons(st)
        self.assertEqual(summary, "Paused: Exclusive app running │ Net paused: Time of day")

        # Redundant 'never' + USER_REQ (4) and snoozed states should not clutter the banner
        manual_st = {
            "cpu_mode": "never",
            "gpu_mode": "never",
            "network_mode": "auto",
            "cpu_snoozed": False,
            "gpu_snoozed": True,
            "cpu_suspend_code": 4,
            "gpu_suspend_code": 4,
            "net_suspend_code": 0,
            "cpu_suspend_reason": "User request",
            "gpu_suspend_reason": "User request",
            "net_suspend_reason": "",
        }
        self.assertEqual(boinc_rpc.summarize_suspend_reasons(manual_st), "")

    def test_get_projects_parses_gui_urls_and_ifteam(self):
        xml_reply = """<boinc_gui_rpc_reply>
<projects>
  <project>
    <project_name>PrimeGrid</project_name>
    <master_url>https://www.primegrid.com/</master_url>
    <user_total_credit>1000</user_total_credit>
    <gui_urls>
      <gui_url>
        <name>Your account</name>
        <description>View account</description>
        <url>https://www.primegrid.com/home.php</url>
      </gui_url>
      <gui_url>
        <name>Unsafe</name>
        <url>file:///etc/passwd</url>
      </gui_url>
      <ifteam>
        <gui_url>
          <name>Team</name>
          <description>View team</description>
          <url>https://www.primegrid.com/team_display.php?teamid=42</url>
        </gui_url>
      </ifteam>
    </gui_urls>
  </project>
</projects>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_prefs._rpc_call", return_value=xml_reply):
            projs = boinc_rpc.get_projects(host="h1")
        self.assertEqual(len(projs), 1)
        links = projs[0]["gui_urls"]
        self.assertEqual(len(links), 3)
        self.assertEqual(links[0]["name"], "Your account")
        self.assertEqual(links[0]["url"], "https://www.primegrid.com/home.php")
        self.assertEqual(links[1]["name"], "Team")
        self.assertIn("teamid=42", links[1]["url"])
        self.assertEqual(links[2]["name"], "Server status")
        self.assertEqual(links[2]["url"], "https://www.primegrid.com/server_status.php")

        # Must not duplicate Server status when project already provides one
        xml_with_status = xml_reply.replace(
            "</gui_urls>",
            "<gui_url><name>Server Status</name><url>https://www.primegrid.com/server_status.php</url></gui_url></gui_urls>",
        )
        with patch("core.boinc_prefs._rpc_call", return_value=xml_with_status):
            projs2 = boinc_rpc.get_projects(host="h1")
        status_links = [g for g in projs2[0]["gui_urls"] if "server_status" in g["url"].lower()]
        self.assertEqual(len(status_links), 1)

    def test_summarize_fleet_cpu_gpu_power_and_efficiency(self):
        rows = [
            {
                "idx": 0, "name": "GPU-Rig", "host": "10.0.0.2", "online": True,
                "running": 6, "running_cpu": 4, "running_gpu": 2, "queued": 10,
                "errors": 0, "deadline_alerts": 1, "rac": 300000.0,
                "max_temp": 86.0, "gpu_watts": 250.0,
            },
            {
                "idx": 1, "name": "CPU-Node", "host": "10.0.0.3", "online": True,
                "running": 8, "running_cpu": 8, "running_gpu": 0, "queued": 4,
                "errors": 1, "deadline_alerts": 0, "rac": 50000.0,
                "max_temp": 68.0, "gpu_watts": None,
            },
            {
                "idx": 2, "name": "Offline", "host": "10.0.0.4", "online": False,
                "running": 0, "running_cpu": 0, "running_gpu": 0, "queued": 0,
                "errors": 0, "deadline_alerts": 0, "rac": 0.0,
                "max_temp": None, "gpu_watts": None,
            },
        ]
        agg = fleet_poller.summarize_fleet(rows)
        self.assertEqual(agg["total_hosts"], 3)
        self.assertEqual(agg["online_count"], 2)
        self.assertEqual(agg["running"], 14)
        self.assertEqual(agg["running_cpu"], 12)
        self.assertEqual(agg["running_gpu"], 2)
        self.assertEqual(agg["queued"], 14)
        self.assertEqual(agg["errors"], 1)
        self.assertEqual(agg["deadline_alerts"], 1)
        self.assertEqual(agg["hot_hosts"], 1)
        self.assertAlmostEqual(agg["total_rac"], 350000.0)
        self.assertAlmostEqual(agg["total_gpu_watts"], 250.0)
        # RAC/W uses only GPU-metered hosts (300000 / 250 = 1200)
        self.assertAlmostEqual(agg["rac_per_watt"], 1200.0)

    def test_app_version_formatting_and_deadline_sorting(self):
        self.assertEqual(boinc_rpc.format_app_version("802"), "8.02")
        self.assertEqual(boinc_rpc.format_app_version("145"), "1.45")
        self.assertEqual(boinc_rpc.format_app_version("1005"), "10.05")
        self.assertEqual(boinc_rpc.format_app_version("N/A"), "")
        self.assertEqual(boinc_rpc.format_app_version(""), "")
        self.assertEqual(boinc_rpc.format_app_label("PPS (Sieve)", "145"), "PPS (Sieve) 1.45")
        self.assertEqual(boinc_rpc.format_app_label("PPS 1.45", "145"), "PPS 1.45")
        self.assertEqual(boinc_rpc.format_deadline_short(0), "N/A")
        self.assertNotEqual(boinc_rpc.format_deadline_short(1766590000.0), "N/A")

        self.assertEqual(boinc_rpc.next_task_sort("default", False, "deadline"), ("deadline", False))
        self.assertEqual(boinc_rpc.next_task_sort("deadline", False, "deadline"), ("deadline", True))

        tasks = [
            {"name": "later", "app": "AppA", "ver_str": "8.02", "plan_class": "cuda112", "deadline_ts": 2000.0},
            {"name": "sooner", "app": "AppB", "ver_str": "1.45", "plan_class": "mt", "deadline_ts": 1000.0},
            {"name": "nodl", "app": "AppC", "ver_str": "", "plan_class": "", "deadline_ts": 0.0},
        ]
        asc = boinc_rpc.filter_and_sort_tasks(tasks, sort_key="deadline", sort_desc=False)
        self.assertEqual([t["name"] for t in asc], ["sooner", "later", "nodl"])
        q_ver = boinc_rpc.filter_and_sort_tasks(tasks, query="8.02")
        self.assertEqual([t["name"] for t in q_ver], ["later"])
        q_pc = boinc_rpc.filter_and_sort_tasks(tasks, query="cuda")
        self.assertEqual([t["name"] for t in q_pc], ["later"])

    def test_fleet_suspended_counts_and_sorting(self):
        fake_tasks = [
            {"state_key": "suspended", "resources": "1 CPU"},
            {"state_key": "suspended", "resources": "1 CPU"},
            {"state_key": "suspended", "resources": "1 NVIDIA GPU"},
            {"state_key": "ready_to_report", "resources": "1 CPU"},
        ]
        fake_cc = {
            "cpu_mode": "auto",
            "gpu_mode": "auto",
            "network_mode": "auto",
            "cpu_suspend_code": 64,
            "cpu_suspend_reason": "Exclusive app running",
            "gpu_suspend_code": 64,
            "gpu_suspend_reason": "Exclusive app running",
        }
        with (
            patch.object(boinc_rpc, "get_all_tasks", return_value=(fake_tasks, None)),
            patch.object(boinc_rpc, "get_projects", return_value=[]),
            patch.object(boinc_rpc, "get_cc_status", return_value=fake_cc),
            patch.object(fleet_poller.sys_info, "get_system_snapshot", return_value=None),
        ):
            row = fleet_poller._poll_single_host(0, {"name": "GamingPC", "host": "10.0.0.5"}, None, None)

        self.assertTrue(row["online"])
        self.assertEqual(row["running"], 0)
        self.assertEqual(row["queued"], 0)
        self.assertEqual(row["suspended"], 3)
        self.assertEqual(row["ready"], 1)
        self.assertEqual(row["total_tasks"], 4)
        self.assertIn("Exclusive app", row["suspend_reason"])

        agg = fleet_poller.summarize_fleet([row])
        self.assertEqual(agg["suspended"], 3)
        self.assertEqual(agg["ready"], 1)

        rows = [
            {"idx": 0, "name": "Zeta", "host": "10.0.0.3", "online": True, "running": 2, "suspended": 0, "queued": 1, "rac": 100.0, "max_temp": None, "gpu_watts": None},
            {"idx": 1, "name": "Alpha", "host": "10.0.0.1", "online": False, "running": 0, "suspended": 0, "queued": 0, "rac": 0.0, "max_temp": None, "gpu_watts": None},
            {"idx": 2, "name": "Beta", "host": "10.0.0.2", "online": True, "running": 0, "suspended": 8, "queued": 0, "rac": 500.0, "max_temp": 65.0, "gpu_watts": 120.0},
            {"idx": 3, "name": "Gamma", "host": "10.0.0.4", "online": True, "running": 4, "suspended": 0, "queued": 2, "rac": 300.0, "max_temp": 82.0, "gpu_watts": 250.0},
        ]
        self.assertEqual(fleet_poller.next_fleet_sort("default", False, "host"), ("host", False))
        self.assertEqual(fleet_poller.next_fleet_sort("host", False, "host"), ("host", True))
        self.assertEqual(fleet_poller.next_fleet_sort("default", False, "rac"), ("rac", True))

        by_host_asc = fleet_poller.sort_fleet_rows(rows, "host", False)
        self.assertEqual([r["name"] for r in by_host_asc], ["Alpha", "Beta", "Gamma", "Zeta"])
        by_host_desc = fleet_poller.sort_fleet_rows(rows, "host", True)
        self.assertEqual([r["name"] for r in by_host_desc], ["Zeta", "Gamma", "Beta", "Alpha"])

        by_temp_desc = fleet_poller.sort_fleet_rows(rows, "temp", True)
        self.assertEqual([r["name"] for r in by_temp_desc[:2]], ["Gamma", "Beta"])
        by_temp_asc = fleet_poller.sort_fleet_rows(rows, "temp", False)
        self.assertEqual([r["name"] for r in by_temp_asc[:2]], ["Beta", "Gamma"])

        by_tasks_desc = fleet_poller.sort_fleet_rows(rows, "tasks", True)
        self.assertEqual([r["name"] for r in by_tasks_desc], ["Gamma", "Zeta", "Beta", "Alpha"])

    def test_poll_fleet_tasks_and_messages_merge_and_search(self):
        hosts = [
            {"name": "Ryzen-01", "host": "10.0.0.1", "passwd": "p1"},
            {"name": "Server-02", "host": "10.0.0.2", "passwd": "p2"},
            {"name": "Offline-03", "host": "10.0.0.3", "passwd": "p3"},
        ]

        def fake_tasks(cwd=None, host=None, passwd=None, custom_prefixes=None):
            if host == "10.0.0.1":
                return ([{"name": "wu_a", "app": "PPS", "project": "PrimeGrid", "project_url": "https://pg/", "state_key": "running", "state_label": "Running", "fraction": 0.5, "remaining": "0:10:00", "remaining_sec": 600, "elapsed_sec": 100, "cpu_sec": 90, "deadline_ts": 0}], None)
            if host == "10.0.0.2":
                return ([{"name": "wu_b", "app": "SRBase", "project": "SRBase", "project_url": "https://sr/", "state_key": "queued", "state_label": "Queued", "fraction": 0.0, "remaining": "0:20:00", "remaining_sec": 1200, "elapsed_sec": 0, "cpu_sec": 0, "deadline_ts": 0}], None)
            return (None, "Timeout")

        with patch.object(boinc_rpc, "get_all_tasks", side_effect=fake_tasks):
            combined, online_c, total_c = fleet_poller.poll_fleet_tasks(hosts)
        self.assertEqual((online_c, total_c), (2, 3))
        self.assertEqual(len(combined), 2)
        by_host = boinc_rpc.filter_and_sort_tasks(combined, sort_key="host", sort_desc=True)
        self.assertEqual([t["host_name"] for t in by_host], ["Server-02", "Ryzen-01"])
        q_host = boinc_rpc.filter_and_sort_tasks(combined, query="ryzen")
        self.assertEqual([t["name"] for t in q_host], ["wu_a"])

        def fake_msgs(cwd=None, host=None, passwd=None, limit=60):
            if host == "10.0.0.1":
                return [
                    {"seq": 10, "ts": 1000.0, "time": "10:00:00", "project": "PrimeGrid", "priority": "1", "severity": "ok", "body": "Finished task"},
                    {"seq": 11, "ts": 3000.0, "time": "10:33:20", "project": "PrimeGrid", "priority": "2", "severity": "error", "body": "Computation error"},
                ]
            if host == "10.0.0.2":
                return [
                    {"seq": 1, "ts": 2000.0, "time": "10:16:40", "project": "SRBase", "priority": "1", "severity": "info", "body": "Starting work"},
                ]
            return []

        with patch.object(boinc_rpc, "get_messages", side_effect=fake_msgs):
            merged = fleet_poller.poll_fleet_messages(hosts, limit=50)
        self.assertEqual([m["host_name"] for m in merged], ["Ryzen-01", "Server-02", "Ryzen-01"])
        filtered = boinc_rpc.filter_messages(merged, mode="all", query="server-02")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["project"], "SRBase")
        exported = boinc_rpc.format_messages_text(merged)
        self.assertIn("[Ryzen-01", exported)
        self.assertIn("[Server-02", exported)

    def test_poll_fleet_transfers_aggregates_and_annotates_hosts(self):
        hosts = [
            {"name": "Ryzen-01", "host": "10.0.0.1", "passwd": "p1"},
            {"name": "Server-02", "host": "10.0.0.2", "passwd": "p2"},
            {"name": "Offline-03", "host": "10.0.0.3", "passwd": "p3"},
        ]

        def fake_xfers(cwd=None, host=None, passwd=None):
            if host == "10.0.0.1":
                return [{"name": "file_a.dat", "project_url": "https://pg/", "direction": "Upload", "size_mb": 4.2, "fraction": 0.6, "status": "Active (120 KB/s)"}]
            if host == "10.0.0.2":
                return [{"name": "file_b.bin", "project_url": "https://sr/", "direction": "Download", "size_mb": 1.5, "fraction": 0.0, "status": "Pending"}]
            raise RuntimeError("Unreachable")

        with patch.object(boinc_rpc, "get_file_transfers", side_effect=fake_xfers):
            combined, online_c, total_c = fleet_poller.poll_fleet_transfers(hosts)
        self.assertEqual((online_c, total_c), (2, 3))
        self.assertEqual(len(combined), 2)
        self.assertEqual(combined[0]["host_name"], "Ryzen-01")
        self.assertEqual(combined[0]["host_addr"], "10.0.0.1")
        self.assertEqual(combined[0]["host_passwd"], "p1")
        self.assertEqual(combined[1]["host_name"], "Server-02")
        self.assertEqual(combined[1]["host_idx"], 1)


if __name__ == "__main__":
    unittest.main()
