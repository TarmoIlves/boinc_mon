import os
import tempfile
import unittest
from unittest.mock import patch

from core import boinc_rpc, config_manager, ssh_telemetry, sys_info


class TestWindowsPlatformLayer(unittest.TestCase):
    def test_config_dir_windows_and_posix(self):
        win_dir = config_manager.get_config_dir(
            platform_name="win32",
            env={"APPDATA": r"C:\Users\Alice\AppData\Roaming"},
        )
        self.assertTrue(win_dir.endswith("boinc-mon"))
        self.assertIn("Alice", win_dir)

        posix_dir = config_manager.get_config_dir(platform_name="linux", env={})
        self.assertTrue(posix_dir.endswith(os.path.join(".config", "boinc-watch")))

        with tempfile.TemporaryDirectory() as tmp:
            ov = config_manager.get_config_dir(
                platform_name="win32",
                env={"BOINC_MON_CONFIG_DIR": tmp, "APPDATA": r"C:\X"},
            )
            self.assertEqual(ov, tmp)

            marker = os.path.join(tmp, config_manager.PORTABLE_MARKER)
            with open(marker, "w", encoding="ascii") as f:
                f.write("portable\n")
            port_dir = config_manager.get_config_dir(
                platform_name="win32",
                env={"APPDATA": r"C:\X"},
                exe_dir=tmp,
                is_frozen=True,
            )
            self.assertEqual(port_dir, tmp)

            os.remove(marker)
            cfg_json = os.path.join(tmp, "config.json")
            with open(cfg_json, "w", encoding="utf-8") as f:
                f.write("{}")
            port_dir2 = config_manager.get_config_dir(
                platform_name="win32",
                env={"APPDATA": r"C:\X"},
                exe_dir=tmp,
                is_frozen=True,
            )
            self.assertEqual(port_dir2, tmp)

            os.remove(cfg_json)
            fallback = config_manager.get_config_dir(
                platform_name="win32",
                env={"APPDATA": r"C:\X"},
                exe_dir=tmp,
                is_frozen=True,
            )
            self.assertTrue(fallback.endswith("boinc-mon"))

    def test_boinc_data_dirs_windows_priority_and_bom_passwd(self):
        dirs = boinc_rpc.get_boinc_data_dirs(
            platform_name="win32",
            env={
                "BOINC_DATA_DIR": r"D:\CustomBOINC",
                "PROGRAMDATA": r"C:\ProgramData",
            },
            reg_datadir=r"E:\RegBOINC",
        )
        self.assertEqual(dirs[0], r"D:\CustomBOINC")
        self.assertEqual(dirs[1], r"E:\RegBOINC")
        self.assertTrue(any("ProgramData" in d and d.endswith("BOINC") for d in dirs))

        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = os.path.join(tmp, "gui_rpc_auth.cfg")
            with open(cfg_file, "wb") as f:
                f.write(b"\xef\xbb\xbfsecret_win_rpc_pass\r\n")
            with patch.object(boinc_rpc, "get_boinc_data_dirs", return_value=[tmp]):
                self.assertEqual(boinc_rpc.find_local_passwd(), "secret_win_rpc_pass")

    def test_win_cpu_pct_calculation(self):
        # First sample -> None
        self.assertIsNone(sys_info._compute_win_cpu_pct(None, 100, 200, 50))
        # kernel includes idle: d_idle=50, d_kernel=150, d_user=50 => total=200, busy=150 => 75%
        pct = sys_info._compute_win_cpu_pct((100, 200, 50), 150, 350, 100)
        self.assertAlmostEqual(pct, 75.0)
        # Fully idle: d_idle=100, d_kernel=100, d_user=0 => 0%
        self.assertAlmostEqual(sys_info._compute_win_cpu_pct((0, 0, 0), 100, 100, 0), 0.0)
        # 100% busy: d_idle=0, d_kernel=50, d_user=150 => 100%
        self.assertAlmostEqual(sys_info._compute_win_cpu_pct((0, 0, 0), 0, 50, 150), 100.0)

    def test_windows_system_snapshot_dispatch(self):
        with (
            patch.object(sys_info.sys, "platform", "win32"),
            patch.object(sys_info, "_get_windows_cpu_usage", return_value=(42.5, "N/A")),
            patch.object(sys_info, "_get_windows_memory_usage", return_value=(50.0, 8.0, 16.0)),
            patch.object(sys_info, "_get_windows_cpu_topology", return_value=(4, 8)),
            patch.object(sys_info, "_get_windows_cpu_freq_ghz", return_value=2.4),
            patch.object(sys_info, "_get_windows_uptime_str", return_value="3h 15m"),
            patch.object(sys_info, "get_nvidia_gpus", return_value=[]),
        ):
            snap = sys_info.get_system_snapshot({"host": None})
        self.assertAlmostEqual(snap["cpu_pct"], 42.5)
        self.assertEqual(snap["cpu_cores"], 4)
        self.assertEqual(snap["cpu_threads"], 8)
        self.assertAlmostEqual(snap["cpu_freq_ghz"], 2.4)
        self.assertEqual(snap["uptime_str"], "3h 15m")
        self.assertIsNone(snap["cpu_temp"])
        self.assertEqual(snap["source"], "local")

    def test_ssh_command_and_askpass_windows_vs_posix(self):
        win_cmd = ssh_telemetry.build_ssh_command("10.0.0.5", "tarmo", 2222, timeout=4.0, platform_name="win32")
        self.assertNotIn("ControlMaster=auto", win_cmd)
        self.assertFalse(any("ControlPath=" in arg for arg in win_cmd))
        self.assertEqual(win_cmd[-3:], ["tarmo@10.0.0.5", "python3", "-"])

        posix_cmd = ssh_telemetry.build_ssh_command("10.0.0.5", "tarmo", 22, timeout=4.0, platform_name="linux", uid=1000)
        self.assertIn("ControlMaster=auto", posix_cmd)
        self.assertIn("ControlPath=/tmp/boinc_mon_1000_%C", posix_cmd)

        with patch.object(ssh_telemetry.sys, "platform", "win32"):
            ssh_telemetry._WIN_ASKPASS_PATH = None
            ask_path = ssh_telemetry._ensure_askpass()
            self.assertTrue(ask_path.endswith(".cmd"))
            self.assertTrue(os.path.isfile(ask_path))
            with open(ask_path, "r", encoding="ascii") as f:
                content = f.read()
            self.assertIn("BOINC_MON_SSH_SECRET", content)
            ssh_telemetry.close_all_sockets()
            self.assertFalse(os.path.exists(ask_path))

    def test_windows_ico_asset_and_spec_exist(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        ico_path = os.path.join(root, "packaging", "windows", "boinc-mon.ico")
        spec_path = os.path.join(root, "packaging", "windows", "boinc_gtk.spec")
        iss_path = os.path.join(root, "packaging", "windows", "boinc_mon.iss")
        self.assertTrue(os.path.isfile(ico_path))
        self.assertTrue(os.path.isfile(spec_path))
        self.assertTrue(os.path.isfile(iss_path))
        with open(ico_path, "rb") as f:
            hdr = f.read(6)
        # Valid Windows ICO header: reserved=0, type=1, count>=5
        self.assertEqual(hdr[:4], b"\x00\x00\x01\x00")
        self.assertGreaterEqual(int.from_bytes(hdr[4:6], "little"), 5)

    def test_multi_instance_host_port_for_rpc_local_and_ssh(self):
        from core import boinc_prefs

        self.assertEqual(ssh_telemetry.strip_host_port("127.0.0.1:31418"), "127.0.0.1")
        self.assertEqual(ssh_telemetry.strip_host_port("localhost:31418"), "localhost")
        self.assertEqual(ssh_telemetry.strip_host_port("192.168.1.50:31418"), "192.168.1.50")
        self.assertEqual(ssh_telemetry.strip_host_port("[::1]:31418"), "::1")
        self.assertEqual(ssh_telemetry.strip_host_port("::1"), "::1")

        self.assertTrue(ssh_telemetry.is_local_host("127.0.0.1:31418"))
        self.assertTrue(ssh_telemetry.is_local_host("localhost:31418"))
        self.assertTrue(ssh_telemetry.is_local_host("[::1]:31418"))
        self.assertFalse(ssh_telemetry.is_local_host("192.168.1.50:31418"))

        self.assertEqual(boinc_prefs.parse_rpc_host_port("127.0.0.1:31418"), ("127.0.0.1", 31418))
        self.assertEqual(boinc_prefs.parse_rpc_host_port("[::1]:31418"), ("::1", 31418))
        self.assertEqual(boinc_prefs.parse_rpc_host_port("::1"), ("::1", 31416))
        self.assertEqual(boinc_prefs.parse_rpc_host_port("192.168.1.50"), ("192.168.1.50", 31416))

        # SSH command strips :31418 so SSH connects to port 22 on 192.168.1.50
        cmd = ssh_telemetry.build_ssh_command("192.168.1.50:31418", "tarmo", 22, platform_name="win32")
        self.assertEqual(cmd[-3:], ["tarmo@192.168.1.50", "python3", "-"])

        # Session secret stored for host:31418 is shared with base host (same physical machine)
        ssh_telemetry.set_session_secret("192.168.1.50:31418", "tarmo", 22, "s3cr3t")
        self.assertEqual(ssh_telemetry._SESSION_SECRETS.get(("192.168.1.50", "tarmo", 22)), "s3cr3t")
        ssh_telemetry.set_session_secret("192.168.1.50", "tarmo", 22, "")
        self.assertNotIn(("192.168.1.50", "tarmo", 22), ssh_telemetry._SESSION_SECRETS)

    def test_windows_ssl_context_loads_root_and_skips_bad_certs(self):
        import ssl
        from core import version

        loaded = []

        class _FakeCtx:
            def load_verify_locations(self, cadata=None):
                if "BAD" in (cadata or ""):
                    raise ssl.SSLError("malformed cert")
                loaded.append(cadata)

        fake_entries = {
            "ROOT": [
                (b"GOOD_DER", "x509_asn", True),
                (b"BAD_DER", "x509_asn", {"1.3.6.1.5.5.7.3.1"}),
                (b"SKIP_DER", "x509_asn", {"1.3.6.1.5.5.7.3.4"}),  # emailProtection only
            ],
            "CA": [],
        }

        def fake_enum(store):
            return fake_entries.get(store, [])

        def fake_der_to_pem(der):
            return f"PEM:{der.decode('ascii')}"

        with (
            patch.object(version.ssl, "create_default_context", return_value=_FakeCtx()),
            patch.object(version.ssl, "enum_certificates", fake_enum, create=True),
            patch.object(version.ssl, "DER_cert_to_PEM_cert", fake_der_to_pem),
        ):
            version.create_ssl_context(platform_name="win32")

        self.assertEqual(loaded, ["PEM:GOOD_DER"])

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "packaging", "windows", "boinc_gtk.spec"), encoding="utf-8") as f:
            spec_txt = f.read()
        self.assertIn("ca-bundle.crt", spec_txt)


if __name__ == "__main__":
    unittest.main()
