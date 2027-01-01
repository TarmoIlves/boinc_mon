"""Non-intrusive, zero-dependency GitHub release update checker."""

import json
import re
import time
import urllib.error
import urllib.request

from core.version import APP_VERSION, LATEST_RELEASE_API_URL, RELEASES_URL, REPO_SLUG, create_ssl_context

CHECK_INTERVAL_SECONDS = 24 * 3600
DEFAULT_TIMEOUT_SECONDS = 4.0

_SEMVER_RE = re.compile(r"^\s*[vV]?(\d+(?:\.\d+){1,3})(.*)$")


def parse_version(ver_str, allow_prerelease=False):
    """Parse a SemVer-like string (e.g. 'v1.4.2') into a 3+ int tuple, or None."""
    if not isinstance(ver_str, str):
        return None
    m = _SEMVER_RE.match(ver_str)
    if not m:
        return None
    core_part, suffix = m.group(1), m.group(2).strip()
    if suffix and not allow_prerelease:
        if suffix.startswith("-") or re.search(r"(alpha|beta|rc|dev|pre)", suffix, re.IGNORECASE):
            return None
    parts = [int(p) for p in core_part.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def normalize_version(ver_str):
    """Return canonical 'X.Y.Z' string without leading 'v', or '' if invalid."""
    parsed = parse_version(ver_str)
    if not parsed:
        return ""
    return ".".join(str(p) for p in parsed)


def _is_prerelease(ver_str):
    if not isinstance(ver_str, str):
        return False
    m = _SEMVER_RE.match(ver_str)
    if not m:
        return False
    suffix = m.group(2).strip()
    return bool(suffix and (suffix.startswith("-") or re.search(r"(alpha|beta|rc|dev|pre)", suffix, re.IGNORECASE)))


def is_newer_version(latest, current=APP_VERSION):
    """Return True iff stable latest is strictly greater than current (supports prerelease current)."""
    lat_t = parse_version(latest, allow_prerelease=False)
    cur_t = parse_version(current, allow_prerelease=True)
    if not lat_t or not cur_t:
        return False
    max_len = max(len(lat_t), len(cur_t))
    lat_p = lat_t + (0,) * (max_len - len(lat_t))
    cur_p = cur_t + (0,) * (max_len - len(cur_t))
    if lat_p != cur_p:
        return lat_p > cur_p
    # Final release (e.g. 2.0.0) is newer than a prerelease of the same version (e.g. 2.0.0rc1)
    return _is_prerelease(current)


def fetch_latest_release(timeout=DEFAULT_TIMEOUT_SECONDS, api_url=LATEST_RELEASE_API_URL):
    """Query GitHub Releases API for the latest non-draft, non-prerelease tag.

    Returns (info_dict, None) on success or (None, error_str) on failure.
    """
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"boinc-mon/{APP_VERSION}",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=create_ssl_context()) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, str(exc)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, f"Invalid JSON response: {exc}"

    if not isinstance(data, dict):
        return None, "Unexpected response format"
    if data.get("draft") or data.get("prerelease"):
        return None, "Latest release is a draft or prerelease"

    tag = str(data.get("tag_name") or "").strip()
    ver = normalize_version(tag)
    if not ver:
        return None, f"Unrecognized version tag: {tag or '(empty)'}"

    url = str(data.get("html_url") or "").strip() or f"https://github.com/{REPO_SLUG}/releases/tag/{tag}"
    name = str(data.get("name") or tag).strip()
    body = str(data.get("body") or "").strip()
    return {
        "version": ver,
        "tag": tag or f"v{ver}",
        "url": url,
        "name": name,
        "notes": body,
    }, None


def dismiss_update(cfg, version):
    """Persistently dismiss notifications for a specific version."""
    norm = normalize_version(version)
    if norm and isinstance(cfg, dict):
        cfg["dismissed_update_version"] = norm
    return norm


def check_for_update(cfg, current_version=APP_VERSION, force=False, now=None, fetcher=None):
    """Check whether a newer release is available, respecting opt-out, 24h cache, and dismiss state.

    Returns a dict with:
      - status: 'disabled' | 'update_available' | 'dismissed' | 'up_to_date' | 'error'
      - update_available: bool (True only when newer AND not suppressed by dismiss unless force=True)
      - is_newer: bool (True whenever latest > current)
      - dismissed: bool
      - current_version: str
      - latest_version: str
      - url: str
      - name: str
      - notes: str
      - from_cache: bool
      - config_changed: bool
      - cache_patch: dict (fields to merge into config on the UI/main thread)
      - error: str
    """
    cur_ver = normalize_version(current_version) or str(current_version)
    now_ts = float(time.time() if now is None else now)

    base = {
        "status": "up_to_date",
        "update_available": False,
        "is_newer": False,
        "dismissed": False,
        "current_version": cur_ver,
        "latest_version": "",
        "url": RELEASES_URL,
        "name": "",
        "notes": "",
        "from_cache": False,
        "config_changed": False,
        "cache_patch": {},
        "error": "",
    }

    from core import demo_data
    if demo_data.is_demo_mode():
        base["status"] = "disabled"
        return base

    if not force and not cfg.get("check_updates", True):
        base["status"] = "disabled"
        return base

    last_ts = float(cfg.get("last_update_check") or 0)
    cached_ver = normalize_version(str(cfg.get("latest_known_version") or ""))
    cached_url = str(cfg.get("latest_known_url") or "").strip() or RELEASES_URL
    use_cache = (
        not force
        and last_ts > 0
        and (now_ts - last_ts) >= 0
        and (now_ts - last_ts) < CHECK_INTERVAL_SECONDS
        and bool(cached_ver)
    )

    if use_cache:
        latest_ver = cached_ver
        release_url = cached_url
        release_name = f"v{latest_ver}"
        release_notes = ""
        from_cache = True
        cache_patch = {}
    else:
        fetch_fn = fetcher if fetcher is not None else fetch_latest_release
        info, err = fetch_fn()
        if err or not info:
            base["status"] = "error"
            base["error"] = err or "Unable to check for updates"
            return base
        latest_ver = info["version"]
        release_url = info.get("url") or RELEASES_URL
        release_name = info.get("name") or f"v{latest_ver}"
        release_notes = info.get("notes") or ""
        from_cache = False
        cache_patch = {
            "last_update_check": int(now_ts),
            "latest_known_version": latest_ver,
            "latest_known_url": release_url,
        }

    newer = is_newer_version(latest_ver, cur_ver)
    dismissed_ver = normalize_version(str(cfg.get("dismissed_update_version") or ""))
    is_dismissed = newer and bool(dismissed_ver) and dismissed_ver == latest_ver

    base.update({
        "is_newer": newer,
        "dismissed": is_dismissed,
        "latest_version": latest_ver,
        "url": release_url,
        "name": release_name,
        "notes": release_notes,
        "from_cache": from_cache,
        "config_changed": bool(cache_patch),
        "cache_patch": cache_patch,
    })

    if newer and (force or not is_dismissed):
        base["status"] = "update_available"
        base["update_available"] = True
    elif is_dismissed:
        base["status"] = "dismissed"
        base["update_available"] = False
    else:
        base["status"] = "up_to_date"
        base["update_available"] = False
    return base
