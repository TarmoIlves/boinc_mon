import io
import unittest
from unittest.mock import patch

from cli import terminal_rules
from core import config_manager, rules_engine


class TestRulesEngine(unittest.TestCase):
    def test_make_normalize_and_summary(self):
        r = rules_engine.make_rule(
            "GPU Guard",
            condition="gpu_temp_high",
            threshold=999.0,
            action="snooze_gpu",
            host="Rig1",
            cooldown_min=0,
        )
        self.assertEqual(r["threshold"], 115.0)
        self.assertEqual(r["cooldown_min"], 1)
        summary = rules_engine.format_rule_summary(r)
        self.assertIn("GPU Temp ≥ 115°C", summary)
        self.assertIn("Snooze GPU (1h)", summary)
        self.assertIn("Rig1", summary)

        dups = rules_engine.normalize_rules([r, dict(r)])
        self.assertEqual(len(dups), 2)
        self.assertNotEqual(dups[0]["id"], dups[1]["id"])

    def test_gpu_temp_hysteresis_and_cooldown(self):
        actions_called = []

        def fake_exec(action, host_cfg, data_dir, target_task):
            actions_called.append((action, host_cfg.get("name")))
            return True, "GPU snoozed"

        eng = rules_engine.RulesEngine(action_executor=fake_exec)
        rule = rules_engine.make_rule(
            "GPU Hot",
            condition="gpu_temp_high",
            threshold=88.0,
            action="snooze_gpu",
            cooldown_min=30,
        )
        host = {"name": "Rig1", "host": "10.0.0.5"}

        # Below threshold -> no fire
        evs = eng.evaluate_host([rule], True, host, hw={"gpus": [{"name": "RTX 4090", "temp": 82.0}]}, now=1000.0)
        self.assertEqual(evs, [])

        # At/above threshold -> fires once
        evs = eng.evaluate_host([rule], True, host, hw={"gpus": [{"name": "RTX 4090", "temp": 89.0}]}, now=1010.0)
        self.assertEqual(len(evs), 1)
        self.assertEqual(actions_called, [("snooze_gpu", "Rig1")])

        # Dips slightly inside hysteresis band (86.5°C > 85°C) then spikes -> still blocked by cooldown/hysteresis
        eng.evaluate_host([rule], True, host, hw={"gpus": [{"name": "RTX 4090", "temp": 86.5}]}, now=1100.0)
        evs = eng.evaluate_host([rule], True, host, hw={"gpus": [{"name": "RTX 4090", "temp": 89.5}]}, now=1200.0)
        self.assertEqual(evs, [])

        # Even if it cools below hysteresis (80°C), cooldown (30m = 1800s) prevents rapid re-fire
        eng.evaluate_host([rule], True, host, hw={"gpus": [{"name": "RTX 4090", "temp": 80.0}]}, now=1500.0)
        evs = eng.evaluate_host([rule], True, host, hw={"gpus": [{"name": "RTX 4090", "temp": 90.0}]}, now=2000.0)
        self.assertEqual(evs, [])

        # After cooldown elapses (1010 + 1800 = 2810) -> fires again
        evs = eng.evaluate_host([rule], True, host, hw={"gpus": [{"name": "RTX 4090", "temp": 90.0}]}, now=2900.0)
        self.assertEqual(len(evs), 1)
        self.assertEqual(len(actions_called), 2)
        self.assertEqual(len(eng.get_activity_log()), 2)

    def test_stalled_task_detection_and_suspend_task_action(self):
        suspended = []

        def fake_exec(action, host_cfg, data_dir, target_task):
            suspended.append((action, target_task.get("name") if target_task else None))
            return True, "Suspended"

        eng = rules_engine.RulesEngine(action_executor=fake_exec)
        rule = rules_engine.make_rule(
            "Stall Watch",
            condition="task_stalled",
            threshold=15.0,
            action="suspend_task",
            cooldown_min=30,
        )
        host = {"name": "Localhost", "host": None}
        task = {"name": "wu_stuck_0", "project_url": "https://proj/", "state_key": "running", "fraction": 0.42}

        # Initial observation at t=1000
        self.assertEqual(eng.evaluate_host([rule], True, host, tasks=[task], now=1000.0), [])
        # 10 min later -> still under 15 min
        self.assertEqual(eng.evaluate_host([rule], True, host, tasks=[task], now=1600.0), [])
        # Progress moves at t=1700 -> timer resets!
        task_moved = dict(task, fraction=0.43)
        self.assertEqual(eng.evaluate_host([rule], True, host, tasks=[task_moved], now=1700.0), [])
        # 10 min after movement -> still not stalled
        self.assertEqual(eng.evaluate_host([rule], True, host, tasks=[task_moved], now=2300.0), [])
        # 16 min after movement (1700 + 960 = 2660) -> triggers suspend_task!
        evs = eng.evaluate_host([rule], True, host, tasks=[task_moved], now=2660.0)
        self.assertEqual(len(evs), 1)
        self.assertEqual(suspended, [("suspend_task", "wu_stuck_0")])

    def test_deadline_errors_offline_and_host_filter(self):
        eng = rules_engine.RulesEngine(action_executor=lambda *a: (True, "OK"))
        r_due = rules_engine.make_rule("Due", condition="deadline_near", threshold=2.0, action="notify", host="RigA")
        r_err = rules_engine.make_rule("Errs", condition="error_tasks", threshold=2.0, action="notify", host="all")
        r_off = rules_engine.make_rule("Off", condition="host_offline", action="notify", host="RigB", cooldown_min=10)

        now = 5000.0
        tasks_a = [
            {"name": "wu_due", "project_url": "https://p/", "state_key": "running", "deadline_ts": now + 3600.0, "fraction": 0.5},
            {"name": "wu_e1", "project_url": "https://p/", "state_key": "error", "deadline_ts": 0.0},
            {"name": "wu_e2", "project_url": "https://p/", "state_key": "error", "deadline_ts": 0.0},
        ]
        # RigA matches r_due and r_err, does NOT match r_off
        evs_a = eng.evaluate_host([r_due, r_err, r_off], True, {"name": "RigA", "host": "10.0.0.1"}, tasks=tasks_a, online=True, now=now)
        self.assertEqual({e["rule_name"] for e in evs_a}, {"Due", "Errs"})

        # RigB offline triggers r_off
        evs_b = eng.evaluate_host([r_due, r_err, r_off], True, {"name": "RigB", "host": "10.0.0.2"}, online=False, error_msg="timed out", now=now)
        self.assertEqual([e["rule_name"] for e in evs_b], ["Off"])

        # Master disabled -> zero events
        evs_dis = eng.evaluate_host([r_due, r_err, r_off], False, {"name": "RigB", "host": "10.0.0.2"}, online=False, now=now + 5000)
        self.assertEqual(evs_dis, [])

    def test_tui_rules_manager_preset_toggle_and_delete(self):
        cfg = {
            "automation_enabled": True,
            "automation_rules": [],
            "hosts": [{"name": "Localhost", "host": None}],
        }
        eng = rules_engine.RulesEngine(action_executor=lambda *a: (True, "OK"))
        # Flow: p -> 1 (add preset 1) -> 1 -> t (disable rule 1) -> t (toggle global OFF) -> q (exit)
        inputs = iter(["p", "1", "1", "t", "t", "q"])
        saved_calls = []
        with (
            patch("builtins.input", side_effect=lambda *_: next(inputs)),
            patch("sys.stdout", new_callable=io.StringIO),
            patch.object(config_manager, "save_config", side_effect=lambda c: saved_calls.append(dict(c))),
        ):
            summary = terminal_rules.prompt_rules_manager(cfg, eng)

        self.assertIn("1 configured", summary)
        self.assertIn("OFF", summary)
        self.assertFalse(cfg["automation_enabled"])
        self.assertEqual(len(cfg["automation_rules"]), 1)
        self.assertFalse(cfg["automation_rules"][0]["enabled"])
        self.assertGreaterEqual(len(saved_calls), 3)


if __name__ == "__main__":
    unittest.main()
