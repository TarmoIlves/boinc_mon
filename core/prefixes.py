import json
import os
import re
import subprocess
import sys
from core import config_manager

KNOWN_PREFIXES = {}
PROJECT_URL_NAMES = {}

BOINC_PROJECT_LIST_URL = "https://boinc.berkeley.edu/project_list.php"
CACHE_PATH = os.path.join(config_manager.CONFIG_DIR, "boinc_projects_cache.json")
LOCAL_XML_PATHS = [
    "/var/lib/boinc-client/all_projects_list.xml",
    "/var/lib/boinc/all_projects_list.xml",
    "/etc/boinc-client/all_projects_list.xml",
    os.path.expanduser("~/boinc-data/all_projects_list.xml"),
]
if sys.platform == "win32":
    _pd = os.environ.get("PROGRAMDATA") or r"C:\ProgramData"
    LOCAL_XML_PATHS.insert(0, os.path.join(_pd, "BOINC", "all_projects_list.xml"))

def _parse_projects_xml(xml_text):
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml_text)
    projects = []
    for proj in root.findall("project"):
        name = (proj.findtext("name") or "").strip()
        url = (proj.findtext("url") or "").strip()
        area = (proj.findtext("general_area") or "").strip()
        if name and url:
            projects.append({"name": name, "url": url, "area": area})
    return sorted(projects, key=lambda p: p["name"].lower())

def _read_local_boinc_xml():
    for path in LOCAL_XML_PATHS:
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    projs = _parse_projects_xml(f.read())
                if projs:
                    return projs
            except Exception:
                continue
    return []

def _fetch_via_boinccmd():
    try:
        kwargs = {}
        if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        out = subprocess.run(
            ["boinccmd", "--get_all_projects_list"],
            capture_output=True,
            text=True,
            timeout=4.0,
            check=True,
            **kwargs,
        ).stdout
        projects = []
        for block in re.split(r"-{5,}", out):
            m_name = re.search(r"^\s*name:\s*(.+)$", block, re.M)
            m_url = re.search(r"^\s*URL:\s*(.+)$", block, re.M | re.I)
            m_area = re.search(r"^\s*general area:\s*(.+)$", block, re.M | re.I)
            if m_name and m_url:
                projects.append({
                    "name": m_name.group(1).strip(),
                    "url": m_url.group(1).strip(),
                    "area": m_area.group(1).strip() if m_area else "",
                })
        return sorted(projects, key=lambda p: p["name"].lower())
    except Exception:
        return []

def get_official_boinc_projects(force_refresh=False, timeout=5.0):
    """Load official BOINC project directory from local cache, BOINC XML, or Berkeley."""
    from core import demo_data
    if demo_data.is_demo_mode():
        return demo_data.get_demo_projects_catalog()

    if not force_refresh and os.path.isfile(CACHE_PATH):
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached:
                return cached
        except (OSError, json.JSONDecodeError):
            pass

    # 1. Try local BOINC client's all_projects_list.xml (instant & works offline)
    projects = _read_local_boinc_xml()

    # 2. Try querying boinccmd --get_all_projects_list
    if not projects:
        projects = _fetch_via_boinccmd()

    # 3. Fallback to Berkeley XML endpoint
    if not projects:
        try:
            import urllib.request
            from core.version import create_ssl_context

            req = urllib.request.Request(
                BOINC_PROJECT_LIST_URL,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout, context=create_ssl_context()) as resp:
                projects = _parse_projects_xml(resp.read().decode("utf-8", errors="ignore"))
        except Exception:
            projects = []

    if projects:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(projects, f, indent=2)

    return projects

