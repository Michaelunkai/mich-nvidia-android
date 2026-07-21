#!/data/data/com.termux/files/usr/bin/bash
set -eu

PROJECT_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
MODEL="nvidia/nemotron-3-ultra-550b-a55b"
AUDIT="$PROJECT_ROOT/runtime/.codex/logs/nvidia-request-audit.jsonl"
VERSION_CODE="30"
VERSION_NAME="4.14.0"
APK="$PROJECT_ROOT/dist/MichNvidiaAndroid-$VERSION_NAME.apk"
APK_SHA_FILE="$APK.sha256"
NVIDIA_PACKAGE="com.michaelovsky.codexnvidia.isolated"
NVIDIA_SIGNER_SHA256="f9eddd82a7fe4e0ce902f956e35f29dbaea2b7cd97f33f29fa323945a7df528f"
ORIGINAL_PACKAGE="com.michaelovsky.codexapplauncher"
ORIGINAL_SHA256="80c32fcf81be6fe412caf7890d82e09c806ea14119f1a997e2231e2582eeee52"
RISH="/data/data/com.termux/files/home/.local/bin/rish"

wait_http() {
  url=$1
  attempts=${2:-30}
  count=0
  while [ "$count" -lt "$attempts" ]; do
    if curl -fsS --connect-timeout 2 --max-time 4 "$url" >/dev/null 2>&1; then
      return 0
    fi
    count=$((count + 1))
    sleep 1
  done
  printf 'Timed out waiting for %s after %s attempts\n' "$url" "$attempts" >&2
  return 1
}

"$PROJECT_ROOT/isolation-preflight.sh"
test -f "$APK"
test -f "$APK_SHA_FILE"
test -f "$PROJECT_ROOT/runtime/.codex/config.toml"
test -f "$PROJECT_ROOT/runtime/.codex/webui-custom-providers.json"
test -f "$PROJECT_ROOT/workspace/AGENTS.md"
test -f "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
test -f "$PROJECT_ROOT/nvidia_session_supervisor.py"
test -f "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/BootReceiver.java"
test -f "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/CompletionChime.java"
test -x "$PROJECT_ROOT/bin/codex-pentest"
test -x "$PROJECT_ROOT/bin/codex-recall"
test -f "$PROJECT_ROOT/runtime/.codex/skills/authorized-pentesting/SKILL.md"
test -f "$PROJECT_ROOT/runtime/.codex/skills/adaptive-task-memory/SKILL.md"
test -f "$PROJECT_ROOT/runtime/.codex/skills/github-windows-autonomy/SKILL.md"
test -f "$PROJECT_ROOT/runtime/.codex/skills/headless-package-autonomy/SKILL.md"
test -f "$PROJECT_ROOT/runtime/.codex/vault/windows-gateway.json"
if grep -Eiq 'secret|token|password|private.?key' "$PROJECT_ROOT/runtime/.codex/vault/windows-gateway.json"; then exit 1; fi
test -f "$PROJECT_ROOT/runtime/.codex/skills/android-rapid-automation/SKILL.md"
test -f "$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp/dist/nvidia-autonomy-progress.js"
cmp -s "$PROJECT_ROOT/web/nvidia-autonomy-progress.js" "$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp/dist/nvidia-autonomy-progress.js"
grep -Fq '<script src="/nvidia-autonomy-progress.js?v=3.13.0"></script>' "$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp/dist/index.html"
test -x "$PROJECT_ROOT/build-nvidia-autonomy.sh"
test -x "$PROJECT_ROOT/sync-nvidia-web.sh"
test -x "$PROJECT_ROOT/vendor/termux-api-client/build-project-client.sh"
test -x "$PROJECT_ROOT/vendor/termux-api-client/runtime/libexec/termux-api-broadcast"
test "$(find "$PROJECT_ROOT/bin" -maxdepth 1 -type l -name 'termux-*' | wc -l)" -eq 57
test -f "$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp/dist-cli/index.js"
grep -Fq "model = \"$MODEL\"" "$PROJECT_ROOT/runtime/.codex/config.toml"
grep -Fq "\"model\": \"$MODEL\"" "$PROJECT_ROOT/runtime/.codex/webui-custom-providers.json"
grep -Fq "$MODEL" "$PROJECT_ROOT/workspace/AGENTS.md"
grep -Fq 'model_context_window = 1000000' "$PROJECT_ROOT/runtime/.codex/config.toml"
grep -Fq 'model_auto_compact_token_limit = 900000' "$PROJECT_ROOT/runtime/.codex/config.toml"
grep -Fq 'Default Guidance Parity' "$PROJECT_ROOT/workspace/AGENTS.md"
grep -Fq 'does not add a separate refusal policy' "$PROJECT_ROOT/workspace/AGENTS.md"
if grep -Fq 'WEB RESEARCH GATE' "$PROJECT_ROOT/workspace/AGENTS.md"; then exit 1; fi
if grep -Fq 'LIVE PROGRESS CONTRACT' "$PROJECT_ROOT/workspace/AGENTS.md"; then exit 1; fi
grep -Fq 'START_STICKY' "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/NvidiaRuntimeService.java"
grep -Fq 'checkCompletionEvents' "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/NvidiaRuntimeService.java"
grep -Fq 'CHIME_DURATION_MS = 3000' "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/CompletionChime.java"
grep -Fq 'android.intent.action.BOOT_COMPLETED' "$PROJECT_ROOT/AndroidManifest.xml"
grep -Fq 'android.intent.action.MY_PACKAGE_REPLACED' "$PROJECT_ROOT/AndroidManifest.xml"
grep -Fq 'android.permission.RECEIVE_BOOT_COMPLETED' "$PROJECT_ROOT/AndroidManifest.xml"
grep -Fq 'thread/archive' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
grep -Fq 'force_nonempty_content' "$PROJECT_ROOT/nvidia_isolated_proxy.py"
grep -Fq 'repair_tool_choice_validation' "$PROJECT_ROOT/nvidia_isolated_proxy.py"
grep -Fq 'REQUEST_DEADLINE_SECONDS' "$PROJECT_ROOT/nvidia_isolated_proxy.py"
grep -Fq '↻ Refresh' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
grep -Fq 'friendlyProviderError' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
grep -Fq 'friendlyTransportText' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
grep -Fq 'visualViewport' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
grep -Fq 'nativePlanVisible' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
grep -Fq 'na-empty-command-heading' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
if grep -Fq 'position:fixed; left:50%; top:92px' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"; then exit 1; fi
if grep -Fq 'window.location.reload' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"; then exit 1; fi
grep -Fq '@JavascriptInterface public void refreshGui()' "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/MainActivity.java"
grep -Fq 'healthExecutor' "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/NvidiaRuntimeService.java"
grep -Fq 'completionExecutor' "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/NvidiaRuntimeService.java"
grep -Fq 'flock -n 9' "$PROJECT_ROOT/nvidia-isolated-start.sh"
grep -Fq '9>&-' "$PROJECT_ROOT/nvidia-isolated-start.sh"
grep -Fq 'ORPHAN_STALE_SECONDS' "$PROJECT_ROOT/nvidia_session_supervisor.py"
grep -Fq 'turn/interrupt' "$PROJECT_ROOT/nvidia_session_supervisor.py"
grep -Fq 'MAX_UPSTREAM_ATTEMPTS' "$PROJECT_ROOT/nvidia_isolated_proxy.py"
grep -Fq 'extend_rate_limit_cooldown' "$PROJECT_ROOT/nvidia_isolated_proxy.py"
grep -Fq 'sanitize_structured_tool_calls' "$PROJECT_ROOT/nvidia_isolated_proxy.py"
grep -Fq 'maybe_queue_temporary_recovery' "$PROJECT_ROOT/nvidia_session_supervisor.py"
grep -Fq 'Force-clean idle threads' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
if grep -Fq 'Archive ${candidates.length} non-running thread' "$PROJECT_ROOT/web/nvidia-autonomy-progress.js"; then exit 1; fi
node --check "$PROJECT_ROOT/web/nvidia-autonomy-progress.js" >/dev/null
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s "$PROJECT_ROOT/tests" >/dev/null
PYTHONDONTWRITEBYTECODE=1 python - "$PROJECT_ROOT/runtime/.codex/android/app-label-index.json" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as stream:
    index = json.load(stream)
assert index.get("version") == 1
assert int(index.get("indexedCount", 0)) >= 100
assert index.get("entries", {}).get("com.google.android.apps.bard", {}).get("label") == "Gemini"
PY
HOME="$PROJECT_ROOT/runtime/home" CODEX_RUNTIME_ROOT="$PROJECT_ROOT/runtime/.codex" \
  "$PROJECT_ROOT/bin/codex-android" capabilities | grep -Fq '"termuxApiCommandCount": 57'
CODEX_RUNTIME_ROOT="$PROJECT_ROOT/runtime/.codex" "$PROJECT_ROOT/bin/codex-recall" 'Android package install' | grep -Fq '"ok": true'
gateway_status=$(CODEX_RUNTIME_ROOT="$PROJECT_ROOT/runtime/.codex" \
  "$PROJECT_ROOT/bin/codex-win" '{"action":"status"}' --timeout 8 --retries 1 2>&1 || true)
if printf '%s' "$gateway_status" | grep -Fq '"verified": true'; then
  printf 'Windows gateway: verified online\n'
elif printf '%s' "$gateway_status" | grep -Fq 'Windows gateway unavailable after bounded retries'; then
  printf 'Windows gateway: externally offline (Android release verification continues)\n'
else
  printf 'Unexpected Windows gateway verification result:\n%s\n' "$gateway_status" >&2
  exit 1
fi
"$PROJECT_ROOT/bin/termux-battery-status" | grep -Fq '"present": true'
wait_http http://127.0.0.1:18769/vault-health 30
curl -fsS --connect-timeout 2 --max-time 4 'http://127.0.0.1:18769/completion-events?after=0' | grep -Fq '"latestSequence"'
wait_http http://127.0.0.1:5901/codex-api/meta/methods 30
curl -fsS --connect-timeout 2 --max-time 15 http://127.0.0.1:5901/codex-api/custom-proxy/v1/models | grep -Fq "$MODEL"
curl -fsS --connect-timeout 2 --max-time 4 http://127.0.0.1:5900/codex-api/meta/methods >/dev/null
workspace_state=$(curl -fsS --connect-timeout 2 --max-time 4 http://127.0.0.1:5901/codex-api/workspace-roots-state)
printf '%s' "$workspace_state" | grep -Fq '/data/data/com.termux/files/home/com.michaelovsky.codexsubscription.isolated'
printf '%s' "$workspace_state" | grep -Fq '/data/data/com.termux/files/home/nvidia-isolated-app'
test -s "$AUDIT"
grep -F "\"model\":\"$MODEL\"" "$AUDIT" | grep -F '"upstream":"integrate.api.nvidia.com"' | grep -F '"status":200' | tail -n 1 >/dev/null
APK_SHA256=$(sha256sum "$APK" | awk '{print $1}')
grep -Fq "$APK_SHA256  $(basename "$APK")" "$APK_SHA_FILE"
apksigner verify --verbose "$APK" >/dev/null
apksigner verify --print-certs "$APK" 2>&1 | grep -Fq "certificate SHA-256 digest: $NVIDIA_SIGNER_SHA256"
aapt dump badging "$APK" | grep -Fq "package: name='$NVIDIA_PACKAGE' versionCode='$VERSION_CODE' versionName='$VERSION_NAME'"
installed_path=$("$RISH" -c "pm path $NVIDIA_PACKAGE" 2>&1 | sed -n 's/^package://p' | head -n 1)
test -n "$installed_path"
"$RISH" -c "toybox sha256sum $installed_path" 2>&1 | grep -Fq "$APK_SHA256"
apksigner verify --print-certs "$installed_path" 2>&1 | grep -Fq "certificate SHA-256 digest: $NVIDIA_SIGNER_SHA256"
"$RISH" -c "dumpsys package $NVIDIA_PACKAGE | grep -m1 versionName=$VERSION_NAME" >/dev/null 2>&1
"$RISH" -c "dumpsys package $NVIDIA_PACKAGE | grep -m1 versionCode=$VERSION_CODE" >/dev/null 2>&1
"$RISH" -c "dumpsys activity services $NVIDIA_PACKAGE | grep -Fq $NVIDIA_PACKAGE/.NvidiaRuntimeService" >/dev/null 2>&1
resumed_activity=$("$RISH" -c "dumpsys activity activities | grep -m1 mResumedActivity" 2>/dev/null || true)
case "$resumed_activity" in
  *"$NVIDIA_PACKAGE"*)
    printf 'NVIDIA activity unexpectedly resumed: %s\n' "$resumed_activity" >&2
    exit 1
    ;;
esac
original_path=$("$RISH" -c "pm path $ORIGINAL_PACKAGE" 2>&1 | sed -n 's/^package://p' | head -n 1)
test -n "$original_path"
"$RISH" -c "toybox sha256sum $original_path" 2>&1 | grep -Fq "$ORIGINAL_SHA256"
"$RISH" -c "dumpsys package $ORIGINAL_PACKAGE | grep -m1 versionName=1.8.30" >/dev/null 2>&1
test -z "$(find /sdcard/Download -maxdepth 1 -name '.codex-install-*' -print -quit)"
test -z "$(find /sdcard/Download -maxdepth 1 -name '.nvidia-ui-*' -print -quit)"
test -z "$(find /sdcard/Download -maxdepth 1 -name '.nvidia-screenshot-*' -print -quit)"
test -z "$("$RISH" -c 'find /data/local/tmp -maxdepth 1 -name "codex-install-*" -print -quit' 2>&1)"
printf 'APK_SHA256=%s\n' "$APK_SHA256"
printf 'NVIDIA_ISOLATED_VERIFIED\n'
