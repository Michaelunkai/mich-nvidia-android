import pathlib
import subprocess
import unittest
import xml.etree.ElementTree as ET


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
PROGRESS_SOURCE = PROJECT_ROOT / "web" / "nvidia-autonomy-progress.js"
PROGRESS_DIST = (
    PROJECT_ROOT
    / "vendor"
    / "codexapp-native-npm"
    / "node_modules"
    / "codexapp"
    / "dist"
    / "nvidia-autonomy-progress.js"
)
INDEX_HTML = PROGRESS_DIST.parent / "index.html"
MAIN_ACTIVITY = (
    PROJECT_ROOT
    / "src"
    / "com"
    / "michaelovsky"
    / "codexnvidia"
    / "isolated"
    / "MainActivity.java"
)
COMPLETION_CHIME = MAIN_ACTIVITY.parent / "CompletionChime.java"
RUNTIME_SERVICE = MAIN_ACTIVITY.parent / "NvidiaRuntimeService.java"
BOOT_RECEIVER = MAIN_ACTIVITY.parent / "BootReceiver.java"


class ProgressNotificationTests(unittest.TestCase):
    def test_progress_is_singleton_and_never_fabricates_a_prompt_derived_plan(self):
        source = PROGRESS_SOURCE.read_text()
        self.assertIn("window.__NVIDIA_AUTONOMY_PROGRESS_LOADING__", source)
        self.assertIn('document.querySelectorAll(`[id="${PANEL_ID}"]`)', source)
        self.assertIn("candidate.parentNode.removeChild(candidate)", source)
        self.assertIn("createBaselinePlan(request)", source)
        baseline = source[source.index("function createBaselinePlan"):source.index("function planStepByKey")]
        self.assertIn("state.planSteps = [];", baseline)
        self.assertIn("state.planIsBaseline = false;", baseline)
        self.assertNotIn("generatedPlanLabels", baseline)
        render = source[source.index("function render()") : source.index("function upsertActivityStep")]
        self.assertIn('panel.innerHTML = ""', render)
        self.assertNotIn('<span>Plan</span>', render)
        self.assertNotIn("NVIDIA WORKING", source)
        self.assertNotIn("NVIDIA working", source)
        self.assertNotIn("formatElapsed", source)
        self.assertNotIn('class="na-time"', source)
        self.assertIn('NativeFetch("http://127.0.0.1:18769/v1/request-progress"', source)

    def test_4_4_effort_selection_is_captured_per_turn(self):
        source = PROGRESS_SOURCE.read_text()
        self.assertIn("rpcRequest.params && rpcRequest.params.effort", source)
        self.assertIn("setToolbarStatus(`Effort: ${state.selectedEffort}`)", source)

    def test_progress_asset_is_valid_and_deployed_before_main_bundle(self):
        source = PROGRESS_SOURCE.read_text()
        if PROGRESS_DIST.exists() and INDEX_HTML.exists():
            deployed = PROGRESS_DIST.read_text()
            index = INDEX_HTML.read_text()
            self.assertEqual(source, deployed)
            self.assertLess(
                index.index('<script src="/nvidia-autonomy-progress.js?v=3.13.0"></script>'),
                index.index('<script type="module"'),
            )
        else:
            sync = (PROJECT_ROOT / "sync-nvidia-web.sh").read_text()
            self.assertIn('SOURCE="$PROJECT_ROOT/web/nvidia-autonomy-progress.js"', sync)
            self.assertIn('TARGET="$DIST_ROOT/nvidia-autonomy-progress.js"', sync)
            self.assertIn('SCRIPT_TAG=\'<script src="/nvidia-autonomy-progress.js?v=3.13.0"></script>\'', sync)
            self.assertIn('cmp -s "$SOURCE" "$TARGET"', sync)
        check = subprocess.run(
            ["node", "--check", str(PROGRESS_SOURCE)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_progress_renderer_uses_events_and_never_displays_raw_reasoning(self):
        source = PROGRESS_SOURCE.read_text()
        for event in (
            '"turn/started"',
            '"item/started"',
            '"turn/plan/updated"',
            '"turn/completed"',
        ):
            self.assertIn(event, source)
        self.assertIn("humanizeCommand", source)
        self.assertIn("Searching online and comparing current sources", source)
        self.assertIn("Building and signing the Android release", source)
        self.assertNotIn("reasoningText", source)
        self.assertNotIn("params.delta", source)
        self.assertIn('VERSION = "3.13.0"', source)
        self.assertIn('const API_VERSION = 10', source)
        self.assertIn('matchBaselineStep(key, label, status)', source)
        self.assertIn('const USER_PROGRESS_INTERVAL_MS = 90000', source)
        self.assertNotIn("suppressMalformedOutput", source)
        self.assertNotIn("nvidia-malformed-tool-output", source)

    def test_native_progress_uses_human_actions_verified_cadence_and_plan_reconciliation(self):
        desktop_state = (
            PROJECT_ROOT
            / "vendor"
            / "nvidia-frontier-src"
            / "src"
            / "composables"
            / "useDesktopState.ts"
        ).read_text()
        conversation = (
            PROJECT_ROOT
            / "vendor"
            / "nvidia-frontier-src"
            / "src"
            / "components"
            / "content"
            / "ThreadConversation.vue"
        ).read_text()
        self.assertIn("humanizeCommandActivity", desktop_state)
        self.assertIn("Checking the paired Windows PC connection", desktop_state)
        self.assertIn("reconcileCommandWithLivePlan", desktop_state)
        self.assertIn("completeCurrentTurnActivity", desktop_state)
        self.assertIn(">NOW<", conversation)
        self.assertIn("function progressStatusSentence", conversation)
        self.assertIn("ageMs < 90_000", conversation)
        self.assertIn("Last verified action", conversation)
        self.assertIn("michnvidiaandroid:provider-progress", desktop_state)
        self.assertIn("NVIDIA is processing the request", desktop_state)
        self.assertIn("no first response token has arrived yet", desktop_state)
        self.assertIn("compactPlanStepText", desktop_state)
        self.assertIn("NVIDIA accepted the task", desktop_state)
        self.assertNotIn('class="turn-progress-current"', conversation)
        self.assertNotIn('class="turn-progress-footer"', conversation)
        self.assertIn("liveOverlay.activityLabel", conversation)
        self.assertIn("isInternalNvidiaContinuationMessage", conversation)
        self.assertIn("[NVIDIA internal continuation]", conversation)

    def test_safe_archive_projects_recovery_and_effort_are_wired(self):
        source = PROGRESS_SOURCE.read_text()
        self.assertIn('rpc("thread/list"', source)
        self.assertIn('rpc("thread/archive"', source)
        self.assertNotIn('rpc("thread/delete"', source)
        self.assertIn("threadIsActive", source)
        self.assertIn("Force-clean idle threads", source)
        self.assertIn('"inprogress", "in_progress", "running", "pending"', source)
        self.assertNotIn("Archive ${candidates.length} non-running thread", source)
        self.assertIn("createIfMissing: false", source)
        self.assertIn('/data/data/com.termux/files/home/', source)
        self.assertIn("Remove ${path} from the project list", source)
        self.assertNotIn("scheduleRecovery", source)
        self.assertNotIn('rpc("turn/start"', source)
        self.assertIn("scheduleReconciliation", source)
        self.assertIn("reconcileThreadState", source)
        self.assertIn("pauseForTransientRecovery", source)
        self.assertIn("Temporary interruption · verifying recovery", source)
        self.assertIn('rpc("thread/read"', source)
        self.assertIn('NativeFetch("/codex-api/threads/delete-all"', source)
        self.assertIn("Clean sessions and threads", source)
        self.assertIn("Projects, project files, plugins, skills, accounts, settings, models, memories, and project automations stay intact", source)
        self.assertIn("DELETE ALL SESSIONS", source)
        self.assertIn("RECONCILE_TIMEOUT_MS", source)
        self.assertIn("state.selectedEffort", source)
        self.assertIn("resynchronizeWorkspace", source)
        self.assertNotIn("window.location.reload", source)

    def test_refresh_reconnect_and_human_readable_errors_are_wired(self):
        activity = MAIN_ACTIVITY.read_text()
        service = RUNTIME_SERVICE.read_text()
        progress = PROGRESS_SOURCE.read_text()
        launcher = (PROJECT_ROOT / "nvidia-isolated-start.sh").read_text()
        self.assertIn('@JavascriptInterface public void refreshGui()', activity)
        self.assertIn('refreshGuiNow()', activity)
        self.assertNotIn('recoverGui("Refreshing NVIDIA workspace")', activity)
        self.assertIn("onReceivedError", activity)
        self.assertIn("isRecoverableMainFrameError", activity)
        self.assertNotIn("WebViewClient.ERROR_UNKNOWN", activity)
        self.assertIn("onReceivedHttpError", activity)
        self.assertIn("onRenderProcessGone", activity)
        self.assertIn("EXTRA_FORCE_RUNTIME_START, true", activity)
        self.assertIn("↻ Refresh", progress)
        self.assertIn("isLiveEventSocket", progress)
        self.assertIn('pathname === "/codex-api/ws"', progress)
        self.assertNotIn("schedulePageReconnect", progress)
        self.assertIn("friendlyProviderError", progress)
        self.assertIn("humanizeProviderErrors", progress)
        self.assertIn("Live progress is delayed — reconnecting and checking the turn", progress)
        self.assertIn("softRefresh", progress)
        self.assertIn("detail.handled = true", progress)
        self.assertIn('if (document.readyState === "loading")', progress)
        self.assertIn("else initializeDocument();", progress)
        self.assertIn("healthExecutor", service)
        self.assertIn("completionExecutor", service)
        self.assertIn('flock -n 9', launcher)
        self.assertEqual(launcher.count('9>&-'), 3)
        self.assertIn("nvidia-proxy-source.sha256", launcher)

    def test_native_progress_handshake_and_soft_refresh_preserve_the_current_route_first(self):
        activity = MAIN_ACTIVITY.read_text()
        self.assertIn('NATIVE_RELEASE = "4.14.0"', activity)
        self.assertIn('PROGRESS_RELEASE = "3.13.0"', activity)
        self.assertIn("__nvidia_progress", activity)
        self.assertIn('PROGRESS_ASSET_PATH = "/nvidia-autonomy-progress.js"', activity)
        self.assertIn('PROGRESS_HANDSHAKE_EVENT = "michnvidiaandroid:progress-handshake"', activity)
        self.assertIn('SOFT_REFRESH_EVENT = "michnvidiaandroid:soft-refresh"', activity)
        self.assertIn('ensureProgressAssetInjected(view, "page-finished")', activity)
        self.assertIn('ensureProgressAssetInjected(webView, "resume")', activity)
        self.assertIn("asset.src='", activity)
        self.assertIn("?native=", activity)
        self.assertIn("typeof api.softRefresh==='function'", activity)
        self.assertIn("detail.handled===true", activity)
        self.assertIn("webView.loadUrl(route != null && route.startsWith(WEB_URL) ? route : WEB_URL)", activity)

    def test_webview_privileged_bridges_are_scoped_to_the_loopback_gui(self):
        activity = MAIN_ACTIVITY.read_text()
        self.assertIn("shouldOverrideUrlLoading", activity)
        self.assertIn("routeNavigation(destination", activity)
        self.assertIn("isTrustedGuiUri(request.getOrigin())", activity)
        self.assertIn('"127.0.0.1".equals(uri.getHost())', activity)
        self.assertIn("uri.getPort() == 5901", activity)
        self.assertIn("Intent.CATEGORY_BROWSABLE", activity)

    def test_visible_native_brand_and_release_are_michnvidiaandroid(self):
        strings = (PROJECT_ROOT / "res" / "values" / "strings.xml").read_text()
        manifest = (PROJECT_ROOT / "AndroidManifest.xml").read_text()
        service = RUNTIME_SERVICE.read_text()
        build = (PROJECT_ROOT / "build-nvidia-autonomy.sh").read_text()
        self.assertIn("MichNvidiaAndroid", strings)
        self.assertIn('android:versionCode="30"', manifest)
        self.assertIn('android:versionName="4.14.0"', manifest)
        self.assertIn("MichNvidiaAndroid runtime", service)
        self.assertIn('.setContentTitle("MichNvidiaAndroid")', service)
        self.assertIn('VERSION_CODE="30"', build)
        self.assertIn('VERSION_NAME="4.14.0"', build)
        self.assertIn('ARTIFACT="MichNvidiaAndroid-$VERSION_NAME.apk"', build)
        self.assertIn('EXPECTED_PACKAGE="com.michaelovsky.codexnvidia.isolated"', build)

    def test_compaction_is_hidden_and_recovers_without_false_completion(self):
        progress = PROGRESS_SOURCE.read_text()
        template = (PROJECT_ROOT / "runtime-template" / ".codex" / "config.toml").read_text()
        self.assertIn("NVIDIA_INTERNAL_CONTEXT_CHECKPOINT", template)
        self.assertIn("internalCompactionText", progress)
        self.assertIn('.conversation-item[data-role="assistant"]', progress)
        self.assertIn('method === "thread/compacted"', progress)
        self.assertIn('type === "contextcompaction"', progress)
        self.assertIn("awaitCompactionContinuation", progress)
        completed = progress[progress.index('if (method === "turn/completed")'):progress.index('if (method === "turn/failed"')]
        self.assertIn("state.compactionPending", completed)
        self.assertIn("awaitCompactionContinuation", completed)

    def test_native_plan_owns_display_only_while_its_visible_heading_is_present(self):
        progress = PROGRESS_SOURCE.read_text()
        render = progress[progress.index("function render()") : progress.index("function upsertActivityStep")]
        self.assertIn('panel.classList.add("na-hidden")', render)
        self.assertIn('panel.innerHTML = ""', render)
        self.assertNotIn('nativePlanOwnsDisplay', render)
        self.assertIn('if (nativeProgressSurfaceChanged) syncInjectedPanelVisibility();', progress)
        self.assertIn('recoverActiveProgressFromDom()', progress)
        self.assertIn('root.nodeType === Node.TEXT_NODE && root.parentElement', progress)
        self.assertIn('na-empty-command-heading', progress)

    def test_native_settings_cleanup_and_manual_stop_marker_are_release_owned(self):
        source_app = PROJECT_ROOT / "vendor" / "nvidia-frontier-src" / "src" / "App.vue"
        source_gateway = PROJECT_ROOT / "vendor" / "nvidia-frontier-src" / "src" / "api" / "codexGateway.ts"
        source_bridge = PROJECT_ROOT / "vendor" / "nvidia-frontier-src" / "src" / "server" / "codexAppServerBridge.ts"
        compiled_bridge = PROJECT_ROOT / "vendor" / "codexapp-native-npm" / "node_modules" / "codexapp" / "dist-cli" / "index.js"
        app = source_app.read_text()
        gateway = source_gateway.read_text()
        bridge = source_bridge.read_text()
        compiled = compiled_bridge.read_text()
        self.assertIn("Delete all sessions and threads", app)
        self.assertIn("deleteAllSessionsAndThreads(deleteSessionsConfirmation.value)", app)
        self.assertIn("/codex-api/threads/delete-all", gateway)
        self.assertIn("/codex-api/threads/delete-all", bridge)
        self.assertIn("/codex-api/nvidia/manual-stop", bridge)
        self.assertIn("manual-stops.jsonl", bridge)
        self.assertIn("/codex-api/nvidia/manual-stop", compiled)
        self.assertIn("manual-stops.jsonl", compiled)
        dist_root = compiled_bridge.parents[1] / "dist"
        bundles = list((dist_root / "assets").glob("*.js"))
        self.assertTrue(bundles)
        self.assertTrue(any("Delete all sessions and threads" in path.read_text(errors="ignore") for path in bundles))

    def test_supervisor_starts_only_after_gui_readiness(self):
        launcher = (PROJECT_ROOT / "nvidia-isolated-start.sh").read_text()
        readiness = launcher.rindex("if ! wait_for_gui 45; then")
        supervisor = launcher.rindex('"$SUPERVISOR_SOURCE" >>')
        self.assertGreater(supervisor, readiness)

    def test_supervisor_source_generation_is_replaced_before_launch(self):
        launcher = (PROJECT_ROOT / "nvidia-isolated-start.sh").read_text()
        self.assertIn('SUPERVISOR_HASH_FILE=', launcher)
        self.assertIn('supervisor_source_hash=$(sha256sum "$SUPERVISOR_SOURCE"', launcher)
        self.assertLess(launcher.index('kill "${process##*/}"'), launcher.rindex('"$SUPERVISOR_SOURCE" >>'))

    def test_boot_and_user_unlock_restore_the_sticky_foreground_runtime(self):
        manifest = (PROJECT_ROOT / "AndroidManifest.xml").read_text()
        receiver = (PROJECT_ROOT / "src" / "com" / "michaelovsky" / "codexnvidia" / "isolated" / "BootReceiver.java").read_text()
        service = (PROJECT_ROOT / "src" / "com" / "michaelovsky" / "codexnvidia" / "isolated" / "NvidiaRuntimeService.java").read_text()
        self.assertIn("android.intent.action.BOOT_COMPLETED", manifest)
        self.assertIn("android.intent.action.USER_UNLOCKED", manifest)
        self.assertIn("Intent.ACTION_USER_UNLOCKED", receiver)
        self.assertIn("return START_STICKY", service)

    def test_synthetic_bottom_plan_is_never_rendered(self):
        source = (PROJECT_ROOT / "web" / "nvidia-autonomy-progress.js").read_text()
        render = source[source.index("function render()") : source.index("function upsertActivityStep")]
        self.assertIn('panel.innerHTML = ""', render)
        self.assertNotIn('class="na-plan"', render)

    def test_progress_v3_is_keyed_humanized_verified_and_behavior_tested(self):
        progress = PROGRESS_SOURCE.read_text()
        self.assertIn("state.planSteps = plan.map", progress)
        self.assertIn("itemEventKey(event)", progress)
        self.assertIn("const key = itemEventKey(event);", progress)
        self.assertIn("markActivityStep(key, status, label);", progress)
        self.assertIn("completeLivePlanStep(key, label, status);", progress)
        self.assertNotIn("completeActiveStep", progress)
        self.assertNotIn("state.steps", progress)
        for item_type in (
            "agentmessage",
            "collabagenttoolcall",
            "commandexecution",
            "contextcompaction",
            "dynamictoolcall",
            "enteredreviewmode",
            "exitedreviewmode",
            "filechange",
            "hookprompt",
            "imagegeneration",
            "imageview",
            "mcptoolcall",
            "plan",
            "reasoning",
            "sleep",
            "subagentactivity",
            "usermessage",
            "websearch",
        ):
            self.assertIn(f'type === "{item_type}"', progress)
        self.assertIn("QUIET_SIGNAL_MS", progress)
        self.assertIn("STALLED_SIGNAL_MS", progress)
        self.assertIn('new NativeEventSource("/codex-api/events")', progress)
        self.assertIn("discoverRouteActivity", progress)
        self.assertIn("READY_MARKER", progress)
        self.assertIn('michnvidiaandroid:progress-handshake', progress)
        behavior = subprocess.run(
            ["node", str(PROJECT_ROOT / "tests" / "nvidia_progress_state_test.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(behavior.returncode, 0, behavior.stderr)
        self.assertIn("nvidia progress state tests passed", behavior.stdout)

    def test_socket_recovery_and_stream_mutations_never_trigger_page_blink(self):
        activity = MAIN_ACTIVITY.read_text()
        progress = PROGRESS_SOURCE.read_text()
        socket_start = progress.index("function observeSocket")
        socket_end = progress.index("function installSocketTap")
        socket_logic = progress[socket_start:socket_end]
        self.assertIn("scheduleLiveSocketWarning", socket_logic)
        self.assertNotIn("location.reload", socket_logic)
        self.assertNotIn("animation:na-pulse", progress)
        self.assertIn('if (record.type === "characterData") {', progress)
        self.assertIn('humanizeProviderErrorTextNode(record.target)', progress)
        self.assertIn('hideInternalCompactionTextNode(record.target)', progress)
        self.assertIn('repairVisibleTextNode(record.target)', progress)
        self.assertIn('friendlyTransportText', progress)
        self.assertIn('visualViewport', progress)
        self.assertIn('na-keyboard-open', progress)
        self.assertIn("scheduleToolbarEnsure", progress)
        self.assertNotIn("window.location.reload", progress)
        self.assertNotIn("position:fixed; left:50%; top:92px", progress)
        self.assertIn("nativePlanVisible", progress)
        self.assertIn('panel.innerHTML = ""', progress)
        self.assertIn("na-empty-command-heading", progress)
        self.assertNotIn("NVIDIA WORKING", progress)
        self.assertNotIn('class="na-time"', progress)
        self.assertIn("__NVIDIA_AUTONOMY_PROGRESS_LOADING__", progress)
        self.assertIn("createBaselinePlan", progress)
        self.assertIn("advanceBaseline", progress)
        create_start = activity.index("@Override public void onCreate")
        create_end = activity.index("private void showStartingPage")
        create_logic = activity[create_start:create_end]
        self.assertIn("loadGuiWithWatchdog(WEB_URL)", create_logic)
        self.assertNotIn("webView.loadUrl(WEB_URL)", create_logic)
        self.assertNotIn("showStartingPage();", create_logic)
        self.assertNotIn("waitForRuntimeOnce();", create_logic)

    def test_runtime_notification_updates_are_silent_and_deduplicated(self):
        service = RUNTIME_SERVICE.read_text()
        self.assertIn("channel.setSound(null, null)", service)
        self.assertIn("channel.enableVibration(false)", service)
        self.assertIn("setOnlyAlertOnce(true)", service)
        self.assertIn("text.equals(lastNotificationText)", service)
        self.assertIn("runtimeStartQueued.compareAndSet(false, true)", service)
        self.assertIn("now - lastRuntimeDispatchAt < 5000L", service)

    def test_completion_signal_is_once_per_turn(self):
        source = PROGRESS_SOURCE.read_text()
        self.assertIn("const completedTurns = new Set()", source)
        self.assertIn("completedTurns.has(id)", source)
        self.assertIn("window.NvidiaAutonomy.missionComplete(id)", source)
        self.assertIn('"nvidia-autonomy:mission-complete"', source)

    def test_native_bridge_is_loopback_restricted_and_deduplicated(self):
        activity = MAIN_ACTIVITY.read_text()
        chime = COMPLETION_CHIME.read_text()
        self.assertIn('@JavascriptInterface public void missionComplete(String turnId)', activity)
        self.assertIn('addJavascriptInterface(new NvidiaAutonomyBridge(), "NvidiaAutonomy")', activity)
        self.assertIn('!currentUrl.startsWith(WEB_URL)', activity)
        self.assertIn('CompletionChime.signal(getApplicationContext(), normalized)', activity)
        self.assertIn('seen.contains(normalized)', chime)

    def test_completion_chime_is_exactly_three_seconds_and_custom(self):
        source = COMPLETION_CHIME.read_text()
        self.assertIn("CHIME_DURATION_MS = 3000", source)
        self.assertIn("CHIME_SAMPLE_RATE = 24000", source)
        self.assertIn("AudioAttributes.USAGE_NOTIFICATION_EVENT", source)
        self.assertIn("double[] frequencies = {392.00, 587.33, 783.99, 987.77, 1318.51}", source)
        self.assertIn("Executors.newSingleThreadExecutor", source)
        self.assertIn("CHIME_SAMPLE_RATE * CHIME_DURATION_MS / 1000", source)
        self.assertIn("MAX_REMEMBERED_TURNS = 256", source)
        self.assertIn("seen.contains(normalized)", source)
        self.assertIn('Log.i("NvidiaCompletionChime", "play-start " + turnId)', source)

    def test_ui_and_background_share_one_completion_deduplicator(self):
        activity = MAIN_ACTIVITY.read_text()
        service = RUNTIME_SERVICE.read_text()
        progress = PROGRESS_SOURCE.read_text()
        self.assertIn("CompletionChime.signal(getApplicationContext(), normalized)", activity)
        self.assertIn("CompletionChime.signal(getApplicationContext()", service)
        self.assertIn("checkCompletionEvents", service)
        self.assertIn("18769/completion-events?after=", service)
        self.assertIn("cursorWasInitialized || completedAtMs", service)
        self.assertIn("notifyCompletion(turnId)", progress)
        self.assertIn('method === "turn/interrupted"', progress)

    def test_boot_and_package_update_restore_only_the_watchdog(self):
        receiver = BOOT_RECEIVER.read_text()
        service = RUNTIME_SERVICE.read_text()
        manifest = (PROJECT_ROOT / "AndroidManifest.xml").read_text()
        self.assertIn("Intent.ACTION_BOOT_COMPLETED", receiver)
        self.assertIn("Intent.ACTION_MY_PACKAGE_REPLACED", receiver)
        self.assertIn("context.startForegroundService(watchdog)", receiver)
        self.assertNotIn("startActivity", receiver)
        self.assertIn("EXTRA_FORCE_RUNTIME_START", service)
        self.assertIn("startTermuxRuntime()", service)
        self.assertIn("android.permission.RECEIVE_BOOT_COMPLETED", manifest)
        self.assertIn('android:name=".BootReceiver"', manifest)
        self.assertIn('android.intent.action.BOOT_COMPLETED', manifest)
        self.assertIn('android.intent.action.MY_PACKAGE_REPLACED', manifest)

    def test_private_sticky_watchdog_never_opens_a_gui(self):
        service = RUNTIME_SERVICE.read_text()
        manifest = (PROJECT_ROOT / "AndroidManifest.xml").read_text()
        self.assertIn("START_STICKY", service)
        self.assertIn("startForeground(NOTIFICATION_ID", service)
        self.assertIn("18769/vault-health", service)
        self.assertIn("5901/codex-api/meta/methods", service)
        self.assertNotIn("5900/codex-api", service)
        self.assertNotIn("startActivity(", service)
        self.assertIn('android:exported="false"', manifest)
        self.assertIn('android:name=".NvidiaRuntimeService"', manifest)

    def test_all_icon_routes_use_the_new_project_mark(self):
        foreground = PROJECT_ROOT / "res" / "drawable" / "ic_nvidia_autonomy_foreground.xml"
        monochrome = PROJECT_ROOT / "res" / "drawable" / "ic_nvidia_autonomy_monochrome.xml"
        notification = PROJECT_ROOT / "res" / "drawable" / "ic_nvidia_isolated.xml"
        ET.parse(foreground)
        ET.parse(monochrome)
        ET.parse(notification)
        foreground_text = foreground.read_text()
        self.assertIn("M54,12L88,31L88,77L54,96L20,77L20,31z", foreground_text)
        self.assertIn("M36,72L36,51L45,62L54,51L63,62L72,51L72,72", foreground_text)
        self.assertIn("M41,35L34,25M67,35L74,25", foreground_text)
        self.assertGreaterEqual(foreground_text.count("<path"), 10)
        self.assertIn("M36,72L36,51L45,62L54,51L63,62L72,51L72,72", monochrome.read_text())
        notification_text = notification.read_text()
        self.assertIn('android:width="24dp"', notification_text)
        self.assertNotIn("M0,0h108v108h-108z", notification_text)
        self.assertIn("M33,73L33,44L45,59L54,44L63,59L75,44L75,73", notification_text)
        for relative in (
            "res/mipmap-anydpi-v26/ic_launcher.xml",
            "res/mipmap-anydpi-v26/ic_launcher_round.xml",
            "res/mipmap-anydpi-v33/ic_launcher.xml",
            "res/mipmap-anydpi-v33/ic_launcher_round.xml",
            "res/mipmap-anydpi/ic_launcher.xml",
            "res/mipmap-anydpi/ic_launcher_round.xml",
        ):
            path = PROJECT_ROOT / relative
            ET.parse(path)
            self.assertIn("ic_nvidia_autonomy_foreground", path.read_text())
        self.assertIn(
            "ic_nvidia_autonomy_monochrome",
            (PROJECT_ROOT / "res/mipmap-anydpi-v33/ic_launcher.xml").read_text(),
        )

    def test_progress_contract_is_identical_across_isolated_workspaces(self):
        canonical = (PROJECT_ROOT / "capabilities" / "NVIDIA_AGENT_CONTRACT.md").read_text()
        self.assertIn("Default Guidance Parity", canonical)
        self.assertIn("does not add a separate refusal policy", canonical)
        self.assertNotIn("LIVE PROGRESS CONTRACT", canonical)
        self.assertNotIn("WEB RESEARCH GATE", canonical)
        self.assertEqual(canonical, (PROJECT_ROOT / "workspace" / "AGENTS.md").read_text())
        runtime_contract = PROJECT_ROOT / "runtime" / "home" / "AGENTS.md"
        if not runtime_contract.exists():
            runtime_contract = PROJECT_ROOT / "runtime-template" / "home" / "AGENTS.md"
        self.assertEqual(canonical, runtime_contract.read_text())
        active_path = PROJECT_ROOT / "runtime" / ".codex" / "config.toml"
        if not active_path.exists():
            active_path = PROJECT_ROOT / "runtime-template" / ".codex" / "config.toml"
        active = active_path.read_text()
        template = (PROJECT_ROOT / "runtime-template" / ".codex" / "config.toml").read_text()
        self.assertIn("without adding NVIDIA-project-specific refusal categories", active)
        self.assertIn("without adding NVIDIA-project-specific refusal categories", template)
        self.assertNotIn("human-readable progress update", active)
        self.assertNotIn("codex-research --sources", active)


if __name__ == "__main__":
    unittest.main()
