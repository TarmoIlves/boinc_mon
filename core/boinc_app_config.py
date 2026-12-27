"""Direct BOINC TCP GUI RPC editor for per-project app_config.xml.

Reads and writes project-specific app_config.xml via <get_app_config> /
<set_app_config> followed by <read_cc_config/> reload (zero SSH file hacks),
preserving unknown XML tags while offering structured controls and validation.
"""

from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from core.boinc_prefs import _rpc_call

BASE_APP_CONFIG_XML = "<app_config>\n</app_config>\n"


def default_app_config():
    return {
        "project_max_concurrent": 0,
        "report_results_immediately": False,
        "apps": [],
        "app_versions": [],
    }


def _norm_url(url):
    return (url or "").strip().rstrip("/").lower()


def _parse_opt_float(raw):
    txt = (raw or "").strip()
    if not txt:
        return None
    try:
        return float(txt)
    except ValueError:
        return None


def _parse_opt_int(raw, default=0):
    txt = (raw or "").strip()
    if not txt:
        return default
    try:
        return int(round(float(txt)))
    except ValueError:
        return default


def _fmt_num(val):
    f = float(val)
    if f == int(f):
        return str(int(f))
    return f"{f:.4f}".rstrip("0").rstrip(".")


def extract_app_config_xml(raw_reply):
    """Extract the <app_config>...</app_config> block from raw RPC reply or user text."""
    if not raw_reply:
        return BASE_APP_CONFIG_XML
    if "<app_config/>" in raw_reply:
        return BASE_APP_CONFIG_XML
    if "<app_config" not in raw_reply:
        return BASE_APP_CONFIG_XML
    try:
        s = raw_reply.index("<app_config")
        e = raw_reply.index("</app_config>") + len("</app_config>")
        return raw_reply[s:e]
    except ValueError:
        return BASE_APP_CONFIG_XML


def validate_app_config_xml(xml_text):
    """Validate XML syntax and basic app_config schema constraints.

    Returns (ok: bool, clean_xml_or_error_msg: str).
    """
    raw = (xml_text or "").strip()
    if not raw:
        return True, BASE_APP_CONFIG_XML
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return False, f"Invalid XML syntax: {exc}"
    if root.tag.strip() != "app_config":
        return False, f"Root XML tag must be <app_config>, got <{root.tag}>"

    pmc_txt = (root.findtext("project_max_concurrent") or "").strip()
    if pmc_txt:
        try:
            if int(float(pmc_txt)) < 0:
                return False, "project_max_concurrent must be >= 0"
        except ValueError:
            return False, f"Invalid project_max_concurrent: {pmc_txt!r}"

    for app_el in root.findall("app"):
        aname = (app_el.findtext("name") or "").strip()
        if not aname:
            return False, "<app> entry is missing required <name>"
        mc_txt = (app_el.findtext("max_concurrent") or "").strip()
        if mc_txt:
            try:
                if int(float(mc_txt)) < 0:
                    return False, f"<app> '{aname}': max_concurrent must be >= 0"
            except ValueError:
                return False, f"<app> '{aname}': invalid max_concurrent {mc_txt!r}"
        gv_el = app_el.find("gpu_versions")
        if gv_el is not None:
            for tag, allow_zero in (("gpu_usage", False), ("cpu_usage", True)):
                v_txt = (gv_el.findtext(tag) or "").strip()
                if v_txt:
                    try:
                        val = float(v_txt)
                    except ValueError:
                        return False, f"<app> '{aname}': invalid {tag} {v_txt!r}"
                    if (val < 0.0) or (not allow_zero and val <= 0.0):
                        cmp_s = ">= 0" if allow_zero else "> 0"
                        return False, f"<app> '{aname}': {tag} must be {cmp_s}"

    for av_el in root.findall("app_version"):
        aname = (av_el.findtext("app_name") or "").strip()
        if not aname:
            return False, "<app_version> entry is missing required <app_name>"
        for tag in ("avg_ncpus", "ngpus"):
            v_txt = (av_el.findtext(tag) or "").strip()
            if v_txt:
                try:
                    if float(v_txt) < 0.0:
                        return False, f"<app_version> '{aname}': {tag} must be >= 0"
                except ValueError:
                    return False, f"<app_version> '{aname}': invalid {tag} {v_txt!r}"

    if hasattr(ET, "indent"):
        ET.indent(root, space="   ")
    return True, ET.tostring(root, encoding="unicode") + "\n"


def parse_app_config(xml_text):
    """Parse app_config.xml into structured dict + cleaned XML string."""
    data = default_app_config()
    clean_xml = extract_app_config_xml(xml_text)
    try:
        root = ET.fromstring(clean_xml)
    except ET.ParseError:
        return data, BASE_APP_CONFIG_XML

    pmc = _parse_opt_int(root.findtext("project_max_concurrent"), 0)
    data["project_max_concurrent"] = max(0, pmc)

    rri = (root.findtext("report_results_immediately") or "").strip()
    data["report_results_immediately"] = rri in ("1", "true", "True", "yes")

    for app_el in root.findall("app"):
        name = (app_el.findtext("name") or "").strip()
        if not name:
            continue
        mc = max(0, _parse_opt_int(app_el.findtext("max_concurrent"), 0))
        fde = (app_el.findtext("fraction_done_exact") or "").strip() in ("1", "true", "True", "yes")
        gpu_u = None
        cpu_u = None
        gv_el = app_el.find("gpu_versions")
        if gv_el is not None:
            gpu_u = _parse_opt_float(gv_el.findtext("gpu_usage"))
            cpu_u = _parse_opt_float(gv_el.findtext("cpu_usage"))
        data["apps"].append({
            "name": name,
            "max_concurrent": mc,
            "gpu_usage": gpu_u,
            "cpu_usage": cpu_u,
            "fraction_done_exact": fde,
        })

    for av_el in root.findall("app_version"):
        aname = (av_el.findtext("app_name") or "").strip()
        if not aname:
            continue
        data["app_versions"].append({
            "app_name": aname,
            "plan_class": (av_el.findtext("plan_class") or "").strip(),
            "avg_ncpus": _parse_opt_float(av_el.findtext("avg_ncpus")),
            "ngpus": _parse_opt_float(av_el.findtext("ngpus")),
            "cmdline": (av_el.findtext("cmdline") or "").strip(),
        })

    if hasattr(ET, "indent"):
        ET.indent(root, space="   ")
    return data, ET.tostring(root, encoding="unicode") + "\n"


def merge_app_config_xml(base_xml, data):
    """Merge structured app_config settings into existing XML while preserving unknown tags."""
    try:
        root = ET.fromstring(extract_app_config_xml(base_xml))
    except ET.ParseError:
        root = ET.fromstring(BASE_APP_CONFIG_XML)

    # Top-level project_max_concurrent (remove when 0/default to keep XML tidy)
    pmc = max(0, _parse_opt_int(str(data.get("project_max_concurrent", 0)), 0))
    pmc_el = root.find("project_max_concurrent")
    if pmc > 0:
        if pmc_el is None:
            pmc_el = ET.Element("project_max_concurrent")
            root.insert(0, pmc_el)
        pmc_el.text = str(pmc)
    elif pmc_el is not None:
        root.remove(pmc_el)

    rri = bool(data.get("report_results_immediately", False))
    rri_el = root.find("report_results_immediately")
    if rri:
        if rri_el is None:
            rri_el = ET.SubElement(root, "report_results_immediately")
        rri_el.text = "1"
    elif rri_el is not None:
        root.remove(rri_el)

    # Preserve any extra child tags on existing <app> elements by app name
    old_apps = {}
    for old_el in list(root.findall("app")):
        an = (old_el.findtext("name") or "").strip()
        if an and an not in old_apps:
            old_apps[an] = old_el
        root.remove(old_el)

    managed_app_tags = {"name", "max_concurrent", "gpu_versions", "fraction_done_exact"}
    for app in (data.get("apps") or []):
        aname = (app.get("name") or "").strip()
        if not aname:
            continue
        app_el = ET.SubElement(root, "app")
        ET.SubElement(app_el, "name").text = aname
        mc = max(0, _parse_opt_int(str(app.get("max_concurrent", 0)), 0))
        if mc > 0:
            ET.SubElement(app_el, "max_concurrent").text = str(mc)
        if app.get("fraction_done_exact"):
            ET.SubElement(app_el, "fraction_done_exact").text = "1"
        gpu_u = app.get("gpu_usage")
        cpu_u = app.get("cpu_usage")
        if gpu_u is not None or cpu_u is not None:
            gv_el = ET.SubElement(app_el, "gpu_versions")
            if gpu_u is not None:
                ET.SubElement(gv_el, "gpu_usage").text = _fmt_num(gpu_u)
            if cpu_u is not None:
                ET.SubElement(gv_el, "cpu_usage").text = _fmt_num(cpu_u)
        prev_el = old_apps.get(aname)
        if prev_el is not None:
            for extra in list(prev_el):
                if extra.tag not in managed_app_tags:
                    app_el.append(extra)

    # Preserve extra child tags on existing <app_version> elements by (app_name, plan_class)
    old_avs = {}
    for old_el in list(root.findall("app_version")):
        key = (
            (old_el.findtext("app_name") or "").strip(),
            (old_el.findtext("plan_class") or "").strip(),
        )
        if key[0] and key not in old_avs:
            old_avs[key] = old_el
        root.remove(old_el)

    managed_av_tags = {"app_name", "plan_class", "avg_ncpus", "ngpus", "cmdline"}
    for av in (data.get("app_versions") or []):
        aname = (av.get("app_name") or "").strip()
        if not aname:
            continue
        pcls = (av.get("plan_class") or "").strip()
        av_el = ET.SubElement(root, "app_version")
        ET.SubElement(av_el, "app_name").text = aname
        if pcls:
            ET.SubElement(av_el, "plan_class").text = pcls
        if av.get("avg_ncpus") is not None:
            ET.SubElement(av_el, "avg_ncpus").text = _fmt_num(av["avg_ncpus"])
        if av.get("ngpus") is not None:
            ET.SubElement(av_el, "ngpus").text = _fmt_num(av["ngpus"])
        cmdline = (av.get("cmdline") or "").strip()
        if cmdline:
            ET.SubElement(av_el, "cmdline").text = cmdline
        prev_el = old_avs.get((aname, pcls))
        if prev_el is not None:
            for extra in list(prev_el):
                if extra.tag not in managed_av_tags:
                    av_el.append(extra)

    if hasattr(ET, "indent"):
        ET.indent(root, space="   ")
    return ET.tostring(root, encoding="unicode") + "\n"


def get_project_known_apps(project_url, host_cfg=None, cwd=None):
    """Discover internal BOINC <app><name> and <plan_class> values for project_url from <get_state/>."""
    target = _norm_url(project_url)
    if not target:
        return [], {}
    try:
        reply = _rpc_call(host_cfg, cwd, "<get_state/>")
        s = reply.index("<client_state")
        e = reply.index("</client_state>") + len("</client_state>")
        root = ET.fromstring(reply[s:e])
    except Exception:
        return [], {}

    app_names = []
    seen_apps = set()
    plan_classes = {}
    cur_proj_matches = False

    # In BOINC client_state.xml, each <project> is followed by its <app> and <app_version> tags.
    for child in root:
        tag = child.tag.strip()
        if tag == "project":
            m_url = _norm_url(child.findtext("master_url"))
            cur_proj_matches = (m_url == target)
        elif tag == "app" and cur_proj_matches:
            an = (child.findtext("name") or "").strip()
            if an and an not in seen_apps:
                seen_apps.add(an)
                app_names.append(an)
        elif tag == "app_version" and cur_proj_matches:
            an = (child.findtext("app_name") or "").strip()
            pc = (child.findtext("plan_class") or "").strip()
            if an:
                if an not in seen_apps:
                    seen_apps.add(an)
                    app_names.append(an)
                if pc:
                    plan_classes.setdefault(an, [])
                    if pc not in plan_classes[an]:
                        plan_classes[an].append(pc)
    return app_names, plan_classes


def load_app_config(project_url, host_cfg=None, cwd=None):
    """Fetch per-project app_config.xml directly via BOINC TCP GUI RPC."""
    url = (project_url or "").strip()
    if not url:
        return default_app_config(), BASE_APP_CONFIG_XML, False, "Missing project URL"
    payload = f"<get_app_config>\n   <url>{xml_escape(url)}</url>\n</get_app_config>"
    try:
        reply = _rpc_call(host_cfg, cwd, payload)
        if "<error>" in reply and "<app_config" not in reply:
            # BOINC returns <error>not found</error> or -108 when no app_config.xml exists yet
            low = reply.lower()
            if "not found" in low or "-108" in low or "no app_config" in low:
                return default_app_config(), BASE_APP_CONFIG_XML, False, None
            return default_app_config(), BASE_APP_CONFIG_XML, False, f"BOINC RPC error: {reply.strip()}"
        has_existing = "<app_config" in reply
        data, xml_str = parse_app_config(reply)
        return data, xml_str, has_existing, None
    except Exception as exc:
        return default_app_config(), BASE_APP_CONFIG_XML, False, str(exc)


def save_app_config(project_url, xml_body, host_cfg=None, cwd=None):
    """Validate and save per-project app_config.xml via GUI RPC + <read_cc_config/> reload."""
    url = (project_url or "").strip()
    if not url:
        return False, "Missing project URL"
    ok_xml, clean_or_err = validate_app_config_xml(xml_body)
    if not ok_xml:
        return False, clean_or_err

    payload = (
        "<set_app_config>\n"
        f"   <url>{xml_escape(url)}</url>\n"
        f"{clean_or_err.strip()}\n"
        "</set_app_config>"
    )
    try:
        reply = _rpc_call(host_cfg, cwd, payload)
        if "<error>" in reply:
            return False, f"BOINC RPC rejected app_config: {reply.strip()}"
        reload_reply = _rpc_call(host_cfg, cwd, "<read_cc_config/>")
        if "<error>" in reload_reply:
            return False, f"Saved, but <read_cc_config/> failed: {reload_reply.strip()}"
        return True, "app_config.xml saved & reloaded"
    except Exception as exc:
        return False, str(exc)


def save_app_config_multi_host(project_url, xml_body, hosts, cwd=None):
    """Apply validated app_config.xml concurrently across one or more target hosts."""
    ok_xml, clean_or_err = validate_app_config_xml(xml_body)
    if not ok_xml:
        return {
            "ok_count": 0,
            "fail_count": len(hosts or []),
            "results": [],
            "summary": clean_or_err,
        }
    targets = list(hosts or [])
    if not targets:
        return {"ok_count": 0, "fail_count": 0, "results": [], "summary": "No target hosts selected"}

    def _one(h_cfg):
        h_name = h_cfg.get("name") or h_cfg.get("host") or "Localhost"
        ok, msg = save_app_config(project_url, clean_or_err, host_cfg=h_cfg, cwd=cwd)
        return {"name": h_name, "host": h_cfg.get("host") or "localhost", "ok": ok, "msg": msg}

    if len(targets) == 1:
        results = [_one(targets[0])]
    else:
        with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
            results = list(pool.map(_one, targets))

    ok_c = sum(1 for r in results if r["ok"])
    fail_c = len(results) - ok_c
    if len(results) == 1:
        summary = results[0]["msg"] if results[0]["ok"] else f"Error: {results[0]['msg']}"
    elif fail_c == 0:
        summary = f"app_config.xml saved & reloaded on {ok_c}/{len(results)} host(s)"
    else:
        first_fail = next((r for r in results if not r["ok"]), None)
        det = f" ({first_fail['name']}: {first_fail['msg']})" if first_fail else ""
        summary = f"app_config.xml: {ok_c}/{len(results)} OK, {fail_c} failed{det}"

    return {
        "ok_count": ok_c,
        "fail_count": fail_c,
        "results": results,
        "summary": summary,
    }
