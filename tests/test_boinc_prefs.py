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
