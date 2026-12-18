import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from core import boinc_cc_config


class TestBoincCcConfig(unittest.TestCase):
    def test_parse_empty_or_invalid_returns_defaults(self):
        for raw in ("", "<boinc_gui_rpc_reply><error>-1</error></boinc_gui_rpc_reply>", "<cc_config><broken"):
            opts, flags, extra, xml_str = boinc_cc_config.parse_cc_config(raw)
            self.assertEqual(opts, boinc_cc_config.DEFAULT_OPTIONS)
            self.assertEqual(flags, boinc_cc_config.DEFAULT_LOG_FLAGS)
            self.assertEqual(extra, {})
            self.assertIn("<cc_config>", xml_str)

    def test_parse_curated_flags_and_extra_options(self):
        reply = """<boinc_gui_rpc_reply>
<cc_config>
  <log_flags>
    <sched_op_debug>1</sched_op_debug>
    <http_debug>true</http_debug>
    <coproc_debug>0</coproc_debug>
  </log_flags>
  <options>
    <report_results_immediately>1</report_results_immediately>
    <allow_remote_gui_rpc>yes</allow_remote_gui_rpc>
    <ncpus>4</ncpus>
    <max_file_xfers>12</max_file_xfers>
    <dont_check_file_sizes>1</dont_check_file_sizes>
    <exclude_gpu><url>https://example.org/</url></exclude_gpu>
    <empty_custom></empty_custom>
  </options>
</cc_config>
</boinc_gui_rpc_reply>"""
        opts, flags, extra, xml_str = boinc_cc_config.parse_cc_config(reply)
        self.assertTrue(opts["report_results_immediately"])
        self.assertTrue(opts["allow_remote_gui_rpc"])
        self.assertEqual(opts["ncpus"], 4)
        self.assertEqual(opts["max_file_xfers"], 12)
        self.assertTrue(flags["sched_op_debug"])
        self.assertTrue(flags["http_debug"])
        self.assertFalse(flags["coproc_debug"])
        self.assertEqual(extra, {"dont_check_file_sizes": "1"})
        self.assertTrue(xml_str.startswith("<cc_config>"))

    def test_merge_preserves_unknown_tags_and_updates_extra_opts(self):
        base = """<cc_config>
  <log_flags>
    <custom_log_flag>1</custom_log_flag>
  </log_flags>
  <options>
    <exclude_gpu><url>https://example.org/</url></exclude_gpu>
    <old_custom>42</old_custom>
    <keep_me>99</keep_me>
  </options>
</cc_config>"""
        opts = dict(boinc_cc_config.DEFAULT_OPTIONS)
        opts["report_results_immediately"] = True
        opts["ncpus"] = 8
        flags = dict(boinc_cc_config.DEFAULT_LOG_FLAGS)
        flags["work_fetch_debug"] = True
        extra = {
            "old_custom": "",       # empty removes tag
            "new_custom": "hello",  # new adds tag
            "ncpus": "999",         # curated key ignored in extra_opts
        }

        merged = boinc_cc_config.merge_cc_config_xml(base, opts, flags, extra)
        root = ET.fromstring(merged)

        self.assertEqual(root.findtext("log_flags/custom_log_flag"), "1")
        self.assertEqual(root.findtext("log_flags/work_fetch_debug"), "1")
        self.assertEqual(root.findtext("options/report_results_immediately"), "1")
        self.assertEqual(root.findtext("options/ncpus"), "8")
        self.assertIsNotNone(root.find("options/exclude_gpu"))
        self.assertEqual(root.findtext("options/keep_me"), "99")
        self.assertIsNone(root.find("options/old_custom"))
        self.assertEqual(root.findtext("options/new_custom"), "hello")

    def test_load_and_save_cc_config_rpc(self):
        sample = "<boinc_gui_rpc_reply><cc_config><options><ncpus>2</ncpus></options></cc_config></boinc_gui_rpc_reply>"
        with patch("core.boinc_cc_config._rpc_call", return_value=sample):
            opts, flags, extra, xml_str, has_existing, err = boinc_cc_config.load_cc_config({"host": "h1"})
        self.assertIsNone(err)
        self.assertTrue(has_existing)
        self.assertEqual(opts["ncpus"], 2)

        ok, msg = boinc_cc_config.save_cc_config("<cc_config><broken></cc_config>", {"host": "h1"})
        self.assertFalse(ok)
        self.assertIn("Invalid XML", msg)

        with patch("core.boinc_cc_config._rpc_call", return_value="<boinc_gui_rpc_reply><error>-1</error></boinc_gui_rpc_reply>"):
            ok, msg = boinc_cc_config.save_cc_config("<cc_config/>", {"host": "h1"})
        self.assertFalse(ok)
        self.assertIn("rejected", msg)

        with patch("core.boinc_cc_config._rpc_call", return_value="<boinc_gui_rpc_reply><success/></boinc_gui_rpc_reply>") as rpc_mock, \
             patch("core.boinc_cc_config.run_boinccmd", return_value="") as cmd_mock:
            ok, msg = boinc_cc_config.save_cc_config("<cc_config><options/></cc_config>", {"host": "h1", "passwd": "pw"})
        self.assertTrue(ok)
        self.assertIn("saved", msg)
        rpc_mock.assert_called_once()
        cmd_mock.assert_called_once_with(["--read_cc_config"], cwd=None, host="h1", passwd="pw")


if __name__ == "__main__":
    unittest.main()
