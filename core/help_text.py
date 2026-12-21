"""Shared Help & Shortcuts legend content for both GTK 4 and Terminal TUI."""

HELP_SECTIONS = (
    (
        "Navigation & Views",
        (
            ("◀ / ▶  or  h / l  or  Click", "Switch active BOINC host (also Left/Right arrows in GTK 4)"),
            ("1 – 4  or  Tab  or  Click", "Switch tab: Running, All Tasks, Transfers, Fleet Overview"),
            ("↑ / ↓  or  j / k", "Move row selection in TUI task, transfer, or fleet lists"),
            ("PgUp / PgDn  or  Wheel", "Scroll long task or transfer lists in TUI"),
            ("?  or  F1  (or ☰ → Help)", "Open this Help & Shortcuts reference"),
            ("V  (or ☰ → About / Updates)", "About BOINC Monitor, version/links, check for updates, or toggle startup check"),
            ("t  /  ☰ → App Preferences", "Cycle color theme in TUI / open Settings dialog in GTK 4"),
            ("q  /  Ctrl+C", "Quit and cleanly close RPC & SSH sockets"),
        ),
    ),
    (
        "Tasks & File Transfers",
        (
            ("Space  (or ⏸ / ▶ button)", "Suspend / Resume selected task, retry transfer, or open fleet host"),
            ("x  /  Delete  (or ✕ button)", "Abort selected task or file transfer (with confirmation in GTK 4 & TUI)"),
            ("Enter  /  v  (or ℹ button)", "Inspect Task Properties (resources, slot, PID, checkpoint, deadline, RAM)"),
            ("/  (or Filter dropdown)", "Filter All Tasks: All, Running, Queued, Suspended, Ready, Error"),
            ("\\  (or Task Search box)", "Search All Tasks by app, task name, project, or resource"),
            ("+ / Ins / *  (or Checkboxes)", "Mark/unmark tasks (+) or select/clear all (*) for batch Suspend/Resume/Abort"),
            ("r  (TUI when marked)", "Resume all marked tasks (Space toggles pause/resume, x aborts marked)"),
            ("Click Column Header", "Sort Running Tasks or All Tasks by column (▲ asc / ▼ desc)"),
            ("o  /  O  (TUI)", "Cycle sort column (o) or flip sort direction ▲/▼ (O)"),
        ),
    ),
    (
        "Projects & Host Controls",
        (
            ("P  or  Click Project Row", "Project Properties & controls (Update, Suspend/Resume, NNT, Reset)"),
            ("U", "Update all attached projects on the active host"),
            ("a  /  d", "Attach project (Email+Pass / Create / Key) (a) / Detach project (d)"),
            ("D  (or ☰ → Disk Usage)", "Show BOINC & per-project disk usage breakdown"),
            ("G  (or ☰ → Credit Stats)", "View per-project credit statistics & daily graphs"),
            ("c  /  g  /  n  (or Click)", "Cycle CPU / GPU / Network mode (g, n lowercase): Auto, Always, Never"),
            ("N  (or ☰ → Project Notices)", "View project & BOINC notices (clears unread indicator)"),
            ("z  /  Z  (or ☰ → Snooze)", "Snooze CPU (z) or GPU (Z) for 1 hour; press again to cancel & restore"),
            ("b  (or ☰ → Benchmarks)", "Run CPU benchmarks on the active host"),
            ("i  (or ☰ → Host Info)", "Show Host Info (CPU, Whetstone/Dhrystone MIPS, RAM, disk)"),
            ("p  (or ☰ → Computing Prefs)", "Edit or reload global_prefs_override.xml via BOINC GUI RPC"),
            ("R  (or ☰ → cc_config.xml)", "Edit & reload cc_config.xml (incl. Exclusive Apps) via GUI RPC"),
            ("y  (or ☰ → Proxy Settings)", "Configure HTTP & SOCKS proxy settings via BOINC GUI RPC"),
            ("W  (or ☰ → Shut Down Client)", "Gracefully shut down the connected BOINC daemon (<quit/>, confirms)"),
            ("s  (or SSH unlock button)", "Enter SSH password or key passphrase for remote telemetry"),
        ),
    ),
    (
        "Fleet-Wide Bulk Actions",
        (
            ("f  /  F  (or Fleet buttons)", "Run bulk actions across all online hosts simultaneously"),
            ("Update Projects", "Trigger project update on every project across online hosts"),
            ("Retry Transfers", "Retry all transfers + send network_available to online hosts"),
            ("Set CPU / GPU / Net Mode", "Apply Auto, Always, or Never mode across all online hosts"),
        ),
    ),
    (
        "Event Log Filter, Search & Export",
        (
            ("m  (or Log dropdown)", "Cycle Event Log severity: All → Warn+Err → Error (keeps seqno order)"),
            ("M  (or Log Search box)", "Filter Event Log by text (project, message body, time); blank clears"),
            ("e  (or 📋 Copy / 💾 Save)", "Export Event Log to a file (TUI & GTK 4) or copy visible lines (GTK 4)"),
            ("[ERR]", "Red (bold): pri 2/3 or failure/error/abort/HTTP 4xx–5xx messages"),
            ("[WRN]", "Yellow: pri 4 or backoff/deferring/no tasks/suspending/timeout"),
            ("[OK ]", "Green: finished/completed/starting task/resuming/reported/new tasks"),
            ("info", "White: general neutral client and preference messages"),
        ),
    ),
    (
        "Mode, Status & Alert Indicators",
        (
            ("Au  /  Al  /  Nv", "Fleet C/G/N modes: Au = Auto (Cyan), Al = Always (Green), Nv = Never (Red)"),
            ("Zzz MM:SS  (Yellow)", "CPU or GPU temporarily snoozed (countdown until automatic resume)"),
            ("⏸ Paused: <reason>", "BOINC Auto mode suspend reason (Computer in use, Exclusive app, Time of day, etc.)"),
            ("! HH:MM:SS  (Yellow)", "Approaching task deadline (12 hours or less remaining)"),
            ("! HH:MM:SS  (Red)", "Critical or overdue task deadline (3 hours or less remaining)"),
            ("✕ N Err  /  ! N Due", "Active host header summary for error tasks & deadline alerts"),
            ("● Online!", "Fleet row alert: host has error tasks, deadline alerts, or temp ≥ 85°C"),
        ),
    ),
)
