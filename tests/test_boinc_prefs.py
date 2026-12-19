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


if __name__ == "__main__":
    unittest.main()
