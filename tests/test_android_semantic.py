import importlib.util
import pathlib
import unittest
from unittest import mock


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME_PATH = PROJECT_ROOT / "bin" / "codex_runtime.py"
SPEC = importlib.util.spec_from_file_location("nvidia_codex_runtime", RUNTIME_PATH)
RUNTIME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNTIME)


UI_XML = """<?xml version='1.0' encoding='UTF-8'?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout"
        package="com.example.app" content-desc="" checkable="false" checked="false"
        clickable="false" enabled="true" focusable="false" focused="false"
        scrollable="false" long-clickable="false" password="false" selected="false"
        bounds="[0,0][1080,2400]">
    <node index="1" text="Search" resource-id="com.example.app:id/search"
          class="android.widget.Button" package="com.example.app"
          content-desc="Search everything" checkable="false" checked="false"
          clickable="true" enabled="true" focusable="true" focused="false"
          scrollable="false" long-clickable="true" password="false" selected="false"
          bounds="[100,200][500,320]" />
    <node index="2" text="draft" resource-id="com.example.app:id/input"
          class="android.widget.EditText" package="com.example.app"
          content-desc="Prompt" checkable="false" checked="false"
          clickable="true" enabled="true" focusable="true" focused="true"
          scrollable="false" long-clickable="true" password="false" selected="false"
          bounds="[50,1800][1000,2000]" />
    <node index="3" text="should-not-leak" resource-id="com.example.app:id/password"
          class="android.widget.EditText" package="com.example.app"
          content-desc="Password" checkable="false" checked="false"
          clickable="true" enabled="true" focusable="true" focused="false"
          scrollable="false" long-clickable="true" password="true" selected="false"
          bounds="[50,2050][1000,2200]" />
  </node>
</hierarchy>"""


class AndroidSemanticTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "root": PROJECT_ROOT / "runtime" / ".codex",
            "test_mode": True,
            "env": {},
        }

    def test_parse_hierarchy_and_redact_password(self):
        hierarchy = RUNTIME.parse_android_ui_xml(UI_XML)
        self.assertEqual(hierarchy["elementCount"], 4)
        self.assertEqual(hierarchy["packages"], ["com.example.app"])
        search = hierarchy["elements"][1]
        self.assertEqual(search["center"], {"x": 300, "y": 260})
        self.assertTrue(search["clickable"])
        self.assertTrue(hierarchy["elements"][2]["editable"])
        self.assertEqual(hierarchy["elements"][3]["text"], "")
        self.assertTrue(hierarchy["elements"][3]["password"])

    def test_selector_supports_all_semantic_fields(self):
        elements = RUNTIME.parse_android_ui_xml(UI_XML)["elements"]
        selectors = (
            {"text": "search"},
            {"textContains": "ear"},
            {"contentDescription": "search everything"},
            {"descriptionContains": "everything"},
            {"resourceId": "com.example.app:id/search"},
            {"resourceIdContains": "id/search"},
            {"className": "android.widget.Button"},
            {"classContains": "button"},
            {"package": "com.example.app", "clickable": True, "editable": False},
            {"contains": "everything"},
            {"textRegex": "^sea.*h$"},
        )
        for selector in selectors:
            with self.subTest(selector=selector):
                self.assertIn(1, [item["index"] for item in RUNTIME.select_ui_elements(elements, selector)])

    def test_match_index_is_deterministic(self):
        elements = RUNTIME.parse_android_ui_xml(UI_XML)["elements"]
        matches = RUNTIME.select_ui_elements(
            elements, {"package": "com.example.app", "clickable": True, "matchIndex": 1}
        )
        self.assertEqual([item["index"] for item in matches], [2])

    def test_alias_and_fuzzy_package_scoring(self):
        self.assertIn("com.facebook.katana", RUNTIME.ANDROID_APP_ALIASES["facebook"])
        self.assertIn("com.tinder", RUNTIME.ANDROID_APP_ALIASES["tinder"])
        self.assertEqual(RUNTIME.APP_ADAPTERS["photos"]["selectors"]["people"][0]["text"], "People & pets")
        direct = RUNTIME.android_package_score("com.spotify.music", "spotify", "spotify")
        unrelated = RUNTIME.android_package_score("com.example.reader", "spotify", "spotify")
        self.assertGreater(direct, unrelated)

    def test_display_label_scoring_handles_unrelated_package_names(self):
        self.assertEqual(RUNTIME.android_label_score("Google Wallet", "google wallet"), 9000)
        self.assertGreater(
            RUNTIME.android_label_score("Samsung Health", "health"),
            RUNTIME.android_label_score("Samsung Health", "browser"),
        )

    def test_verified_launch_uses_component_and_foreground_readback(self):
        resolved = {
            "query": "Example",
            "package": "com.example.app",
            "component": "com.example.app/.MainActivity",
            "score": 9000,
            "alternatives": [],
            "inventoryCount": 20,
            "inventoryBackend": "test",
            "componentEvidence": {},
        }
        before = {"package": "com.other", "component": "com.other/.Main"}
        foreground = {"package": "com.example.app", "component": "com.example.app/.MainActivity"}
        with mock.patch.object(RUNTIME, "resolve_android_app", return_value=resolved), \
             mock.patch.object(RUNTIME, "android_foreground", side_effect=[before, foreground]), \
             mock.patch.object(RUNTIME, "wait_for_android_package", return_value=(foreground, [])), \
             mock.patch.object(RUNTIME, "run_privileged", return_value=RUNTIME.command_result(backend="test")), \
             mock.patch.object(RUNTIME.time, "sleep", return_value=None):
            result = RUNTIME.launch_android_app("Example", {**self.context, "test_mode": False})
        self.assertTrue(result["verified"])
        self.assertEqual(result["package"], "com.example.app")
        self.assertEqual(result["attempts"][0]["command"][-1], "com.example.app/.MainActivity")

    def test_sequence_compiles_structured_selectors(self):
        arguments = RUNTIME.android_sequence_step_arguments(
            {
                "action": "tap-element",
                "selector": {"text": "Continue", "clickable": True},
                "after_selector": {"text": "Done"},
                "timeout": 8,
            }
        )
        self.assertEqual(arguments[0], "tap-element")
        self.assertIn("--selector", arguments)
        self.assertIn('{"text":"Continue","clickable":true}', arguments)
        self.assertIn("--after-selector", arguments)

    def test_sequence_preserves_per_step_verification(self):
        steps = [{"action": "focus"}, {"action": "capabilities"}]
        with mock.patch.object(
            RUNTIME, "handle_android", return_value=RUNTIME.command_result(verified=True)
        ):
            result = RUNTIME.execute_android_sequence(steps, self.context)
        self.assertTrue(result["verified"])
        self.assertEqual(result["completedSteps"], 2)

    def test_protected_package_guard_blocks_destructive_shell_routes(self):
        for command in (
            ["am", "force-stop", "com.michaelovsky.codexapplauncher"],
            ["pm", "clear", "com.michaelovsky.codexnvidia.isolated"],
            ["pm", "uninstall", "com.termux"],
        ):
            with self.subTest(command=command):
                with self.assertRaises(RUNTIME.CommandFailure):
                    RUNTIME.guard_android_shell_command(command)

    def test_android_text_encoding_preserves_words(self):
        self.assertEqual(RUNTIME.encode_android_input_text("hello world"), "hello%sworld")
        self.assertEqual(RUNTIME.encode_android_input_text("100% ready"), "100%25%sready")

    def test_app_target_aliases_match_positional_syntax(self):
        self.assertEqual(RUNTIME.target_from_arguments(["Facebook"], {}), "Facebook")
        self.assertEqual(RUNTIME.target_from_arguments([], {"label": "Facebook"}), "Facebook")
        self.assertEqual(
            RUNTIME.target_from_arguments([], {"package": "com.facebook.katana"}),
            "com.facebook.katana",
        )
        with self.assertRaises(RUNTIME.CommandFailure):
            RUNTIME.target_from_arguments(["Facebook"], {"package": "com.android.chrome"})

    def test_android_help_returns_machine_readable_alias_contract(self):
        result = RUNTIME.handle_android(["--help"], self.context)
        self.assertTrue(result["verified"])
        self.assertIn("--package", result["targetAliases"])
        self.assertIn("--label", result["targetAliases"])

    def test_typed_intent_builds_a_shell_safe_structured_activity_launch(self):
        result = RUNTIME.handle_protocol([
            "intent",
            "--json",
            '{"action":"android.intent.action.VIEW","package":"com.facebook.katana",'
            '"data":"https://www.facebook.com/groups/","categories":["android.intent.category.BROWSABLE"],'
            '"flags":"0x10000000","extras":{"source":"MichNvidiaAndroid","fresh":true,"count":2}}',
        ], self.context)
        arguments = result["arguments"]
        self.assertEqual(arguments[:4], ["am", "start", "-W", "-a"])
        self.assertIn("com.facebook.katana", arguments)
        self.assertIn("--es", arguments)
        self.assertIn("--ez", arguments)
        self.assertIn("--el", arguments)
        self.assertEqual(result["risk"], "reversible_local")

    def test_typed_intent_rejects_unknown_fields_and_unbounded_data(self):
        for payload in (
            '{"action":"android.intent.action.VIEW","shell":"whoami"}',
            '{"data":"not-an-absolute-uri"}',
        ):
            with self.subTest(payload=payload), self.assertRaises(RUNTIME.CommandFailure):
                RUNTIME.handle_protocol(["intent", "--json", payload], self.context)

    def test_shizuku_inner_exit_code_cannot_be_mistaken_for_success(self):
        candidates = [
            ("shizuku", ["rish", "-c", "pm install -r staged.apk"]),
            ("termux", ["pm", "install", "-r", "staged.apk"]),
        ]
        outer_success_inner_failure = RUNTIME.command_result(
            exitCode=0,
            stdout="__CODEX_INNER_EXIT__=255\n",
            stderr="",
        )
        fallback_success = RUNTIME.command_result(exitCode=0, stdout="Success\n", stderr="")
        with mock.patch.object(RUNTIME, "privilege_candidates", return_value=candidates), mock.patch.object(
            RUNTIME, "run_process", side_effect=[outer_success_inner_failure, fallback_success]
        ):
            result = RUNTIME.run_privileged(["pm", "install", "-r", "staged.apk"])
        self.assertEqual(result["backend"], "termux")

    def test_shizuku_success_marker_is_removed_from_public_output(self):
        candidates = [("shizuku", ["rish", "-c", "pm path example"])]
        marked = RUNTIME.command_result(
            exitCode=0,
            stdout="package:/data/app/example/base.apk\n__CODEX_INNER_EXIT__=0\n",
            stderr="",
        )
        with mock.patch.object(RUNTIME, "privilege_candidates", return_value=candidates), mock.patch.object(
            RUNTIME, "run_process", return_value=marked
        ):
            result = RUNTIME.run_privileged(["pm", "path", "example"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["innerExitCode"], 0)
        self.assertNotIn("__CODEX_INNER_EXIT__", result["stdout"])


if __name__ == "__main__":
    unittest.main()
