"""Offline synthetic `--demo` mode engine for BOINC Monitor (100% stdlib, zero network/SSH/disk I/O).

Simulates a realistic 3-host BOINC fleet (local Ryzen workstation with NVIDIA RTX 4080,
remote EPYC dual-GPU server over SSH tunnel, and a CPU-only ARM64 lab node) via native
BOINC GUI RPC XML replies so every parser, tab, chart, editor, and fleet view works
identically in both GTK 4 and Terminal TUI without exposing any real host/user data.
"""

import copy
import math
import re
import threading
import time
from xml.sax.saxutils import escape as xml_escape

_LOCK = threading.Lock()
_DEMO_ACTIVE = False
_DEMO_START_TS = time.time()
_DEMO_CONFIG = None
_HOST_STATES = {}

HOST_LOCAL = "localhost"
HOST_EPYC = "198.51.100.21"
HOST_ARM = "198.51.100.34"

PROJECTS_CATALOG = [
    {
        "name": "PrimeGrid",
        "url": "https://www.primegrid.com/",
        "area": "Mathematics, computing, and games",
    },
    {
        "name": "Einstein@Home",
        "url": "https://einstein.phys.uwm.edu/",
        "area": "Physical Science",
    },
    {
        "name": "World Community Grid",
        "url": "https://www.worldcommunitygrid.org/",
        "area": "Biology and Medicine",
    },
    {
        "name": "SiDock@home",
        "url": "https://www.sidock.si/sidock/",
        "area": "Biology and Medicine",
    },
    {
        "name": "Asteroids@home",
        "url": "https://asteroidsathome.net/boinc/",
        "area": "Physical Science",
    },
    {
        "name": "SRBase",
        "url": "https://srbase.my-firewall.org/sr5/",
        "area": "Mathematics, computing, and games",
    },
    {
        "name": "MilkyWay@home",
        "url": "https://milkyway.cs.rpi.edu/milkyway/",
        "area": "Physical Science",
    },
    {
        "name": "Yoyo@home",
        "url": "https://www.rechenkraft.net/yoyo/",
        "area": "Multiple applications",
    },
    {
        "name": "NumberFields@home",
        "url": "https://numberfields.asu.edu/NumberFields/",
        "area": "Mathematics, computing, and games",
    },
    {
        "name": "Amicable Numbers",
        "url": "https://sech.me/boinc/Amicable/",
        "area": "Mathematics, computing, and games",
    },
]

_DEFAULT_PREFS_XML = """<global_preferences>
   <run_on_batteries>0</run_on_batteries>
   <run_if_user_active>1</run_if_user_active>
   <run_gpu_if_user_active>1</run_gpu_if_user_active>
   <leave_apps_in_memory>1</leave_apps_in_memory>
   <suspend_cpu_usage>35.00</suspend_cpu_usage>
   <idle_time_to_run>3.00</idle_time_to_run>
   <cpu_scheduling_period_minutes>60.00</cpu_scheduling_period_minutes>
   <disk_interval>60.00</disk_interval>
   <max_ncpus_pct>85.00</max_ncpus_pct>
   <cpu_usage_limit>100.00</cpu_usage_limit>
   <ram_max_used_busy_pct>60.00</ram_max_used_busy_pct>
   <ram_max_used_idle_pct>85.00</ram_max_used_idle_pct>
   <vm_max_used_pct>75.00</vm_max_used_pct>
   <disk_min_free_gb>10.00</disk_min_free_gb>
   <disk_max_used_pct>80.00</disk_max_used_pct>
   <disk_max_used_gb>100.00</disk_max_used_gb>
   <work_buf_min_days>0.25</work_buf_min_days>
   <work_buf_additional_days>0.75</work_buf_additional_days>
   <max_bytes_sec_down>0.0</max_bytes_sec_down>
   <max_bytes_sec_up>0.0</max_bytes_sec_up>
</global_preferences>
"""

_DEFAULT_CC_CONFIG_XML = """<cc_config>
   <log_flags>
      <task>1</task>
      <file_xfer>1</file_xfer>
      <sched_ops>1</sched_ops>
      <cpu_sched>0</cpu_sched>
      <coproc_debug>0</coproc_debug>
   </log_flags>
   <options>
      <report_results_immediately>1</report_results_immediately>
      <allow_remote_gui_rpc>1</allow_remote_gui_rpc>
      <use_all_gpus>1</use_all_gpus>
      <exclusive_gpu_app>blender</exclusive_gpu_app>
   </options>
</cc_config>
"""

_DEFAULT_APP_CONFIG_XML = """<app_config>
   <project_max_concurrent>6</project_max_concurrent>
   <app>
      <name>llrPPS</name>
      <max_concurrent>4</max_concurrent>
   </app>
   <app_version>
      <app_name>genefer17mega</app_name>
      <plan_class>openclatiGFN17MEGA</plan_class>
      <avg_ncpus>0.50</avg_ncpus>
      <ngpus>1.00</ngpus>
   </app_version>
</app_config>
"""

_DEFAULT_PROXY_XML = """<proxy_info>
   <use_http_proxy>0</use_http_proxy>
   <use_socks_proxy>0</use_socks_proxy>
   <http_server_name></http_server_name>
   <http_server_port>8080</http_server_port>
   <socks_server_name></socks_server_name>
   <socks_server_port>1080</socks_server_port>
   <noproxy_hosts>localhost,127.0.0.1</noproxy_hosts>
</proxy_info>
"""


def _build_default_demo_config():
    return {
        "refresh_seconds": 2,
        "rpc_timeout_seconds": 4.0,
        "message_count": 7,
        "remember_window_size": False,
        "window_width": 1520,
        "window_height": 870,
        "window_maximized": False,
        "ui_font_scale": 100,
        "log_font_size": 12,
        "tray_enabled": False,
        "minimize_to_tray": False,
        "notify_notices": False,
        "notify_task_errors": False,
        "notify_high_temp": False,
        "notify_host_offline": False,
        "temp_alert_cpu_c": 85,
        "temp_alert_gpu_c": 90,
        "check_updates": False,
        "last_update_check": 0,
        "latest_known_version": "",
        "latest_known_url": "",
        "dismissed_update_version": "",
        "history_enabled": True,
        "history_retention_days": 30,
        "history_max_entries": 5000,
        "automation_enabled": True,
        "automation_rules": [
            {
                "id": "demo-rule-gpu-temp",
                "name": "GPU Thermal Guard (>= 88 C)",
                "enabled": True,
                "host": "all",
                "condition": "gpu_temp_high",
                "threshold": 88.0,
                "action": "snooze_gpu",
                "cooldown_min": 15,
            },
            {
                "id": "demo-rule-stalled",
                "name": "Stalled Task Alert (>= 30 min)",
                "enabled": True,
                "host": "all",
                "condition": "task_stalled",
                "threshold": 30.0,
                "action": "notify",
                "cooldown_min": 30,
            },
        ],
        "task_columns": {
            "cpu_eff": True,
            "ckpt_age": False,
            "ram": True,
            "swap": False,
            "priority": False,
        },
        "highlight_low_efficiency": True,
        "theme": {
            "preset": "Xed Cobalt",
            "bg_hex": "#001b33",
            "accent_hex": "#00d7ff",
        },
        "hosts": [
            {
                "name": "Workstation-Ryzen",
                "host": None,
                "passwd": None,
                "ssh_user": None,
                "ssh_port": 22,
                "ssh_enabled": True,
                "ssh_tunnel": False,
                "ssh_jump": "",
            },
            {
                "name": "Server-EPYC",
                "host": HOST_EPYC,
                "passwd": "demo-rpc-password",
                "ssh_user": "cruncher",
                "ssh_port": 22,
                "ssh_enabled": True,
                "ssh_tunnel": True,
                "ssh_jump": "",
            },
            {
                "name": "Lab-ARM64",
                "host": HOST_ARM,
                "passwd": "demo-rpc-password",
                "ssh_user": "cruncher",
                "ssh_port": 22,
                "ssh_enabled": True,
                "ssh_tunnel": False,
                "ssh_jump": "",
            },
        ],
        "saved_projects": [
            {"name": "PrimeGrid", "url": "https://www.primegrid.com/", "key": "demo_key_primegrid_0000000000000000"},
            {"name": "Einstein@Home", "url": "https://einstein.phys.uwm.edu/", "key": "demo_key_einstein_00000000000000000"},
        ],
        "last_attach_email": "",
        "custom_prefixes": {},
    }


def _norm_host_key(host_cfg):
    raw = ""
    if isinstance(host_cfg, dict):
        raw = str(host_cfg.get("host") or "").strip().lower()
    elif isinstance(host_cfg, str):
        raw = host_cfg.strip().lower()
    if not raw or raw in ("localhost", "127.0.0.1", "::1"):
        return HOST_LOCAL
    if ":" in raw and not raw.startswith("["):
        raw = raw.rsplit(":", 1)[0]
    if raw == HOST_EPYC:
        return HOST_EPYC
    if raw == HOST_ARM:
        return HOST_ARM
    return HOST_LOCAL


def _build_initial_host_states():
    now = time.time()
    return {
        HOST_LOCAL: {
            "name": "Workstation-Ryzen",
            "cpu_mode": "auto",
            "gpu_mode": "auto",
            "network_mode": "auto",
            "cpu_delay": 0.0,
            "gpu_delay": 0.0,
            "net_delay": 0.0,
            "prefs_xml": _DEFAULT_PREFS_XML,
            "cc_config_xml": _DEFAULT_CC_CONFIG_XML,
            "app_configs": {
                "https://www.primegrid.com/": _DEFAULT_APP_CONFIG_XML,
            },
            "proxy_xml": _DEFAULT_PROXY_XML,
            "projects": [
                {
                    "name": "PrimeGrid",
                    "url": "https://www.primegrid.com/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 150.0,
                    "user_total_credit": 14820450.0,
                    "host_total_credit": 6245120.0,
                    "user_expavg_credit": 182400.0,
                    "host_expavg_credit": 76850.0,
                    "disk_usage": 2140 * 1024 * 1024,
                    "njobs_success": 4218,
                    "njobs_error": 7,
                    "sched_priority": 0.42,
                    "rec": 61200.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
                {
                    "name": "Einstein@Home",
                    "url": "https://einstein.phys.uwm.edu/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 120.0,
                    "user_total_credit": 9310800.0,
                    "host_total_credit": 4108300.0,
                    "user_expavg_credit": 114200.0,
                    "host_expavg_credit": 49320.0,
                    "disk_usage": 1680 * 1024 * 1024,
                    "njobs_success": 2845,
                    "njobs_error": 4,
                    "sched_priority": -0.18,
                    "rec": 48900.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
                {
                    "name": "World Community Grid",
                    "url": "https://www.worldcommunitygrid.org/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 100.0,
                    "user_total_credit": 5128400.0,
                    "host_total_credit": 1954200.0,
                    "user_expavg_credit": 29450.0,
                    "host_expavg_credit": 12840.0,
                    "disk_usage": 845 * 1024 * 1024,
                    "njobs_success": 6192,
                    "njobs_error": 11,
                    "sched_priority": 0.85,
                    "rec": 24100.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
                {
                    "name": "SiDock@home",
                    "url": "https://www.sidock.si/sidock/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 80.0,
                    "user_total_credit": 2490100.0,
                    "host_total_credit": 918500.0,
                    "user_expavg_credit": 14800.0,
                    "host_expavg_credit": 6420.0,
                    "disk_usage": 412 * 1024 * 1024,
                    "njobs_success": 1984,
                    "njobs_error": 2,
                    "sched_priority": 0.14,
                    "rec": 11500.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
            ],
            "tasks": [
                {
                    "name": "genefer17mega_82144512_0",
                    "wu_name": "genefer17mega_82144512",
                    "app_name": "genefer17mega",
                    "app_friendly": "Genefer 17 Mega",
                    "ver_num": "2309",
                    "plan_class": "OCLcudaGFN17MEGA",
                    "project_url": "https://www.primegrid.com/",
                    "resources": "0.5 CPUs + 1 NVIDIA GPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.742,
                    "elapsed_sec": 1248.0,
                    "cpu_sec": 598.0,
                    "ckpt_sec": 562.0,
                    "rem_sec": 434.0,
                    "deadline_offset": 86400 * 4.2,
                    "slot": "0",
                    "pid": "18422",
                    "wss_mb": 412.0,
                    "swap_mb": 528.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "LATeah2068L_916.0_0_0.0_21188244_1",
                    "wu_name": "LATeah2068L_916.0_0_0.0_21188244",
                    "app_name": "hsgamma_FGRPB1G",
                    "app_friendly": "Gamma-ray pulsar binary search #1",
                    "ver_num": "128",
                    "plan_class": "FGRPopencl1K-nvidia",
                    "project_url": "https://einstein.phys.uwm.edu/",
                    "resources": "0.25 CPUs + 1 NVIDIA GPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.418,
                    "elapsed_sec": 815.0,
                    "cpu_sec": 212.0,
                    "ckpt_sec": 198.0,
                    "rem_sec": 1135.0,
                    "deadline_offset": 86400 * 6.5,
                    "slot": "1",
                    "pid": "18510",
                    "wss_mb": 348.0,
                    "swap_mb": 490.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "MCM1_0248819_7241_0",
                    "wu_name": "MCM1_0248819_7241",
                    "app_name": "mcm1",
                    "app_friendly": "Mapping Cancer Markers",
                    "ver_num": "761",
                    "plan_class": "",
                    "project_url": "https://www.worldcommunitygrid.org/",
                    "resources": "1 CPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.864,
                    "elapsed_sec": 9412.0,
                    "cpu_sec": 9298.0,
                    "ckpt_sec": 9140.0,
                    "rem_sec": 1482.0,
                    "deadline_offset": 86400 * 2.8,
                    "slot": "2",
                    "pid": "18604",
                    "wss_mb": 142.0,
                    "swap_mb": 196.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "MCM1_0248824_1190_1",
                    "wu_name": "MCM1_0248824_1190",
                    "app_name": "mcm1",
                    "app_friendly": "Mapping Cancer Markers",
                    "ver_num": "761",
                    "plan_class": "",
                    "project_url": "https://www.worldcommunitygrid.org/",
                    "resources": "1 CPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.529,
                    "elapsed_sec": 5620.0,
                    "cpu_sec": 5542.0,
                    "ckpt_sec": 5410.0,
                    "rem_sec": 5004.0,
                    "deadline_offset": 86400 * 3.1,
                    "slot": "3",
                    "pid": "18631",
                    "wss_mb": 138.0,
                    "swap_mb": 190.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "corona_Eprot_v1_run_18842_0",
                    "wu_name": "corona_Eprot_v1_run_18842",
                    "app_name": "cmdock-l",
                    "app_friendly": "CurieMarieDock 0.2.0 long",
                    "ver_num": "200",
                    "plan_class": "",
                    "project_url": "https://www.sidock.si/sidock/",
                    "resources": "1 CPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.635,
                    "elapsed_sec": 11840.0,
                    "cpu_sec": 11685.0,
                    "ckpt_sec": 11420.0,
                    "rem_sec": 6805.0,
                    "deadline_offset": 86400 * 1.4,
                    "slot": "4",
                    "pid": "18705",
                    "wss_mb": 184.0,
                    "swap_mb": 240.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "llrPPS_418902114_2",
                    "wu_name": "llrPPS_418902114",
                    "app_name": "llrPPS",
                    "app_friendly": "PPS (LLR)",
                    "ver_num": "902",
                    "plan_class": "mt",
                    "project_url": "https://www.primegrid.com/",
                    "resources": "4 CPUs",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.312,
                    "elapsed_sec": 2190.0,
                    "cpu_sec": 8540.0,
                    "ckpt_sec": 8100.0,
                    "rem_sec": 4830.0,
                    "deadline_offset": 86400 * 5.0,
                    "slot": "5",
                    "pid": "18788",
                    "wss_mb": 265.0,
                    "swap_mb": 340.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "MCM1_0248850_4412_0",
                    "wu_name": "MCM1_0248850_4412",
                    "app_name": "mcm1",
                    "app_friendly": "Mapping Cancer Markers",
                    "ver_num": "761",
                    "plan_class": "",
                    "project_url": "https://www.worldcommunitygrid.org/",
                    "resources": "1 CPU",
                    "state": "2",
                    "active_state": "0",
                    "fraction": 0.0,
                    "elapsed_sec": 0.0,
                    "cpu_sec": 0.0,
                    "ckpt_sec": 0.0,
                    "rem_sec": 10800.0,
                    "deadline_offset": 86400 * 5.5,
                    "slot": "-",
                    "pid": "-",
                    "wss_mb": 0.0,
                    "swap_mb": 0.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "corona_Eprot_v1_run_18915_1",
                    "wu_name": "corona_Eprot_v1_run_18915",
                    "app_name": "cmdock-l",
                    "app_friendly": "CurieMarieDock 0.2.0 long",
                    "ver_num": "200",
                    "plan_class": "",
                    "project_url": "https://www.sidock.si/sidock/",
                    "resources": "1 CPU",
                    "state": "2",
                    "active_state": "0",
                    "fraction": 0.0,
                    "elapsed_sec": 0.0,
                    "cpu_sec": 0.0,
                    "ckpt_sec": 0.0,
                    "rem_sec": 16200.0,
                    "deadline_offset": 3600 * 9.5,  # approaching deadline (<12h)
                    "slot": "-",
                    "pid": "-",
                    "wss_mb": 0.0,
                    "swap_mb": 0.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "genefer17mega_82143990_0",
                    "wu_name": "genefer17mega_82143990",
                    "app_name": "genefer17mega",
                    "app_friendly": "Genefer 17 Mega",
                    "ver_num": "2309",
                    "plan_class": "OCLcudaGFN17MEGA",
                    "project_url": "https://www.primegrid.com/",
                    "resources": "0.5 CPUs + 1 NVIDIA GPU",
                    "state": "5",
                    "active_state": "0",
                    "fraction": 1.0,
                    "elapsed_sec": 1642.0,
                    "cpu_sec": 790.0,
                    "ckpt_sec": 790.0,
                    "rem_sec": 0.0,
                    "deadline_offset": 86400 * 3.0,
                    "slot": "-",
                    "pid": "-",
                    "wss_mb": 0.0,
                    "swap_mb": 0.0,
                    "suspended": False,
                    "ready_to_report": True,
                },
            ],
            "transfers": [
                {
                    "name": "genefer17mega_82143990_0_r19201442_0",
                    "project_url": "https://www.primegrid.com/",
                    "is_upload": True,
                    "nbytes": 18.4 * 1024 * 1024,
                    "xferred": 12.1 * 1024 * 1024,
                    "speed": 640.0 * 1024.0,
                    "active": True,
                },
                {
                    "name": "LATeah2068L_920.0_input.dat",
                    "project_url": "https://einstein.phys.uwm.edu/",
                    "is_upload": False,
                    "nbytes": 46.2 * 1024 * 1024,
                    "xferred": 14.8 * 1024 * 1024,
                    "speed": 0.0,
                    "active": False,
                    "retry_sec": 115.0,
                },
            ],
            "messages": [
                (101, now - 480, "BOINC", "1", "Starting BOINC client version 8.0.4 for x86_64-pc-linux-gnu"),
                (102, now - 472, "BOINC", "1", "CUDA: NVIDIA GPU 0: NVIDIA GeForce RTX 4080 (driver version 565.77, CUDA 12.7, 16376MB)"),
                (103, now - 310, "PrimeGrid", "1", "Computation for task genefer17mega_82143990_0 finished"),
                (104, now - 285, "PrimeGrid", "1", "Started upload of genefer17mega_82143990_0_r19201442_0"),
                (105, now - 190, "Einstein@Home", "1", "Temporarily failed download of LATeah2068L_920.0_input.dat: transient HTTP error"),
                (106, now - 120, "World Community Grid", "1", "Scheduler request completed: got 2 new tasks"),
                (107, now - 38, "SiDock@home", "1", "Starting task corona_Eprot_v1_run_18842_0"),
            ],
            "host_info": {
                "domain_name": "workstation-ryzen.local",
                "os_name": "Linux Ubuntu",
                "os_version": "Ubuntu 24.04.2 LTS [6.8.0-51-generic]",
                "p_vendor": "AuthenticAMD",
                "p_model": "AMD Ryzen 9 7950X 16-Core Processor [Family 25 Model 97]",
                "p_ncpus": "32",
                "p_fpops": str(7650.0 * 1e6),
                "p_iops": str(28400.0 * 1e6),
                "m_nbytes": str(64 * (1024 ** 3)),
                "m_swap": str(16 * (1024 ** 3)),
                "d_total": str(1000 * (1024 ** 3)),
                "d_free": str(612 * (1024 ** 3)),
            },
            "disk": {
                "d_total": 1000 * (1024 ** 3),
                "d_free": 612 * (1024 ** 3),
                "d_boinc": 380 * (1024 ** 2),
                "d_allowed": 100 * (1024 ** 3),
            },
            "notices": [
                {
                    "seqno": 203,
                    "title": "PrimeGrid Tour de Primes — Monthly Challenge Update",
                    "project": "PrimeGrid",
                    "category": "project",
                    "link": "https://www.primegrid.com/",
                    "create_time": now - 3600 * 6,
                    "description": "Thank you for crunching PrimeGrid! New GFN-17 Mega and PPS-LLR workunits are ready with double verification enabled.",
                },
                {
                    "seqno": 202,
                    "title": "Einstein@Home: New Gamma-Ray Pulsar Binary Search Batch",
                    "project": "Einstein@Home",
                    "category": "project",
                    "link": "https://einstein.phys.uwm.edu/",
                    "create_time": now - 86400 * 2,
                    "description": "A fresh batch of Fermi-LAT gamma-ray pulsar binary search tasks is now available for OpenCL/CUDA GPUs and multi-core CPUs.",
                },
                {
                    "seqno": 201,
                    "title": "World Community Grid: Mapping Cancer Markers Progress",
                    "project": "World Community Grid",
                    "category": "project",
                    "link": "https://www.worldcommunitygrid.org/",
                    "create_time": now - 86400 * 5,
                    "description": "Research teams have completed validation of the latest lung and ovarian cancer biomarker signatures thanks to volunteer computing.",
                },
            ],
            "hw": {
                "cpu_pct": 78.4,
                "load_str": "24.60, 23.95, 22.80",
                "cpu_freq_ghz": 5.15,
                "cpu_cores": 16,
                "cpu_threads": 32,
                "uptime_str": "18d 14h",
                "mem_pct": 34.2,
                "mem_used_gb": 21.9,
                "mem_total_gb": 64.0,
                "cpu_temp": 68.5,
                "gpus": [
                    {
                        "vendor": "NVIDIA",
                        "name": "NVIDIA GeForce RTX 4080",
                        "busy": 97.0,
                        "vram_used_gb": 4.2,
                        "vram_total_gb": 16.0,
                        "temp": 66.0,
                        "power_w": 248.0,
                        "power_cap_w": 320.0,
                        "fan_pct": 54.0,
                        "clock_mhz": 2610.0,
                    }
                ],
                "source": "local",
                "ssh_error": None,
            },
        },
        HOST_EPYC: {
            "name": "Server-EPYC",
            "cpu_mode": "always",
            "gpu_mode": "always",
            "network_mode": "always",
            "cpu_delay": 0.0,
            "gpu_delay": 0.0,
            "net_delay": 0.0,
            "prefs_xml": _DEFAULT_PREFS_XML,
            "cc_config_xml": _DEFAULT_CC_CONFIG_XML,
            "app_configs": {},
            "proxy_xml": _DEFAULT_PROXY_XML,
            "projects": [
                {
                    "name": "PrimeGrid",
                    "url": "https://www.primegrid.com/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 200.0,
                    "user_total_credit": 14820450.0,
                    "host_total_credit": 8575330.0,
                    "user_expavg_credit": 182400.0,
                    "host_expavg_credit": 105550.0,
                    "disk_usage": 3120 * 1024 * 1024,
                    "njobs_success": 8914,
                    "njobs_error": 12,
                    "sched_priority": 0.65,
                    "rec": 94100.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
                {
                    "name": "Asteroids@home",
                    "url": "https://asteroidsathome.net/boinc/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 100.0,
                    "user_total_credit": 4620000.0,
                    "host_total_credit": 4620000.0,
                    "user_expavg_credit": 68400.0,
                    "host_expavg_credit": 68400.0,
                    "disk_usage": 940 * 1024 * 1024,
                    "njobs_success": 5412,
                    "njobs_error": 5,
                    "sched_priority": 0.21,
                    "rec": 52400.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
                {
                    "name": "SRBase",
                    "url": "https://srbase.my-firewall.org/sr5/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 100.0,
                    "user_total_credit": 3180400.0,
                    "host_total_credit": 3180400.0,
                    "user_expavg_credit": 41200.0,
                    "host_expavg_credit": 41200.0,
                    "disk_usage": 620 * 1024 * 1024,
                    "njobs_success": 3890,
                    "njobs_error": 3,
                    "sched_priority": -0.09,
                    "rec": 35800.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
            ],
            "tasks": [
                {
                    "name": "genefer21_1490882_0",
                    "wu_name": "genefer21_1490882",
                    "app_name": "genefer21",
                    "app_friendly": "Genefer 21",
                    "ver_num": "2309",
                    "plan_class": "OCLcudaGFN21",
                    "project_url": "https://www.primegrid.com/",
                    "resources": "1 CPU + 1 NVIDIA GPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.612,
                    "elapsed_sec": 19440.0,
                    "cpu_sec": 19120.0,
                    "ckpt_sec": 18840.0,
                    "rem_sec": 12320.0,
                    "deadline_offset": 86400 * 11.0,
                    "slot": "0",
                    "pid": "4112",
                    "wss_mb": 780.0,
                    "swap_mb": 980.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "ps_190814_input_88214_1",
                    "wu_name": "ps_190814_input_88214",
                    "app_name": "period_search",
                    "app_friendly": "Period Search Application",
                    "ver_num": "10218",
                    "plan_class": "opencl_101_amd_linux",
                    "project_url": "https://asteroidsathome.net/boinc/",
                    "resources": "0.5 CPUs + 1 AMD GPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.824,
                    "elapsed_sec": 542.0,
                    "cpu_sec": 265.0,
                    "ckpt_sec": 240.0,
                    "rem_sec": 116.0,
                    "deadline_offset": 86400 * 6.0,
                    "slot": "1",
                    "pid": "4195",
                    "wss_mb": 310.0,
                    "swap_mb": 420.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "srbase_R5_6200412_0",
                    "wu_name": "srbase_R5_6200412",
                    "app_name": "srbase",
                    "app_friendly": "Sierpinski/Riesel Base 5",
                    "ver_num": "415",
                    "plan_class": "mt",
                    "project_url": "https://srbase.my-firewall.org/sr5/",
                    "resources": "8 CPUs",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.455,
                    "elapsed_sec": 3810.0,
                    "cpu_sec": 29800.0,
                    "ckpt_sec": 29100.0,
                    "rem_sec": 4560.0,
                    "deadline_offset": 86400 * 4.5,
                    "slot": "2",
                    "pid": "4220",
                    "wss_mb": 420.0,
                    "swap_mb": 560.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "ps_190814_input_88240_0",
                    "wu_name": "ps_190814_input_88240",
                    "app_name": "period_search",
                    "app_friendly": "Period Search Application",
                    "ver_num": "10218",
                    "plan_class": "avx512",
                    "project_url": "https://asteroidsathome.net/boinc/",
                    "resources": "1 CPU",
                    "state": "2",
                    "active_state": "0",
                    "fraction": 0.0,
                    "elapsed_sec": 0.0,
                    "cpu_sec": 0.0,
                    "ckpt_sec": 0.0,
                    "rem_sec": 6400.0,
                    "deadline_offset": 86400 * 7.0,
                    "slot": "-",
                    "pid": "-",
                    "wss_mb": 0.0,
                    "swap_mb": 0.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
            ],
            "transfers": [
                {
                    "name": "srbase_R5_6199910_0_r812401_0",
                    "project_url": "https://srbase.my-firewall.org/sr5/",
                    "is_upload": True,
                    "nbytes": 6.8 * 1024 * 1024,
                    "xferred": 5.9 * 1024 * 1024,
                    "speed": 910.0 * 1024.0,
                    "active": True,
                },
            ],
            "messages": [
                (201, now - 620, "BOINC", "1", "Starting BOINC client version 8.0.4 for x86_64-pc-linux-gnu"),
                (202, now - 610, "BOINC", "1", "CUDA: NVIDIA GPU 0: NVIDIA GeForce RTX 4090 (24564MB); OpenCL: AMD GPU 0: Radeon RX 7900 XTX (24576MB)"),
                (203, now - 240, "PrimeGrid", "1", "Checkpoint saved for genefer21_1490882_0 at 61.2%"),
                (204, now - 95, "Asteroids@home", "1", "Scheduler request completed: got 4 new tasks"),
                (205, now - 42, "SRBase", "1", "Started upload of srbase_R5_6199910_0_r812401_0"),
            ],
            "host_info": {
                "domain_name": "server-epyc.lab",
                "os_name": "Linux Debian",
                "os_version": "Debian GNU/Linux 12 (bookworm) [6.1.0-28-amd64]",
                "p_vendor": "AuthenticAMD",
                "p_model": "AMD EPYC 7543P 32-Core Processor [Family 25 Model 1]",
                "p_ncpus": "64",
                "p_fpops": str(6820.0 * 1e6),
                "p_iops": str(25900.0 * 1e6),
                "m_nbytes": str(128 * (1024 ** 3)),
                "m_swap": str(32 * (1024 ** 3)),
                "d_total": str(2000 * (1024 ** 3)),
                "d_free": str(1480 * (1024 ** 3)),
            },
            "disk": {
                "d_total": 2000 * (1024 ** 3),
                "d_free": 1480 * (1024 ** 3),
                "d_boinc": 520 * (1024 ** 2),
                "d_allowed": 250 * (1024 ** 3),
            },
            "notices": [
                {
                    "seqno": 301,
                    "title": "Asteroids@home: AVX-512 & OpenCL Performance Update",
                    "project": "Asteroids@home",
                    "category": "project",
                    "link": "https://asteroidsathome.net/boinc/",
                    "create_time": now - 86400 * 1.5,
                    "description": "Updated Period Search applications bring improved throughput on AMD EPYC and modern RDNA3 GPUs.",
                },
            ],
            "hw": {
                "cpu_pct": 91.2,
                "load_str": "58.40, 57.90, 56.10",
                "cpu_freq_ghz": 3.45,
                "cpu_cores": 32,
                "cpu_threads": 64,
                "uptime_str": "46d 09h",
                "mem_pct": 28.6,
                "mem_used_gb": 36.6,
                "mem_total_gb": 128.0,
                "cpu_temp": 71.0,
                "gpus": [
                    {
                        "vendor": "NVIDIA",
                        "name": "NVIDIA GeForce RTX 4090",
                        "busy": 99.0,
                        "vram_used_gb": 6.8,
                        "vram_total_gb": 24.0,
                        "temp": 69.0,
                        "power_w": 362.0,
                        "power_cap_w": 450.0,
                        "fan_pct": 62.0,
                        "clock_mhz": 2580.0,
                    },
                    {
                        "vendor": "AMD",
                        "name": "AMD Radeon RX 7900 XTX",
                        "busy": 96.0,
                        "vram_used_gb": 5.1,
                        "vram_total_gb": 24.0,
                        "temp": 73.0,
                        "power_w": 298.0,
                        "power_cap_w": 355.0,
                        "fan_pct": 58.0,
                        "clock_mhz": 2410.0,
                    },
                ],
                "source": "ssh",
                "ssh_error": None,
            },
        },
        HOST_ARM: {
            "name": "Lab-ARM64",
            "cpu_mode": "auto",
            "gpu_mode": "never",
            "network_mode": "auto",
            "cpu_delay": 0.0,
            "gpu_delay": 0.0,
            "net_delay": 0.0,
            "prefs_xml": _DEFAULT_PREFS_XML,
            "cc_config_xml": _DEFAULT_CC_CONFIG_XML,
            "app_configs": {},
            "proxy_xml": _DEFAULT_PROXY_XML,
            "projects": [
                {
                    "name": "World Community Grid",
                    "url": "https://www.worldcommunitygrid.org/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 100.0,
                    "user_total_credit": 5128400.0,
                    "host_total_credit": 684200.0,
                    "user_expavg_credit": 29450.0,
                    "host_expavg_credit": 4820.0,
                    "disk_usage": 380 * 1024 * 1024,
                    "njobs_success": 1842,
                    "njobs_error": 2,
                    "sched_priority": 0.30,
                    "rec": 8400.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
                {
                    "name": "SiDock@home",
                    "url": "https://www.sidock.si/sidock/",
                    "user_name": "DemoCruncher",
                    "team_name": "Gridcoin",
                    "resource_share": 100.0,
                    "user_total_credit": 2490100.0,
                    "host_total_credit": 412600.0,
                    "user_expavg_credit": 14800.0,
                    "host_expavg_credit": 3190.0,
                    "disk_usage": 265 * 1024 * 1024,
                    "njobs_success": 1120,
                    "njobs_error": 1,
                    "sched_priority": -0.05,
                    "rec": 5200.0,
                    "suspended": False,
                    "no_new_tasks": False,
                },
            ],
            "tasks": [
                {
                    "name": "MCM1_0248912_8814_0",
                    "wu_name": "MCM1_0248912_8814",
                    "app_name": "mcm1",
                    "app_friendly": "Mapping Cancer Markers",
                    "ver_num": "761",
                    "plan_class": "aarch64",
                    "project_url": "https://www.worldcommunitygrid.org/",
                    "resources": "1 CPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.714,
                    "elapsed_sec": 14210.0,
                    "cpu_sec": 14090.0,
                    "ckpt_sec": 13800.0,
                    "rem_sec": 5690.0,
                    "deadline_offset": 86400 * 3.4,
                    "slot": "0",
                    "pid": "1420",
                    "wss_mb": 124.0,
                    "swap_mb": 168.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
                {
                    "name": "corona_Eprot_v1_run_19102_0",
                    "wu_name": "corona_Eprot_v1_run_19102",
                    "app_name": "cmdock-l",
                    "app_friendly": "CurieMarieDock 0.2.0 long",
                    "ver_num": "200",
                    "plan_class": "aarch64",
                    "project_url": "https://www.sidock.si/sidock/",
                    "resources": "1 CPU",
                    "state": "2",
                    "active_state": "1",
                    "fraction": 0.388,
                    "elapsed_sec": 8910.0,
                    "cpu_sec": 8830.0,
                    "ckpt_sec": 8620.0,
                    "rem_sec": 14050.0,
                    "deadline_offset": 86400 * 4.8,
                    "slot": "1",
                    "pid": "1448",
                    "wss_mb": 162.0,
                    "swap_mb": 210.0,
                    "suspended": False,
                    "ready_to_report": False,
                },
            ],
            "transfers": [],
            "messages": [
                (301, now - 720, "BOINC", "1", "Starting BOINC client version 8.0.2 for aarch64-unknown-linux-gnu"),
                (302, now - 280, "World Community Grid", "1", "Checkpoint saved for MCM1_0248912_8814_0"),
                (303, now - 110, "SiDock@home", "1", "Scheduler request completed: got 1 new task"),
            ],
            "host_info": {
                "domain_name": "lab-arm64.local",
                "os_name": "Linux Debian",
                "os_version": "Debian GNU/Linux 12 (bookworm) [6.6.51-arm64]",
                "p_vendor": "ARM",
                "p_model": "ARM Cortex-A76 8-Core (aarch64)",
                "p_ncpus": "8",
                "p_fpops": str(3480.0 * 1e6),
                "p_iops": str(14200.0 * 1e6),
                "m_nbytes": str(16 * (1024 ** 3)),
                "m_swap": str(4 * (1024 ** 3)),
                "d_total": str(256 * (1024 ** 3)),
                "d_free": str(194 * (1024 ** 3)),
            },
            "disk": {
                "d_total": 256 * (1024 ** 3),
                "d_free": 194 * (1024 ** 3),
                "d_boinc": 115 * (1024 ** 2),
                "d_allowed": 40 * (1024 ** 3),
            },
            "notices": [],
            "hw": {
                "cpu_pct": 84.0,
                "load_str": "6.82, 6.75, 6.60",
                "cpu_freq_ghz": 2.40,
                "cpu_cores": 8,
                "cpu_threads": 8,
                "uptime_str": "62d 03h",
                "mem_pct": 22.5,
                "mem_used_gb": 3.6,
                "mem_total_gb": 16.0,
                "cpu_temp": 54.0,
                "gpus": [],
                "source": "ssh",
                "ssh_error": None,
            },
        },
    }


def enable_demo_mode():
    """Activate offline synthetic `--demo` mode with clean in-memory state."""
    global _DEMO_ACTIVE, _DEMO_START_TS, _DEMO_CONFIG, _HOST_STATES
    with _LOCK:
        _DEMO_ACTIVE = True
        _DEMO_START_TS = time.time()
        _DEMO_CONFIG = _build_default_demo_config()
        _HOST_STATES = _build_initial_host_states()


def disable_demo_mode():
    """Deactivate `--demo` mode and release in-memory demo state."""
    global _DEMO_ACTIVE, _DEMO_CONFIG, _HOST_STATES
    with _LOCK:
        _DEMO_ACTIVE = False
        _DEMO_CONFIG = None
        _HOST_STATES = {}


def is_demo_mode():
    return bool(_DEMO_ACTIVE)


def get_demo_config():
    global _DEMO_CONFIG
    with _LOCK:
        if _DEMO_CONFIG is None:
            _DEMO_CONFIG = _build_default_demo_config()
        return copy.deepcopy(_DEMO_CONFIG)


def save_demo_config(cfg):
    global _DEMO_CONFIG
    with _LOCK:
        _DEMO_CONFIG = copy.deepcopy(cfg)


def get_demo_projects_catalog():
    return copy.deepcopy(PROJECTS_CATALOG)


def _get_state_locked(host_cfg):
    if not _HOST_STATES:
        _HOST_STATES.update(_build_initial_host_states())
    key = _norm_host_key(host_cfg)
    return _HOST_STATES.get(key) or _HOST_STATES[HOST_LOCAL]


def get_demo_system_snapshot(host_cfg=None):
    """Return realistic slightly-animated hardware telemetry for the requested demo host."""
    with _LOCK:
        st = _get_state_locked(host_cfg)
        hw = copy.deepcopy(st["hw"])
        dt = max(0.0, time.time() - _DEMO_START_TS)
        wave = math.sin(dt * 0.4)
        if st["cpu_mode"] == "never":
            hw["cpu_pct"] = round(max(2.0, 5.2 + wave * 1.1), 1)
            hw["cpu_temp"] = round(max(36.0, (hw.get("cpu_temp") or 60.0) - 20.0), 1)
        else:
            hw["cpu_pct"] = round(min(99.5, max(10.0, (hw.get("cpu_pct") or 75.0) + wave * 1.8)), 1)
            hw["cpu_temp"] = round((hw.get("cpu_temp") or 65.0) + wave * 0.7, 1)
        for idx, g in enumerate(hw.get("gpus") or []):
            g_wave = math.sin(dt * 0.35 + idx)
            if st["gpu_mode"] == "never":
                g["busy"] = 2.0
                g["temp"] = 37.0
                g["power_w"] = 22.0
                g["fan_pct"] = 0.0
            else:
                g["busy"] = round(min(100.0, max(0.0, (g.get("busy") or 95.0) + g_wave * 1.2)), 1)
                g["temp"] = round((g.get("temp") or 66.0) + g_wave * 0.6, 1)
                g["power_w"] = round((g.get("power_w") or 220.0) + g_wave * 4.5, 1)
        return hw


def get_demo_history_records():
    """Return 24 realistic synthetic completed/error/aborted task history records."""
    now = time.time()
    templates = [
        ("Workstation-Ryzen", "localhost", "PrimeGrid", "https://www.primegrid.com/", "Genefer 17 Mega", "23.09", "OCLcudaGFN17MEGA", "0.5 CPUs + 1 NVIDIA GPU", "genefer17mega_82143801_0", "completed", "Completed", 0, 1618.0, 782.0, 1800),
        ("Workstation-Ryzen", "localhost", "Einstein@Home", "https://einstein.phys.uwm.edu/", "Gamma-ray pulsar binary search #1", "1.28", "FGRPopencl1K-nvidia", "0.25 CPUs + 1 NVIDIA GPU", "LATeah2068L_914.0_0_0.0_21187910_0", "completed", "Completed", 0, 1924.0, 495.0, 3900),
        ("Workstation-Ryzen", "localhost", "World Community Grid", "https://www.worldcommunitygrid.org/", "Mapping Cancer Markers", "7.61", "", "1 CPU", "MCM1_0248772_3109_0", "completed", "Completed", 0, 10845.0, 10690.0, 7400),
        ("Server-EPYC", HOST_EPYC, "PrimeGrid", "https://www.primegrid.com/", "Genefer 21", "23.09", "OCLcudaGFN21", "1 CPU + 1 NVIDIA GPU", "genefer21_1490790_0", "completed", "Completed", 0, 31420.0, 30980.0, 10800),
        ("Server-EPYC", HOST_EPYC, "Asteroids@home", "https://asteroidsathome.net/boinc/", "Period Search Application", "102.18", "opencl_101_amd_linux", "0.5 CPUs + 1 AMD GPU", "ps_190814_input_88112_0", "completed", "Completed", 0, 648.0, 318.0, 14400),
        ("Server-EPYC", HOST_EPYC, "SRBase", "https://srbase.my-firewall.org/sr5/", "Sierpinski/Riesel Base 5", "4.15", "mt", "8 CPUs", "srbase_R5_6199910_0", "completed", "Completed", 0, 7940.0, 61920.0, 19200),
        ("Workstation-Ryzen", "localhost", "SiDock@home", "https://www.sidock.si/sidock/", "CurieMarieDock 0.2.0 long", "2.00", "", "1 CPU", "corona_Eprot_v1_run_18711_0", "completed", "Completed", 0, 18420.0, 18140.0, 26500),
        ("Lab-ARM64", HOST_ARM, "World Community Grid", "https://www.worldcommunitygrid.org/", "Mapping Cancer Markers", "7.61", "aarch64", "1 CPU", "MCM1_0248610_4120_1", "completed", "Completed", 0, 19840.0, 19610.0, 32400),
        ("Server-EPYC", HOST_EPYC, "Asteroids@home", "https://asteroidsathome.net/boinc/", "Period Search Application", "102.18", "opencl_101_amd_linux", "0.5 CPUs + 1 AMD GPU", "ps_190814_input_87904_2", "error", "Error (195)", 195, 118.0, 52.0, 41200),
        ("Workstation-Ryzen", "localhost", "PrimeGrid", "https://www.primegrid.com/", "PPS (LLR)", "9.02", "mt", "4 CPUs", "llrPPS_418889401_1", "completed", "Completed", 0, 6910.0, 27140.0, 52800),
        ("Lab-ARM64", HOST_ARM, "SiDock@home", "https://www.sidock.si/sidock/", "CurieMarieDock 0.2.0 long", "2.00", "aarch64", "1 CPU", "corona_Eprot_v1_run_18602_0", "completed", "Completed", 0, 22610.0, 22410.0, 68400),
        ("Workstation-Ryzen", "localhost", "Einstein@Home", "https://einstein.phys.uwm.edu/", "Gamma-ray pulsar binary search #1", "1.28", "FGRPopencl1K-nvidia", "0.25 CPUs + 1 NVIDIA GPU", "LATeah2068L_909.0_0_0.0_21185022_0", "completed", "Completed", 0, 1890.0, 488.0, 86400 * 1.1),
        ("Server-EPYC", HOST_EPYC, "PrimeGrid", "https://www.primegrid.com/", "Genefer 21", "23.09", "OCLcudaGFN21", "1 CPU + 1 NVIDIA GPU", "genefer21_1490512_1", "completed", "Completed", 0, 31980.0, 31450.0, 86400 * 1.4),
        ("Workstation-Ryzen", "localhost", "World Community Grid", "https://www.worldcommunitygrid.org/", "Mapping Cancer Markers", "7.61", "", "1 CPU", "MCM1_0248415_9012_0", "aborted", "Aborted", -197, 240.0, 232.0, 86400 * 1.7),
        ("Server-EPYC", HOST_EPYC, "SRBase", "https://srbase.my-firewall.org/sr5/", "Sierpinski/Riesel Base 5", "4.15", "mt", "8 CPUs", "srbase_R5_6198220_0", "completed", "Completed", 0, 8120.0, 63400.0, 86400 * 2.1),
        ("Workstation-Ryzen", "localhost", "PrimeGrid", "https://www.primegrid.com/", "Genefer 17 Mega", "23.09", "OCLcudaGFN17MEGA", "0.5 CPUs + 1 NVIDIA GPU", "genefer17mega_82141220_0", "completed", "Completed", 0, 1605.0, 774.0, 86400 * 2.5),
        ("Lab-ARM64", HOST_ARM, "World Community Grid", "https://www.worldcommunitygrid.org/", "Mapping Cancer Markers", "7.61", "aarch64", "1 CPU", "MCM1_0248101_1402_0", "completed", "Completed", 0, 20120.0, 19950.0, 86400 * 3.0),
        ("Server-EPYC", HOST_EPYC, "Asteroids@home", "https://asteroidsathome.net/boinc/", "Period Search Application", "102.18", "opencl_101_amd_linux", "0.5 CPUs + 1 AMD GPU", "ps_190814_input_87400_0", "completed", "Completed", 0, 662.0, 325.0, 86400 * 3.6),
        ("Workstation-Ryzen", "localhost", "SiDock@home", "https://www.sidock.si/sidock/", "CurieMarieDock 0.2.0 long", "2.00", "", "1 CPU", "corona_Eprot_v1_run_18204_1", "error", "Error (-185)", -185, 84.0, 78.0, 86400 * 4.2),
        ("Server-EPYC", HOST_EPYC, "PrimeGrid", "https://www.primegrid.com/", "Genefer 21", "23.09", "OCLcudaGFN21", "1 CPU + 1 NVIDIA GPU", "genefer21_1489940_0", "completed", "Completed", 0, 31110.0, 30640.0, 86400 * 5.1),
    ]
    out = []
    for (
        h_name, h_addr, proj, p_url, app, ver, plan, res, t_name,
        status, st_label, exit_code, el_sec, cpu_sec, age_sec,
    ) in templates:
        h_key = h_addr.lower() if h_addr != "localhost" else h_name.lower()
        out.append({
            "id": f"{h_key}|{p_url.rstrip('/')}|{t_name}",
            "host_name": h_name,
            "host_addr": h_addr,
            "project": proj,
            "project_url": p_url,
            "app": app,
            "ver_str": ver,
            "app_display": f"{app} {ver}" if ver else app,
            "plan_class": plan,
            "name": t_name,
            "wu_name": t_name.rsplit("_", 1)[0],
            "resources": res,
            "resources_short": res.replace("NVIDIA GPU", "NV").replace("AMD GPU", "AMD").replace("CPUs", "C").replace("CPU", "C"),
            "status": status,
            "status_label": st_label,
            "exit_status": exit_code,
            "elapsed_sec": el_sec,
            "cpu_sec": cpu_sec,
            "completed_ts": round(now - age_sec, 2),
        })
    return out


def _render_projects_xml(st):
    parts = []
    for p in st["projects"]:
        u = xml_escape(p["url"])
        nm = xml_escape(p["name"])
        base = p["url"].rstrip("/")
        parts.append(
            "<project>\n"
            f"  <master_url>{u}</master_url>\n"
            f"  <project_name>{nm}</project_name>\n"
            f"  <user_name>{xml_escape(p['user_name'])}</user_name>\n"
            f"  <team_name>{xml_escape(p['team_name'])}</team_name>\n"
            f"  <resource_share>{p['resource_share']:.1f}</resource_share>\n"
            f"  <user_total_credit>{p['user_total_credit']:.2f}</user_total_credit>\n"
            f"  <host_total_credit>{p['host_total_credit']:.2f}</host_total_credit>\n"
            f"  <user_expavg_credit>{p['user_expavg_credit']:.2f}</user_expavg_credit>\n"
            f"  <host_expavg_credit>{p['host_expavg_credit']:.2f}</host_expavg_credit>\n"
            f"  <disk_usage>{p['disk_usage']:.0f}</disk_usage>\n"
            f"  <njobs_success>{p['njobs_success']}</njobs_success>\n"
            f"  <njobs_error>{p['njobs_error']}</njobs_error>\n"
            f"  <sched_priority>{p['sched_priority']:.4f}</sched_priority>\n"
            f"  <rec>{p['rec']:.2f}</rec>\n"
            f"  {'<suspended_via_gui/>' if p.get('suspended') else ''}\n"
            f"  {'<dont_request_more_work/>' if p.get('no_new_tasks') else ''}\n"
            "  <gui_urls>\n"
            f"    <gui_url><name>Project Website</name><description>Open {nm} home page</description><url>{u}</url></gui_url>\n"
            f"    <gui_url><name>Server status</name><description>Project server status</description><url>{xml_escape(base + '/server_status.php')}</url></gui_url>\n"
            "  </gui_urls>\n"
            "</project>"
        )
    return "\n".join(parts)


def _render_state_xml(st):
    now = time.time()
    dt = max(0.0, now - _DEMO_START_TS)
    parts = ["<client_state>", _render_projects_xml(st)]

    seen_apps = set()
    for t in st["tasks"]:
        ak = (t["project_url"], t["app_name"])
        if ak not in seen_apps:
            seen_apps.add(ak)
            parts.append(
                "<app>\n"
                f"  <name>{xml_escape(t['app_name'])}</name>\n"
                f"  <user_friendly_name>{xml_escape(t['app_friendly'])}</user_friendly_name>\n"
                "</app>"
            )
        parts.append(
            "<workunit>\n"
            f"  <name>{xml_escape(t['wu_name'])}</name>\n"
            f"  <app_name>{xml_escape(t['app_name'])}</app_name>\n"
            f"  <version_num>{xml_escape(t['ver_num'])}</version_num>\n"
            "</workunit>"
        )

    for t in st["tasks"]:
        is_gpu = "GPU" in t["resources"].upper()
        paused_by_mode = (st["gpu_mode"] == "never" and is_gpu) or (st["cpu_mode"] == "never" and not is_gpu)
        is_exec = t["active_state"] == "1" and not t["suspended"] and not t["ready_to_report"] and not paused_by_mode
        prog_delta = (dt * 0.00035) if is_exec else 0.0
        frac = min(0.995, t["fraction"] + prog_delta) if not t["ready_to_report"] else 1.0
        el = t["elapsed_sec"] + (dt if is_exec else 0.0)
        cpu = t["cpu_sec"] + (dt * (0.5 if is_gpu else 0.98) if is_exec else 0.0)
        rem = max(0.0, t["rem_sec"] - (dt if is_exec else 0.0))
        dl = now + t["deadline_offset"]

        at_xml = ""
        if t["active_state"] == "1" and not t["ready_to_report"]:
            at_state = "9" if (t["suspended"] or paused_by_mode) else "1"
            at_xml = (
                "  <active_task>\n"
                f"    <active_task_state>{at_state}</active_task_state>\n"
                f"    <fraction_done>{frac:.6f}</fraction_done>\n"
                f"    <current_cpu_time>{cpu:.2f}</current_cpu_time>\n"
                f"    <checkpoint_cpu_time>{t['ckpt_sec']:.2f}</checkpoint_cpu_time>\n"
                f"    <elapsed_time>{el:.2f}</elapsed_time>\n"
                f"    <slot>{xml_escape(t['slot'])}</slot>\n"
                f"    <pid>{xml_escape(t['pid'])}</pid>\n"
                f"    <working_set_size_smoothed>{t['wss_mb'] * 1024 * 1024:.0f}</working_set_size_smoothed>\n"
                f"    <swap_size>{t['swap_mb'] * 1024 * 1024:.0f}</swap_size>\n"
                "  </active_task>\n"
            )
        parts.append(
            "<result>\n"
            f"  <name>{xml_escape(t['name'])}</name>\n"
            f"  <wu_name>{xml_escape(t['wu_name'])}</wu_name>\n"
            f"  <version_num>{xml_escape(t['ver_num'])}</version_num>\n"
            f"  <plan_class>{xml_escape(t['plan_class'])}</plan_class>\n"
            f"  <project_url>{xml_escape(t['project_url'])}</project_url>\n"
            f"  <resources>{xml_escape(t['resources'])}</resources>\n"
            f"  <state>{xml_escape(t['state'])}</state>\n"
            f"  {'<suspended_via_gui/>' if t['suspended'] else ''}\n"
            f"  {'<ready_to_report/>' if t['ready_to_report'] else ''}\n"
            f"  <report_deadline>{dl:.0f}</report_deadline>\n"
            f"  <estimated_cpu_time_remaining>{rem:.1f}</estimated_cpu_time_remaining>\n"
            f"  <final_elapsed_time>{el:.2f}</final_elapsed_time>\n"
            f"  <final_cpu_time>{cpu:.2f}</final_cpu_time>\n"
            f"{at_xml}"
            "</result>"
        )

    parts.append("</client_state>")
    return "\n".join(parts)


def _render_cc_status_xml(st):
    mode_num = {"always": "1", "auto": "2", "never": "3"}
    c_m = mode_num.get(st["cpu_mode"], "2")
    g_m = mode_num.get(st["gpu_mode"], "2")
    n_m = mode_num.get(st["network_mode"], "2")
    return (
        "<cc_status>\n"
        f"  <task_mode>{c_m}</task_mode>\n"
        f"  <task_mode_delay>{st['cpu_delay']:.1f}</task_mode_delay>\n"
        f"  <task_suspend_reason>{'4' if st['cpu_mode'] == 'never' else '0'}</task_suspend_reason>\n"
        f"  <gpu_mode>{g_m}</gpu_mode>\n"
        f"  <gpu_mode_delay>{st['gpu_delay']:.1f}</gpu_mode_delay>\n"
        f"  <gpu_suspend_reason>{'4' if st['gpu_mode'] == 'never' else '0'}</gpu_suspend_reason>\n"
        f"  <network_mode>{n_m}</network_mode>\n"
        f"  <network_mode_delay>{st['net_delay']:.1f}</network_mode_delay>\n"
        f"  <network_suspend_reason>{'4' if st['network_mode'] == 'never' else '0'}</network_suspend_reason>\n"
        "</cc_status>"
    )


def _render_transfers_xml(st):
    now = time.time()
    parts = ["<file_transfers>"]
    for x in st["transfers"]:
        fx = ""
        retry_tag = ""
        if x.get("active"):
            fx = (
                "  <file_xfer>\n"
                f"    <bytes_xferred>{x['xferred']:.0f}</bytes_xferred>\n"
                f"    <xfer_speed>{x['speed']:.0f}</xfer_speed>\n"
                "  </file_xfer>\n"
            )
        else:
            retry_tag = f"    <next_request_time>{now + x.get('retry_sec', 90.0):.0f}</next_request_time>\n"
        parts.append(
            "<file_transfer>\n"
            f"  <name>{xml_escape(x['name'])}</name>\n"
            f"  <project_url>{xml_escape(x['project_url'])}</project_url>\n"
            f"  <nbytes>{x['nbytes']:.0f}</nbytes>\n"
            f"  <bytes_xferred>{x['xferred']:.0f}</bytes_xferred>\n"
            "  <persistent_file_xfer>\n"
            f"    {'<is_upload/>' if x.get('is_upload') else ''}\n"
            f"{retry_tag}"
            "  </persistent_file_xfer>\n"
            f"{fx}"
            "</file_transfer>"
        )
    parts.append("</file_transfers>")
    return "\n".join(parts)


def _render_messages_xml(st, seq_after=0):
    parts = ["<msgs>"]
    for seq, ts, proj, pri, body in st["messages"]:
        if seq <= seq_after:
            continue
        parts.append(
            "<msg>\n"
            f"  <seqno>{seq}</seqno>\n"
            f"  <time>{ts:.0f}</time>\n"
            f"  <project>{xml_escape(proj)}</project>\n"
            f"  <pri>{pri}</pri>\n"
            f"  <body>{xml_escape(body)}</body>\n"
            "</msg>"
        )
    parts.append("</msgs>")
    return "\n".join(parts)


def _render_host_info_xml(st):
    hi = st["host_info"]
    lines = ["<host_info>"]
    for k, v in hi.items():
        lines.append(f"  <{k}>{xml_escape(str(v))}</{k}>")
    lines.append("</host_info>")
    return "\n".join(lines)


def _render_disk_usage_xml(st):
    dk = st["disk"]
    lines = [
        "<disk_usage_summary>",
        f"  <d_total>{dk['d_total']:.0f}</d_total>",
        f"  <d_free>{dk['d_free']:.0f}</d_free>",
        f"  <d_boinc>{dk['d_boinc']:.0f}</d_boinc>",
        f"  <d_allowed>{dk['d_allowed']:.0f}</d_allowed>",
    ]
    for p in st["projects"]:
        lines.append(
            "  <project>\n"
            f"    <master_url>{xml_escape(p['url'])}</master_url>\n"
            f"    <disk_usage>{p['disk_usage']:.0f}</disk_usage>\n"
            "  </project>"
        )
    lines.append("</disk_usage_summary>")
    return "\n".join(lines)


def _render_notices_xml(st):
    lines = ["<notices>"]
    for n in st["notices"]:
        lines.append(
            "  <notice>\n"
            f"    <seqno>{n['seqno']}</seqno>\n"
            f"    <title>{xml_escape(n['title'])}</title>\n"
            f"    <project_name>{xml_escape(n['project'])}</project_name>\n"
            f"    <category>{xml_escape(n['category'])}</category>\n"
            f"    <link>{xml_escape(n['link'])}</link>\n"
            f"    <create_time>{n['create_time']:.0f}</create_time>\n"
            f"    <description>{xml_escape(n['description'])}</description>\n"
            "  </notice>"
        )
    lines.append("</notices>")
    return "\n".join(lines)


def _render_statistics_xml(st):
    now_day = int(time.time() // 86400) * 86400
    lines = ["<statistics>"]
    for idx, p in enumerate(st["projects"]):
        lines.append(f"  <project_statistics>\n    <master_url>{xml_escape(p['url'])}</master_url>")
        h_tot = p["host_total_credit"]
        u_tot = p["user_total_credit"]
        h_rac = p["host_expavg_credit"]
        u_rac = p["user_expavg_credit"]
        for d in range(59, -1, -1):
            day_ts = now_day - d * 86400
            factor = 1.0 - (d / 65.0) * 0.28
            wave = 1.0 + 0.08 * math.sin(d * 0.35 + idx)
            d_hrac = max(100.0, h_rac * (0.88 + 0.14 * (1.0 - d / 60.0)) * wave)
            d_urac = max(200.0, u_rac * (0.88 + 0.14 * (1.0 - d / 60.0)) * wave)
            d_htot = max(0.0, h_tot - d * (h_rac * 0.92))
            d_utot = max(0.0, u_tot - d * (u_rac * 0.92))
            lines.append(
                "    <daily_statistics>\n"
                f"      <day>{day_ts}</day>\n"
                f"      <user_total_credit>{d_utot * (0.98 + 0.02 * factor):.2f}</user_total_credit>\n"
                f"      <user_expavg_credit>{d_urac:.2f}</user_expavg_credit>\n"
                f"      <host_total_credit>{d_htot:.2f}</host_total_credit>\n"
                f"      <host_expavg_credit>{d_hrac:.2f}</host_expavg_credit>\n"
                "    </daily_statistics>"
            )
        lines.append("  </project_statistics>")
    lines.append("</statistics>")
    return "\n".join(lines)


def _extract_tag(xml_text, tag):
    m = re.search(rf"<{tag}>(.*?)</{tag}>", xml_text, re.S)
    return m.group(1).strip() if m else ""


def _parse_mode_request(xml_text):
    mode = "auto"
    if "<always/>" in xml_text:
        mode = "always"
    elif "<never/>" in xml_text:
        mode = "never"
    elif "<restore/>" in xml_text:
        mode = "auto"
    dur_str = _extract_tag(xml_text, "duration")
    try:
        dur = max(0.0, float(dur_str)) if dur_str else 0.0
    except ValueError:
        dur = 0.0
    return mode, dur


def handle_demo_rpc(host_cfg, request_xml):
    """Handle any BOINC GUI RPC XML request in-memory while `--demo` mode is active."""
    req = (request_xml or "").strip()
    with _LOCK:
        st = _get_state_locked(host_cfg)

        if "<get_state" in req:
            body = _render_state_xml(st)
        elif "<get_project_status" in req:
            body = f"<projects>\n{_render_projects_xml(st)}\n</projects>"
        elif "<get_cc_status" in req:
            body = _render_cc_status_xml(st)
        elif "<get_file_transfers" in req:
            body = _render_transfers_xml(st)
        elif "<get_messages" in req:
            seq_s = _extract_tag(req, "seqno")
            seq_after = int(seq_s) if seq_s.isdigit() else 0
            body = _render_messages_xml(st, seq_after=seq_after)
        elif "<get_host_info" in req:
            body = _render_host_info_xml(st)
        elif "<get_disk_usage" in req:
            body = _render_disk_usage_xml(st)
        elif "<get_notices" in req:
            body = _render_notices_xml(st)
        elif "<get_statistics" in req:
            body = _render_statistics_xml(st)
        elif "<get_old_results" in req:
            body = "<old_results/>"
        elif "<get_global_prefs_override" in req:
            body = st["prefs_xml"]
        elif "<set_global_prefs_override" in req:
            m = re.search(r"<global_preferences>.*?</global_preferences>", req, re.S)
            st["prefs_xml"] = m.group(0) if m else "<error>-108</error>"
            body = "<success/>"
        elif "<read_global_prefs_override" in req:
            body = "<success/>"
        elif "<get_cc_config" in req:
            body = st["cc_config_xml"]
        elif "<set_cc_config" in req:
            m = re.search(r"<cc_config>.*?</cc_config>", req, re.S)
            if m:
                st["cc_config_xml"] = m.group(0)
            body = "<success/>"
        elif "<read_cc_config" in req:
            body = "<success/>"
        elif "<get_app_config" in req:
            url = _extract_tag(req, "url")
            body = st["app_configs"].get(url, "<error>-108</error>")
        elif "<set_app_config" in req:
            url = _extract_tag(req, "url")
            m = re.search(r"<app_config>.*?</app_config>", req, re.S)
            if m and url:
                st["app_configs"][url] = m.group(0)
            elif url:
                st["app_configs"].pop(url, None)
            body = "<success/>"
        elif "<get_proxy_settings" in req:
            body = st["proxy_xml"]
        elif "<set_proxy_settings" in req:
            m = re.search(r"<proxy_info>.*?</proxy_info>", req, re.S)
            if m:
                st["proxy_xml"] = m.group(0)
            body = "<success/>"
        elif "<set_run_mode" in req:
            mode, dur = _parse_mode_request(req)
            st["cpu_mode"] = mode
            st["cpu_delay"] = dur
            body = "<success/>"
        elif "<set_gpu_mode" in req:
            mode, dur = _parse_mode_request(req)
            st["gpu_mode"] = mode
            st["gpu_delay"] = dur
            body = "<success/>"
        elif "<set_network_mode" in req:
            mode, dur = _parse_mode_request(req)
            st["network_mode"] = mode
            st["net_delay"] = dur
            body = "<success/>"
        elif "<suspend_result" in req or "<resume_result" in req or "<abort_result" in req:
            t_name = _extract_tag(req, "name")
            for t in list(st["tasks"]):
                if t["name"] == t_name:
                    if "<suspend_result" in req:
                        t["suspended"] = True
                    elif "<resume_result" in req:
                        t["suspended"] = False
                    elif "<abort_result" in req:
                        st["tasks"].remove(t)
                    break
            body = "<success/>"
        elif "<project_suspend" in req or "<project_resume" in req or "<project_nomorework" in req or "<project_allowmorework" in req:
            p_url = _extract_tag(req, "project_url")
            for p in st["projects"]:
                if p["url"] == p_url:
                    if "<project_suspend" in req:
                        p["suspended"] = True
                    elif "<project_resume" in req:
                        p["suspended"] = False
                    elif "<project_nomorework" in req:
                        p["no_new_tasks"] = True
                    elif "<project_allowmorework" in req:
                        p["no_new_tasks"] = False
                    break
            body = "<success/>"
        elif "<abort_file_transfer" in req:
            fn = _extract_tag(req, "filename")
            st["transfers"] = [x for x in st["transfers"] if x["name"] != fn]
            body = "<success/>"
        elif "<retry_file_transfer" in req:
            fn = _extract_tag(req, "filename")
            for x in st["transfers"]:
                if x["name"] == fn:
                    x["active"] = True
                    x["speed"] = 512.0 * 1024.0
            body = "<success/>"
        elif "<lookup_account_poll" in req or "<create_account_poll" in req:
            body = "<account_out><authenticator>demo_auth_key_00000000000000000000</authenticator></account_out>"
        else:
            body = "<success/>"

        return f"<boinc_gui_rpc_reply>\n{body}\n</boinc_gui_rpc_reply>\n"
