import io
import json
import pathlib
import re
import unittest
import urllib.error
from unittest import mock

from cli.terminal_props import show_update_screen
from cli.terminal_theme import visible_width
from cli.terminal_views import build_dashboard
from core import config_manager, update_check
from core.version import APP_VERSION, RELEASES_URL, get_about_info


class _FakeResponse:
    def __init__(self, payload):
        self._buf = io.BytesIO(payload.encode("utf-8"))

    def read(self):
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class UpdateCheckTests(unittest.TestCase):
    def test_app_version_matches_pyproject(self):
        pyproject = pathlib.Path(__file__).resolve().parent.parent / "pyproject.toml"
        text = pyproject.read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
        self.assertIsNotNone(m, "version entry missing from pyproject.toml")
        self.assertEqual(APP_VERSION, m.group(1))

    def test_semver_parsing_and_comparison(self):
        self.assertEqual(update_check.parse_version("v1.4.2"), (1, 4, 2))
        self.assertEqual(update_check.parse_version("1.5"), (1, 5, 0))
        self.assertIsNone(update_check.parse_version("v1.5.0-beta.1"))
        self.assertIsNone(update_check.parse_version("not-a-version"))
        self.assertEqual(update_check.normalize_version("V1.4.2"), "1.4.2")

        self.assertTrue(update_check.is_newer_version("v1.4.2", "1.4.1"))
        self.assertTrue(update_check.is_newer_version("1.5.0", "1.4.9"))
        self.assertTrue(update_check.is_newer_version("2.0.0", "1.99.99"))
        self.assertFalse(update_check.is_newer_version("v1.4.1", "1.4.1"))
        self.assertFalse(update_check.is_newer_version("1.3.9", "1.4.1"))
        self.assertFalse(update_check.is_newer_version("v1.5.0-rc1", "1.4.1"))

    def test_opt_out_and_force_check(self):
        cfg = {"check_updates": False}
        called = []

        def fake_fetch():
            called.append(True)
            return {
                "version": "1.4.2",
                "tag": "v1.4.2",
                "url": "https://github.com/TarmoIlves/boinc_mon/releases/tag/v1.4.2",
                "name": "v1.4.2",
                "notes": "Bug fixes",
            }, None

        res_auto = update_check.check_for_update(cfg, current_version="1.4.1", force=False, now=1000, fetcher=fake_fetch)
        self.assertEqual(res_auto["status"], "disabled")
        self.assertFalse(res_auto["update_available"])
        self.assertEqual(called, [])

        res_force = update_check.check_for_update(cfg, current_version="1.4.1", force=True, now=1000, fetcher=fake_fetch)
        self.assertEqual(res_force["status"], "update_available")
        self.assertTrue(res_force["update_available"])
        self.assertTrue(res_force["config_changed"])
        self.assertEqual(len(called), 1)

    def test_24h_cache_and_expiry(self):
        calls = []

        def fake_fetch():
            calls.append(1)
            return {
                "version": "1.4.2",
                "tag": "v1.4.2",
                "url": "https://github.com/TarmoIlves/boinc_mon/releases/tag/v1.4.2",
                "name": "v1.4.2",
                "notes": "",
            }, None

        cfg = {
            "check_updates": True,
            "last_update_check": 10_000,
            "latest_known_version": "1.4.2",
            "latest_known_url": "https://github.com/TarmoIlves/boinc_mon/releases/tag/v1.4.2",
            "dismissed_update_version": "",
        }

        res_cached = update_check.check_for_update(
            cfg, current_version="1.4.1", force=False, now=10_000 + 3600, fetcher=fake_fetch
        )
        self.assertTrue(res_cached["from_cache"])
        self.assertTrue(res_cached["update_available"])
        self.assertFalse(res_cached["config_changed"])
        self.assertEqual(calls, [])

        res_expired = update_check.check_for_update(
            cfg,
            current_version="1.4.1",
            force=False,
            now=10_000 + update_check.CHECK_INTERVAL_SECONDS + 5,
            fetcher=fake_fetch,
        )
        self.assertFalse(res_expired["from_cache"])
        self.assertTrue(res_expired["config_changed"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(res_expired["cache_patch"]["latest_known_version"], "1.4.2")

    def test_dismiss_suppresses_only_dismissed_version(self):
        cfg = {
            "check_updates": True,
            "last_update_check": 5000,
            "latest_known_version": "1.4.2",
            "latest_known_url": RELEASES_URL,
            "dismissed_update_version": "",
        }
        update_check.dismiss_update(cfg, "v1.4.2")
        self.assertEqual(cfg["dismissed_update_version"], "1.4.2")

        res_sup = update_check.check_for_update(cfg, current_version="1.4.1", force=False, now=5100)
        self.assertEqual(res_sup["status"], "dismissed")
        self.assertFalse(res_sup["update_available"])
        self.assertTrue(res_sup["is_newer"])
        self.assertTrue(res_sup["dismissed"])

        cfg["latest_known_version"] = "1.5.0"
        res_newer = update_check.check_for_update(cfg, current_version="1.4.1", force=False, now=5100)
        self.assertEqual(res_newer["status"], "update_available")
        self.assertTrue(res_newer["update_available"])

    def test_offline_error_is_silent_and_does_not_poison_cache(self):
        cfg = {"check_updates": True, "last_update_check": 0}

        def failing_fetch():
            return None, "Network unreachable"

        res = update_check.check_for_update(cfg, current_version="1.4.1", force=False, now=9999, fetcher=failing_fetch)
        self.assertEqual(res["status"], "error")
        self.assertFalse(res["update_available"])
        self.assertFalse(res["config_changed"])
        self.assertEqual(res["cache_patch"], {})

    def test_fetch_latest_release_mocked_http(self):
        payload = json.dumps({
            "tag_name": "v1.4.2",
            "html_url": "https://github.com/TarmoIlves/boinc_mon/releases/tag/v1.4.2",
            "name": "v1.4.2 — Update Checker",
            "body": "Added startup update notifications.",
            "draft": False,
            "prerelease": False,
        })
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(payload)):
            info, err = update_check.fetch_latest_release()
        self.assertIsNone(err)
        self.assertEqual(info["version"], "1.4.2")
        self.assertIn("releases/tag/v1.4.2", info["url"])

        pre_payload = json.dumps({"tag_name": "v1.5.0-rc1", "draft": False, "prerelease": True})
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(pre_payload)):
            info2, err2 = update_check.fetch_latest_release()
        self.assertIsNone(info2)
        self.assertIsNotNone(err2)

        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            info3, err3 = update_check.fetch_latest_release()
        self.assertIsNone(info3)
        self.assertIn("offline", err3)

    def test_tui_dashboard_renders_update_banner_within_width(self):
        cfg = json.loads(json.dumps(config_manager.DEFAULT_CONFIG))
        active_host = cfg["hosts"][0]
        upd = {
            "update_available": True,
            "current_version": "1.4.1",
            "latest_version": "1.4.2",
            "url": "https://github.com/TarmoIlves/boinc_mon/releases/tag/v1.4.2",
        }
        with mock.patch("shutil.get_terminal_size", return_value=mock.Mock(columns=80, lines=30)):
            out = build_dashboard(
                all_tasks=[],
                projects=[],
                transfers=[],
                messages=[],
                hw=None,
                cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                active_host=active_host,
                host_idx=0,
                host_count=1,
                active_tab=0,
                cfg=cfg,
                error=None,
                update_info=upd,
            )
        self.assertIn("Update v1.4.2 available", out)
        lines = out.splitlines()
        widths = {visible_width(ln) for ln in lines}
        self.assertEqual(len(widths), 1, f"TUI box widths inconsistent: {widths}")

        with mock.patch("shutil.get_terminal_size", return_value=mock.Mock(columns=80, lines=30)):
            out_hidden = build_dashboard(
                all_tasks=[],
                projects=[],
                transfers=[],
                messages=[],
                hw=None,
                cc_status={"cpu_mode": "auto", "gpu_mode": "auto", "network_mode": "auto"},
                active_host=active_host,
                host_idx=0,
                host_count=1,
                active_tab=0,
                cfg=cfg,
                error=None,
                update_info={"update_available": False},
            )
        self.assertNotIn("Update v1.4.2 available", out_hidden)

    def test_about_info_matches_pyproject_and_tui_renders_about(self):
        pyproject = (pathlib.Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
        about = get_about_info(extra_runtime="GTK 4.14.0")
        self.assertEqual(about["version"], APP_VERSION)
        self.assertIn(about["author"], pyproject)
        self.assertIn(about["repo_url"], pyproject)
        self.assertIn(about["issues_url"], pyproject)
        self.assertIn("MIT", about["license"])
        self.assertIn("GTK 4.14.0", about["runtime_summary"])
        self.assertIn(f"Python {about['python_version']}", about["runtime_summary"])

        buf = io.StringIO()
        cfg = json.loads(json.dumps(config_manager.DEFAULT_CONFIG))
        with mock.patch("builtins.input", return_value=""), mock.patch("sys.stdout", buf):
            info, notice = show_update_screen(cfg, cached_info=None)
        rendered = buf.getvalue()
        self.assertIsNone(info)
        self.assertEqual(notice, "")
        self.assertIn("ABOUT & UPDATES", rendered)
        self.assertIn(f"v{APP_VERSION}", rendered)
        self.assertIn(about["author"], rendered)
        self.assertIn(about["repo_url"], rendered)
        self.assertIn(about["issues_url"], rendered)


if __name__ == "__main__":
    unittest.main()
