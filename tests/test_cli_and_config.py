import os
import tempfile
import unittest
from unittest.mock import patch

from cli import terminal_box, terminal_theme, terminal_views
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


if __name__ == "__main__":
    unittest.main()
