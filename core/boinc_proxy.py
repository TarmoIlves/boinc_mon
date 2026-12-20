import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape
from core.boinc_prefs import _rpc_call

DEFAULT_PROXY = {
    "use_http_proxy": False,
    "use_http_auth": False,
    "http_server_name": "",
    "http_server_port": 8080,
    "http_user_name": "",
    "http_user_passwd": "",
    "use_socks_proxy": False,
    "socks_version": 5,
    "socks_server_name": "",
    "socks_server_port": 1080,
    "socks5_user_name": "",
    "socks5_user_passwd": "",
    "no_proxy": "",
}

_BOOL_TAGS = ("use_http_proxy", "use_http_auth", "use_socks_proxy")
_STR_TAGS = (
    "http_server_name",
    "http_user_name",
    "http_user_passwd",
    "socks_server_name",
    "socks5_user_name",
    "socks5_user_passwd",
    "no_proxy",
)


def _xml_flag(root, tag):
    el = root.find(tag)
    if el is None:
        return False
    txt = (el.text or "").strip().lower()
    return txt not in ("0", "false", "no")


def _to_port(val, default):
    try:
        p = int(float(val))
        return p if 1 <= p <= 65535 else default
    except (ValueError, TypeError):
        return default


def parse_proxy_xml(xml_text):
    cfg = dict(DEFAULT_PROXY)
    if not xml_text or "<proxy_info" not in xml_text:
        return cfg
    try:
        start = xml_text.index("<proxy_info")
        end = xml_text.index("</proxy_info>") + len("</proxy_info>")
        root = ET.fromstring(xml_text[start:end])
    except (ValueError, ET.ParseError):
        return cfg

    for btag in _BOOL_TAGS:
        cfg[btag] = _xml_flag(root, btag)

    for stag in _STR_TAGS:
        cfg[stag] = (root.findtext(stag) or "").strip()

    cfg["http_server_port"] = _to_port(root.findtext("http_server_port"), 8080)
    cfg["socks_server_port"] = _to_port(root.findtext("socks_server_port"), 1080)

    try:
        sv = int(float((root.findtext("socks_version") or "5").strip()))
        cfg["socks_version"] = 4 if sv == 4 else 5
    except ValueError:
        cfg["socks_version"] = 5

    return cfg


def build_proxy_xml(proxy_cfg):
    cfg = dict(DEFAULT_PROXY)
    if isinstance(proxy_cfg, dict):
        cfg.update(proxy_cfg)

    lines = ["<proxy_info>"]
    if cfg.get("use_http_proxy"):
        lines.append("   <use_http_proxy/>")
    if cfg.get("use_socks_proxy"):
        lines.append("   <use_socks_proxy/>")
    if cfg.get("use_http_auth"):
        lines.append("   <use_http_auth/>")

    sv = 4 if str(cfg.get("socks_version", 5)).strip() == "4" else 5
    http_port = _to_port(cfg.get("http_server_port"), 8080)
    socks_port = _to_port(cfg.get("socks_server_port"), 1080)

    lines.append(f"   <socks_version>{sv}</socks_version>")
    lines.append(f"   <http_server_name>{_xml_escape(str(cfg.get('http_server_name') or '').strip())}</http_server_name>")
    lines.append(f"   <http_server_port>{http_port}</http_server_port>")
    lines.append(f"   <http_user_name>{_xml_escape(str(cfg.get('http_user_name') or '').strip())}</http_user_name>")
    lines.append(f"   <http_user_passwd>{_xml_escape(str(cfg.get('http_user_passwd') or ''))}</http_user_passwd>")
    lines.append(f"   <socks_server_name>{_xml_escape(str(cfg.get('socks_server_name') or '').strip())}</socks_server_name>")
    lines.append(f"   <socks_server_port>{socks_port}</socks_server_port>")
    lines.append(f"   <socks5_user_name>{_xml_escape(str(cfg.get('socks5_user_name') or '').strip())}</socks5_user_name>")
    lines.append(f"   <socks5_user_passwd>{_xml_escape(str(cfg.get('socks5_user_passwd') or ''))}</socks5_user_passwd>")
    lines.append(f"   <no_proxy>{_xml_escape(str(cfg.get('no_proxy') or '').strip())}</no_proxy>")
    lines.append("</proxy_info>\n")
    return "\n".join(lines)


def load_proxy_settings(host_cfg=None, cwd=None):
    """Fetch BOINC HTTP & SOCKS proxy settings via <get_proxy_settings/> GUI RPC."""
    try:
        reply = _rpc_call(host_cfg, cwd, "<get_proxy_settings/>")
        if "<error>" in reply and "<proxy_info" not in reply:
            return dict(DEFAULT_PROXY), f"BOINC RPC error: {reply.strip()}"
        return parse_proxy_xml(reply), None
    except Exception as e:
        return dict(DEFAULT_PROXY), str(e)


def save_proxy_settings(proxy_cfg, host_cfg=None, cwd=None):
    """Apply BOINC HTTP & SOCKS proxy settings via <set_proxy_settings> GUI RPC."""
    payload = f"<set_proxy_settings>\n{build_proxy_xml(proxy_cfg)}</set_proxy_settings>"
    try:
        reply = _rpc_call(host_cfg, cwd, payload)
        if "<error>" in reply:
            return False, f"BOINC RPC rejected proxy settings: {reply.strip()}"
        return True, "Proxy settings applied"
    except Exception as e:
        return False, str(e)
