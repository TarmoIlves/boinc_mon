import xml.etree.ElementTree as ET
from core.boinc_prefs import _rpc_call
from core.boinc_rpc import run_boinccmd

DEFAULT_OPTIONS = {
    "use_all_gpus": False,
    "report_results_immediately": False,
    "allow_remote_gui_rpc": False,
    "ncpus": -1,
    "max_file_xfers": 8,
    "max_file_xfers_per_project": 2,
    "fetch_minimal_work": False,
    "skip_cpu_benchmarks": False,
    "http_1_0": False,
}

BOOL_OPTIONS = {
    "use_all_gpus",
    "report_results_immediately",
    "allow_remote_gui_rpc",
    "fetch_minimal_work",
    "skip_cpu_benchmarks",
    "http_1_0",
}
INT_OPTIONS = {"ncpus", "max_file_xfers", "max_file_xfers_per_project"}

DEFAULT_LOG_FLAGS = {
    "sched_op_debug": False,
    "cpu_sched_debug": False,
    "coproc_debug": False,
    "http_debug": False,
    "file_xfer_debug": False,
    "work_fetch_debug": False,
}

BASE_XML = """<cc_config>
   <log_flags>
   </log_flags>
   <options>
   </options>
</cc_config>
"""

def _extract_cc_xml(raw_reply):
    if not raw_reply or "<cc_config" not in raw_reply:
        return BASE_XML
    try:
        s = raw_reply.index("<cc_config")
        e = raw_reply.index("</cc_config>") + len("</cc_config>")
        return raw_reply[s:e]
    except ValueError:
        return BASE_XML

def parse_cc_config(xml_text):
    opts = dict(DEFAULT_OPTIONS)
    flags = dict(DEFAULT_LOG_FLAGS)
    extra_opts = {}
    clean_xml = _extract_cc_xml(xml_text)

    try:
        root = ET.fromstring(clean_xml)
    except ET.ParseError:
        return opts, flags, extra_opts, BASE_XML

    opt_el = root.find("options")
    if opt_el is not None:
        for child in opt_el:
            k = child.tag.strip()
            val = (child.text or "").strip()
            if k in DEFAULT_OPTIONS:
                if not val:
                    continue
                if k in BOOL_OPTIONS:
                    opts[k] = val in ("1", "true", "True", "yes")
                elif k in INT_OPTIONS:
                    try:
                        opts[k] = int(float(val))
                    except ValueError:
                        pass
            elif len(child) == 0 and val:
                extra_opts[k] = val

    flg_el = root.find("log_flags")
    if flg_el is not None:
        for k in DEFAULT_LOG_FLAGS:
            val = (flg_el.findtext(k) or "").strip()
            if val:
                flags[k] = val in ("1", "true", "True", "yes")

    return opts, flags, extra_opts, clean_xml

def merge_cc_config_xml(base_xml, opts, flags, extra_opts=None):
    """Merge curated options, custom <options> tags, and log_flags into existing XML."""
    try:
        root = ET.fromstring(_extract_cc_xml(base_xml))
    except ET.ParseError:
        root = ET.fromstring(BASE_XML)

    flg_el = root.find("log_flags")
    if flg_el is None:
        flg_el = ET.SubElement(root, "log_flags")
    for k, v in flags.items():
        child = flg_el.find(k)
        if child is None:
            child = ET.SubElement(flg_el, k)
        child.text = "1" if v else "0"

    opt_el = root.find("options")
    if opt_el is None:
        opt_el = ET.SubElement(root, "options")
    for k, v in opts.items():
        child = opt_el.find(k)
        if child is None:
            child = ET.SubElement(opt_el, k)
        child.text = ("1" if v else "0") if k in BOOL_OPTIONS else str(int(v))

    if isinstance(extra_opts, dict):
        for k, v in extra_opts.items():
            tag = k.strip()
            if not tag or tag in DEFAULT_OPTIONS:
                continue
            val = str(v).strip()
            child = opt_el.find(tag)
            if not val:
                if child is not None:
                    opt_el.remove(child)
            else:
                if child is None:
                    child = ET.SubElement(opt_el, tag)
                child.text = val

    if hasattr(ET, "indent"):
        ET.indent(root, space="   ")
    return ET.tostring(root, encoding="unicode") + "\n"

def load_cc_config(host_cfg=None, cwd=None):
    """Fetch cc_config.xml from the active BOINC daemon via GUI RPC."""
    try:
        reply = _rpc_call(host_cfg, cwd, "<get_cc_config/>")
        has_existing = "<cc_config" in reply
        opts, flags, extra_opts, xml_str = parse_cc_config(reply)
        return opts, flags, extra_opts, xml_str, has_existing, None
    except Exception as e:
        return dict(DEFAULT_OPTIONS), dict(DEFAULT_LOG_FLAGS), {}, BASE_XML, False, str(e)

def save_cc_config(xml_body, host_cfg=None, cwd=None):
    """Write cc_config.xml via BOINC GUI RPC and trigger --read_cc_config."""
    host = host_cfg.get("host") if isinstance(host_cfg, dict) else None
    passwd = host_cfg.get("passwd") if isinstance(host_cfg, dict) else None
    clean_xml = _extract_cc_xml(xml_body)
    try:
        ET.fromstring(clean_xml)
    except ET.ParseError as e:
        return False, f"Invalid XML: {e}"

    try:
        reply = _rpc_call(host_cfg, cwd, f"<set_cc_config>\n{clean_xml}\n</set_cc_config>")
        if "<error>" in reply:
            return False, f"BOINC RPC rejected cc_config: {reply.strip()}"
        run_boinccmd(["--read_cc_config"], cwd=cwd, host=host, passwd=passwd)
        return True, "cc_config.xml saved & reloaded"
    except Exception as e:
        return False, str(e)

