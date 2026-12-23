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

            self.assertTrue(boinc_actions.reload_prefs(host="h1")[0])
            self.assertEqual(mock_rpc.call_args[0][2], "<read_global_prefs_override/>")

            self.assertTrue(boinc_actions.quit_client(host="h1")[0])
            self.assertEqual(mock_rpc.call_args[0][2], "<quit/>")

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

    def test_boinc_passwd_hash_and_lookup_account_polling(self):
        import hashlib

        expected = hashlib.md5(b"MyPass123user@example.com").hexdigest()
        self.assertEqual(boinc_actions.boinc_passwd_hash("  USER@Example.COM ", "MyPass123"), expected)
        self.assertNotEqual(boinc_actions.boinc_passwd_hash("user@example.com", "mypass123"), expected)

        in_prog = "<boinc_gui_rpc_reply><account_out><error_num>-204</error_num></account_out></boinc_gui_rpc_reply>"
        found = "<boinc_gui_rpc_reply><account_out><error_num>0</error_num><authenticator>abc123authkey</authenticator></account_out></boinc_gui_rpc_reply>"
        with patch("core.boinc_actions._rpc_call", side_effect=[OK_REPLY, in_prog, found]) as mock_rpc, \
             patch("core.boinc_actions.time.sleep"):
            ok, auth = boinc_actions.lookup_account(
                "https://einstein.example/", "User@Example.com", "MyPass123", host="h1", poll_interval=0.05
            )
        self.assertTrue(ok)
        self.assertEqual(auth, "abc123authkey")
        self.assertIn("<lookup_account>", mock_rpc.call_args_list[0][0][2])
        self.assertIn(f"<passwd_hash>{expected}</passwd_hash>", mock_rpc.call_args_list[0][0][2])
        self.assertEqual(mock_rpc.call_args_list[1][0][2], "<lookup_account_poll/>")
        self.assertEqual(mock_rpc.call_args_list[2][0][2], "<lookup_account_poll/>")

        bad_pw = "<boinc_gui_rpc_reply><account_out><error_num>-206</error_num></account_out></boinc_gui_rpc_reply>"
        with patch("core.boinc_actions._rpc_call", side_effect=[OK_REPLY, bad_pw]):
            ok2, msg2 = boinc_actions.lookup_account("https://einstein.example/", "u@e.com", "wrong")
        self.assertFalse(ok2)
        self.assertEqual(msg2, "Invalid password")

    def test_create_account_and_attach_with_credentials(self):
        created = "<boinc_gui_rpc_reply><account_out><authenticator>newkey999</authenticator></account_out></boinc_gui_rpc_reply>"
        with patch("core.boinc_actions._rpc_call", side_effect=[OK_REPLY, created, OK_REPLY]) as mock_rpc:
            ok, msg, key = boinc_actions.attach_with_credentials(
                "https://proj.example/",
                "alice@example.com",
                "secret",
                create=True,
                user_name="",
                project_name="Proj&One",
                host="h1",
            )
        self.assertTrue(ok)
        self.assertEqual(msg, "OK")
        self.assertEqual(key, "newkey999")
        create_xml = mock_rpc.call_args_list[0][0][2]
        self.assertIn("<create_account>", create_xml)
        self.assertIn("<user_name>alice</user_name>", create_xml)
        self.assertEqual(mock_rpc.call_args_list[1][0][2], "<create_account_poll/>")
        attach_xml = mock_rpc.call_args_list[2][0][2]
        self.assertIn("<project_attach>", attach_xml)
        self.assertIn("<authenticator>newkey999</authenticator>", attach_xml)
        self.assertIn("<project_name>Proj&amp;One</project_name>", attach_xml)

        # Failed lookup must not call project_attach
        err_out = "<boinc_gui_rpc_reply><account_out><error_num>-136</error_num><error_msg>No such email</error_msg></account_out></boinc_gui_rpc_reply>"
        with patch("core.boinc_actions._rpc_call", side_effect=[OK_REPLY, err_out]) as mock_rpc2:
            ok2, msg2, key2 = boinc_actions.attach_with_credentials("https://proj.example/", "none@example.com", "pw")
        self.assertFalse(ok2)
        self.assertEqual(msg2, "No such email")
        self.assertEqual(key2, "")
        self.assertEqual(mock_rpc2.call_count, 2)

    def test_tui_prompt_attach_email_password(self):
        import io
        from contextlib import redirect_stdout
        import boinc_watch

        cfg = {"saved_projects": []}
        directory = [{"name": "Einstein@Home", "url": "https://einsteinathome.org/", "area": "Physics"}]
        # Pick dir #1 -> mode 1 (Sign In) -> email -> save key 'y'
        inputs = ["1", "1", "user@example.com", "y"]
        with redirect_stdout(io.StringIO()), \
             patch("boinc_watch.get_official_boinc_projects", return_value=directory), \
             patch("boinc_watch.getpass.getpass", return_value="pw123"), \
             patch("boinc_watch.config_manager.save_config") as mock_save, \
             patch("core.boinc_actions.attach_with_credentials", return_value=(True, "OK", "key_from_rpc")) as mock_att, \
             patch("builtins.input", side_effect=inputs):
            res = boinc_watch._prompt_attach(cfg, None, "h1", "rpcpass")

        self.assertEqual(res, "Attached Einstein@Home")
        mock_att.assert_called_once()
        self.assertTrue(mock_save.called)
        self.assertEqual(cfg["last_attach_email"], "user@example.com")
        self.assertEqual(cfg["saved_projects"][0]["key"], "key_from_rpc")

        # Second attach pressing Enter on email reuses saved last_attach_email
        inputs_reuse = ["1", "1", "", "n"]
        with redirect_stdout(io.StringIO()), \
             patch("boinc_watch.get_official_boinc_projects", return_value=directory), \
             patch("boinc_watch.getpass.getpass", return_value="pw123"), \
             patch("boinc_watch.config_manager.save_config"), \
             patch("core.boinc_actions.attach_with_credentials", return_value=(True, "OK", "key2")) as mock_att2, \
             patch("builtins.input", side_effect=inputs_reuse):
            res2 = boinc_watch._prompt_attach(cfg, None, "h1", "rpcpass")
        self.assertEqual(res2, "Attached Einstein@Home")
        self.assertEqual(mock_att2.call_args[0][1], "user@example.com")

    def test_multi_host_project_attach_and_host_selection_parser(self):
        import boinc_watch

        self.assertEqual(boinc_watch.parse_host_selection("", 3, active_idx=1), [1])
        self.assertEqual(boinc_watch.parse_host_selection("all", 3, active_idx=0), [0, 1, 2])
        self.assertEqual(boinc_watch.parse_host_selection("3,1,3", 3, active_idx=0), [2, 0])
        self.assertIsNone(boinc_watch.parse_host_selection("9", 3, active_idx=0))

        hosts = [
            {"name": "Local", "host": None, "passwd": None},
            {"name": "Rig2", "host": "10.0.0.2", "passwd": "p2"},
            {"name": "Rig3", "host": "10.0.0.3", "passwd": "p3"},
        ]

        def fake_attach(url, key, cwd=None, host=None, passwd=None, project_name=""):
            if host is None:
                return True, "OK"
            if host == "10.0.0.2":
                return False, "Already attached to project"
            return False, "Connection refused"

        with patch("core.boinc_actions.lookup_account", return_value=(True, "authkey32")) as mock_lu, \
             patch("core.boinc_actions.attach_project", side_effect=fake_attach) as mock_ap:
            ok, summary, key, res = boinc_actions.attach_with_credentials_multi(
                hosts, "https://proj.example/", "u@example.com", "pw", project_name="ProjX"
            )

        self.assertFalse(ok)
        self.assertEqual(key, "authkey32")
        mock_lu.assert_called_once()
        self.assertEqual(mock_ap.call_count, 3)
        self.assertEqual(res["ok_count"], 1)
        self.assertEqual(res["already_count"], 1)
        self.assertEqual(res["fail_count"], 1)
        self.assertIn("1 attached", summary)
        self.assertIn("1 already attached", summary)
        self.assertIn("1 failed", summary)

    def test_tui_shutdown_client_confirm_and_reload_prefs(self):
        import io
        from contextlib import redirect_stdout
        import boinc_watch
        from cli import terminal_prefs
        from core import boinc_prefs

        with redirect_stdout(io.StringIO()), \
             patch("builtins.input", return_value="n"), \
             patch("core.boinc_actions.quit_client") as mock_quit:
            self.assertEqual(boinc_watch._prompt_shutdown_client({"name": "Rig01", "host": "h1"}, None), "Cancelled")
            mock_quit.assert_not_called()

        with redirect_stdout(io.StringIO()), \
             patch("builtins.input", return_value="y"), \
             patch("core.boinc_actions.quit_client", return_value=(True, "OK")) as mock_quit2:
            res = boinc_watch._prompt_shutdown_client({"name": "Rig01", "host": "h1", "passwd": "pw"}, None)
        self.assertEqual(res, "Shutting down BOINC on Rig01")
        mock_quit2.assert_called_once_with(cwd=None, host="h1", passwd="pw")

        with redirect_stdout(io.StringIO()), \
             patch("core.boinc_prefs.load_computing_prefs", return_value=(boinc_prefs.default_prefs(), True, None)), \
             patch("core.boinc_actions.reload_prefs", return_value=(True, "OK")) as mock_rel, \
             patch("builtins.input", return_value="r"):
            res_rel = terminal_prefs.prompt_computing_prefs({"name": "Local", "host": None}, None)
        self.assertEqual(res_rel, "Reloaded local computing preferences")
        mock_rel.assert_called_once_with(cwd=None, host=None, passwd=None)

    def test_batch_task_action_and_tui_batch_abort(self):
        import io
        from contextlib import redirect_stdout
        import boinc_watch

        items = [
            {"project_url": "https://p.example/", "name": "t1"},
            {"project_url": "https://p.example/", "name": "t2"},
        ]
        with patch("core.boinc_actions._rpc_call", return_value=OK_REPLY):
            ok_c, fail_c, msg = boinc_actions.batch_task_action(items, "suspend", host="h1")
        self.assertEqual((ok_c, fail_c), (2, 0))
        self.assertEqual(msg, "Suspended 2/2 task(s)")

        err_reply = "<boinc_gui_rpc_reply><error>Not found</error></boinc_gui_rpc_reply>"
        with patch("core.boinc_actions._rpc_call", side_effect=[OK_REPLY, err_reply]):
            ok_c2, fail_c2, msg2 = boinc_actions.batch_task_action(items, "abort", host="h1")
        self.assertEqual((ok_c2, fail_c2), (1, 1))
        self.assertIn("1 failed", msg2)

        self.assertEqual(boinc_actions.batch_task_action([], "resume")[2], "No tasks selected")
        self.assertIn("Invalid", boinc_actions.batch_task_action(items, "bogus")[2])

        with redirect_stdout(io.StringIO()), \
             patch("builtins.input", return_value="y"), \
             patch("core.boinc_actions.batch_task_action", return_value=(2, 0, "Aborted 2/2 task(s)")) as mock_b:
            res = boinc_watch._prompt_abort_tasks_batch(items, None, "h1", None)
        self.assertEqual(res, "Aborted 2/2 task(s)")
        mock_b.assert_called_once()


if __name__ == "__main__":
    unittest.main()
