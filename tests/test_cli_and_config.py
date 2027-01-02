import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from cli import terminal_box, terminal_props, terminal_theme, terminal_views
from core import config_manager, prefixes


class TestCliAndConfig(unittest.TestCase):
    def test_visible_width_and_truncate(self):
        colored = f"{terminal_theme.RED}hello{terminal_theme.RESET}"
        self.assertEqual(terminal_theme.visible_width(colored), 5)
        self.assertEqual(terminal_box.truncate("abcdefghij", 7), "abcd...")
        self.assertEqual(terminal_box.truncate("abc", 7), "abc")

    def test_render_box_enforces_min_width(self):
        box = terminal_box.render_box(["hi", None, "there"], bg_ansi="")
        lines = box.splitlines()
        self.assertEqual(len(lines), 5)
        # Top border: ╭ + (76 + 2) dashes + ╮
        self.assertEqual(terminal_theme.visible_width(lines[0]), terminal_box.MIN_BOX_WIDTH + 4)

    def test_make_progress_bar_handles_invalid_and_bounds(self):
        na_bar = terminal_box.make_progress_bar("bad", width=10)
        self.assertIn("N/A", na_bar)
        full_bar = terminal_box.make_progress_bar(1.5, width=10)
        self.assertIn("100.0%", full_bar)

    def test_config_manager_save_and_merge_defaults(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "config.json")
            with patch.object(config_manager, "CONFIG_DIR", tmpdir), \
                 patch.object(config_manager, "CONFIG_PATH", cfg_path):
                cfg = config_manager.load_config()
                self.assertEqual(cfg["refresh_seconds"], 2)
                self.assertTrue(os.path.isfile(cfg_path))

                cfg["refresh_seconds"] = 5
                cfg["theme"]["preset"] = "Nord"
                config_manager.save_config(cfg)

                reloaded = config_manager.load_config()
                self.assertEqual(reloaded["refresh_seconds"], 5)
                self.assertEqual(reloaded["theme"]["preset"], "Nord")
                self.assertIn("accent_hex", reloaded["theme"])

    def test_parse_official_projects_xml_sorted(self):
        xml_text = """<projects>
  <project><name>Rosetta@home</name><url>https://boinc.bakerlab.org/rosetta/</url><general_area>Biology</general_area></project>
  <project><name>Asteroids@home</name><url>https://asteroidsathome.net/boinc/</url><general_area>Astronomy</general_area></project>
  <project><name>MissingURL</name><url></url></project>
</projects>"""
        parsed = prefixes._parse_projects_xml(xml_text)
        self.assertEqual([p["name"] for p in parsed], ["Asteroids@home", "Rosetta@home"])

    def test_fleet_tab_bulk_action_hitboxes(self):
        fleet_rows = [{
            "idx": 0,
            "name": "Local",
            "host": "localhost",
            "online": True,
            "error": None,
            "running": 2,
            "queued": 3,
            "rac": 1200.0,
            "host_credit": 5000.0,
            "cpu_mode": "auto",
            "gpu_mode": "always",
            "net_mode": "auto",
            "cpu_pct": 25.0,
            "mem_pct": 40.0,
            "max_temp": 60.0,
            "gpu_watts": 120.0,
        }]
        rendered = terminal_views.build_dashboard(
            all_tasks=[],
            projects=[],
            transfers=[],
            messages=[],
            hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "always", "network_mode": "auto"},
            active_host={"name": "Local", "host": None},
            host_idx=0,
            host_count=1,
            active_tab=4,
            cfg={"refresh_seconds": 2},
            error=None,
            fleet_rows=fleet_rows,
        )
        lines = rendered.splitlines()
        actions = {act: (r_min, c_min, c_max) for r_min, _r_max, c_min, c_max, act in terminal_box._hitboxes}
        for key, label in (
            ("FLEET_BULK", "[ f: Bulk Actions ]"),
            ("FLEET_UPDATE_ALL", "[ Update Projects ]"),
            ("FLEET_RETRY_XFERS", "[ Retry Transfers ]"),
        ):
            self.assertIn(key, actions)
            r_min, c_min, c_max = actions[key]
            plain = terminal_theme.ANSI_RE.sub("", lines[r_min - 1])
            self.assertEqual(plain[c_min - 1 : c_max], label)

    def test_compute_scroll_window_bounds(self):
        self.assertEqual(terminal_box.compute_scroll_window(0, 5, 10, 2), (0, 0, 0, 0))
        self.assertEqual(terminal_box.compute_scroll_window(5, 3, 10, 0), (0, 5, 3, 0))
        self.assertEqual(terminal_box.compute_scroll_window(50, 28, 10, 0), (19, 29, 28, 19))
        self.assertEqual(terminal_box.compute_scroll_window(50, 5, 10, 20), (5, 15, 5, 5))
        self.assertEqual(terminal_box.compute_scroll_window(50, 99, 10, 0), (40, 50, 49, 40))

    def test_all_tasks_windowed_scroll_and_project_hitbox(self):
        tasks = [
            {
                "app": "App",
                "name": f"task_{i}",
                "state_key": "queued",
                "state_label": "Queued",
                "fraction": 0.0,
                "remaining": "0:10:00",
            }
            for i in range(40)
        ]
        projects = [{
            "name": "ProjOne",
            "url": "https://p1.example/",
            "user_credit": "100.0",
            "host_credit": "50.0",
            "rac": "10.0",
            "status_key": "active",
            "status_label": "Active",
            "suspended": False,
            "no_new_tasks": False,
        }]
        rendered = terminal_views.build_dashboard(
            all_tasks=tasks,
            projects=projects,
            transfers=[],
            messages=[],
            hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None},
            host_idx=0,
            host_count=1,
            active_tab=1,
            cfg={"refresh_seconds": 2},
            error=None,
            selected_row=32,
            scroll_offset=0,
            window_size=10,
        )
        self.assertIn("Showing 24-33 of 40", rendered)
        self.assertIn("task_32", rendered)
        self.assertNotIn("task_0 ", rendered)
        acts = {act for *_, act in terminal_box._hitboxes}
        self.assertIn("PROJ_SEL_0", acts)
        self.assertIn("SEL_23", acts)
        self.assertIn("SEL_32", acts)
        self.assertNotIn("SEL_0", acts)

    def test_prompt_project_properties_actions(self):
        proj = {
            "name": "ProjOne",
            "url": "https://p1.example/",
            "status_label": "Active",
            "suspended": False,
            "no_new_tasks": False,
        }
        with redirect_stdout(io.StringIO()), \
             patch("builtins.input", return_value="s"), \
             patch("core.boinc_actions.project_action", return_value=(True, "OK")) as mock_act:
            msg = terminal_props.prompt_project_properties([proj], host="h1", selected_idx=0)
        self.assertEqual(msg, "Suspended ProjOne")
        mock_act.assert_called_once_with("https://p1.example/", "suspend", cwd=None, host="h1", passwd=None)

        with redirect_stdout(io.StringIO()), \
             patch("builtins.input", return_value="n"), \
             patch("core.boinc_actions.project_action", return_value=(True, "OK")) as mock_act2:
            msg2 = terminal_props.prompt_project_properties([proj], host="h1", selected_idx=0)
        self.assertEqual(msg2, "No New Tasks: ProjOne")
        mock_act2.assert_called_once_with("https://p1.example/", "nomorework", cwd=None, host="h1", passwd=None)

        with redirect_stdout(io.StringIO()), \
             patch("builtins.input", side_effect=["r", "n"]), \
             patch("core.boinc_actions.project_action", return_value=(True, "OK")) as mock_act3:
            msg3 = terminal_props.prompt_project_properties([proj], host="h1", selected_idx=0)
        self.assertEqual(msg3, "Cancelled")
        mock_act3.assert_not_called()

        with redirect_stdout(io.StringIO()), \
             patch("builtins.input", side_effect=["r", "y"]), \
             patch("core.boinc_actions.project_action", return_value=(True, "OK")) as mock_act4:
            msg4 = terminal_props.prompt_project_properties([proj], host="h1", selected_idx=0)
        self.assertEqual(msg4, "Reset ProjOne")
        mock_act4.assert_called_once_with("https://p1.example/", "reset", cwd=None, host="h1", passwd=None)

    def test_event_log_filter_header_and_badges(self):
        msgs = [
            {"seq": 1, "time": "10:00:00", "project": "BOINC", "priority": "1", "severity": "info", "body": "General prefs"},
            {"seq": 2, "time": "10:00:01", "project": "Proj", "priority": "1", "severity": "ok", "body": "Task finished"},
            {"seq": 3, "time": "10:00:02", "project": "Proj", "priority": "3", "severity": "warn", "body": "Scheduler backoff"},
            {"seq": 4, "time": "10:00:03", "project": "Proj", "priority": "2", "severity": "error", "body": "Download failed"},
        ]
        rendered_all = terminal_views.build_dashboard(
            all_tasks=[], projects=[], transfers=[], messages=msgs, hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=0, cfg={"refresh_seconds": 2, "message_count": 6}, error=None,
            log_filter="all",
        )
        self.assertIn("[OK ]", rendered_all)
        self.assertIn("[WRN]", rendered_all)
        self.assertIn("[ERR]", rendered_all)
        self.assertLess(rendered_all.index("General prefs"), rendered_all.index("Download failed"))

        rendered_warn = terminal_views.build_dashboard(
            all_tasks=[], projects=[], transfers=[], messages=msgs, hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=0, cfg={"refresh_seconds": 2, "message_count": 6}, error=None,
            log_filter="warn",
        )
        lines = rendered_warn.splitlines()
        actions = {act: (r_min, c_min, c_max) for r_min, _r_max, c_min, c_max, act in terminal_box._hitboxes}
        self.assertIn("CYCLE_LOG_FILTER", actions)
        r_min, c_min, c_max = actions["CYCLE_LOG_FILTER"]
        plain = terminal_theme.ANSI_RE.sub("", lines[r_min - 1])
        self.assertEqual(plain[c_min - 1 : c_max], "[ m: Warn+Err ]")
        self.assertIn("(2/4)", rendered_warn)
        self.assertIn("Scheduler backoff", rendered_warn)
        self.assertIn("Download failed", rendered_warn)
        self.assertNotIn("General prefs", rendered_warn)
        self.assertNotIn("Task finished", rendered_warn)

    def test_all_tasks_filter_and_sort_hitboxes(self):
        tasks = [
            {"app": "Beta", "name": "t_b", "state_key": "queued", "state_label": "Queued", "fraction": 0.1, "elapsed": "0:01:00", "cpu": "0:00:50", "remaining": "0:05:00", "remaining_sec": 300.0},
            {"app": "Alpha", "name": "t_a", "state_key": "running", "state_label": "Running", "fraction": 0.8, "elapsed": "0:05:00", "cpu": "0:04:50", "remaining": "0:02:00", "remaining_sec": 120.0},
            {"app": "Alpha", "name": "t_c", "state_key": "error", "state_label": "Compute Error", "fraction": 0.2, "elapsed": "0:02:00", "cpu": "0:01:50", "remaining": "0:01:00", "remaining_sec": 60.0},
        ]
        rendered = terminal_views.build_dashboard(
            all_tasks=tasks, projects=[], transfers=[], messages=[], hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=1, cfg={"refresh_seconds": 2}, error=None,
            task_filter="running", task_sort="remaining", task_sort_desc=False,
        )
        lines = rendered.splitlines()
        actions = {act: (r_min, c_min, c_max) for r_min, _r_max, c_min, c_max, act in terminal_box._hitboxes}
        self.assertIn("CYCLE_TASK_FILTER", actions)
        r_min, c_min, c_max = actions["CYCLE_TASK_FILTER"]
        self.assertEqual(terminal_theme.ANSI_RE.sub("", lines[r_min - 1])[c_min - 1 : c_max], "[ /: Filter: Running ]")
        for col in ("SORT_app", "SORT_name", "SORT_state", "SORT_progress", "SORT_remaining"):
            self.assertIn(col, actions)
        r_rem, c_rem_min, c_rem_max = actions["SORT_remaining"]
        self.assertEqual(
            terminal_theme.ANSI_RE.sub("", lines[r_rem - 1])[c_rem_min - 1 : c_rem_max].strip(),
            "REMAINING ▲",
        )
        self.assertIn("(1/3)", rendered)
        self.assertIn("t_a", rendered)
        self.assertNotIn("t_b", rendered)

        rendered_run = terminal_views.build_dashboard(
            all_tasks=tasks, projects=[], transfers=[], messages=[], hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=0, cfg={"refresh_seconds": 2}, error=None,
            task_sort="progress", task_sort_desc=True,
        )
        run_lines = rendered_run.splitlines()
        run_actions = {act: (r_min, c_min, c_max) for r_min, _r_max, c_min, c_max, act in terminal_box._hitboxes}
        for col in ("SORT_app", "SORT_name", "SORT_progress", "SORT_elapsed", "SORT_cpu", "SORT_remaining"):
            self.assertIn(col, run_actions)
        rp, cp_min, cp_max = run_actions["SORT_progress"]
        self.assertEqual(
            terminal_theme.ANSI_RE.sub("", run_lines[rp - 1])[cp_min - 1 : cp_max].strip(),
            "PROGRESS ▼",
        )

        rendered_empty = terminal_views.build_dashboard(
            all_tasks=tasks, projects=[], transfers=[], messages=[], hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=1, cfg={"refresh_seconds": 2}, error=None,
            task_filter="suspended", task_sort="default",
        )
        self.assertIn("No tasks matching filter 'Suspended' (3 total).", rendered_empty)

    def test_visual_alerts_in_header_tasks_and_fleet(self):
        import time
        soon = time.time() + 1800
        tasks = [
            {
                "app": "App", "name": "t_crit", "state_key": "running", "state_label": "Running",
                "fraction": 0.5, "elapsed": "0:10:00", "cpu": "0:09:00", "remaining": "0:05:00",
                "deadline_ts": soon,
            },
            {
                "app": "App", "name": "t_err", "state_key": "error", "state_label": "Compute Error",
                "fraction": 0.2, "elapsed": "0:01:00", "cpu": "0:00:50", "remaining": "0:00:00",
                "deadline_ts": 0.0,
            },
        ]
        fleet_rows = [{
            "idx": 0, "name": "Rig1", "host": "h1", "online": True, "error": None,
            "running": 1, "queued": 0, "errors": 1, "deadline_alerts": 1,
            "rac": 500.0, "host_credit": 1000.0, "cpu_mode": "auto", "gpu_mode": "auto",
            "net_mode": "auto", "cpu_pct": 50.0, "mem_pct": 40.0, "max_temp": 88.0, "gpu_watts": 200.0,
        }]
        rendered = terminal_views.build_dashboard(
            all_tasks=tasks, projects=[], transfers=[], messages=[], hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Rig1", "host": "h1"}, host_idx=0, host_count=1,
            active_tab=4, cfg={"refresh_seconds": 2}, error=None, fleet_rows=fleet_rows,
        )
        self.assertIn("✕ 1 Err", rendered)
        self.assertIn("! 1 Due", rendered)
        self.assertIn("! 1 Err, 1 Due, 1 Hot", rendered)
        self.assertIn("● Online!", rendered)

    def test_help_screen_and_tui_hitbox(self):
        from core import help_text

        titles = [sec for sec, _ in help_text.HELP_SECTIONS]
        self.assertIn("Navigation & Views", titles)
        self.assertIn("Event Log Filter, Search & Export", titles)
        self.assertIn("Mode, Status & Alert Indicators", titles)

        buf = io.StringIO()
        with redirect_stdout(buf), patch("builtins.input", return_value=""):
            res = terminal_props.show_help_screen()
        self.assertEqual(res, "")
        out = buf.getvalue()
        self.assertIn("HELP & SHORTCUTS", out)
        self.assertIn("[ERR]", out)
        self.assertIn("[WRN]", out)
        self.assertIn("[OK ]", out)

        rendered = terminal_views.build_dashboard(
            all_tasks=[], projects=[], transfers=[], messages=[], hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=0, cfg={"refresh_seconds": 2}, error=None,
        )
        lines = rendered.splitlines()
        actions = {act: (r_min, c_min, c_max) for r_min, _r_max, c_min, c_max, act in terminal_box._hitboxes}
        self.assertIn("HELP", actions)
        r_min, c_min, c_max = actions["HELP"]
        self.assertEqual(terminal_theme.ANSI_RE.sub("", lines[r_min - 1])[c_min - 1 : c_max], "? Help")

    def test_tui_snooze_badge_rendering(self):
        rendered = terminal_views.build_dashboard(
            all_tasks=[], projects=[], transfers=[], messages=[], hw=None,
            cc_status={
                "cpu_mode": "never", "cpu_delay": 3542.0, "cpu_snoozed": True,
                "gpu_mode": "never", "gpu_delay": 0.0, "gpu_snoozed": False,
                "network_mode": "auto", "net_delay": 0.0,
            },
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=0, cfg={"refresh_seconds": 2}, error=None,
        )
        plain = terminal_theme.ANSI_RE.sub("", rendered)
        self.assertIn("[CPU: Zzz 59:02]", plain)
        self.assertIn("[GPU: Never]", plain)

    def test_tui_context_aware_help_lines_fit_min_width(self):
        expected_tokens = {
            0: "Spc Pause",
            1: "/ Filter",
            2: "Spc Retry",
            3: "/ Status",
            4: "f Bulk Actions",
        }
        for tab_idx, token in expected_tokens.items():
            rendered = terminal_views.build_dashboard(
                all_tasks=[], projects=[], transfers=[], messages=[], hw=None,
                cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
                active_tab=tab_idx, cfg={"refresh_seconds": 2}, error=None,
            )
            help_plain = terminal_theme.ANSI_RE.sub("", rendered.splitlines()[2]).strip("│ ").strip()
            self.assertTrue(help_plain.startswith("? Help"))
            self.assertIn(token, help_plain)
            self.assertLessEqual(len(help_plain), terminal_box.MIN_BOX_WIDTH)

    def test_tui_show_disk_usage(self):
        fake_disk = {
            "total_bytes": 100.0,
            "free_bytes": 40.0,
            "boinc_other_bytes": 5.0,
            "projects_bytes": 15.0,
            "boinc_total_bytes": 20.0,
            "other_bytes": 40.0,
            "allowed_bytes": 30.0,
            "boinc_avail_bytes": 10.0,
            "total_str": "100.0 GB",
            "free_str": "40.0 GB",
            "boinc_other_str": "5.0 GB",
            "boinc_total_str": "20.0 GB",
            "other_str": "40.0 GB",
            "allowed_str": "30.0 GB",
            "boinc_avail_str": "10.0 GB",
            "projects": [
                {"name": "Einstein@Home", "url": "https://e/", "bytes": 15.0, "size_str": "15.0 GB", "share_boinc": 0.75}
            ],
        }
        buf = io.StringIO()
        with redirect_stdout(buf), \
             patch("core.boinc_rpc.get_disk_usage", return_value=(fake_disk, None)), \
             patch("builtins.input", return_value=""):
            res = terminal_props.show_disk_usage({"name": "Local", "host": None}, None)
        self.assertEqual(res, "")
        out = buf.getvalue()
        self.assertIn("DISK USAGE BREAKDOWN", out)
        self.assertIn("Einstein@Home", out)
        self.assertIn("15.0 GB", out)

    def test_tui_notices_view_and_unread_badge(self):
        fake_notices = [{
            "seq": 42,
            "title": "Maintenance",
            "body": "Back online soon",
            "project": "PrimeGrid",
            "category": "scheduler",
            "link": "https://primegrid.com/",
            "time_ts": 1700000000.0,
            "time_str": "2023-11-15 00:13",
        }]
        buf = io.StringIO()
        with redirect_stdout(buf), \
             patch("core.boinc_rpc.get_notices", return_value=(fake_notices, None)), \
             patch("builtins.input", return_value=""):
            res = terminal_props.show_notices({"name": "Local", "host": "notice_tui_test"}, None)
        self.assertEqual(res, "")
        out = buf.getvalue()
        self.assertIn("PROJECT NOTICES", out)
        self.assertIn("PrimeGrid", out)
        self.assertIn("Back online soon", out)

        rendered = terminal_views.build_dashboard(
            all_tasks=[], projects=[], transfers=[], messages=[], hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=0, cfg={"refresh_seconds": 2}, error=None,
            unread_notices=3,
        )
        self.assertIn("✉ 3 New", terminal_theme.ANSI_RE.sub("", rendered))

    def test_tui_statistics_view_and_chart_rendering(self):
        fake_stats = [
            {
                "name": "Einstein@Home",
                "url": "https://einsteinathome.org/",
                "latest": {"host_total": 15000.0, "host_rac": 1200.0, "user_total": 20000.0, "user_rac": 1800.0},
                "days": [
                    {"day_ts": 1700006400.0, "date_str": "2023-11-15", "short_date": "Nov 15", "host_total": 10000.0, "host_rac": 900.0, "user_total": 16000.0, "user_rac": 1500.0},
                    {"day_ts": 1700092800.0, "date_str": "2023-11-16", "short_date": "Nov 16", "host_total": 12500.0, "host_rac": 1050.0, "user_total": 18000.0, "user_rac": 1650.0},
                    {"day_ts": 1700179200.0, "date_str": "2023-11-17", "short_date": "Nov 17", "host_total": 15000.0, "host_rac": 1200.0, "user_total": 20000.0, "user_rac": 1800.0},
                ],
            },
            {
                "name": "PrimeGrid",
                "url": "https://primegrid.com/",
                "latest": {"host_total": 5000.0, "host_rac": 300.0, "user_total": 6000.0, "user_rac": 350.0},
                "days": [
                    {"day_ts": 1700179200.0, "date_str": "2023-11-17", "short_date": "Nov 17", "host_total": 5000.0, "host_rac": 300.0, "user_total": 6000.0, "user_rac": 350.0},
                ],
            },
        ]

        chart_lines = terminal_props.render_unicode_chart(fake_stats[0]["days"], metric="host_total", width=40, height=6)
        self.assertEqual(len(chart_lines), 8)  # 6 chart rows + axis + date labels
        self.assertIn("15.0k", terminal_theme.ANSI_RE.sub("", chart_lines[0]))
        self.assertIn("Nov 15", terminal_theme.ANSI_RE.sub("", chart_lines[-1]))
        self.assertIn("No daily data", terminal_props.render_unicode_chart([], metric="host_total")[0])

        buf = io.StringIO()
        with redirect_stdout(buf), \
             patch("core.boinc_rpc.get_statistics", return_value=(fake_stats, None)), \
             patch("builtins.input", side_effect=["m", "n", ""]):
            res = terminal_props.show_statistics({"name": "Local", "host": None}, None)
        self.assertEqual(res, "")
        out = terminal_theme.ANSI_RE.sub("", buf.getvalue())
        self.assertIn("CREDIT STATISTICS", out)
        self.assertIn("Einstein@Home", out)
        self.assertIn("Host Avg (RAC)", out)
        self.assertIn("PrimeGrid", out)

    def test_event_log_search_and_export_hitboxes_and_prompts(self):
        msgs = [
            {"seq": 1, "time": "10:00:00", "project": "BOINC", "priority": "1", "severity": "info", "body": "General prefs"},
            {"seq": 2, "time": "10:00:02", "project": "Proj", "priority": "3", "severity": "warn", "body": "Scheduler backoff"},
            {"seq": 3, "time": "10:00:03", "project": "Proj", "priority": "2", "severity": "error", "body": "Download failed"},
        ]
        rendered = terminal_views.build_dashboard(
            all_tasks=[], projects=[], transfers=[], messages=msgs, hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=0, cfg={"refresh_seconds": 2, "message_count": 6}, error=None,
            log_filter="warn", log_query="download",
        )
        lines = rendered.splitlines()
        actions = {act: (r_min, c_min, c_max) for r_min, _r_max, c_min, c_max, act in terminal_box._hitboxes}
        for act, expected in (
            ("CYCLE_LOG_FILTER", "[ m: Warn+Err ]"),
            ("LOG_SEARCH", '[ M: "download" ]'),
            ("LOG_EXPORT", "[ e: Export ]"),
        ):
            self.assertIn(act, actions)
            r_min, c_min, c_max = actions[act]
            plain = terminal_theme.ANSI_RE.sub("", lines[r_min - 1])
            self.assertEqual(plain[c_min - 1 : c_max], expected)
        self.assertIn("(1/3)", rendered)
        self.assertIn("Download failed", rendered)
        self.assertNotIn("Scheduler backoff", rendered)

        with redirect_stdout(io.StringIO()), patch("builtins.input", return_value="cuda"):
            self.assertEqual(terminal_props.prompt_log_search(""), "cuda")

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "exported.txt")
            with redirect_stdout(io.StringIO()), patch("builtins.input", side_effect=["f", out_path]):
                res = terminal_props.prompt_log_export(msgs, "warn", "download", {"name": "Local"})
            self.assertIn("Saved 1 line(s)", res)
            with open(out_path, "r", encoding="utf-8") as f:
                saved = f.read()
            self.assertIn("Download failed", saved)
            self.assertNotIn("Scheduler backoff", saved)

    def test_all_tasks_search_marked_and_resources_tui(self):
        tasks = [
            {
                "app": "GPU App", "name": "gpu_t1", "project": "Einstein@Home",
                "project_url": "https://e/", "resources": "0.5 CPUs + 1 NVIDIA GPU",
                "resources_short": "0.5C+1NV", "state_key": "running", "state_label": "Running",
                "fraction": 0.6, "elapsed": "0:05:00", "cpu": "0:01:00", "remaining": "0:03:00",
            },
            {
                "app": "CPU App", "name": "cpu_t2", "project": "PrimeGrid",
                "project_url": "https://p/", "resources": "",
                "resources_short": "1 CPU", "state_key": "queued", "state_label": "Queued",
                "fraction": 0.0, "elapsed": "0:00:00", "cpu": "0:00:00", "remaining": "0:20:00",
            },
        ]
        rendered = terminal_views.build_dashboard(
            all_tasks=tasks, projects=[], transfers=[], messages=[], hw=None,
            cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
            active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
            active_tab=1, cfg={"refresh_seconds": 2}, error=None,
            task_filter="all", task_query="nvidia", marked_tasks={("https://e/", "gpu_t1")},
        )
        lines = rendered.splitlines()
        actions = {act: (r_min, c_min, c_max) for r_min, _r_max, c_min, c_max, act in terminal_box._hitboxes}
        self.assertIn("TASK_SEARCH", actions)
        r_min, c_min, c_max = actions["TASK_SEARCH"]
        self.assertEqual(terminal_theme.ANSI_RE.sub("", lines[r_min - 1])[c_min - 1 : c_max], '[ \\: "nvidia" ]')
        plain = terminal_theme.ANSI_RE.sub("", rendered)
        self.assertIn("Marked 1 task(s):", plain)
        self.assertIn("✓", plain)
        self.assertIn("gpu_t1", plain)
        self.assertNotIn("cpu_t2", plain)

    def test_notification_tracker_baseline_and_alerts(self):
        from core.notifications import NotificationTracker

        tr = NotificationTracker()
        # Baseline poll with existing error & notice must not fire alerts
        self.assertIsNone(tr.check_tasks("h1", "Rig1", [{"name": "old_err", "state_key": "error"}]))
        self.assertIsNone(tr.check_notices("h1", "Rig1", [{"seq": 10, "project": "BOINC", "title": "Old"}]))

        # Same error repeated -> no duplicate alert
        self.assertIsNone(tr.check_tasks("h1", "Rig1", [{"name": "old_err", "state_key": "error"}]))

        # New error task appears -> single alert
        a1 = tr.check_tasks("h1", "Rig1", [
            {"name": "old_err", "state_key": "error"},
            {"name": "new_err_1", "state_key": "error"},
        ])
        self.assertIsNotNone(a1)
        self.assertIn("Rig1", a1[0])
        self.assertIn("new_err_1", a1[1])

        # Multiple new errors at once -> summarized alert
        a2 = tr.check_tasks("h1", "Rig1", [
            {"name": "e_a", "state_key": "error"},
            {"name": "e_b", "state_key": "error"},
            {"name": "e_c", "state_key": "error"},
        ])
        self.assertIn("(3)", a2[0])
        self.assertIn("+1 more", a2[1])

        # New notice arrives -> alert fires once
        n1 = tr.check_notices("h1", "Rig1", [
            {"seq": 12, "project": "PrimeGrid", "title": "Challenge starts"},
            {"seq": 10, "project": "BOINC", "title": "Old"},
        ])
        self.assertIsNotNone(n1)
        self.assertIn("PrimeGrid", n1[0])
        self.assertIn("Challenge starts", n1[1])
        self.assertIsNone(tr.check_notices("h1", "Rig1", [
            {"seq": 12, "project": "PrimeGrid", "title": "Challenge starts"},
        ]))

    def test_tui_suspend_reason_banner_fits_min_width(self):
        cfg = {
            "refresh_seconds": 2,
            "theme": {"preset": "Xed Cobalt", "bg_hex": "#001b33", "accent_hex": "#00d7ff"},
        }
        cc_st = {
            "cpu_mode": "auto",
            "gpu_mode": "auto",
            "network_mode": "auto",
            "cpu_suspend_code": 0,
            "gpu_suspend_code": 2,
            "net_suspend_code": 0,
            "cpu_suspend_reason": "",
            "gpu_suspend_reason": "Computer in use",
            "net_suspend_reason": "",
        }
        with patch("shutil.get_terminal_size", return_value=os.terminal_size((80, 30))):
            out = terminal_views.build_dashboard(
                all_tasks=[],
                projects=[],
                transfers=[],
                messages=[],
                hw=None,
                cc_status=cc_st,
                active_host={"name": "Localhost", "host": None},
                host_idx=0,
                host_count=1,
                active_tab=0,
                cfg=cfg,
                error=None,
            )
        self.assertIn("GPU paused: Computer in use", out)
        widths = {terminal_theme.visible_width(ln) for ln in out.splitlines()}
        self.assertEqual(len(widths), 1, f"Inconsistent TUI box widths: {widths}")

    def test_tui_project_properties_renders_and_opens_gui_url(self):
        projs = [{
            "name": "PrimeGrid",
            "url": "https://www.primegrid.com/",
            "status_label": "Active",
            "suspended": False,
            "no_new_tasks": False,
            "gui_urls": [
                {"name": "Your account", "description": "Account", "url": "https://www.primegrid.com/home.php"},
                {"name": "Team", "description": "Team page", "url": "https://www.primegrid.com/team.php"},
            ],
        }]
        buf = io.StringIO()
        with patch("builtins.input", return_value="1"), patch("cli.terminal_props.open_url", return_value=True) as m_open, redirect_stdout(buf):
            res = terminal_props.prompt_project_properties(projs, selected_idx=0)
        rendered = buf.getvalue()
        self.assertIn("Web Links:", rendered)
        self.assertIn("Your account", rendered)
        self.assertIn("https://www.primegrid.com/home.php", rendered)
        m_open.assert_called_once_with("https://www.primegrid.com/home.php")
        self.assertEqual(res, "Opened Your account")

    def test_tui_fleet_aggregate_cpu_gpu_and_rac_per_watt(self):
        cfg = {
            "refresh_seconds": 2,
            "theme": {"preset": "Xed Cobalt", "bg_hex": "#001b33", "accent_hex": "#00d7ff"},
        }
        fleet_rows = [{
            "idx": 0, "name": "Rig1", "host": "localhost", "online": True,
            "running": 5, "running_cpu": 3, "running_gpu": 2, "queued": 7,
            "errors": 0, "deadline_alerts": 0, "rac": 240000.0,
            "cpu_mode": "auto", "gpu_mode": "auto", "net_mode": "auto",
            "cpu_pct": 80.0, "mem_pct": 40.0, "max_temp": 71.0, "gpu_watts": 200.0,
        }]
        with patch("shutil.get_terminal_size", return_value=os.terminal_size((80, 30))):
            out = terminal_views.build_dashboard(
                all_tasks=[], projects=[], transfers=[], messages=[], hw=None,
                cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                active_host={"name": "Rig1", "host": None}, host_idx=0, host_count=1,
                active_tab=4, cfg=cfg, error=None, fleet_rows=fleet_rows,
            )
        self.assertIn("5 Run (3C+2G)", out)
        self.assertIn("200.0W", out)
        self.assertIn("RAC/W", out)
        widths = {terminal_theme.visible_width(ln) for ln in out.splitlines()}
        self.assertEqual(len(widths), 1, f"Inconsistent TUI Fleet box widths: {widths}")

    def test_notification_tracker_temp_hysteresis_and_host_offline(self):
        from core.notifications import NotificationTracker

        tr = NotificationTracker()
        # Baseline offline does not alert on startup
        self.assertIsNone(tr.check_host_online("h_down", "DownRig", False, "Timeout"))
        self.assertIsNone(tr.check_host_online("h_down", "DownRig", False, "Timeout"))

        # Online -> offline fires once; repeated offline stays silent; recovery re-arms
        self.assertIsNone(tr.check_host_online("h1", "Rig1", True))
        off1 = tr.check_host_online("h1", "Rig1", False, "Connection refused")
        self.assertIsNotNone(off1)
        self.assertIn("Offline", off1[0])
        self.assertIn("Connection refused", off1[1])
        self.assertIsNone(tr.check_host_online("h1", "Rig1", False, "Connection refused"))
        self.assertIsNone(tr.check_host_online("h1", "Rig1", True))
        off2 = tr.check_host_online("h1", "Rig1", False, "Timed out")
        self.assertIsNotNone(off2)

        # Temperature alert with hysteresis & cooldown
        hw_hot = {"cpu_temp": 86.0, "gpus": [{"vendor": "NVIDIA", "temp": 91.5}]}
        t1 = tr.check_temperatures("h1", "Rig1", hw_hot, cpu_limit=85, gpu_limit=90, hysteresis=3, cooldown_sec=300, now=100.0)
        self.assertIsNotNone(t1)
        self.assertIn("CPU: 86.0°C", t1[1])
        self.assertIn("NVIDIA: 91.5°C", t1[1])

        # Still hot within cooldown -> suppressed
        self.assertIsNone(
            tr.check_temperatures("h1", "Rig1", hw_hot, cpu_limit=85, gpu_limit=90, hysteresis=3, cooldown_sec=300, now=150.0)
        )
        # Slight dip inside hysteresis band (84°C vs 85-3=82°C) -> still suppressed on bounce back
        self.assertIsNone(
            tr.check_temperatures("h1", "Rig1", {"cpu_temp": 84.0, "gpus": [{"vendor": "NVIDIA", "temp": 89.0}]}, cpu_limit=85, gpu_limit=90, hysteresis=3, cooldown_sec=300, now=160.0)
        )
        self.assertIsNone(
            tr.check_temperatures("h1", "Rig1", hw_hot, cpu_limit=85, gpu_limit=90, hysteresis=3, cooldown_sec=300, now=170.0)
        )
        # Cool below hysteresis (81°C) -> re-arms CPU alert immediately on next spike
        self.assertIsNone(
            tr.check_temperatures("h1", "Rig1", {"cpu_temp": 81.0, "gpus": [{"vendor": "NVIDIA", "temp": 89.0}]}, cpu_limit=85, gpu_limit=90, hysteresis=3, cooldown_sec=300, now=180.0)
        )
        t2 = tr.check_temperatures("h1", "Rig1", {"cpu_temp": 85.5, "gpus": [{"vendor": "NVIDIA", "temp": 89.0}]}, cpu_limit=85, gpu_limit=90, hysteresis=3, cooldown_sec=300, now=190.0)
        self.assertIsNotNone(t2)
        self.assertIn("CPU: 85.5°C", t2[1])

        # Past cooldown while continuously hot -> fires reminder
        t3 = tr.check_temperatures("h1", "Rig1", hw_hot, cpu_limit=85, gpu_limit=90, hysteresis=3, cooldown_sec=300, now=500.0)
        self.assertIsNotNone(t3)

        # Fleet max temp helper
        ft1 = tr.check_fleet_max_temp("h2", "Rig2", 88.0, limit=85, now=100.0)
        self.assertIsNotNone(ft1)
        self.assertIn("88.0°C", ft1[1])
        self.assertIsNone(tr.check_fleet_max_temp("h2", "Rig2", 88.0, limit=85, now=120.0))

    def test_rich_sys_and_gpu_telemetry_and_responsive_tui(self):
        from core import ssh_telemetry, sys_info

        # format_uptime & format_cores_threads edge cases
        self.assertEqual(ssh_telemetry.format_uptime(14 * 86400 + 6 * 3600 + 120), "14d 6h")
        self.assertEqual(ssh_telemetry.format_uptime(5 * 3600 + 22 * 60), "5h 22m")
        self.assertEqual(ssh_telemetry.format_uptime(42 * 60), "42m")
        self.assertIsNone(ssh_telemetry.format_uptime(None))
        self.assertIsNone(ssh_telemetry.format_uptime(-5))
        self.assertEqual(ssh_telemetry.format_cores_threads(16, 32), "16C / 32T")
        self.assertEqual(ssh_telemetry.format_cores_threads(16, 32, compact=True), "16C/32T")
        self.assertEqual(ssh_telemetry.format_cores_threads(None, 8), "8T")

        # Remote probe script must compile cleanly
        compile(ssh_telemetry._REMOTE_PROBE, "<remote_probe>", "exec")

        # Mocked nvidia-smi with fan, clock, and model name
        fake_nv = "88, 2048, 12288, 67, 185.5, 250.0, 62, 2490, NVIDIA GeForce RTX 4070\n"
        with patch("shutil.which", return_value="/usr/bin/nvidia-smi"), patch(
            "subprocess.run", return_value=type("R", (), {"stdout": fake_nv})()
        ):
            gpus = sys_info.get_nvidia_gpus()
        self.assertEqual(len(gpus), 1)
        self.assertEqual(gpus[0]["name"], "NVIDIA GeForce RTX 4070")
        self.assertAlmostEqual(gpus[0]["fan_pct"], 62.0)
        self.assertAlmostEqual(gpus[0]["clock_mhz"], 2490.0)

        hw = {
            "cpu_pct": 75.0,
            "load_str": "4.10, 3.90, 3.70",
            "cpu_freq_ghz": 4.35,
            "cpu_cores": 16,
            "cpu_threads": 32,
            "uptime_str": "14d 6h",
            "mem_pct": 50.0,
            "mem_used_gb": 16.0,
            "mem_total_gb": 32.0,
            "cpu_temp": 66.0,
            "gpus": gpus,
            "ssh_error": None,
        }
        wide_lines = terminal_views.format_hardware_lines(hw, {"name": "Localhost"}, target_w=145)
        self.assertIn("16C/32T", wide_lines[0])
        self.assertIn("4.35GHz", wide_lines[0])
        self.assertIn("14d 6h", wide_lines[0])
        self.assertIn("62%", wide_lines[1])
        self.assertIn("2490MHz", wide_lines[1])
        # Verify every │ separator aligns vertically across SYS and GPU rows
        import re
        ansi_re = re.compile(r"\x1b\[[0-9;]*m")
        sys_pipes = [i for i, ch in enumerate(ansi_re.sub("", wide_lines[0])) if ch == "│"]
        gpu_pipes = [i for i, ch in enumerate(ansi_re.sub("", wide_lines[1])) if ch == "│"]
        self.assertEqual(sys_pipes, gpu_pipes)
        self.assertEqual(len(sys_pipes), 5)

        narrow_lines = terminal_views.format_hardware_lines(hw, {"name": "Localhost"}, target_w=115)
        self.assertIn("16C/32T", narrow_lines[0])
        self.assertNotIn("4.35GHz", narrow_lines[0])
        self.assertNotIn("2490MHz", narrow_lines[1])

    def test_gtk_theme_font_scale_and_log_font_size(self):
        from gui import gtk_theme

        self.assertEqual(config_manager.DEFAULT_CONFIG["ui_font_scale"], 100)
        self.assertEqual(config_manager.DEFAULT_CONFIG["log_font_size"], 12)
        self.assertEqual(gtk_theme.clamp_font_settings(50, 4), (80, 8))
        self.assertEqual(gtk_theme.clamp_font_settings(300, 99), (200, 24))
        self.assertEqual(gtk_theme.clamp_font_settings("bad", None), (100, 12))

        css = gtk_theme.build_css("#001b33", "#00d7ff", ui_font_scale=130, log_font_size=14)
        self.assertIn("font-size: 130%;", css)
        self.assertIn("font-size: 14pt;", css)
        self.assertIn("font-size: 1.05em;", css)
        self.assertNotIn("font-size: 12px", css)

    def test_tui_app_version_and_responsive_deadline_column(self):
        from core.boinc_rpc import format_deadline_short

        dl_ts = 1766590000.0
        dl_short = format_deadline_short(dl_ts)
        tasks = [
            {
                "app": "PPS (Sieve)", "app_display": "PPS (Sieve) 1.45", "ver_num": "145", "ver_str": "1.45",
                "name": "pps_wu_001", "project": "PrimeGrid", "project_url": "https://pg/",
                "resources": "1 NVIDIA GPU", "resources_short": "1NV",
                "state_key": "running", "state_label": "Running",
                "fraction": 0.5, "elapsed": "0:10:00", "cpu": "0:09:00", "remaining": "0:10:00",
                "deadline_ts": dl_ts, "deadline_short": dl_short,
            }
        ]
        with patch("shutil.get_terminal_size", return_value=os.terminal_size((145, 35))):
            wide = terminal_views.build_dashboard(
                all_tasks=tasks, projects=[], transfers=[], messages=[], hw=None,
                cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
                active_tab=0, cfg={"refresh_seconds": 2}, error=None,
            )
            wide_plain = terminal_theme.ANSI_RE.sub("", wide)
            self.assertIn("PPS (Sieve) 1.45", wide_plain)
            self.assertIn("DEADLINE", wide_plain)
            self.assertIn(dl_short, wide_plain)
            actions = {act for *_coords, act in terminal_box._hitboxes}
            self.assertIn("SORT_deadline", actions)

        with patch("shutil.get_terminal_size", return_value=os.terminal_size((100, 35))):
            narrow = terminal_views.build_dashboard(
                all_tasks=tasks, projects=[], transfers=[], messages=[], hw=None,
                cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                active_host={"name": "Local", "host": None}, host_idx=0, host_count=1,
                active_tab=0, cfg={"refresh_seconds": 2}, error=None,
            )
            narrow_plain = terminal_theme.ANSI_RE.sub("", narrow)
            self.assertIn("PPS (Sieve) 1.45", narrow_plain)
            self.assertNotIn("DEADLINE", narrow_plain)

    def test_open_url_linux_detached_fallback_and_validation(self):
        from core import version as ver_mod

        self.assertFalse(ver_mod.open_url(""))
        self.assertFalse(ver_mod.open_url("file:///etc/passwd"))
        self.assertFalse(ver_mod.open_url("javascript:alert(1)"))

        # Linux: xdg-open returns non-zero -> falls back to gio open cleanly in detached session
        calls = []
        done = []

        class _FakeProc:
            def __init__(self, cmd):
                self._cmd = cmd

            def wait(self):
                rc = 1 if self._cmd[0] == "xdg-open" else 0
                if rc == 0:
                    done.append(True)
                return rc

        def _fake_popen(cmd, **kwargs):
            calls.append((cmd, kwargs))
            return _FakeProc(cmd)

        class _SyncThread:
            def __init__(self, target, **_kw):
                self._target = target

            def start(self):
                self._target()

        with patch("core.version.shutil.which", side_effect=lambda b: f"/usr/bin/{b}"), \
             patch("core.version.subprocess.Popen", side_effect=_fake_popen), \
             patch("core.version.threading.Thread", _SyncThread):
            ok = ver_mod.open_url("https://www.primegrid.com/", platform_name="linux")

        self.assertTrue(ok)
        self.assertEqual([c[0] for c in calls], [
            ["xdg-open", "https://www.primegrid.com/"],
            ["gio", "open", "https://www.primegrid.com/"],
        ])
        self.assertTrue(calls[0][1]["start_new_session"])
        self.assertTrue(calls[0][1]["close_fds"])
        self.assertEqual(done, [True])

    def test_hidpi_dialog_scaling_and_tui_host_picker_and_fleet_view(self):
        import json
        from cli import terminal_props
        from gui import gtk_theme

        class _FakeWin:
            def __init__(self, cfg=None, parent=None):
                self.cfg = cfg
                self._p = parent

            def get_transient_for(self):
                return self._p

        self.assertEqual(gtk_theme.scale_dialog_size(100, 600, 480), (600, 480))
        self.assertEqual(gtk_theme.scale_dialog_size(80, 600, 480), (600, 480))
        self.assertEqual(gtk_theme.scale_dialog_size({"ui_font_scale": 150}, 700, 500), (1050, 750))
        nested = _FakeWin(cfg=None, parent=_FakeWin(cfg={"ui_font_scale": 200}))
        sw, sh = gtk_theme.scale_dialog_size(nested, 900, 600)
        self.assertEqual((sw, sh), (1680, 1020))

        hosts = [
            {"name": "Localhost", "host": None},
            {"name": "Ryzen-7950X3D", "host": "192.168.1.20"},
            {"name": "GPU-Rig", "host": "192.168.1.21:31418"},
        ]
        with patch("builtins.input", return_value="2"), patch("sys.stdout", io.StringIO()):
            idx, msg = terminal_props.prompt_select_host(hosts, 0)
        self.assertEqual(idx, 1)
        self.assertIn("Ryzen-7950X3D", msg)

        with patch("builtins.input", return_value="rig"), patch("sys.stdout", io.StringIO()):
            idx2, msg2 = terminal_props.prompt_select_host(hosts, 0)
        self.assertEqual(idx2, 2)
        self.assertIn("GPU-Rig", msg2)

        fleet_rows = [
            {
                "idx": 0, "name": "Zeta", "host": "10.0.0.2", "online": True, "error": None,
                "running": 0, "running_cpu": 0, "running_gpu": 0, "queued": 0, "suspended": 8,
                "ready": 0, "suspend_reason": "Paused: Exclusive app running",
                "errors": 0, "deadline_alerts": 0, "rac": 12000.0, "host_credit": 100000.0,
                "cpu_mode": "auto", "gpu_mode": "auto", "net_mode": "auto",
                "cpu_pct": 12.0, "mem_pct": 40.0, "max_temp": 55.0, "gpu_watts": 45.0,
            },
            {
                "idx": 1, "name": "Alpha", "host": "10.0.0.1", "online": True, "error": None,
                "running": 4, "running_cpu": 3, "running_gpu": 1, "queued": 2, "suspended": 0,
                "ready": 0, "suspend_reason": "",
                "errors": 0, "deadline_alerts": 0, "rac": 50000.0, "host_credit": 500000.0,
                "cpu_mode": "always", "gpu_mode": "auto", "net_mode": "auto",
                "cpu_pct": 85.0, "mem_pct": 52.0, "max_temp": 68.0, "gpu_watts": 210.0,
            },
        ]
        cfg = json.loads(json.dumps(config_manager.DEFAULT_CONFIG))
        with patch("shutil.get_terminal_size", return_value=os.terminal_size((100, 36))):
            dash = terminal_views.build_dashboard(
                [], [], [], [], None,
                {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                hosts[0], 0, len(hosts), 4, cfg, None,
                fleet_rows=fleet_rows,
                marked_fleet_hosts={0},
                fleet_sort="host",
                fleet_sort_desc=False,
            )
        self.assertIn("0/0(8s)", dash)
        self.assertIn("8 Sus", dash)
        self.assertIn("HOST ▲", dash)
        self.assertIn("✓", dash)
        self.assertLess(dash.index("Alpha"), dash.index("Zeta"))
        widths = {terminal_theme.visible_width(ln) for ln in dash.splitlines()}
        self.assertEqual(len(widths), 1, f"Inconsistent TUI box widths: {widths}")

    def test_tui_all_computers_tasks_and_event_log_box_alignment(self):
        import json

        hosts = [
            {"name": "Ryzen-01", "host": None},
            {"name": "Server-02", "host": "10.0.0.2"},
        ]
        tasks = [
            {
                "host_idx": 0, "host_name": "Ryzen-01", "host_addr": None, "host_passwd": None,
                "app": "PPS", "ver_num": "145", "ver_str": "1.45", "name": "wu_ryzen_1",
                "project": "PrimeGrid", "project_url": "https://pg/", "resources": "1 CPU",
                "resources_short": "1 CPU", "state_key": "running", "state_label": "Running",
                "suspended": False, "fraction": 0.45, "elapsed": "0:10:00", "cpu": "0:09:50",
                "remaining": "0:12:00", "deadline_ts": 0, "deadline_short": "N/A",
            },
            {
                "host_idx": 1, "host_name": "Server-02", "host_addr": "10.0.0.2", "host_passwd": "pw",
                "app": "SRBase", "ver_num": "201", "ver_str": "2.01", "name": "wu_srv_2",
                "project": "SRBase", "project_url": "https://sr/", "resources": "1 NVIDIA GPU",
                "resources_short": "1NV", "state_key": "queued", "state_label": "Queued",
                "suspended": False, "fraction": 0.0, "elapsed": "0:00:00", "cpu": "0:00:00",
                "remaining": "0:30:00", "deadline_ts": 0, "deadline_short": "N/A",
            },
        ]
        msgs = [
            {"seq": 1, "ts": 100.0, "time": "11:00:01", "host_name": "Ryzen-01", "project": "PrimeGrid", "priority": "1", "severity": "ok", "body": "Completed task"},
            {"seq": 2, "ts": 200.0, "time": "11:00:05", "host_name": "Server-02", "project": "SRBase", "priority": "4", "severity": "warn", "body": "Deferring comms"},
        ]
        cfg = json.loads(json.dumps(config_manager.DEFAULT_CONFIG))
        with patch("shutil.get_terminal_size", return_value=os.terminal_size((120, 36))):
            dash = terminal_views.build_dashboard(
                tasks, [], [], msgs, None,
                {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                hosts[0], 0, len(hosts), 1, cfg, None,
                all_hosts_tasks=True,
                all_hosts_log=True,
                task_sort="host",
                task_sort_desc=False,
            )
        self.assertIn("[ A: All Hosts ]", dash)
        self.assertIn("[ L: All Hosts ]", dash)
        self.assertIn("HOST ▲", dash)
        self.assertIn("[Ryzen-01", dash)
        self.assertIn("[Server-02", dash)
        widths = {terminal_theme.visible_width(ln) for ln in dash.splitlines()}
        self.assertEqual(len(widths), 1, f"Inconsistent All-Computers TUI box widths: {widths}")

    def test_tui_all_computers_transfers_and_zebra_striping_box_alignment(self):
        import json
        from gui import gtk_theme

        self.assertTrue(terminal_theme.supports_truecolor({"COLORTERM": "truecolor", "TERM": "xterm-256color"}))
        self.assertFalse(terminal_theme.supports_truecolor({"COLORTERM": "truecolor", "TERM": "linux"}))
        self.assertFalse(terminal_theme.supports_truecolor({"TERM": "xterm"}))
        alt_bg = terminal_theme.hex_to_ansi_bg_tinted("#001b33", delta=10)
        self.assertEqual(alt_bg, "\033[48;2;10;37;61m")

        hosts = [
            {"name": "Ryzen-01", "host": None},
            {"name": "Server-02", "host": "10.0.0.2"},
        ]
        xfers = [
            {"host_idx": 0, "host_name": "Ryzen-01", "host_addr": None, "host_passwd": None,
             "name": "upload_alpha_001.dat", "project_url": "https://pg/", "direction": "Upload",
             "size_mb": 12.5, "fraction": 0.4, "status": "Active (250 KB/s)"},
            {"host_idx": 1, "host_name": "Server-02", "host_addr": "10.0.0.2", "host_passwd": "pw",
             "name": "download_beta_002.bin", "project_url": "https://sr/", "direction": "Download",
             "size_mb": 3.0, "fraction": 0.0, "status": "Retry in 0:00:45"},
        ]
        cfg = json.loads(json.dumps(config_manager.DEFAULT_CONFIG))
        with patch.dict(os.environ, {"COLORTERM": "truecolor", "TERM": "xterm-256color"}), \
             patch("shutil.get_terminal_size", return_value=os.terminal_size((100, 36))):
            dash = terminal_views.build_dashboard(
                [], [], xfers, [], None,
                {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                hosts[0], 0, len(hosts), 2, cfg, None,
                all_hosts_transfers=True,
            )
        self.assertIn("[ A: All Computers ]", dash)
        self.assertIn("HOST", dash)
        self.assertIn("Ryzen-01", dash)
        self.assertIn("Server-02", dash)
        self.assertIn("\033[48;2;9;36;60m", dash)
        widths = {terminal_theme.visible_width(ln) for ln in dash.splitlines()}
        self.assertEqual(len(widths), 1, f"Inconsistent Transfers TUI box widths: {widths}")

        # Verify pure-Python GTK theme helpers (CSS classes + scrim ref-counting) without needing GTK
        css = gtk_theme.build_css()
        for selector in ("window.dialog-popup", ".modal-scrim", ".table-header-row", ".table-row-alt", ".theme-toast"):
            self.assertIn(selector, css)

        class _DummyParent:
            def __init__(self):
                self.depth = 0
            def push_modal_scrim(self):
                self.depth += 1
            def pop_modal_scrim(self):
                self.depth = max(0, self.depth - 1)

        class _DummyDialog:
            def __init__(self):
                self.classes = []
                self.handlers = {}
            def add_css_class(self, c):
                self.classes.append(c)
            def connect(self, sig, fn):
                self.handlers[sig] = fn

        parent = _DummyParent()
        dlg = _DummyDialog()
        gtk_theme.style_dialog_window(dlg, parent)
        self.assertIn("dialog-popup", dlg.classes)
        self.assertEqual(parent.depth, 1)
        dlg.handlers["close-request"]()
        dlg.handlers["destroy"]()
        self.assertEqual(parent.depth, 0)

    def test_gridcoin_theme_preset_shared_across_core_cli_and_gtk(self):
        from core import themes as core_themes
        from gui import gtk_theme

        self.assertIs(terminal_theme.PRESET_THEMES, core_themes.PRESET_THEMES)
        self.assertIs(gtk_theme.PRESET_THEMES, core_themes.PRESET_THEMES)
        self.assertIn("Gridcoin", core_themes.PRESET_THEMES)
        self.assertEqual(
            core_themes.PRESET_THEMES["Gridcoin"],
            {"bg_hex": "#160d29", "accent_hex": "#b08cff"},
        )
        self.assertEqual(
            core_themes.resolve_theme({"theme": {"preset": "Gridcoin"}}),
            {"bg_hex": "#160d29", "accent_hex": "#b08cff"},
        )
        # Default fallback remains Xed Cobalt in boinc_mon
        self.assertEqual(
            core_themes.resolve_theme({}),
            core_themes.PRESET_THEMES["Xed Cobalt"],
        )
        # Active ToggleButton accent CSS rules present
        css = gtk_theme.build_css("#160d29", "#b08cff")
        self.assertIn("button:checked, button.toggle:checked", css)
        self.assertIn("#b08cff", css)

    def test_tui_theme_picker_truecolor_preview_and_custom_hex(self):
        import io
        from cli import terminal_box, terminal_props

        # Verify 't' vs 'T' keybindings (works in headless CI where sys.stdin.isatty() is False)
        with patch("sys.stdin.isatty", return_value=True), \
             patch("sys.stdin.fileno", return_value=0), \
             patch("select.select", return_value=([0], [], [])), \
             patch("os.read", return_value=b"t"):
            self.assertEqual(terminal_box.read_input(0.05), "CYCLE_THEME")
        with patch("sys.stdin.isatty", return_value=True), \
             patch("sys.stdin.fileno", return_value=0), \
             patch("select.select", return_value=([0], [], [])), \
             patch("os.read", return_value=b"T"):
            self.assertEqual(terminal_box.read_input(0.05), "THEME_PICKER")

        # Select Gridcoin preset (#2) in truecolor mode
        cfg = {"theme": {"preset": "Xed Cobalt", "bg_hex": "#001b33", "accent_hex": "#00d7ff"}}
        buf = io.StringIO()
        with patch.dict(os.environ, {"COLORTERM": "truecolor", "TERM": "xterm-256color"}), \
             patch("sys.stdout", buf), \
             patch("builtins.input", return_value="2"), \
             patch.object(config_manager, "save_config") as mock_save:
            msg = terminal_props.prompt_theme_picker(cfg)
        self.assertEqual(msg, "Theme: Gridcoin")
        self.assertEqual(cfg["theme"]["preset"], "Gridcoin")
        self.assertEqual(cfg["theme"]["bg_hex"], "#160d29")
        self.assertEqual(cfg["theme"]["accent_hex"], "#b08cff")
        mock_save.assert_called_once()
        # Verify truecolor ANSI escape for Gridcoin background appeared in preview output
        self.assertIn("\033[48;2;22;13;41m", buf.getvalue())

        # Select Custom hex colors
        with patch("sys.stdout", io.StringIO()), \
             patch("builtins.input", side_effect=["c", "#112233", "aabbcc"]), \
             patch.object(config_manager, "save_config") as mock_save2:
            msg2 = terminal_props.prompt_theme_picker(cfg)
        self.assertIn("Custom", msg2)
        self.assertEqual(cfg["theme"]["preset"], "Custom")
        self.assertEqual(cfg["theme"]["bg_hex"], "#112233")
        self.assertEqual(cfg["theme"]["accent_hex"], "#aabbcc")
        mock_save2.assert_called_once()

    def test_matrix_crt_preset_and_terminal_style_css(self):
        from core import themes as core_themes
        from gui import gtk_theme

        self.assertIn("Matrix CRT", core_themes.PRESET_THEMES)
        th = core_themes.resolve_theme({"theme": {"preset": "Matrix CRT"}})
        self.assertEqual(th["bg_hex"], "#030a04")
        self.assertEqual(th["accent_hex"], "#00ff41")
        self.assertEqual(th["text_hex"], "#b7ffc7")
        self.assertTrue(th["terminal_style"])

        # Explicit override works on any preset (and can disable on Matrix CRT)
        th_off = core_themes.resolve_theme({"theme": {"preset": "Matrix CRT", "terminal_style": False}})
        self.assertFalse(th_off["terminal_style"])
        th_on = core_themes.resolve_theme({"theme": {"preset": "Matrix", "terminal_style": True}})
        self.assertTrue(th_on["terminal_style"])

        css = gtk_theme.build_css(
            th["bg_hex"], th["accent_hex"],
            text_hex=th["text_hex"], terminal_style=True,
        )
        self.assertIn("#00ff41", css)
        self.assertIn("#b7ffc7", css)
        self.assertIn("border-radius: 2px", css)
        self.assertIn("monospace", css)

    def test_windows_tui_key_translation_and_truecolor_detection(self):
        from cli import terminal_box, terminal_theme

        # Windows extended scan codes (msvcrt '\xe0' / '\x00' prefix)
        self.assertEqual(terminal_box._translate_windows_key("\xe0", lambda: "H"), b"\x1b[A")
        self.assertEqual(terminal_box._translate_windows_key("\xe0", lambda: "P"), b"\x1b[B")
        self.assertEqual(terminal_box._translate_windows_key("\xe0", lambda: "K"), b"\x1b[D")
        self.assertEqual(terminal_box._translate_windows_key("\xe0", lambda: "M"), b"\x1b[C")
        self.assertEqual(terminal_box._translate_windows_key("\xe0", lambda: "I"), b"\x1b[5~")
        self.assertEqual(terminal_box._translate_windows_key("\xe0", lambda: "Q"), b"\x1b[6~")
        self.assertEqual(terminal_box._translate_windows_key("\xe0", lambda: "S"), b"\x1b[3~")
        self.assertEqual(terminal_box._translate_windows_key("\x00", lambda: ";"), b"\x1bOP")
        self.assertEqual(terminal_box._translate_windows_key("t"), b"t")

        # VT sequence tail drained cleanly (e.g. Windows Terminal SGR/arrows)
        tail = ["[", "A"]
        self.assertEqual(
            terminal_box._translate_windows_key("\x1b", lambda: tail.pop(0), lambda: bool(tail)),
            b"\x1b[A",
        )

        # Windows Terminal truecolor enabled while tty1 stays 16-color
        self.assertTrue(terminal_theme.supports_truecolor({"WT_SESSION": "abc-123"}))
        self.assertFalse(terminal_theme.supports_truecolor({"TERM": "linux"}))

    def test_boinc_watch_smoke_test_exits_cleanly_without_tty(self):
        import sys
        import boinc_watch
        from core import demo_data

        buf = io.StringIO()
        try:
            with patch.object(sys, "argv", ["boinc-watch", "--smoke-test"]), \
                 patch("sys.stdout", buf):
                rc = boinc_watch.main()
        finally:
            demo_data.disable_demo_mode()
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("BOINC MONITOR", out)
        self.assertIn("[DEMO]", out)


if __name__ == "__main__":
    unittest.main()
