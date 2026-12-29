import io
import json
import unittest
from unittest.mock import patch

from cli import terminal_props, terminal_theme, terminal_views
from core import boinc_rpc, config_manager


class TestTaskColumnsAndMetrics(unittest.TestCase):
    def test_rpc_parses_efficiency_ckpt_age_ram_and_project_priority(self):
        state_xml = """<boinc_gui_rpc_reply><client_state>
            <project>
                <master_url>https://proj.example/</master_url>
                <project_name>TestProj</project_name>
                <sched_priority>-1.25</sched_priority>
            </project>
            <app><name>fast_app</name><user_friendly_name>FastApp</user_friendly_name></app>
            <workunit><name>wu_1</name><app_name>fast_app</app_name></workunit>
            <result>
                <name>wu_1_0</name>
                <wu_name>wu_1</wu_name>
                <version_num>210</version_num>
                <project_url>https://proj.example/</project_url>
                <state>2</state>
                <resources>1 CPU</resources>
                <active_task>
                    <active_task_state>1</active_task_state>
                    <elapsed_time>200.0</elapsed_time>
                    <current_cpu_time>190.0</current_cpu_time>
                    <checkpoint_cpu_time>130.0</checkpoint_cpu_time>
                    <fraction_done>0.5</fraction_done>
                    <working_set_size_smoothed>268435456</working_set_size_smoothed>
                    <swap_size>536870912</swap_size>
                </active_task>
            </result>
            <result>
                <name>wu_gpu_0</name>
                <wu_name>wu_1</wu_name>
                <version_num>210</version_num>
                <project_url>https://proj.example/</project_url>
                <state>2</state>
                <resources>0.2 CPUs + 1 NVIDIA GPU</resources>
                <active_task>
                    <active_task_state>1</active_task_state>
                    <elapsed_time>200.0</elapsed_time>
                    <current_cpu_time>20.0</current_cpu_time>
                    <checkpoint_cpu_time>15.0</checkpoint_cpu_time>
                    <fraction_done>0.4</fraction_done>
                    <working_set_size_smoothed>134217728</working_set_size_smoothed>
                    <swap_size>0</swap_size>
                </active_task>
            </result>
        </client_state></boinc_gui_rpc_reply>"""

        with patch.object(boinc_rpc, "_call_rpc", return_value=state_xml):
            tasks, err = boinc_rpc.get_all_tasks()
        self.assertIsNone(err)
        self.assertEqual(len(tasks), 2)
        cpu_t, gpu_t = tasks[0], tasks[1]

        self.assertAlmostEqual(cpu_t["cpu_eff_pct"], 95.0)
        self.assertEqual(cpu_t["cpu_eff_str"], "95.0%")
        self.assertAlmostEqual(cpu_t["ckpt_age_sec"], 60.0)
        self.assertEqual(cpu_t["ram_str"], "256M")
        self.assertEqual(cpu_t["swap_str"], "512M")
        self.assertEqual(cpu_t["proj_priority_str"], "-1.25")
        self.assertEqual(boinc_rpc.task_efficiency_level(cpu_t), "good")

        # GPU task using 10% CPU must NOT be flagged as low CPU efficiency
        self.assertAlmostEqual(gpu_t["cpu_eff_pct"], 10.0)
        self.assertEqual(boinc_rpc.task_efficiency_level(gpu_t), "neutral")

        # Low-efficiency CPU-only task IS flagged as 'low'
        low_cpu = dict(cpu_t, cpu_eff_pct=25.0, elapsed_sec=120.0)
        self.assertEqual(boinc_rpc.task_efficiency_level(low_cpu), "low")

        # Sorting by eff & ram works
        by_eff = boinc_rpc.filter_and_sort_tasks(tasks, sort_key="eff", sort_desc=True)
        self.assertEqual(by_eff[0]["name"], "wu_1_0")
        by_ram = boinc_rpc.filter_and_sort_tasks(tasks, sort_key="ram", sort_desc=False)
        self.assertEqual(by_ram[0]["name"], "wu_gpu_0")

    def test_project_status_parses_sched_priority_and_rec(self):
        proj_xml = """<boinc_gui_rpc_reply><projects>
            <project>
                <project_name>Einstein@Home</project_name>
                <master_url>https://einsteinathome.org/</master_url>
                <sched_priority>-0.42</sched_priority>
                <rec>12345.6</rec>
            </project>
        </projects></boinc_gui_rpc_reply>"""
        with patch.object(boinc_rpc, "_call_rpc", return_value=proj_xml):
            projs = boinc_rpc.get_projects()
        self.assertEqual(len(projs), 1)
        self.assertEqual(projs[0]["sched_priority"], "-0.42")
        self.assertEqual(projs[0]["rec"], "12,345.6")

    def test_tui_optional_columns_render_and_stay_aligned(self):
        cfg = json.loads(json.dumps(config_manager.DEFAULT_CONFIG))
        for k in cfg["task_columns"]:
            cfg["task_columns"][k] = True

        task = {
            "app": "FastApp",
            "app_display": "FastApp 2.10",
            "name": "wu_alpha_12345_0",
            "wu_name": "wu_alpha_12345",
            "ver_num": "210",
            "ver_str": "2.10",
            "plan_class": "",
            "project": "TestProj",
            "project_url": "https://proj.example/",
            "resources": "1 CPU",
            "resources_short": "1 C",
            "state_key": "running",
            "state_label": "Running",
            "suspended": False,
            "fraction": 0.5,
            "elapsed_sec": 200.0,
            "cpu_sec": 190.0,
            "ckpt_sec": 130.0,
            "ckpt_age_sec": 60.0,
            "ckpt_age": "0:01:00",
            "cpu_eff_pct": 95.0,
            "cpu_eff_str": "95.0%",
            "proj_priority_raw": -1.25,
            "proj_priority_str": "-1.25",
            "remaining_sec": 200.0,
            "elapsed": "0:03:20",
            "cpu": "0:03:10",
            "checkpoint": "0:02:10",
            "remaining": "0:03:20",
            "deadline": "N/A",
            "deadline_short": "Dec 29 12:00",
            "deadline_ts": 0.0,
            "wss_mb": 256.0,
            "swap_mb": 512.0,
            "ram_str": "256M",
            "swap_str": "512M",
        }
        active = {"name": "Rig1", "host": None, "ssh_enabled": False}
        cc = {"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"}

        for tab in (0, 1):
            for cols in (80, 160, 180):
                with patch.object(terminal_views, "get_target_box_width", return_value=max(76, cols - 4)):
                    out = terminal_views.build_dashboard(
                        [task], [], [], [], None, cc, active, 0, 1, tab, cfg, None
                    )
                widths = {terminal_theme.visible_width(ln) for ln in out.splitlines()}
                self.assertEqual(len(widths), 1, f"Box misaligned tab={tab} cols={cols}: {widths}")
                if cols >= 160:
                    self.assertIn("95.0%", out)
                    self.assertIn("256M", out)
                if cols >= 180:
                    self.assertIn("512M", out)
                    self.assertIn("-1.25", out)

    def test_tui_prompt_task_columns_saves_config(self):
        cfg = json.loads(json.dumps(config_manager.DEFAULT_CONFIG))
        inputs = iter(["1", "3", "h", ""])
        saved = []
        with (
            patch("builtins.input", side_effect=lambda *_: next(inputs)),
            patch("sys.stdout", new_callable=io.StringIO),
            patch.object(config_manager, "save_config", side_effect=lambda c: saved.append(dict(c))),
        ):
            msg = terminal_props.prompt_task_columns(cfg)
        self.assertIn("2 optional column(s) enabled", msg)
        self.assertTrue(cfg["task_columns"]["cpu_eff"])
        self.assertTrue(cfg["task_columns"]["ram"])
        self.assertFalse(cfg["highlight_low_efficiency"])
        self.assertEqual(len(saved), 1)

    def test_normalize_task_columns(self):
        res = config_manager.normalize_task_columns({"cpu_eff": 1, "ram": False, "unknown": True})
        self.assertTrue(res["cpu_eff"])
        self.assertFalse(res["ram"])
        self.assertFalse(res["swap"])
        self.assertNotIn("unknown", res)
        self.assertEqual(
            config_manager.normalize_task_columns(None),
            dict(config_manager.DEFAULT_TASK_COLUMNS),
        )


if __name__ == "__main__":
    unittest.main()
