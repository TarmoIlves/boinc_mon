"""Application version, About metadata, URL launcher, and repository URLs (single source of truth)."""

import os
import platform
import shutil
import subprocess
import sys
import threading
import webbrowser

APP_NAME = "BOINC Monitor"
APP_SLUG = "boinc_mon"
APP_VERSION = "1.5.0"
APP_DESCRIPTION = "Zero-dependency GTK 4 desktop and interactive Terminal monitor for local and remote BOINC clients"
APP_AUTHOR = "Tarmo Ilves"
APP_LICENSE = "MIT License"

REPO_SLUG = "TarmoIlves/boinc_mon"
REPO_URL = f"https://github.com/{REPO_SLUG}"
ISSUES_URL = f"https://github.com/{REPO_SLUG}/issues"
RELEASES_URL = f"https://github.com/{REPO_SLUG}/releases"
LATEST_RELEASE_API_URL = f"https://api.github.com/repos/{REPO_SLUG}/releases/latest"


def get_about_info(extra_runtime=None):
    """Return structured About & runtime environment metadata."""
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    os_name = platform.system() or sys.platform
    os_rel = platform.release()
    arch = platform.machine()
    os_info = f"{os_name} {os_rel}".strip()
    if arch:
        os_info = f"{os_info} ({arch})" if os_info else arch

    parts = [f"Python {py_ver}"]
    if extra_runtime:
        parts.append(str(extra_runtime))
    if os_info:
        parts.append(os_info)

    return {
        "app_name": APP_NAME,
        "slug": APP_SLUG,
        "version": APP_VERSION,
        "description": APP_DESCRIPTION,
        "author": APP_AUTHOR,
        "license": APP_LICENSE,
        "repo_url": REPO_URL,
        "issues_url": ISSUES_URL,
        "releases_url": RELEASES_URL,
        "python_version": py_ver,
        "os_info": os_info,
        "runtime_summary": "  •  ".join(parts),
    }


def open_url(url, platform_name=None):
    """Open an http(s) URL in the user's default browser without blocking UI/TUI.

    On Linux, launches detached xdg-open / gio open with DEVNULL stdio and a
    background reaper thread so cold-launching a browser works reliably even
    when no browser window is currently open and never pollutes or dies with TUI.
    """
    target = (url or "").strip()
    if not target or not target.lower().startswith(("http://", "https://")):
        return False

    plat = platform_name or sys.platform
    if plat == "win32":
        startfile = getattr(os, "startfile", None)
        if callable(startfile):
            try:
                startfile(target)
                return True
            except OSError:
                pass
        try:
            return bool(webbrowser.open(target))
        except Exception:
            return False

    if plat == "darwin":
        candidates = [["open", target]]
    else:
        candidates = []
        if shutil.which("xdg-open"):
            candidates.append(["xdg-open", target])
        if shutil.which("gio"):
            candidates.append(["gio", "open", target])

    if not candidates:
        try:
            return bool(webbrowser.open(target))
        except Exception:
            return False

    def _runner():
        for cmd in candidates:
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
                if proc.wait() == 0:
                    return
            except OSError:
                continue
        try:
            webbrowser.open(target)
        except Exception:
            pass

    threading.Thread(target=_runner, name="boinc-mon-url-open", daemon=True).start()
    return True
