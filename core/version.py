"""Application version, About metadata, and repository URLs (single source of truth)."""

import platform
import sys

APP_NAME = "BOINC Monitor"
APP_SLUG = "boinc_mon"
APP_VERSION = "1.4.5"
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
