import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest import mock


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
RUNTIME_PATH = PROJECT_ROOT / "bin" / "codex_runtime.py"
VENDOR_CLI = PROJECT_ROOT / "vendor" / "codexapp-native-npm" / "node_modules" / "codexapp" / "dist-cli" / "index.js"
SPEC = importlib.util.spec_from_file_location("nvidia_codex_runtime_gallery", RUNTIME_PATH)
RUNTIME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNTIME)


def sample_item(**updates):
    value = {
        "id": "101",
        "collection": "images",
        "contentUri": "content://media/external/images/media/101",
        "displayName": "Screenshot_Example.jpg",
        "mimeType": "image/jpeg",
        "width": 1080,
        "height": 2400,
        "durationMs": None,
        "sizeBytes": 1000,
        "takenAt": "2026-07-20T01:00:00Z",
        "addedAt": "2026-07-20T01:00:00Z",
        "modifiedAt": "2026-07-20T01:00:00Z",
        "relativePath": "Pictures/Screenshots/",
        "path": "/storage/emulated/0/Pictures/Screenshots/Screenshot_Example.jpg",
        "readable": True,
    }
    value.update(updates)
    return value


class GalleryCommandTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "root": pathlib.Path("/tmp/nvidia-gallery-test"),
            "env": {},
            "test_mode": True,
        }

    def test_content_rows_parse_commas_without_losing_columns(self):
        text = (
            "Row: 0 _id=42, _display_name=Holiday, final.jpg, mime_type=image/jpeg, "
            "width=1080, height=720, _size=99, relative_path=DCIM/Camera/, "
            "_data=/storage/emulated/0/DCIM/Camera/Holiday, final.jpg\n"
        )
        rows = RUNTIME.parse_content_query_rows(text)
        self.assertEqual(rows[0]["_id"], "42")
        self.assertEqual(rows[0]["_display_name"], "Holiday, final.jpg")
        self.assertEqual(rows[0]["_data"], "/storage/emulated/0/DCIM/Camera/Holiday, final.jpg")

    def test_media_row_normalizes_types_and_content_uri(self):
        row = {
            "_id": "7",
            "_display_name": "x.jpg",
            "mime_type": "image/jpeg",
            "width": "12",
            "height": "34",
            "_size": "56",
            "date_taken": "1752973200000",
            "_data": "/not/present/x.jpg",
        }
        item = RUNTIME.normalize_android_media_row(row, "images")
        self.assertEqual(item["contentUri"], "content://media/external/images/media/7")
        self.assertEqual(item["width"], 12)
        self.assertEqual(item["sizeBytes"], 56)
        self.assertTrue(item["takenAt"].endswith("Z"))

    def test_filter_supports_search_dates_dimensions_and_screenshot_folder(self):
        items = [
            sample_item(),
            sample_item(
                id="102",
                displayName="camera.jpg",
                relativePath="DCIM/Camera/",
                path="/storage/emulated/0/DCIM/Camera/camera.jpg",
                width=640,
                takenAt="2025-01-01T00:00:00Z",
            ),
        ]
        filtered = RUNTIME.filter_android_media(
            items,
            "screenshots",
            {"after": "2026-01-01", "min-width": "1000"},
        )
        self.assertEqual([item["id"] for item in filtered], ["101"])

    def test_camera_filter_matches_camera_relative_path(self):
        items = [sample_item(), sample_item(id="102", relativePath="DCIM/Camera/", path="/storage/emulated/0/DCIM/Camera/a.jpg")]
        filtered = RUNTIME.filter_android_media(items, "camera", {}, query="")
        self.assertEqual([item["id"] for item in filtered], ["102"])

    def test_permission_denial_is_specific_not_global_isolation_claim(self):
        denied = RUNTIME.command_result(
            backend="shizuku",
            stdout="Permission Denial: opening provider media",
            stderr="",
        )
        with mock.patch.object(RUNTIME, "run_privileged", return_value=denied):
            with self.assertRaises(RUNTIME.CommandFailure) as raised:
                RUNTIME.query_android_media("images", {**self.context, "test_mode": False})
        self.assertEqual(raised.exception.details["errorCode"], "android_media_permission_denied")
        self.assertEqual(raised.exception.details["backend"], "shizuku")

    def test_unsupported_content_syntax_is_not_mistaken_for_empty_gallery(self):
        failed = RUNTIME.command_result(
            backend="shizuku",
            stdout="usage: adb shell content [subcommand] [options]",
            stderr="[ERROR] Unsupported argument: --limit",
        )
        with mock.patch.object(RUNTIME, "run_privileged", return_value=failed):
            with self.assertRaises(RUNTIME.CommandFailure) as raised:
                RUNTIME.query_android_media("images", {**self.context, "test_mode": False})
        self.assertEqual(raised.exception.details["errorCode"], "android_media_query_failed")

    def test_empty_media_store_is_still_a_verified_capability(self):
        with mock.patch.object(RUNTIME, "load_android_media", return_value=([], {"images": "shizuku", "videos": "shizuku", "audio": "shizuku"})):
            result = RUNTIME.handle_gallery(["capabilities"], self.context)
        self.assertTrue(result["verified"])
        self.assertEqual(result["total"], 0)

    def test_pagination_is_deterministic_and_reports_next_offset(self):
        items = [sample_item(id=str(index), takenAt=f"2026-07-20T01:{index:02d}:00Z") for index in range(5)]
        with mock.patch.object(RUNTIME, "load_android_media", return_value=(items, {"images": "test"})):
            result = RUNTIME.handle_gallery(["list", "images", "--offset", "1", "--limit", "2"], self.context)
        self.assertEqual(result["returned"], 2)
        self.assertTrue(result["hasMore"])
        self.assertEqual(result["nextOffset"], 3)
        self.assertEqual([item["id"] for item in result["items"]], ["3", "2"])

    def test_export_contains_every_match_and_hash_readback(self):
        items = [sample_item(id=str(index)) for index in range(3)]
        with tempfile.TemporaryDirectory() as temp_dir:
            destination = pathlib.Path(temp_dir) / "manifest.json"
            with mock.patch.object(RUNTIME, "load_android_media", return_value=(items, {"images": "test"})):
                result = RUNTIME.handle_gallery(["list", "images", "--limit", "1", "--export", str(destination)], self.context)
            self.assertEqual(result["returned"], 1)
            self.assertEqual(result["export"]["items"], 3)
            self.assertEqual(len(json.loads(destination.read_text())), 3)
            self.assertEqual(result["export"]["sha256"], RUNTIME.sha256_file(destination))

    def test_duplicate_groups_require_matching_sha256(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            first = root / "first.jpg"
            second = root / "second.jpg"
            third = root / "third.jpg"
            first.write_bytes(b"same")
            second.write_bytes(b"same")
            third.write_bytes(b"diff")
            items = [
                sample_item(id="1", path=str(first), sizeBytes=4, readable=True),
                sample_item(id="2", path=str(second), sizeBytes=4, readable=True),
                sample_item(id="3", path=str(third), sizeBytes=4, readable=True),
            ]
            groups, hashed, truncated = RUNTIME.exact_media_duplicates(items)
        self.assertEqual(hashed, 3)
        self.assertFalse(truncated)
        self.assertEqual(len(groups), 1)
        self.assertEqual({item["id"] for item in groups[0]["items"]}, {"1", "2"})

    def test_local_media_request_routes_to_gallery_before_web_search(self):
        result = RUNTIME.handle_route("find all images in my gallery".split(), self.context)
        self.assertEqual(result["command"], "codex-gallery")
        self.assertGreater(result["confidence"], 0.9)

    def test_android_capability_report_exposes_local_data_surfaces(self):
        privileged = RUNTIME.command_result(backend="test", stdout="package:/test/base.apk")
        with mock.patch.object(RUNTIME, "run_privileged", return_value=privileged):
            result = RUNTIME.handle_android(["capabilities"], self.context)
        self.assertEqual(result["galleryProbe"], "codex-gallery capabilities")
        self.assertIn("galleryMediaStore", result["localDataSurfaces"])
        self.assertIn("contacts", result["localDataSurfaces"])
        self.assertIn("pairedWindows", result["localDataSurfaces"])


class GalleryPackagingTests(unittest.TestCase):
    def test_skill_and_runtime_guidance_require_real_probe_before_denial(self):
        skill = (PROJECT_ROOT / "skills" / "android-local-device" / "SKILL.md").read_text()
        contract = (PROJECT_ROOT / "capabilities" / "NVIDIA_AGENT_CONTRACT.md").read_text()
        template = (PROJECT_ROOT / "runtime-template" / ".codex" / "config.toml").read_text()
        self.assertIn("codex-gallery capabilities", skill)
        self.assertIn("codex-gallery capabilities", contract)
        self.assertIn("codex-gallery capabilities", template)
        self.assertNotIn("isolated from Android apps and personal data", skill)

    def test_skill_sync_is_project_owned_and_has_no_cross_app_write(self):
        sync = (PROJECT_ROOT / "sync-capabilities.sh").read_text()
        self.assertIn('PROJECT_SKILLS="$PROJECT_ROOT/skills"', sync)
        self.assertIn('DEST_SKILLS="$PROJECT_ROOT/runtime/.codex/skills"', sync)
        self.assertNotIn("com.michaelovsky.codexapplauncher", sync)

    @unittest.skipUnless(VENDOR_CLI.exists(), "run bootstrap-runtime.sh or npm ci to restore vendored node_modules")
    def test_launcher_uses_pid_owner_wait_and_strict_port(self):
        launcher = (PROJECT_ROOT / "nvidia-isolated-start.sh").read_text()
        vendor = VENDOR_CLI.read_text()
        self.assertIn('GUI_PID_FILE="$SUPERVISOR_DIR/codex-web.pid"', launcher)
        self.assertIn("gui_pid_is_expected", launcher)
        self.assertIn('"method":"thread/list"', launcher)
        self.assertIn("stop_expected_gui_group", launcher)
        self.assertIn('[ "$gui_pgid" = "$gui_pid" ]', launcher)
        self.assertIn("wait_for_gui 45", launcher)
        self.assertIn('CODEXAPP_STRICT_PORT="1"', launcher)
        self.assertIn('process.env.CODEXAPP_STRICT_PORT !== "1"', vendor)

    @unittest.skipUnless(VENDOR_CLI.exists(), "run bootstrap-runtime.sh or npm ci to restore vendored node_modules")
    def test_bulk_session_deletion_is_confirmed_transactional_and_verified(self):
        vendor = VENDOR_CLI.read_text()
        self.assertIn('DELETE_ALL_SESSIONS_CONFIRMATION = "DELETE ALL SESSIONS"', vendor)
        self.assertIn('url.pathname === "/codex-api/threads/delete-all"', vendor)
        self.assertIn("Finish active work before deleting sessions", vendor)
        self.assertIn("restoreSessionPurge", vendor)
        self.assertIn("Thread deletion verification failed", vendor)
        self.assertIn('await options.appServer.rpc("thread/delete"', vendor)
        self.assertIn('"project directories and files"', vendor)

    @unittest.skipUnless(VENDOR_CLI.exists(), "run bootstrap-runtime.sh or npm ci to restore vendored node_modules")
    def test_custom_proxy_catalog_and_response_routes_are_compiled_and_loopback_only(self):
        vendor = VENDOR_CLI.read_text()
        self.assertIn('url.pathname === "/codex-api/custom-proxy/v1/responses"', vendor)
        self.assertIn('url.pathname === "/codex-api/custom-proxy/v1/models"', vendor)
        self.assertIn("handleCustomEndpointModelsRequest", vendor)
        self.assertGreaterEqual(
            vendor.count('Custom endpoint proxy is only available from localhost'),
            2,
        )

    def test_gallery_command_is_packaged_and_read_only(self):
        runtime = RUNTIME_PATH.read_text()
        wrapper = PROJECT_ROOT / "bin" / "codex-gallery"
        self.assertTrue(wrapper.exists())
        self.assertIn('"codex-gallery": handle_gallery', runtime)
        self.assertNotIn("content delete", runtime[runtime.index("ANDROID_MEDIA_COLLECTIONS"):runtime.index("def handle_media")])

    def test_browser_fallback_never_routes_into_original_gui(self):
        runtime = RUNTIME_PATH.read_text()
        self.assertNotIn("localhost:5900", runtime)
        self.assertIn("localhost:5901", runtime)
        self.assertIn("nvidia-isolated-app/workspace", runtime)


if __name__ == "__main__":
    unittest.main()
