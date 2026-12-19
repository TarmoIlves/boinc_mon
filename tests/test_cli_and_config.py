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
            active_tab=3,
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


if __name__ == "__main__":
    unittest.main()
