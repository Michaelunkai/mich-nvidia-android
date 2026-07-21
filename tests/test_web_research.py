import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest
import urllib.error
from unittest import mock


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME_PATH = PROJECT_ROOT / "bin" / "codex_runtime.py"
SPEC = importlib.util.spec_from_file_location("nvidia_web_runtime", RUNTIME_PATH)
RUNTIME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNTIME)


class WebResearchTests(unittest.TestCase):
    def setUp(self):
        deployed_root = PROJECT_ROOT / "runtime" / ".codex"
        config_root = deployed_root if (deployed_root / "config.toml").exists() else PROJECT_ROOT / "runtime-template" / ".codex"
        self.context = {
            "root": config_root,
            "test_mode": True,
            "env": {},
        }

    def test_duckduckgo_redirect_is_unwrapped_and_domain_filter_matches(self):
        wrapped = (
            "http://duckduckgo.com/l/?uddg=https%3A%2F%2Fdeveloper.android.com%2Ftraining%2Ftesting"
            "&rut=tracking"
        )
        result = {"title": "Android testing", "url": RUNTIME.normalize_search_result_url(wrapped)}
        self.assertEqual(result["url"], "https://developer.android.com/training/testing")
        self.assertTrue(RUNTIME.search_result_matches(result, domains=["developer.android.com"]))

    def test_jina_results_drop_navigation_assets_and_duplicates(self):
        body = """
        [Search again](http://duckduckgo.com/html/?q=android)
        [Official docs](http://duckduckgo.com/l/?uddg=https%3A%2F%2Fdeveloper.android.com%2Fdocs&rut=x)
        [Official docs duplicate](https://developer.android.com/docs)
        [![Image 1](http://external-content.duckduckgo.com/ip3/developer.android.com.ico)
        """
        results = RUNTIME.parse_search_provider_results(body, 8, "jina-duckduckgo")
        self.assertEqual(results, [{"title": "Official docs", "url": "https://developer.android.com/docs"}])

    def test_visible_html_prefers_main_content(self):
        page = """
        <html><head><title>Example title</title><script>secret()</script></head>
        <body><nav>Large navigation</nav><main><h1>Article</h1><p>Useful answer.</p></main></body></html>
        """
        self.assertEqual(RUNTIME.strip_html(page), "Example title\nArticle\nUseful answer.")

    def test_fetch_reads_full_page_but_bounds_returned_text(self):
        page = (
            "<html><head><title>Deep article</title></head><body>"
            + ("<nav>menu</nav>" * 1000)
            + "<main><h1>Target</h1><p>Late readable content.</p></main></body></html>"
        ).encode()
        response = {
            "body": page,
            "status": 200,
            "headers": {},
            "finalUrl": "https://example.test/article",
            "attempts": 1,
            "contentType": "text/html",
        }
        with mock.patch.object(RUNTIME, "fetch_http", return_value=response) as fetch:
            result = RUNTIME.handle_fetch(
                ["https://example.test/article", "--max", "1000"], self.context
            )
        self.assertGreaterEqual(fetch.call_args.kwargs["maximum"], len(page))
        self.assertIn("Late readable content.", result["text"])
        self.assertNotIn("secret", result["text"])

    def test_fetch_marks_pdf_binary_instead_of_decoding_garbage(self):
        response = {
            "body": b"%PDF-1.7\x00\xffbinary",
            "status": 200,
            "headers": {},
            "finalUrl": "https://example.test/document.pdf",
            "attempts": 1,
            "contentType": "application/pdf",
        }
        with mock.patch.object(RUNTIME, "fetch_http", return_value=response):
            result = RUNTIME.handle_fetch(["https://example.test/document.pdf"], self.context)
        self.assertTrue(result["binary"])
        self.assertEqual(result["text"], "")
        self.assertEqual(result["links"], [])

    def test_robots_unavailable_allows_but_auth_restriction_blocks(self):
        unavailable = RUNTIME.CommandFailure(
            "missing", code=8, details={"errorCode": "http_status", "status": 404}
        )
        with mock.patch.object(RUNTIME, "fetch_http", side_effect=unavailable):
            policy = RUNTIME.robots_policy("https://example.test/public", {"test_mode": False})
        self.assertTrue(policy["allowed"])
        restricted = RUNTIME.CommandFailure(
            "forbidden", code=8, details={"errorCode": "http_status", "status": 403}
        )
        with mock.patch.object(RUNTIME, "fetch_http", side_effect=restricted):
            policy = RUNTIME.robots_policy("https://example.test/private", {"test_mode": False})
        self.assertFalse(policy["allowed"])

    def test_research_returns_provenance_hashes_and_citations(self):
        search = RUNTIME.command_result(
            provider="test-search",
            attempts=1,
            count=2,
            effectiveQuery="test query",
            providerAttempts=[],
            results=[
                {"rank": 1, "title": "One", "url": "https://one.test/page"},
                {"rank": 2, "title": "Two", "url": "https://two.test/page"},
            ],
        )
        pages = [
            RUNTIME.command_result(
                status=200, finalUrl="https://one.test/page", contentType="text/html",
                bytes=100, text="First source text", textTruncated=False,
            ),
            RUNTIME.command_result(
                status=200, finalUrl="https://two.test/page", contentType="text/html",
                bytes=120, text="Second source text", textTruncated=False,
            ),
        ]
        policy = {"allowed": True, "status": 200, "reason": "robots-allowed"}
        with mock.patch.object(RUNTIME, "handle_search", return_value=search), \
             mock.patch.object(RUNTIME, "robots_policy", return_value=policy), \
             mock.patch.object(RUNTIME, "handle_fetch", side_effect=pages):
            result = RUNTIME.handle_research(["--sources", "2", "test query"], self.context)
        self.assertTrue(result["verified"])
        self.assertEqual(result["sourceCount"], 2)
        self.assertEqual(result["provenance"]["robotsStandard"], "RFC 9309")
        self.assertEqual(len(result["sources"][0]["excerptSha256"]), 64)
        self.assertEqual(result["citationHints"][0], "[One](https://one.test/page)")

    def test_commands_and_inherited_contract_are_installed(self):
        self.assertIs(RUNTIME.HANDLERS["codex-identity"], RUNTIME.handle_identity)
        self.assertIs(RUNTIME.HANDLERS["codex-research"], RUNTIME.handle_research)
        self.assertIs(RUNTIME.HANDLERS["codex-web"], RUNTIME.handle_web)
        for name in ("codex-identity", "codex-research", "codex-web"):
            path = PROJECT_ROOT / "bin" / name
            self.assertTrue(path.is_symlink())
            self.assertEqual(path.resolve(), RUNTIME_PATH.resolve())
        canonical = (PROJECT_ROOT / "capabilities" / "NVIDIA_AGENT_CONTRACT.md").read_text()
        self.assertEqual(canonical, (PROJECT_ROOT / "workspace" / "AGENTS.md").read_text())
        deployed_contract = PROJECT_ROOT / "runtime" / "home" / "AGENTS.md"
        contract_path = deployed_contract if deployed_contract.exists() else PROJECT_ROOT / "runtime-template" / "home" / "AGENTS.md"
        self.assertEqual(canonical, contract_path.read_text())
        self.assertIn("Default Guidance Parity", canonical)
        self.assertIn("Except for the live-checklist continuity behavior below", canonical)
        self.assertIn("call the real `update_plan` tool before other task tools", canonical)
        self.assertNotIn("WEB RESEARCH GATE", canonical)
        self.assertNotIn("LIVE PROGRESS CONTRACT", canonical)
        deployed_config = PROJECT_ROOT / "runtime" / ".codex" / "config.toml"
        config = (deployed_config if deployed_config.exists() else PROJECT_ROOT / "runtime-template" / ".codex" / "config.toml").read_text()
        template = (PROJECT_ROOT / "runtime-template" / ".codex" / "config.toml").read_text()
        self.assertIn('developer_instructions = """', config)
        self.assertIn("separate NVIDIA runtime", config)
        self.assertIn("separate NVIDIA runtime", template)
        self.assertIn("without adding NVIDIA-project-specific refusal categories", config)
        self.assertNotIn("For every actionable task", config)
        self.assertIn("model_context_window = 1000000", config)
        self.assertIn("model_auto_compact_token_limit = 900000", config)
        self.assertIn("model_context_window = 1000000", template)
        self.assertIn("model_auto_compact_token_limit = 900000", template)

    def test_android_release_identity_is_isolated_and_current(self):
        manifest = (PROJECT_ROOT / "AndroidManifest.xml").read_text()
        build_script = (PROJECT_ROOT / "build-nvidia-autonomy.sh").read_text()
        verifier = (PROJECT_ROOT / "verify-nvidia-isolated.sh").read_text()
        self.assertIn('package="com.michaelovsky.codexnvidia.isolated"', manifest)
        self.assertIn('android:versionCode="30"', manifest)
        self.assertIn('android:versionName="4.14.0"', manifest)
        self.assertIn('VERSION_CODE="30"', build_script)
        self.assertIn('VERSION_NAME="4.14.0"', build_script)
        self.assertIn('NVIDIA_PACKAGE="com.michaelovsky.codexnvidia.isolated"', verifier)
        self.assertIn('VERSION_CODE="30"', verifier)
        self.assertIn('VERSION_NAME="4.14.0"', verifier)
        self.assertIn('MichNvidiaAndroid-$VERSION_NAME.apk', verifier)
        self.assertNotIn('package="com.michaelovsky.codexapplauncher"', manifest)

    def test_identity_is_verified_from_isolated_config(self):
        result = RUNTIME.handle_identity([], self.context)
        self.assertTrue(result["verified"])
        self.assertEqual(result["provider"], "NVIDIA")
        self.assertEqual(result["model"], "nvidia/nemotron-3-ultra-550b-a55b")
        self.assertEqual(
            result["identityStatement"], "NVIDIA — nvidia/nemotron-3-ultra-550b-a55b"
        )

    def test_public_result_envelope_carries_runtime_identity(self):
        started = RUNTIME.utc_now()
        result = RUNTIME.enrich_result_envelope(
            RUNTIME.command_result(value="ok"), "codex-test", started, started, 0
        )
        self.assertEqual(result["runtimeIdentity"]["provider"], "NVIDIA")
        self.assertEqual(
            result["runtimeIdentity"]["model"], "nvidia/nemotron-3-ultra-550b-a55b"
        )

    def test_windows_gateway_retries_and_verifies_status_markers(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return json.dumps({
                    "ok": True,
                    "gateway": "CODEX_WINDOWS_AUTONOMY_GATEWAY_READY",
                    "companion": "CODEX_PC_BRIDGE_READY",
                    "port": 18767,
                }).encode()

        config = {"host": "100.64.0.1", "port": 18767}
        with mock.patch.object(RUNTIME, "load_json", return_value=config), \
             mock.patch.object(RUNTIME, "vault_request", return_value={"value": "test-secret"}), \
             mock.patch.object(RUNTIME.urllib.request, "urlopen", side_effect=[urllib.error.URLError("temporary"), FakeResponse()]), \
             mock.patch.object(RUNTIME.time, "sleep", return_value=None):
            result = RUNTIME.handle_win(['{"action":"status"}', "--retries", "2"], self.context)
        self.assertTrue(result["verified"])
        self.assertTrue(result["transportVerified"])
        self.assertEqual(result["gatewayAttempts"], 2)

    def test_windows_gateway_retries_concurrent_log_lock_response(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return b'{"ok":true,"gateway":"CODEX_WINDOWS_AUTONOMY_GATEWAY_READY","companion":"CODEX_PC_BRIDGE_READY","port":18767}'

        locked = urllib.error.HTTPError(
            "http://100.64.0.1:18767/", 400, "locked", {}, None
        )
        locked.read = lambda: b'{"error":"bridge.log is being used by another process"}'
        with mock.patch.object(RUNTIME, "load_json", return_value={"host": "100.64.0.1", "port": 18767}), \
             mock.patch.object(RUNTIME, "vault_request", return_value={"value": "test-secret"}), \
             mock.patch.object(RUNTIME.urllib.request, "urlopen", side_effect=[locked, FakeResponse()]), \
             mock.patch.object(RUNTIME.time, "sleep", return_value=None):
            result = RUNTIME.handle_win(['{"action":"status"}', "--retries", "2"], self.context)
        locked.close()
        self.assertTrue(result["verified"])
        self.assertEqual(result["gatewayAttempts"], 2)

    def test_adaptive_recall_is_isolated_and_returns_ranked_lessons(self):
        command = PROJECT_ROOT / "bin" / "codex-recall"
        with tempfile.TemporaryDirectory() as temporary:
            memory = pathlib.Path(temporary) / "memory"
            memory.mkdir()
            (memory / "lessons.md").write_text(
                "- Verify the Android package identity after every install.\n"
                "- Preserve isolated runtime state during package updates.\n"
            )
            env = {"CODEX_RUNTIME_ROOT": temporary}
            run = subprocess.run([str(command), "Android", "package", "install"], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertTrue(result["ok"])
        self.assertGreater(result["lessonCount"], 0)
        self.assertTrue(result["matches"])

    def test_isolated_windows_gateway_config_contains_no_credentials(self):
        config_path = PROJECT_ROOT / "runtime" / ".codex" / "vault" / "windows-gateway.json"
        if config_path.exists():
            config = json.loads(config_path.read_text())
            self.assertEqual(config["transport"], "tailscale")
            self.assertFalse({"secret", "token", "password", "privateKey"} & set(config))
        else:
            ignore = (PROJECT_ROOT / ".gitignore").read_text()
            self.assertIn("/runtime/", ignore)
            self.assertFalse(any(PROJECT_ROOT.glob("**/windows-gateway.json")))


if __name__ == "__main__":
    unittest.main()
