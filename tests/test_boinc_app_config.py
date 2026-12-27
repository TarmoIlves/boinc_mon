import io
import unittest
from unittest.mock import patch

from cli import terminal_app_config
from core import boinc_app_config


class TestBoincAppConfig(unittest.TestCase):
    def test_parse_merge_preserves_unknown_tags(self):
        sample = """<app_config>
   <project_max_concurrent>4</project_max_concurrent>
   <custom_top_flag>1</custom_top_flag>
   <app>
      <name>einsteinbinary_BRP7</name>
      <max_concurrent>2</max_concurrent>
      <gpu_versions>
         <gpu_usage>0.5</gpu_usage>
         <cpu_usage>0.25</cpu_usage>
      </gpu_versions>
      <custom_app_tag>keep_me</custom_app_tag>
   </app>
   <app_version>
      <app_name>einsteinbinary_BRP7</app_name>
      <plan_class>opencl-nvidia</plan_class>
      <avg_ncpus>0.5</avg_ncpus>
      <ngpus>0.5</ngpus>
      <cmdline>--device 0</cmdline>
      <custom_av_tag>stay</custom_av_tag>
   </app_version>
</app_config>
"""
        data, clean = boinc_app_config.parse_app_config(sample)
        self.assertEqual(data["project_max_concurrent"], 4)
        self.assertEqual(len(data["apps"]), 1)
        self.assertEqual(data["apps"][0]["gpu_usage"], 0.5)
        self.assertEqual(data["apps"][0]["cpu_usage"], 0.25)
        self.assertEqual(len(data["app_versions"]), 1)
        self.assertEqual(data["app_versions"][0]["cmdline"], "--device 0")

        data["project_max_concurrent"] = 6
        data["apps"][0]["max_concurrent"] = 3
        merged = boinc_app_config.merge_app_config_xml(clean, data)
        self.assertIn("<project_max_concurrent>6</project_max_concurrent>", merged)
        self.assertIn("<max_concurrent>3</max_concurrent>", merged)
        self.assertIn("<custom_top_flag>1</custom_top_flag>", merged)
        self.assertIn("<custom_app_tag>keep_me</custom_app_tag>", merged)
        self.assertIn("<custom_av_tag>stay</custom_av_tag>", merged)

    def test_validation_rejects_bad_xml_and_schema_errors(self):
        ok, _ = boinc_app_config.validate_app_config_xml("<app_config><project_max_concurrent>2</project_max_concurrent></app_config>")
        self.assertTrue(ok)

        for bad in (
            "<app_config><broken>",
            "<cc_config></cc_config>",
            "<app_config><project_max_concurrent>-1</project_max_concurrent></app_config>",
            "<app_config><app><max_concurrent>1</max_concurrent></app></app_config>",
            "<app_config><app><name>a</name><gpu_versions><gpu_usage>0</gpu_usage></gpu_versions></app></app_config>",
            "<app_config><app_version><cmdline>--x</cmdline></app_version></app_config>",
        ):
            ok_b, err = boinc_app_config.validate_app_config_xml(bad)
            self.assertFalse(ok_b, f"Should have rejected: {bad}")
            self.assertTrue(err)

    def test_load_save_rpc_and_known_app_discovery(self):
        calls = []

        def fake_rpc(host_cfg, cwd, payload, timeout=4.0):
            calls.append((host_cfg.get("name") if host_cfg else "", payload))
            if "<get_app_config>" in payload:
                return "<boinc_gui_rpc_reply><error>not found</error></boinc_gui_rpc_reply>"
            if "<get_state/>" in payload:
                return """<boinc_gui_rpc_reply><client_state>
                    <project><master_url>https://other.org/</master_url></project>
                    <app><name>other_app</name></app>
                    <project><master_url>https://einstein.org/</master_url></project>
                    <app><name>brp7</name></app>
                    <app_version><app_name>brp7</app_name><plan_class>opencl-nvidia</plan_class></app_version>
                </client_state></boinc_gui_rpc_reply>"""
            return "<boinc_gui_rpc_reply><success/></boinc_gui_rpc_reply>"

        with patch.object(boinc_app_config, "_rpc_call", side_effect=fake_rpc):
            data, xml_s, has_ex, err = boinc_app_config.load_app_config("https://einstein.org/", host_cfg={"name": "Rig1"})
            self.assertIsNone(err)
            self.assertFalse(has_ex)
            self.assertEqual(data["project_max_concurrent"], 0)

            apps, plans = boinc_app_config.get_project_known_apps("https://einstein.org/", host_cfg={"name": "Rig1"})
            self.assertEqual(apps, ["brp7"])
            self.assertEqual(plans, {"brp7": ["opencl-nvidia"]})

            res = boinc_app_config.save_app_config_multi_host(
                "https://einstein.org/",
                "<app_config><project_max_concurrent>2</project_max_concurrent></app_config>",
                [{"name": "Rig1", "host": "10.0.0.1"}, {"name": "Rig2", "host": "10.0.0.2"}],
            )
        self.assertEqual(res["ok_count"], 2)
        self.assertEqual(res["fail_count"], 0)
        set_calls = [p for _, p in calls if "<set_app_config>" in p]
        reload_calls = [p for _, p in calls if "<read_cc_config/>" in p]
        self.assertEqual(len(set_calls), 2)
        self.assertEqual(len(reload_calls), 2)

    def test_tui_prompt_app_config_workflow(self):
        saved_xml = []
        # Flow: m -> 3 (project_max_concurrent=3), a -> 1 (pick brp7) -> 2 (max=2) -> 0.5 (gpu) -> 0.5 (cpu) -> n (exact), s (save)
        inputs = iter(["m", "3", "a", "1", "2", "0.5", "0.5", "n", "s"])
        proj = {"name": "Einstein", "url": "https://einstein.org/"}
        active = {"name": "Localhost", "host": None}

        def fake_multi(url, xml_body, hosts, cwd=None):
            saved_xml.append(xml_body)
            return {"ok_count": 1, "fail_count": 0, "results": [], "summary": "app_config.xml saved & reloaded"}

        with (
            patch("builtins.input", side_effect=lambda *_: next(inputs)),
            patch("sys.stdout", new_callable=io.StringIO),
            patch.object(boinc_app_config, "load_app_config", return_value=(boinc_app_config.default_app_config(), boinc_app_config.BASE_APP_CONFIG_XML, False, None)),
            patch.object(boinc_app_config, "get_project_known_apps", return_value=(["brp7"], {"brp7": ["opencl-nvidia"]})),
            patch.object(boinc_app_config, "save_app_config_multi_host", side_effect=fake_multi),
        ):
            msg = terminal_app_config.prompt_app_config([proj], active, selected_project=proj)

        self.assertIn("saved & reloaded", msg)
        self.assertEqual(len(saved_xml), 1)
        self.assertIn("<project_max_concurrent>3</project_max_concurrent>", saved_xml[0])
        self.assertIn("<name>brp7</name>", saved_xml[0])
        self.assertIn("<gpu_usage>0.5</gpu_usage>", saved_xml[0])


if __name__ == "__main__":
    unittest.main()
