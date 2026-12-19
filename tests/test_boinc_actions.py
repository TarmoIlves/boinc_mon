import unittest
from unittest.mock import patch

from core import boinc_actions

OK_REPLY = "<boinc_gui_rpc_reply><success/></boinc_gui_rpc_reply>"


class TestBoincActions(unittest.TestCase):
    def test_project_and_task_actions_xml_and_escaping(self):
        with patch("core.boinc_actions._rpc_call", return_value=OK_REPLY) as mock_rpc:
            ok, _ = boinc_actions.project_action("https://p.example/?a=1&b=2", "update", host="h1", passwd="pw")
            self.assertTrue(ok)
            payload = mock_rpc.call_args[0][2]
            self.assertIn("<project_update>", payload)
            self.assertIn("https://p.example/?a=1&amp;b=2", payload)

            ok, _ = boinc_actions.project_action("https://p.example/", "nomorework", host="h1")
            self.assertTrue(ok)
            self.assertIn("<project_nomorework>", mock_rpc.call_args[0][2])

            ok, _ = boinc_actions.task_action("https://p.example/", "task<1>", "abort", host="h1")
            self.assertTrue(ok)
            t_payload = mock_rpc.call_args[0][2]
            self.assertIn("<abort_result>", t_payload)
            self.assertIn("task&lt;1&gt;", t_payload)

            ok, _ = boinc_actions.retry_transfer("https://p.example/", "f&1.dat", host="h1")
            self.assertTrue(ok)
            f_payload = mock_rpc.call_args[0][2]
            self.assertIn("<retry_file_transfer>", f_payload)
            self.assertIn("f&amp;1.dat", f_payload)

            ok, _ = boinc_actions.abort_transfer("https://p.example/", "f<2>.dat", host="h1")
            self.assertTrue(ok)
            a_payload = mock_rpc.call_args[0][2]
            self.assertIn("<abort_file_transfer>", a_payload)
            self.assertIn("f&lt;2&gt;.dat", a_payload)

            ok, _ = boinc_actions.project_action("https://p.example/", "reset", host="h1")
            self.assertTrue(ok)
            self.assertIn("<project_reset>", mock_rpc.call_args[0][2])

    def test_modes_and_simple_rpcs(self):
        with patch("core.boinc_actions._rpc_call", return_value=OK_REPLY) as mock_rpc:
            self.assertTrue(boinc_actions.set_run_mode("always", 60, host="h1")[0])
            self.assertIn("<set_run_mode>\n<always/>\n<duration>60.0</duration>", mock_rpc.call_args[0][2])

            self.assertTrue(boinc_actions.set_gpu_mode("auto", host="h1")[0])
            self.assertIn("<set_gpu_mode>\n<auto/>", mock_rpc.call_args[0][2])

            self.assertTrue(boinc_actions.set_network_mode("never", host="h1")[0])
            self.assertIn("<set_network_mode>\n<never/>", mock_rpc.call_args[0][2])

            self.assertTrue(boinc_actions.network_available(host="h1")[0])
            self.assertEqual(mock_rpc.call_args[0][2], "<network_available/>")

            self.assertTrue(boinc_actions.run_benchmarks(host="h1")[0])
            self.assertEqual(mock_rpc.call_args[0][2], "<run_benchmarks/>")

            self.assertTrue(boinc_actions.read_cc_config(host="h1")[0])
            self.assertEqual(mock_rpc.call_args[0][2], "<read_cc_config/>")

            self.assertTrue(boinc_actions.attach_project("https://p.example/", "key123", host="h1")[0])
            a_payload = mock_rpc.call_args[0][2]
            self.assertIn("<project_attach>", a_payload)
            self.assertIn("<authenticator>key123</authenticator>", a_payload)

            self.assertTrue(boinc_actions.snooze_cpu(host="h1")[0])
            self.assertIn("<set_run_mode>\n<never/>\n<duration>3600.0</duration>", mock_rpc.call_args[0][2])

            self.assertTrue(boinc_actions.snooze_gpu(1800, host="h1")[0])
            self.assertIn("<set_gpu_mode>\n<never/>\n<duration>1800.0</duration>", mock_rpc.call_args[0][2])

            self.assertTrue(boinc_actions.cancel_snooze_cpu(host="h1")[0])
            self.assertIn("<set_run_mode>\n<restore/>\n<duration>0.0</duration>", mock_rpc.call_args[0][2])

            self.assertTrue(boinc_actions.cancel_snooze_gpu(host="h1")[0])
            self.assertIn("<set_gpu_mode>\n<restore/>\n<duration>0.0</duration>", mock_rpc.call_args[0][2])

    def test_validation_and_error_handling(self):
        self.assertFalse(boinc_actions.project_action("https://p.example/", "bogus")[0])
        self.assertFalse(boinc_actions.task_action("https://p.example/", "t1", "bogus")[0])
        self.assertFalse(boinc_actions.set_run_mode("turbo")[0])
        self.assertFalse(boinc_actions.set_gpu_mode("turbo")[0])
        self.assertFalse(boinc_actions.set_network_mode("turbo")[0])
        self.assertFalse(boinc_actions.attach_project("", "key")[0])

        err_xml = "<boinc_gui_rpc_reply><error>Missing project</error></boinc_gui_rpc_reply>"
        with patch("core.boinc_actions._rpc_call", return_value=err_xml):
            ok, msg = boinc_actions.project_action("https://p.example/", "update")
        self.assertFalse(ok)
        self.assertEqual(msg, "Missing project")

        with patch("core.boinc_actions._rpc_call", side_effect=TimeoutError("timed out")):
            ok, msg = boinc_actions.network_available(host="rig01")
        self.assertFalse(ok)
        self.assertIn("Timeout connecting to rig01", msg)

        with patch("core.boinc_actions._rpc_call", side_effect=PermissionError("unauthorized")):
            ok, msg = boinc_actions.run_benchmarks(host="rig01")
        self.assertFalse(ok)
        self.assertIn("unauthorized", msg)


if __name__ == "__main__":
    unittest.main()
