"""Interactive TUI manager for Automation Rules & Alerts (1:1 parity with GTK 4)."""

from cli.terminal_box import truncate
from cli.terminal_theme import BOLD, CYAN, GRAY, GREEN, RED, RESET, WHITE, YELLOW
from core import config_manager
from core.rules_engine import (
    ACTION_KEYS,
    ACTION_SPECS,
    CONDITION_KEYS,
    CONDITION_SPECS,
    RULE_PRESETS,
    format_rule_summary,
    make_rule,
    normalize_rules,
)


def _prompt_rule_form(hosts, existing=None):
    is_edit = isinstance(existing, dict)
    cur = make_rule(**existing) if is_edit else make_rule("New Rule")
    print("\033[2J\033[H", end="")
    title = f"EDIT RULE — {cur['name']}" if is_edit else "NEW AUTOMATION RULE"
    print(f"{BOLD}{CYAN}⚙ {title}{RESET}\n")

    default_name = cur["name"] if is_edit else ""
    prompt_n = f"  {WHITE}Rule name [{default_name}]: {RESET}" if default_name else f"  {WHITE}Rule name (blank cancels): {RESET}"
    name_in = input(prompt_n).strip()
    if not name_in:
        if is_edit:
            name_in = cur["name"]
        else:
            return None

    host_opts = ["all"] + [
        (h.get("name") or h.get("host") or "Localhost").strip()
        for h in (hosts or [])
        if (h.get("name") or h.get("host") or "").strip()
    ]
    print(f"\n  {BOLD}{WHITE}Target Host:{RESET}")
    for i, ho in enumerate(host_opts):
        lbl = "All Hosts" if ho == "all" else ho
        mark = f" {GREEN}[current]{RESET}" if ho.lower() == cur["host"].lower() else ""
        print(f"    {CYAN}[{i}]{RESET} {lbl}{mark}")
    h_in = input(f"  {WHITE}Host #[0-{len(host_opts) - 1}] (Enter keeps current): {RESET}").strip()
    chosen_host = cur["host"]
    if h_in.isdigit() and 0 <= int(h_in) < len(host_opts):
        chosen_host = host_opts[int(h_in)]

    print(f"\n  {BOLD}{WHITE}Condition:{RESET}")
    for i, ck in enumerate(CONDITION_KEYS, 1):
        sp = CONDITION_SPECS[ck]
        mark = f" {GREEN}[current]{RESET}" if ck == cur["condition"] else ""
        u_txt = f" ({sp['unit']})" if sp["unit"] else ""
        print(f"    {CYAN}[{i}]{RESET} {sp['label']}{u_txt}{mark}")
    c_in = input(f"  {WHITE}Condition #[1-{len(CONDITION_KEYS)}] (Enter keeps current): {RESET}").strip()
    chosen_cond = cur["condition"]
    if c_in.isdigit() and 1 <= int(c_in) <= len(CONDITION_KEYS):
        chosen_cond = CONDITION_KEYS[int(c_in) - 1]

    spec = CONDITION_SPECS[chosen_cond]
    chosen_thr = 0.0
    if spec["needs_threshold"]:
        def_thr = cur["threshold"] if chosen_cond == cur["condition"] else spec["default"]
        t_in = input(
            f"  {WHITE}Threshold {spec['unit']} [{def_thr:g}] ({spec['min']:g}-{spec['max']:g}): {RESET}"
        ).strip()
        chosen_thr = float(t_in) if t_in else def_thr

    print(f"\n  {BOLD}{WHITE}Action:{RESET}")
    for i, ak in enumerate(ACTION_KEYS, 1):
        mark = f" {GREEN}[current]{RESET}" if ak == cur["action"] else ""
        print(f"    {CYAN}[{i}]{RESET} {ACTION_SPECS[ak]['label']}{mark}")
    a_in = input(f"  {WHITE}Action #[1-{len(ACTION_KEYS)}] (Enter keeps current): {RESET}").strip()
    chosen_act = cur["action"]
    if a_in.isdigit() and 1 <= int(a_in) <= len(ACTION_KEYS):
        chosen_act = ACTION_KEYS[int(a_in) - 1]

    cd_in = input(f"  {WHITE}Cooldown minutes [{cur['cooldown_min']}] (1-1440): {RESET}").strip()
    try:
        chosen_cd = int(cd_in) if cd_in else int(cur["cooldown_min"])
    except ValueError:
        chosen_cd = int(cur["cooldown_min"])

    return make_rule(
        name=name_in,
        condition=chosen_cond,
        threshold=chosen_thr,
        action=chosen_act,
        host=chosen_host,
        cooldown_min=chosen_cd,
        enabled=cur["enabled"],
        rule_id=cur["id"] if is_edit else None,
    )


def _show_activity_log(engine):
    while True:
        events = engine.get_activity_log()
        print("\033[2J\033[H", end="")
        print(f"{BOLD}{CYAN}📜 RULE ACTIVITY LOG ({len(events)}){RESET}\n")
        if not events:
            print(f"  {GRAY}No rule triggers recorded yet in this session.{RESET}")
        else:
            for ev in events[:30]:
                st_c = GREEN if ev.get("ok") else RED
                print(
                    f"  {GRAY}{ev.get('time', '')}{RESET}  "
                    f"{BOLD}{CYAN}{truncate(ev.get('host_name', ''), 12):<12}{RESET}  "
                    f"{WHITE}{truncate(ev.get('rule_name', ''), 18):<18}{RESET}  "
                    f"{GRAY}{truncate(ev.get('detail', ''), 34):<34}{RESET}  "
                    f"{st_c}{truncate(ev.get('action_label', '') + ': ' + ev.get('result', ''), 28)}{RESET}"
                )
        ans = input(f"\n  {WHITE}[c] Clear log   [Enter] Back: {RESET}").strip().lower()
        if ans == "c":
            engine.clear_activity_log()
        else:
            return


def prompt_rules_manager(cfg, engine):
    """Interactive cooked-mode Rules & Automation manager for Terminal TUI."""
    notice = ""
    while True:
        enabled = bool(cfg.get("automation_enabled", True))
        rules = normalize_rules(cfg.get("automation_rules", []))
        events_cnt = len(engine.get_activity_log())

        print("\033[2J\033[H", end="")
        st_badge = f"{BOLD}{GREEN}ENABLED{RESET}" if enabled else f"{BOLD}{YELLOW}DISABLED{RESET}"
        print(f"{BOLD}{CYAN}⚙ AUTOMATION RULES & ALERTS{RESET}   Status: {st_badge}   {GRAY}│   Log: {events_cnt} event(s){RESET}\n")
        if notice:
            print(f"  {BOLD}{CYAN}[{notice}]{RESET}\n")
            notice = ""

        if not rules:
            print(f"  {GRAY}No automation rules configured yet. Press [p] to add a preset or [a] for a custom rule.{RESET}")
        else:
            for idx, r in enumerate(rules, 1):
                on_tag = f"{GREEN}[ON ]{RESET}" if r["enabled"] else f"{GRAY}[OFF]{RESET}"
                print(f"  {CYAN}[{idx:>2}]{RESET} {on_tag} {BOLD}{WHITE}{r['name']}{RESET}")
                print(f"       {GRAY}{format_rule_summary(r)}{RESET}")

        print(f"\n  {WHITE}[t]{RESET} Toggle Global ON/OFF   {WHITE}[a]{RESET} Add Custom Rule   {WHITE}[p]{RESET} Add Preset")
        print(f"  {WHITE}[1-{max(1, len(rules))}]{RESET} Manage Rule (toggle/edit/del)   {WHITE}[l]{RESET} Activity Log   {WHITE}[Enter/q]{RESET} Back")
        cmd = input(f"\n  {CYAN}Choice: {RESET}").strip().lower()

        if not cmd or cmd == "q":
            return f"Rules: {len(rules)} configured ({'ON' if enabled else 'OFF'})"

        if cmd == "t":
            cfg["automation_enabled"] = not enabled
            config_manager.save_config(cfg)
            notice = "Automation ENABLED" if cfg["automation_enabled"] else "Automation DISABLED"
        elif cmd == "l":
            _show_activity_log(engine)
        elif cmd == "p":
            print("\033[2J\033[H", end="")
            print(f"{BOLD}{CYAN}⚙ ADD RULE FROM PRESET{RESET}\n")
            for idx, p in enumerate(RULE_PRESETS, 1):
                tmp_r = make_rule(**p)
                print(f"  {CYAN}[{idx}]{RESET} {BOLD}{WHITE}{tmp_r['name']}{RESET}")
                print(f"      {GRAY}{format_rule_summary(tmp_r)}{RESET}")
            pick = input(f"\n  {WHITE}Select preset #[1-{len(RULE_PRESETS)}] (blank cancels): {RESET}").strip()
            if pick.isdigit() and 1 <= int(pick) <= len(RULE_PRESETS):
                rules.append(make_rule(**RULE_PRESETS[int(pick) - 1]))
                cfg["automation_rules"] = normalize_rules(rules)
                config_manager.save_config(cfg)
                notice = f"Added preset: {RULE_PRESETS[int(pick) - 1]['name']}"
        elif cmd == "a":
            try:
                built = _prompt_rule_form(cfg.get("hosts", []))
            except ValueError as exc:
                notice = f"Invalid value: {exc}"
                continue
            if built:
                rules.append(built)
                cfg["automation_rules"] = normalize_rules(rules)
                config_manager.save_config(cfg)
                notice = f"Added rule: {built['name']}"
        elif cmd.isdigit() and 1 <= int(cmd) <= len(rules):
            r_idx = int(cmd) - 1
            target = rules[r_idx]
            sub = input(
                f"  {WHITE}'{target['name']}' — [t]oggle ON/OFF, [e]dit, [d]elete, [Enter] cancel: {RESET}"
            ).strip().lower()
            if sub == "t":
                target["enabled"] = not target["enabled"]
                cfg["automation_rules"] = normalize_rules(rules)
                config_manager.save_config(cfg)
                notice = f"{'Enabled' if target['enabled'] else 'Disabled'}: {target['name']}"
            elif sub == "e":
                try:
                    updated = _prompt_rule_form(cfg.get("hosts", []), existing=target)
                except ValueError as exc:
                    notice = f"Invalid value: {exc}"
                    continue
                if updated:
                    rules[r_idx] = updated
                    cfg["automation_rules"] = normalize_rules(rules)
                    config_manager.save_config(cfg)
                    notice = f"Updated: {updated['name']}"
            elif sub == "d":
                removed = rules.pop(r_idx)
                cfg["automation_rules"] = normalize_rules(rules)
                config_manager.save_config(cfg)
                notice = f"Deleted: {removed['name']}"
