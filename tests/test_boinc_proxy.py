import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from cli import terminal_prefs
from core import boinc_proxy


class TestBoincProxy(unittest.TestCase):
    def test_parse_missing_or_malformed_returns_defaults(self):
        for raw in ("", "<boinc_gui_rpc_reply><error>-1</error></boinc_gui_rpc_reply>", "<proxy_info><broken"):
            self.assertEqual(boinc_proxy.parse_proxy_xml(raw), boinc_proxy.DEFAULT_PROXY)

    def test_build_and_parse_roundtrip_with_escaping(self):
        cfg = {
            "use_http_proxy": True,
            "use_http_auth": True,
            "http_server_name": "proxy.corp.local",
            "http_server_port": 3128,
            "http_user_name": "alice",
            "http_user_passwd": "s3cr&t<pw>",
            "use_socks_proxy": True,
            "socks_version": 4,
            "socks_server_name": "socks.corp.local",
            "socks_server_port": 1081,
            "socks5_user_name": "bob",
            "socks5_user_passwd": "a&b",
            "no_proxy": "localhost,127.0.0.1,.local",
        }
        xml_text = boinc_proxy.build_proxy_xml(cfg)
        self.assertIn("<use_http_proxy/>", xml_text)
        self.assertIn("<use_http_auth/>", xml_text)
        self.assertIn("<use_socks_proxy/>", xml_text)
        self.assertIn("<http_user_passwd>s3cr&amp;t&lt;pw&gt;</http_user_passwd>", xml_text)

        parsed = boinc_proxy.parse_proxy_xml(xml_text)
        self.assertEqual(parsed, cfg)

        # Disabled booleans must be omitted from XML and parse back as False
        off_xml = boinc_proxy.build_proxy_xml(boinc_proxy.DEFAULT_PROXY)
        self.assertNotIn("<use_http_proxy", off_xml)
        self.assertNotIn("<use_socks_proxy", off_xml)
        self.assertFalse(boinc_proxy.parse_proxy_xml(off_xml)["use_http_proxy"])

    def test_load_and_save_proxy_rpc(self):
        reply = """<boinc_gui_rpc_reply>
<proxy_info>
  <use_http_proxy/>
  <http_server_name>proxy.local</http_server_name>
  <http_server_port>8888</http_server_port>
  <no_proxy>127.0.0.1</no_proxy>
</proxy_info>
</boinc_gui_rpc_reply>"""
        with patch("core.boinc_proxy._rpc_call", return_value=reply) as mock_rpc:
            cfg, err = boinc_proxy.load_proxy_settings({"host": "h1"})
        self.assertIsNone(err)
        self.assertTrue(cfg["use_http_proxy"])
        self.assertEqual(cfg["http_server_name"], "proxy.local")
        self.assertEqual(cfg["http_server_port"], 8888)
        self.assertEqual(cfg["no_proxy"], "127.0.0.1")
        mock_rpc.assert_called_once_with({"host": "h1"}, None, "<get_proxy_settings/>")

        with patch("core.boinc_proxy._rpc_call", return_value="<boinc_gui_rpc_reply><success/></boinc_gui_rpc_reply>") as m_save:
            ok, msg = boinc_proxy.save_proxy_settings(cfg, {"host": "h1"})
        self.assertTrue(ok)
        self.assertIn("applied", msg)
        self.assertIn("<set_proxy_settings>", m_save.call_args[0][2])

        with patch("core.boinc_proxy._rpc_call", return_value="<boinc_gui_rpc_reply><error>-155</error></boinc_gui_rpc_reply>"):
            ok2, msg2 = boinc_proxy.save_proxy_settings(cfg, {"host": "h1"})
        self.assertFalse(ok2)
        self.assertIn("rejected", msg2)

    def test_tui_prompt_proxy_settings_workflow(self):
        saved = {}

        def fake_save(cfg, host_cfg=None, cwd=None):
            saved["cfg"] = cfg
            return True, "Proxy settings applied"

        # Toggle #1 (use_http_proxy), set #2 (host), set #3 (port), set #6 (secret via getpass), save [w]
        inputs = ["1", "2", "proxy.lan", "3", "3128", "6", "w"]
        with redirect_stdout(io.StringIO()), \
             patch("core.boinc_proxy.load_proxy_settings", return_value=(dict(boinc_proxy.DEFAULT_PROXY), None)), \
             patch("core.boinc_proxy.save_proxy_settings", side_effect=fake_save), \
             patch("builtins.input", side_effect=inputs), \
             patch("cli.terminal_prefs.getpass.getpass", return_value="topsecret"):
            res = terminal_prefs.prompt_proxy_settings({"name": "Local", "host": None}, None)

        self.assertEqual(res, "Proxy settings applied")
        self.assertTrue(saved["cfg"]["use_http_proxy"])
        self.assertEqual(saved["cfg"]["http_server_name"], "proxy.lan")
        self.assertEqual(saved["cfg"]["http_server_port"], 3128)
        self.assertEqual(saved["cfg"]["http_user_passwd"], "topsecret")


if __name__ == "__main__":
    unittest.main()
