import unittest
from unittest.mock import patch

from core import boinc_prefs


class TestBoincPrefs(unittest.TestCase):
    def test_parse_missing_or_malformed_returns_defaults(self):
        for raw in ("", "<boinc_gui_rpc_reply><error>-108</error></boinc_gui_rpc_reply>", "<global_preferences><bad"):
            prefs, has_ov = boinc_prefs.parse_prefs_xml(raw)
            self.assertEqual(prefs, boinc_prefs.DEFAULT_PREFS)
            self.assertFalse(has_ov)

    def test_build_and_parse_roundtrip_bandwidth_conversion(self):
        custom = dict(boinc_prefs.DEFAULT_PREFS)
        custom.update({
            "run_on_batteries": True,
            "run_if_user_active": False,
            "cpu_usage_limit": 75.5,
            "max_kbps_down": 512.0,
            "max_kbps_up": 128.5,
        })
        xml_text = boinc_prefs.build_prefs_xml(custom)
        self.assertIn("<max_bytes_sec_down>524288.0</max_bytes_sec_down>", xml_text)
        self.assertIn("<max_bytes_sec_up>131584.0</max_bytes_sec_up>", xml_text)

        parsed, has_ov = boinc_prefs.parse_prefs_xml(xml_text)
        self.assertTrue(has_ov)
        self.assertTrue(parsed["run_on_batteries"])
        self.assertFalse(parsed["run_if_user_active"])
        self.assertEqual(parsed["cpu_usage_limit"], 75.5)
        self.assertEqual(parsed["max_kbps_down"], 512.0)
        self.assertEqual(parsed["max_kbps_up"], 128.5)

    def test_extended_prefs_schedule_and_day_overrides_roundtrip(self):
        self.assertEqual(boinc_prefs.fmt_hour(0.0), "00:00")
        self.assertEqual(boinc_prefs.fmt_hour(22.5), "22:30")
        self.assertEqual(boinc_prefs.fmt_hour(24.0), "24:00")
        self.assertAlmostEqual(boinc_prefs.parse_hour("22:30"), 22.5)
        self.assertAlmostEqual(boinc_prefs.parse_hour("7.25"), 7.25)
        with self.assertRaises(ValueError):
            boinc_prefs.parse_hour("25:00")
        with self.assertRaises(ValueError):
            boinc_prefs.parse_hour("12:60")

        custom = boinc_prefs.default_prefs()
        custom.update({
            "leave_apps_in_memory": True,
            "idle_time_to_run": 5.5,
            "cpu_scheduling_period_minutes": 90.0,
            "disk_interval": 120.0,
            "disk_max_used_gb": 50.0,
            "vm_max_used_pct": 60.0,
            "daily_xfer_limit_mb": 2048.0,
            "daily_xfer_period_days": 30,
            "start_hour": 22.0,
            "end_hour": 7.5,
            "net_start_hour": 1.0,
            "net_end_hour": 6.0,
            "day_prefs": {
                0: {"start_hour": 0.0, "end_hour": 24.0, "net_start_hour": 0.0, "net_end_hour": 0.0},
                6: {"start_hour": 20.0, "end_hour": 8.0, "net_start_hour": 2.0, "net_end_hour": 5.0},
                # Equal start/end on both should be omitted
                3: {"start_hour": 0.0, "end_hour": 0.0, "net_start_hour": 0.0, "net_end_hour": 0.0},
            },
        })
        xml_text = boinc_prefs.build_prefs_xml(custom)
        self.assertIn("<leave_apps_in_memory>1</leave_apps_in_memory>", xml_text)
        self.assertIn("<idle_time_to_run>5.50</idle_time_to_run>", xml_text)
        self.assertIn("<cpu_scheduling_period_minutes>90.00</cpu_scheduling_period_minutes>", xml_text)
        self.assertIn("<disk_interval>120.00</disk_interval>", xml_text)
        self.assertIn("<disk_max_used_gb>50.00</disk_max_used_gb>", xml_text)
        self.assertIn("<vm_max_used_pct>60.00</vm_max_used_pct>", xml_text)
        self.assertIn("<daily_xfer_limit_mb>2048.00</daily_xfer_limit_mb>", xml_text)
        self.assertIn("<daily_xfer_period_days>30</daily_xfer_period_days>", xml_text)
        self.assertIn("<start_hour>22.00</start_hour>", xml_text)
        self.assertIn("<end_hour>7.50</end_hour>", xml_text)
        self.assertIn("<day_of_week>0</day_of_week>", xml_text)
        self.assertIn("<day_of_week>6</day_of_week>", xml_text)
        self.assertNotIn("<day_of_week>3</day_of_week>", xml_text)

        parsed, has_ov = boinc_prefs.parse_prefs_xml(xml_text)
        self.assertTrue(has_ov)
        self.assertTrue(parsed["leave_apps_in_memory"])
        self.assertEqual(parsed["idle_time_to_run"], 5.5)
        self.assertEqual(parsed["cpu_scheduling_period_minutes"], 90.0)
        self.assertEqual(parsed["disk_interval"], 120.0)
        self.assertEqual(parsed["disk_max_used_gb"], 50.0)
        self.assertEqual(parsed["vm_max_used_pct"], 60.0)
        self.assertEqual(parsed["daily_xfer_limit_mb"], 2048.0)
        self.assertEqual(parsed["daily_xfer_period_days"], 30)
        self.assertEqual(parsed["start_hour"], 22.0)
        self.assertEqual(parsed["end_hour"], 7.5)
        self.assertEqual(parsed["net_start_hour"], 1.0)
        self.assertEqual(parsed["net_end_hour"], 6.0)
        self.assertEqual(sorted(parsed["day_prefs"].keys()), [0, 6])
        self.assertEqual(parsed["day_prefs"][6]["start_hour"], 20.0)
        self.assertEqual(parsed["day_prefs"][6]["net_end_hour"], 5.0)
        # Ensure DEFAULT_PREFS was never mutated
        self.assertEqual(boinc_prefs.DEFAULT_PREFS["day_prefs"], {})

    def test_tui_computing_prefs_extended_and_day_overrides(self):
        import io
        from contextlib import redirect_stdout
        from cli import terminal_prefs

        saved_holder = {}

        def fake_save(vals, host_cfg=None, cwd=None, clear=False):
            saved_holder["vals"] = vals
            return True, "Computing preferences applied"

        field_num = {f[0]: str(i) for i, f in enumerate(terminal_prefs.FIELDS, 1)}
        inputs = [
            field_num["leave_apps_in_memory"],
            field_num["idle_time_to_run"], "4.5",
            field_num["disk_max_used_gb"], "80",
            field_num["start_hour"], "22:30",
            "d", "1", "21:00", "06:00", "", "", "",
            "w",
        ]
        with redirect_stdout(io.StringIO()), \
             patch("core.boinc_prefs.load_computing_prefs", return_value=(boinc_prefs.default_prefs(), False, None)), \
             patch("core.boinc_prefs.save_computing_prefs", side_effect=fake_save), \
             patch("builtins.input", side_effect=inputs):
            msg = terminal_prefs.prompt_computing_prefs({"name": "Local", "host": None}, None)

        self.assertEqual(msg, "Computing preferences applied")
        vals = saved_holder["vals"]
        self.assertTrue(vals["leave_apps_in_memory"])
        self.assertAlmostEqual(vals["idle_time_to_run"], 4.5)
        self.assertAlmostEqual(vals["disk_max_used_gb"], 80.0)
        self.assertAlmostEqual(vals["start_hour"], 22.5)
        self.assertIn(0, vals["day_prefs"])
        self.assertEqual(vals["day_prefs"][0]["start_hour"], 21.0)
        self.assertEqual(vals["day_prefs"][0]["end_hour"], 6.0)

    def test_load_computing_prefs_no_override_108(self):
        with patch("core.boinc_prefs._rpc_call", return_value="<boinc_gui_rpc_reply><error>-108</error></boinc_gui_rpc_reply>"):
            prefs, has_ov, err = boinc_prefs.load_computing_prefs({"host": "h1"})
        self.assertIsNone(err)
        self.assertFalse(has_ov)
        self.assertEqual(prefs, boinc_prefs.DEFAULT_PREFS)

    def test_load_computing_prefs_connection_error(self):
        with patch("core.boinc_prefs._rpc_call", side_effect=OSError("timed out")):
            prefs, has_ov, err = boinc_prefs.load_computing_prefs({"host": "h1"})
        self.assertIn("timed out", err)
        self.assertFalse(has_ov)
        self.assertEqual(prefs, boinc_prefs.DEFAULT_PREFS)

    def test_save_computing_prefs_apply_and_clear(self):
        with patch("core.boinc_prefs._rpc_call", return_value="<boinc_gui_rpc_reply><success/></boinc_gui_rpc_reply>") as rpc_mock:
            ok, msg = boinc_prefs.save_computing_prefs(boinc_prefs.DEFAULT_PREFS, {"host": "h1", "passwd": "pw"}, clear=False)
            self.assertTrue(ok)
            self.assertIn("applied", msg)
            self.assertEqual(rpc_mock.call_count, 2)
            self.assertIn("<global_preferences>", rpc_mock.call_args_list[0][0][2])
            self.assertEqual(rpc_mock.call_args_list[1][0][2], "<read_global_prefs_override/>")

            rpc_mock.reset_mock()
            ok2, msg2 = boinc_prefs.save_computing_prefs(boinc_prefs.DEFAULT_PREFS, {"host": "h1", "passwd": "pw"}, clear=True)
            self.assertTrue(ok2)
            self.assertIn("Cleared", msg2)
            self.assertEqual(rpc_mock.call_count, 2)
            self.assertEqual(
                rpc_mock.call_args_list[0][0][2],
                "<set_global_prefs_override>\n</set_global_prefs_override>",
            )
            self.assertEqual(rpc_mock.call_args_list[1][0][2], "<read_global_prefs_override/>")

    def test_rpc_socket_reuse_reconnect_and_cleanup(self):
        class FakeSocket:
            def __init__(self, responses):
                self._responses = list(responses)
                self.sent = []
                self.closed = False

            def settimeout(self, _t):
                pass

            def sendall(self, data):
                self.sent.append(data)

            def recv(self, _n):
                item = self._responses.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item

            def close(self):
                self.closed = True

        boinc_prefs.close_all_rpc_sockets()
        s1 = FakeSocket([
            b"<nonce>abc</nonce>\x03",
            b"<authorized/>\x03",
            b"<reply1/>\x03",
            b"<reply2/>\x03",
            ConnectionResetError("drop"),
        ])
        s2 = FakeSocket([
            b"<nonce>def</nonce>\x03",
            b"<authorized/>\x03",
            b"<reply3/>\x03",
        ])

        try:
            with patch("core.boinc_prefs.socket.create_connection", side_effect=[s1, s2]) as mk:
                r1 = boinc_prefs._rpc_call({"host": "h1", "passwd": "pw"}, None, "<get_state/>")
                r2 = boinc_prefs._rpc_call({"host": "h1", "passwd": "pw"}, None, "<get_cc_status/>")
                self.assertEqual(r1, "<reply1/>")
                self.assertEqual(r2, "<reply2/>")
                self.assertEqual(mk.call_count, 1)
                self.assertEqual(sum(b"<auth1/>" in c for c in s1.sent), 1)

                # Pooled s1 fails with ConnectionResetError -> closes s1, opens s2, retries cleanly
                r3 = boinc_prefs._rpc_call({"host": "h1", "passwd": "pw"}, None, "<get_messages/>")
                self.assertEqual(r3, "<reply3/>")
                self.assertTrue(s1.closed)
                self.assertFalse(s2.closed)
                self.assertEqual(mk.call_count, 2)

            boinc_prefs.close_all_rpc_sockets()
            self.assertTrue(s2.closed)
            self.assertEqual(boinc_prefs._RPC_POOL, {})

            s_unauth = FakeSocket([b"<nonce>xyz</nonce>\x03", b"<unauthorized/>\x03"])
            with patch("core.boinc_prefs.socket.create_connection", return_value=s_unauth):
                with self.assertRaises(PermissionError):
                    boinc_prefs._rpc_call({"host": "h2", "passwd": "bad"}, None, "<get_state/>")
            self.assertTrue(s_unauth.closed)
            self.assertEqual(boinc_prefs._RPC_POOL, {})
        finally:
            boinc_prefs.close_all_rpc_sockets()


if __name__ == "__main__":
    unittest.main()
