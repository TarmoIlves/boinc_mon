import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from core import boinc_rpc, config_manager, fleet_poller, ssh_telemetry, ssh_tunnel, sys_info


class TestSecurityAndResilience(unittest.TestCase):
    def test_atomic_config_permissions_and_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = os.path.join(tmp, "private_cfg")
            cfg_path = os.path.join(cfg_dir, "config.json")
            payload = {
                "hosts": [{"name": "Node", "host": "10.0.0.5", "passwd": "super_secret_rpc_pw"}],
                "saved_projects": [{"name": "Proj", "url": "https://ex", "key": "0123456789abcdef"}],
            }
            config_manager.atomic_write_json(cfg_path, payload, secure=True, secure_dir=True)
            self.assertTrue(os.path.isfile(cfg_path))
            if sys.platform != "win32":
                self.assertEqual(stat.S_IMODE(os.stat(cfg_dir).st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(os.stat(cfg_path).st_mode), 0o600)

        raw = (
            'Error loading {"passwd": "my_rpc_pw", "account_key": "abc123key"} '
            '<authenticator>xyz987auth</authenticator> '
            'BOINC_MON_SSH_SECRET=topsecret123 custom_val=MySshPass!'
        )
        redacted = config_manager.redact_secrets(raw, extra_secrets=["MySshPass!"])
        for secret in ("my_rpc_pw", "abc123key", "xyz987auth", "topsecret123", "MySshPass!"):
            self.assertNotIn(secret, redacted)
        self.assertIn("***REDACTED***", redacted)

    def test_ssh_option_injection_and_target_separator(self):
        # Leading '-' injection rejected across host, user, and jump specs
        for bad_host in ("-oProxyCommand=id", "-v", "10.0.0.5;id", "bad host", "10.0.0.5\nid"):
            with self.assertRaises(ValueError):
                ssh_telemetry.validate_ssh_host(bad_host)
            with self.assertRaises(ValueError):
                ssh_telemetry.build_ssh_command(bad_host, "tarmo", 22, platform_name="win32")
            with self.assertRaises(ValueError):
                ssh_tunnel.build_tunnel_command(bad_host, 31416, 49152, ssh_user="tarmo")

        for bad_user in ("-oProxyCommand=id", "root;id", "user@host", "bad user"):
            with self.assertRaises(ValueError):
                ssh_telemetry.validate_ssh_user(bad_user)

        for bad_jump in ("-oProxyCommand=id", "bastion,-oFoo=bar", "u@bastion;id", "u@bastion:99999"):
            with self.assertRaises(ValueError):
                ssh_telemetry.validate_ssh_jump(bad_jump)

        # Valid multi-hop jump passes
        self.assertEqual(
            ssh_telemetry.validate_ssh_jump("alice@b1.example.com:2222,bob@b2.local"),
            "alice@b1.example.com:2222,bob@b2.local",
        )

        # fetch_remote_snapshot returns clean error instead of spawning ssh on bad host
        with patch.object(ssh_telemetry.subprocess, "run") as mock_run:
            snap = ssh_telemetry.fetch_remote_snapshot("-oProxyCommand=id", ssh_user="tarmo")
        self.assertFalse(mock_run.called)
        self.assertIn("Invalid SSH config", snap["ssh_error"])

    def test_control_socket_dir_prefers_xdg_runtime_and_enforces_0700(self):
        if sys.platform == "win32":
            self.skipTest("POSIX ControlMaster permissions only")
        uid = os.getuid()
        with tempfile.TemporaryDirectory(prefix="rt_") as tmp:
            # Short temp dir behaves like XDG_RUNTIME_DIR
            if len(tmp) <= 45:
                sdir = ssh_telemetry.get_control_socket_dir(uid=uid, env={"XDG_RUNTIME_DIR": tmp}, create=True)
                self.assertEqual(sdir, os.path.join(tmp, "boinc-mon"))
                self.assertEqual(stat.S_IMODE(os.stat(sdir).st_mode), 0o700)
                self.assertLessEqual(len(os.path.join(sdir, "a" * 40)), 104)

        # Very long XDG_RUNTIME_DIR falls back to /tmp/boinc_mon_<uid> so sun_path stays < 104 bytes
        long_dir = "/tmp/" + ("x" * 70)
        fallback = ssh_telemetry.get_control_socket_dir(uid=uid, env={"XDG_RUNTIME_DIR": long_dir}, create=False)
        self.assertEqual(fallback, f"/tmp/boinc_mon_{uid}")

    def test_windows_askpass_uses_delayed_expansion(self):
        with patch.object(ssh_telemetry.sys, "platform", "win32"):
            ssh_telemetry._WIN_ASKPASS_PATH = None
            ask_path = ssh_telemetry._ensure_askpass()
            with open(ask_path, "r", encoding="ascii") as f:
                txt = f.read()
            self.assertIn("EnableDelayedExpansion", txt)
            self.assertIn("echo(!BOINC_MON_SSH_SECRET!", txt)
            ssh_telemetry.close_all_sockets()
            self.assertFalse(os.path.exists(ask_path))

    def test_fleet_poller_isolates_timeouts_and_exceptions(self):
        release = threading.Event()
        hosts = [
            {"name": "FastHost", "host": "10.0.0.1", "passwd": "p1", "ssh_enabled": False},
            {"name": "HungHost", "host": "10.0.0.2", "passwd": "p2", "ssh_enabled": False},
            {"name": "CrashHost", "host": "10.0.0.3", "passwd": "p3", "ssh_enabled": False},
        ]

        def fake_get_all_tasks(cwd=None, host=None, passwd=None, custom_prefixes=None):
            if host == "10.0.0.2":
                release.wait(timeout=2.0)
                return [], None
            if host == "10.0.0.3":
                raise RuntimeError("boom")
            return [
                {
                    "name": "wu_1",
                    "project": "Proj",
                    "project_url": "https://proj",
                    "state_key": "running",
                    "resources": "1 CPU",
                    "deadline_ts": 0.0,
                }
            ], None

        try:
            with (
                patch.object(boinc_rpc, "get_all_tasks", side_effect=fake_get_all_tasks),
                patch.object(boinc_rpc, "get_projects", return_value=[{"rac_raw": 123.0, "host_credit_raw": 500.0}]),
                patch.object(boinc_rpc, "get_cc_status", return_value={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"}),
                patch.object(sys_info, "get_system_snapshot", return_value=None),
            ):
                t0 = time.monotonic()
                rows = fleet_poller.poll_fleet(hosts, host_timeout=0.15)
                elapsed = time.monotonic() - t0

            self.assertLess(elapsed, 0.8)
            self.assertEqual(len(rows), 3)
            self.assertTrue(rows[0]["online"])
            self.assertEqual(rows[0]["running"], 1)
            self.assertFalse(rows[1]["online"])
            self.assertIn("timed out", rows[1]["error"].lower())
            self.assertFalse(rows[2]["online"])
            self.assertIn("boom", rows[2]["error"])

            # poll_fleet_tasks also isolates hung/crashing hosts cleanly
            with patch.object(boinc_rpc, "get_all_tasks", side_effect=fake_get_all_tasks):
                combined, online, total = fleet_poller.poll_fleet_tasks(hosts, host_timeout=0.15)
            self.assertEqual((online, total, len(combined)), (1, 3, 1))
            self.assertEqual(combined[0]["host_name"], "FastHost")
        finally:
            release.set()

    def test_unified_boinc_mon_launcher_frontend_selection(self):
        from core import launcher

        self.assertEqual(
            launcher.select_frontend(argv=[], env={"DISPLAY": ":0"}, platform_name="linux", gtk_available=True),
            "gtk",
        )
        self.assertEqual(
            launcher.select_frontend(argv=[], env={"WAYLAND_DISPLAY": "wayland-0"}, platform_name="linux", gtk_available=True),
            "gtk",
        )
        self.assertEqual(
            launcher.select_frontend(argv=[], env={}, platform_name="linux", gtk_available=True),
            "tui",
        )
        self.assertEqual(
            launcher.select_frontend(argv=[], env={"DISPLAY": ":0"}, platform_name="linux", gtk_available=False),
            "tui",
        )
        self.assertEqual(
            launcher.select_frontend(argv=["--tui"], env={"DISPLAY": ":0"}, platform_name="linux", gtk_available=True),
            "tui",
        )
        self.assertEqual(
            launcher.select_frontend(argv=["--gtk"], env={}, platform_name="linux", gtk_available=True),
            "gtk",
        )
        self.assertEqual(
            launcher.select_frontend(argv=[], env={}, platform_name="win32", gtk_available=True),
            "gtk",
        )


if __name__ == "__main__":
    unittest.main()
