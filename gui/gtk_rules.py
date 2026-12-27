import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk, Pango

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
from gui.gtk_theme import clear_box, scale_dialog_size, style_dialog_window


class RuleEditorDialog(Gtk.Window):
    """Modal editor to create or edit a single automation rule."""

    def __init__(self, parent, hosts, on_save, existing_rule=None):
        is_edit = isinstance(existing_rule, dict)
        super().__init__(
            title="Edit Automation Rule" if is_edit else "New Automation Rule",
            transient_for=parent,
            modal=True,
        )
        self.set_default_size(*scale_dialog_size(parent, 520, -1))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self._on_save = on_save
        self._existing_id = existing_rule.get("id") if is_edit else None

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(16)
        self.set_child(root)

        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        root.append(grid)

        rule = make_rule(**existing_rule) if is_edit else make_rule("New Rule")

        grid.attach(Gtk.Label(label="Rule Name:", xalign=0), 0, 0, 1, 1)
        self.e_name = Gtk.Entry(text=rule["name"] if is_edit else "", placeholder_text="e.g. GPU Overheat Protection", hexpand=True)
        grid.attach(self.e_name, 1, 0, 2, 1)

        # Target host dropdown
        self._host_opts = ["All Hosts"]
        seen = set()
        for h in (hosts or []):
            n = (h.get("name") or h.get("host") or "Localhost").strip()
            if n and n.lower() not in seen:
                seen.add(n.lower())
                self._host_opts.append(n)
        if rule["host"].lower() != "all" and rule["host"].lower() not in seen:
            self._host_opts.append(rule["host"])

        grid.attach(Gtk.Label(label="Target Host:", xalign=0), 0, 1, 1, 1)
        self.dd_host = Gtk.DropDown.new_from_strings(self._host_opts)
        if rule["host"].lower() == "all":
            self.dd_host.set_selected(0)
        else:
            for idx, opt in enumerate(self._host_opts):
                if opt.lower() == rule["host"].lower():
                    self.dd_host.set_selected(idx)
                    break
        grid.attach(self.dd_host, 1, 1, 2, 1)

        # Condition dropdown
        grid.attach(Gtk.Label(label="Condition:", xalign=0), 0, 2, 1, 1)
        self.dd_cond = Gtk.DropDown.new_from_strings([CONDITION_SPECS[k]["label"] for k in CONDITION_KEYS])
        self.dd_cond.set_selected(CONDITION_KEYS.index(rule["condition"]))
        grid.attach(self.dd_cond, 1, 2, 2, 1)

        # Threshold spin + unit
        self.lbl_thr = Gtk.Label(label="Threshold:", xalign=0)
        grid.attach(self.lbl_thr, 0, 3, 1, 1)
        self.spin_thr = Gtk.SpinButton.new_with_range(0.0, 1000.0, 1.0)
        self.spin_thr.set_digits(1)
        self.lbl_unit = Gtk.Label(label="", xalign=0)
        self.lbl_unit.add_css_class("muted")
        grid.attach(self.spin_thr, 1, 3, 1, 1)
        grid.attach(self.lbl_unit, 2, 3, 1, 1)

        # Action dropdown
        grid.attach(Gtk.Label(label="Action:", xalign=0), 0, 4, 1, 1)
        self.dd_act = Gtk.DropDown.new_from_strings([ACTION_SPECS[k]["label"] for k in ACTION_KEYS])
        self.dd_act.set_selected(ACTION_KEYS.index(rule["action"]))
        grid.attach(self.dd_act, 1, 4, 2, 1)

        # Cooldown spin
        grid.attach(Gtk.Label(label="Cooldown (min):", xalign=0), 0, 5, 1, 1)
        self.spin_cd = Gtk.SpinButton.new_with_range(1, 1440, 5)
        self.spin_cd.set_value(int(rule["cooldown_min"]))
        self.spin_cd.set_tooltip_text("Minimum minutes before this rule can fire again for the same host/target")
        grid.attach(self.spin_cd, 1, 5, 1, 1)
        lbl_cd_u = Gtk.Label(label="minutes", xalign=0)
        lbl_cd_u.add_css_class("muted")
        grid.attach(lbl_cd_u, 2, 5, 1, 1)

        self.chk_enabled = Gtk.CheckButton(label="Rule enabled", active=bool(rule["enabled"]))
        grid.attach(self.chk_enabled, 1, 6, 2, 1)

        def _sync_cond(*_, init_val=None):
            ck = CONDITION_KEYS[self.dd_cond.get_selected()]
            sp = CONDITION_SPECS[ck]
            needs = sp["needs_threshold"]
            self.lbl_thr.set_sensitive(needs)
            self.spin_thr.set_sensitive(needs)
            self.lbl_unit.set_text(sp["unit"] if needs else "(no threshold)")
            if needs:
                self.spin_thr.set_range(sp["min"], sp["max"])
                self.spin_thr.set_increments(sp["step"], sp["step"] * 5)
                self.spin_thr.set_digits(1 if sp["step"] < 1.0 else 0)
                val = sp["default"] if init_val is None else init_val
                self.spin_thr.set_value(max(sp["min"], min(sp["max"], float(val))))
            else:
                self.spin_thr.set_range(0, 0)
                self.spin_thr.set_value(0)

        self.dd_cond.connect("notify::selected", lambda *_: _sync_cond())
        _sync_cond(init_val=rule["threshold"])

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        b_cancel = Gtk.Button(label="Cancel")
        b_cancel.connect("clicked", lambda *_: self.close())
        b_save = Gtk.Button(label="Save Rule")
        b_save.add_css_class("suggested-action")
        b_save.connect("clicked", self._save)
        self.set_default_widget(b_save)
        btn_bar.append(b_cancel)
        btn_bar.append(b_save)
        root.append(btn_bar)

    def _save(self, *_):
        ck = CONDITION_KEYS[self.dd_cond.get_selected()]
        ak = ACTION_KEYS[self.dd_act.get_selected()]
        h_idx = self.dd_host.get_selected()
        target_host = "all" if h_idx <= 0 else self._host_opts[h_idx]
        built = make_rule(
            name=self.e_name.get_text().strip() or f"{CONDITION_SPECS[ck]['label']} Rule",
            condition=ck,
            threshold=self.spin_thr.get_value(),
            action=ak,
            host=target_host,
            cooldown_min=int(self.spin_cd.get_value()),
            enabled=self.chk_enabled.get_active(),
            rule_id=self._existing_id,
        )
        self._on_save(built)
        self.close()


class RulesDialog(Gtk.Window):
    """GTK 4 Automation, Rules & Alerts manager dialog with Rule Activity Log."""

    def __init__(self, parent, cfg, engine, on_changed=None):
        super().__init__(title="Automation Rules & Alerts", transient_for=parent, modal=True)
        self.set_default_size(*scale_dialog_size(cfg, 820, 540))
        self.set_titlebar(Gtk.HeaderBar())
        style_dialog_window(self, parent)
        self.cfg = cfg
        self.engine = engine
        self._on_changed = on_changed

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, kv, _kc, _st: (self.close(), True)[1] if kv == Gdk.KEY_Escape else False,
        )
        self.add_controller(key_ctrl)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for m in ("top", "bottom", "start", "end"):
            getattr(root, f"set_margin_{m}")(14)
        self.set_child(root)

        # Master bar
        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.chk_master = Gtk.CheckButton(
            label="Enable Automation Rules",
            active=bool(cfg.get("automation_enabled", True)),
        )
        self.chk_master.connect("toggled", self._on_master_toggled)
        top_bar.append(self.chk_master)

        spacer = Gtk.Box(hexpand=True)
        top_bar.append(spacer)

        self.dd_preset = Gtk.DropDown.new_from_strings([p["name"] for p in RULE_PRESETS])
        self.dd_preset.set_tooltip_text("Pick a built-in automation rule preset")
        btn_preset = Gtk.Button(label="+ Preset")
        btn_preset.add_css_class("mini-btn")
        btn_preset.connect("clicked", self._on_add_preset)

        btn_new = Gtk.Button(label="+ New Rule")
        btn_new.add_css_class("suggested-action")
        btn_new.connect("clicked", self._on_new_rule)

        for w in (self.dd_preset, btn_preset, btn_new):
            top_bar.append(w)
        root.append(top_bar)

        self.notebook = Gtk.Notebook(vexpand=True)
        root.append(self.notebook)

        # Page 1: Rules list
        rules_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for m in ("top", "bottom", "start", "end"):
            getattr(rules_page, f"set_margin_{m}")(10)
        lbl_tip = Gtk.Label(
            label=(
                "Rules are evaluated automatically on each poll cycle with hysteresis and cooldowns. "
                "Use Snooze actions for safe temporary pauses or Notify for alert-only monitoring."
            ),
            xalign=0,
            wrap=True,
        )
        lbl_tip.add_css_class("muted")
        rules_page.append(lbl_tip)

        self.rules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        sc_r = Gtk.ScrolledWindow(vexpand=True)
        sc_r.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc_r.set_child(self.rules_box)
        rules_page.append(sc_r)
        self.lbl_rules_tab = Gtk.Label(label="Rules")
        self.notebook.append_page(rules_page, self.lbl_rules_tab)

        # Page 2: Activity Log
        log_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for m in ("top", "bottom", "start", "end"):
            getattr(log_page, f"set_margin_{m}")(10)

        log_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.lbl_log_count = Gtk.Label(label="", xalign=0, hexpand=True)
        self.lbl_log_count.add_css_class("muted")
        btn_clr_log = Gtk.Button(label="🗑 Clear Log")
        btn_clr_log.add_css_class("mini-btn")
        btn_clr_log.connect("clicked", self._on_clear_log)
        log_bar.append(self.lbl_log_count)
        log_bar.append(btn_clr_log)
        log_page.append(log_bar)

        self.log_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sc_l = Gtk.ScrolledWindow(vexpand=True)
        sc_l.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc_l.set_child(self.log_box)
        log_page.append(sc_l)
        self.lbl_log_tab = Gtk.Label(label="Activity Log")
        self.notebook.append_page(log_page, self.lbl_log_tab)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, halign=Gtk.Align.END)
        b_close = Gtk.Button(label="Close")
        b_close.connect("clicked", lambda *_: self.close())
        btn_bar.append(b_close)
        root.append(btn_bar)

        self._render_rules()
        self._render_log()

    def _get_rules(self):
        return normalize_rules(self.cfg.get("automation_rules", []))

    def _persist_rules(self, rules):
        self.cfg["automation_rules"] = normalize_rules(rules)
        config_manager.save_config(self.cfg)
        if self._on_changed is not None:
            self._on_changed(self.cfg)
        self._render_rules()

    def _on_master_toggled(self, chk):
        self.cfg["automation_enabled"] = bool(chk.get_active())
        config_manager.save_config(self.cfg)
        if self._on_changed is not None:
            self._on_changed(self.cfg)

    def _on_add_preset(self, *_):
        idx = self.dd_preset.get_selected()
        if not (0 <= idx < len(RULE_PRESETS)):
            return
        preset = RULE_PRESETS[idx]
        rules = self._get_rules()
        rules.append(make_rule(**preset))
        self._persist_rules(rules)

    def _on_new_rule(self, *_):
        def _save_new(rule):
            rules = self._get_rules()
            rules.append(rule)
            self._persist_rules(rules)

        RuleEditorDialog(self, self.cfg.get("hosts", []), _save_new).present()

    def _on_edit_rule(self, rule):
        def _save_edit(updated):
            rules = self._get_rules()
            for i, r in enumerate(rules):
                if r["id"] == updated["id"]:
                    rules[i] = updated
                    break
            self._persist_rules(rules)

        RuleEditorDialog(self, self.cfg.get("hosts", []), _save_edit, existing_rule=rule).present()

    def _on_toggle_rule(self, rule_id, active):
        rules = self._get_rules()
        for r in rules:
            if r["id"] == rule_id:
                r["enabled"] = bool(active)
                break
        self._persist_rules(rules)

    def _on_delete_rule(self, rule_id):
        rules = [r for r in self._get_rules() if r["id"] != rule_id]
        self._persist_rules(rules)

    def _on_clear_log(self, *_):
        self.engine.clear_activity_log()
        self._render_log()

    def _render_rules(self):
        clear_box(self.rules_box)
        rules = self._get_rules()
        self.lbl_rules_tab.set_text(f"Rules ({len(rules)})")
        if not rules:
            lbl = Gtk.Label(
                label="No automation rules configured yet. Pick a Preset above or click '+ New Rule' to create one.",
                xalign=0,
                wrap=True,
            )
            lbl.add_css_class("muted")
            lbl.set_margin_top(6)
            self.rules_box.append(lbl)
            return

        for r in rules:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            card.add_css_class("host-card")

            chk = Gtk.CheckButton(active=bool(r["enabled"]))
            chk.set_tooltip_text("Enable or disable this rule")
            chk.connect("toggled", lambda b, rid=r["id"]: self._on_toggle_rule(rid, b.get_active()))
            card.append(chk)

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            lbl_name = Gtk.Label(label=r["name"], xalign=0, ellipsize=Pango.EllipsizeMode.END)
            lbl_name.add_css_class("accent" if r["enabled"] else "muted")
            lbl_desc = Gtk.Label(label=format_rule_summary(r), xalign=0, wrap=True)
            lbl_desc.add_css_class("muted")
            info.append(lbl_name)
            info.append(lbl_desc)
            card.append(info)

            b_edit = Gtk.Button(label="Edit")
            b_edit.add_css_class("mini-btn")
            b_edit.connect("clicked", lambda *_, item=r: self._on_edit_rule(item))

            b_del = Gtk.Button(label="✕")
            b_del.add_css_class("mini-btn")
            b_del.set_tooltip_text("Delete rule")
            b_del.connect("clicked", lambda *_, rid=r["id"]: self._on_delete_rule(rid))

            card.append(b_edit)
            card.append(b_del)
            self.rules_box.append(card)

    def _render_log(self):
        clear_box(self.log_box)
        events = self.engine.get_activity_log()
        self.lbl_log_tab.set_text(f"Activity Log ({len(events)})")
        self.lbl_log_count.set_text(f"{len(events)} recorded rule event(s) this session")
        if not events:
            lbl = Gtk.Label(label="No rule triggers recorded yet in this session.", xalign=0)
            lbl.add_css_class("muted")
            lbl.set_margin_top(6)
            self.log_box.append(lbl)
            return

        for idx, ev in enumerate(events):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("table-row")
            if idx % 2 == 1:
                row.add_css_class("table-row-alt")

            l_t = Gtk.Label(label=ev.get("time", ""), xalign=0)
            l_t.add_css_class("muted")
            l_h = Gtk.Label(label=ev.get("host_name", ""), xalign=0, max_width_chars=14, ellipsize=Pango.EllipsizeMode.END)
            l_h.add_css_class("accent")
            l_r = Gtk.Label(label=ev.get("rule_name", ""), xalign=0, max_width_chars=20, ellipsize=Pango.EllipsizeMode.END)
            l_d = Gtk.Label(label=ev.get("detail", ""), xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
            l_d.set_tooltip_text(ev.get("detail", ""))
            l_res = Gtk.Label(
                label=f"{ev.get('action_label', '')}: {ev.get('result', '')}",
                xalign=1,
                max_width_chars=28,
                ellipsize=Pango.EllipsizeMode.END,
            )
            l_res.add_css_class("status-ok" if ev.get("ok") else "status-err")
            l_res.set_tooltip_text(l_res.get_text())

            for w in (l_t, l_h, l_r, l_d, l_res):
                row.append(w)
            self.log_box.append(row)
