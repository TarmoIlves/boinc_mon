import io
import os
import socket
import subprocess
import unittest
from unittest.mock import patch

from cli import terminal_theme, terminal_views
from core import (
    boinc_actions,
    boinc_app_config,
    boinc_cc_config,
    boinc_prefs,
    boinc_proxy,
    boinc_rpc,
    config_manager,
    demo_data,
    fleet_poller,
    launcher,
    prefixes,
    sys_info,
    task_history,
    update_check,
)


def _forbid(*_args, **_kwargs):
    raise AssertionError("Demo mode must never perform real network, SSH, or subprocess I/O")


class TestDemoMode(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self._cleanup_demo)
        demo_data.enable_demo_mode()
        boinc_rpc._msg_cache.clear()
        boinc_rpc._last_msg_seq.clear()
        task_history.reset_runtime_cache()

    def _cleanup_demo(self):
        demo_data.disable_demo_mode()
        boinc_rpc._msg_cache.clear()
        boinc_rpc._last_msg_seq.clear()
        task_history.reset_runtime_cache()

    @patch.object(socket, "create_connection", side_effect=_forbid)
    @patch.object(subprocess, "run", side_effect=_forbid)
    @patch.object(subprocess, "Popen", side_effect=_forbid)
    def test_zero_network_full_pipeline_and_fleet(self, *_mocks):
        cfg = config_manager.load_config()
        hosts = cfg["hosts"]
        self.assertEqual(len(hosts), 3)
        self.assertEqual(hosts[0]["name"], "Workstation-Ryzen")

        # Verify save_config stays in-memory only
        cfg["refresh_seconds"] = 5
        config_manager.save_config(cfg)
        self.assertEqual(config_manager.load_config()["refresh_seconds"], 5)

        # Verify full RPC + telemetry pipeline on every demo host
        for h in hosts:
            tasks, projs, err = boinc_rpc.get_state_bundle(host=h["host"], passwd=h["passwd"])
            self.assertIsNone(err)
            self.assertGreaterEqual(len(tasks), 2)
            self.assertGreaterEqual(len(projs), 2)

            cc = boinc_rpc.get_cc_status(host=h["host"], passwd=h["passwd"])
            self.assertIn(cc["cpu_mode"], ("auto", "always", "never"))

            hi, hi_err = boinc_rpc.get_host_info(host=h["host"], passwd=h["passwd"])
            self.assertIsNone(hi_err)
            self.assertTrue(hi["cpu_model"])

            du, du_err = boinc_rpc.get_disk_usage(host=h["host"], passwd=h["passwd"], projects=projs)
            self.assertIsNone(du_err)
            self.assertGreater(du["total_bytes"], 0)

            stats, st_err = boinc_rpc.get_statistics(host=h["host"], passwd=h["passwd"], projects=projs)
            self.assertIsNone(st_err)
            self.assertGreaterEqual(len(stats), 2)
            self.assertEqual(len(stats[0]["days"]), 60)

            hw = sys_info.get_system_snapshot(h)
            self.assertIsNone(hw["ssh_error"])
            self.assertGreater(hw["cpu_threads"], 0)

        # Local workstation has notices, transfers, messages, prefs, cc_config, app_config, proxy
        local_h = hosts[0]
        notices, n_err = boinc_rpc.get_notices(host=local_h["host"], passwd=local_h["passwd"])
        self.assertIsNone(n_err)
        self.assertEqual(len(notices), 3)

        xfers = boinc_rpc.get_file_transfers(host=local_h["host"], passwd=local_h["passwd"])
        self.assertEqual(len(xfers), 2)

        msgs = boinc_rpc.get_messages(host=local_h["host"], passwd=local_h["passwd"], limit=10)
        self.assertGreaterEqual(len(msgs), 5)

        prefs, has_ov, p_err = boinc_prefs.load_computing_prefs(local_h)
        self.assertIsNone(p_err)
        self.assertTrue(has_ov)
        self.assertEqual(prefs["max_ncpus_pct"], 85.0)

        cc_opts, _cc_flags, _cc_extra, raw_cc, has_cc, cc_err = boinc_cc_config.load_cc_config(local_h)
        self.assertIsNone(cc_err)
        self.assertTrue(has_cc)
        self.assertIn("<cc_config>", raw_cc)
        self.assertTrue(cc_opts["report_results_immediately"])

        app_cfg, raw_ac, has_ac, ac_err = boinc_app_config.load_app_config(
            "https://www.primegrid.com/", host_cfg=local_h
        )
        self.assertIsNone(ac_err)
        self.assertTrue(has_ac)
        self.assertEqual(app_cfg["project_max_concurrent"], 6)
        self.assertIn("<app_config>", raw_ac)

        prx, prx_err = boinc_proxy.load_proxy_settings(local_h)
        self.assertIsNone(prx_err)
        self.assertFalse(prx["use_http_proxy"])

        # Fleet poller works concurrently with zero network I/O
        fleet_rows = fleet_poller.poll_fleet(hosts, custom_prefixes={})
        self.assertEqual(len(fleet_rows), 3)
        self.assertTrue(all(r["online"] for r in fleet_rows))

        # Task history pre-populated in memory
        entries = task_history.get_history()
        self.assertGreaterEqual(len(entries), 15)

        # Official project directory & update check offline
        cat = prefixes.get_official_boinc_projects()
        self.assertGreaterEqual(len(cat), 5)
        upd = update_check.check_for_update(cfg, force=True)
        self.assertEqual(upd["status"], "disabled")

    def test_demo_actions_update_in_memory_state(self):
        cfg = config_manager.load_config()
        local_h = cfg["hosts"][0]
        ok, _msg = boinc_actions.set_gpu_mode("never", duration_sec=3600, host=local_h["host"], passwd=local_h["passwd"])
        self.assertTrue(ok)
        cc = boinc_rpc.get_cc_status(host=local_h["host"], passwd=local_h["passwd"])
        self.assertEqual(cc["gpu_mode"], "never")
        self.assertTrue(cc["gpu_snoozed"])

        ok2, _msg2 = boinc_actions.set_gpu_mode("auto", host=local_h["host"], passwd=local_h["passwd"])
        self.assertTrue(ok2)
        cc2 = boinc_rpc.get_cc_status(host=local_h["host"], passwd=local_h["passwd"])
        self.assertEqual(cc2["gpu_mode"], "auto")

    def test_demo_tui_all_tabs_box_alignment(self):
        cfg = config_manager.load_config()
        hosts = cfg["hosts"]
        active = hosts[0]
        tasks, projects, err = boinc_rpc.get_state_bundle(host=active["host"], passwd=active["passwd"])
        self.assertIsNone(err)
        xfers = boinc_rpc.get_file_transfers(host=active["host"], passwd=active["passwd"])
        msgs = boinc_rpc.get_messages(host=active["host"], passwd=active["passwd"], limit=7)
        cc = boinc_rpc.get_cc_status(host=active["host"], passwd=active["passwd"])
        hw = sys_info.get_system_snapshot(active)
        fleet_rows = fleet_poller.poll_fleet(hosts)
        hist = task_history.get_history()

        for cols, rows in ((80, 28), (132, 38)):
            with patch.dict(os.environ, {"COLORTERM": "truecolor", "TERM": "xterm-256color"}), \
                 patch("shutil.get_terminal_size", return_value=os.terminal_size((cols, rows))):
                for tab_idx in range(5):
                    out = terminal_views.build_dashboard(
                        tasks, projects, xfers, msgs, hw, cc,
                        active, 0, len(hosts), tab_idx, cfg, None,
                        fleet_rows=fleet_rows,
                        history_entries=hist,
                    )
                    self.assertIn("[DEMO]", terminal_theme.ANSI_RE.sub("", out))
                    widths = {terminal_theme.visible_width(ln) for ln in out.splitlines()}
                    self.assertEqual(
                        len(widths), 1,
                        f"Demo TUI tab {tab_idx} @ {cols}x{rows} misaligned widths: {widths}",
                    )

    def test_launcher_help_mentions_demo(self):
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            rc = launcher.main(["--help"])
        self.assertEqual(rc, 0)
        self.assertIn("--demo", buf.getvalue())

    def test_btop_tui_statistics_charts_braille_and_tty1_alignment(self):
        from cli import terminal_charts

        self.assertTrue(terminal_charts.supports_braille({"TERM": "xterm-256color"}))
        self.assertFalse(terminal_charts.supports_braille({"TERM": "linux"}))

        cfg = config_manager.load_config()
        active = cfg["hosts"][0]
        _tasks, projects, _err = boinc_rpc.get_state_bundle(host=active["host"], passwd=active["passwd"])
        stats, err = boinc_rpc.get_statistics(host=active["host"], passwd=active["passwd"], projects=projects)
        self.assertIsNone(err)
        self.assertGreaterEqual(len(stats), 2)

        for use_braille, tc in ((True, True), (False, False)):
            for w, h in ((76, 26), (118, 34)):
                lines, hitboxes = terminal_charts.build_statistics_frame(
                    active, cfg, stats, {"proj_idx": 0, "metric_idx": 0, "err": ""},
                    width=w, height=h, use_braille=use_braille, truecolor=tc,
                )
                self.assertGreaterEqual(len(hitboxes), 6)
                widths = {terminal_theme.visible_width(ln) for ln in lines}
                self.assertEqual(
                    widths, {w},
                    f"Statistics chart misaligned (braille={use_braille}, tc={tc}, {w}x{h}): {widths}",
                )
                joined = "\n".join(lines)
                if use_braille:
                    self.assertTrue(any(0x2800 <= ord(ch) <= 0x28FF for ch in joined))
                if tc:
                    self.assertIn("\033[38;2;", joined)
                else:
                    self.assertNotIn("\033[38;2;", joined)


if __name__ == "__main__":
    unittest.main()
