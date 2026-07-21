#!/data/data/com.termux/files/usr/bin/bash
set -eu

PROJECT_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
EXPECTED_ROOT="/data/data/com.termux/files/home/nvidia-isolated-app"
NVIDIA_PACKAGE="com.michaelovsky.codexnvidia.isolated"
ORIGINAL_PACKAGE="com.michaelovsky.codexapplauncher"
NVIDIA_GUI_PORT="5901"
ORIGINAL_GUI_PORT="5900"
NVIDIA_PROXY_PORT="18769"
ORIGINAL_PROXY_PORT="18768"
MODEL="nvidia/nemotron-3-ultra-550b-a55b"

fail() {
  printf 'ISOLATION_PREFLIGHT_FAILED: %s\n' "$1" >&2
  exit 78
}

[ "$PROJECT_ROOT" = "$EXPECTED_ROOT" ] || fail "unexpected project root"
[ "$NVIDIA_PACKAGE" != "$ORIGINAL_PACKAGE" ] || fail "package collision"
[ "$NVIDIA_GUI_PORT" != "$ORIGINAL_GUI_PORT" ] || fail "GUI port collision"
[ "$NVIDIA_PROXY_PORT" != "$ORIGINAL_PROXY_PORT" ] || fail "proxy port collision"

grep -Fq "package=\"$NVIDIA_PACKAGE\"" "$PROJECT_ROOT/AndroidManifest.xml" || fail "wrong Android package"
grep -Fq "START_SCRIPT = \"$EXPECTED_ROOT/nvidia-isolated-start.sh\"" "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/MainActivity.java" || fail "wrong Android launcher path"
grep -Fq "RUN_COMMAND_WORKDIR\", \"$EXPECTED_ROOT\"" "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/MainActivity.java" || fail "Android workdir is not isolated"
grep -Fq "PORT=$NVIDIA_GUI_PORT" "$PROJECT_ROOT/nvidia-isolated-start.sh" || fail "wrong GUI port"
grep -Fq "PROXY_PORT=$NVIDIA_PROXY_PORT" "$PROJECT_ROOT/nvidia-isolated-start.sh" || fail "wrong proxy port"
grep -Fq 'HOME="$ISOLATED_HOME"' "$PROJECT_ROOT/nvidia-isolated-start.sh" || fail "writable HOME is not isolated"
grep -Fq 'CODEX_HOME="$ISOLATED_CODEX_ROOT"' "$PROJECT_ROOT/nvidia-isolated-start.sh" || fail "CODEX_HOME is not isolated"
grep -Fq 'PATH="$APP_HOME/bin:' "$PROJECT_ROOT/nvidia-isolated-start.sh" || fail "project command runtime is not first in PATH"
grep -Fq '"$APP_HOME/vendor/codexapp-native-npm/node_modules/codexapp/dist-cli/index.js"' "$PROJECT_ROOT/nvidia-isolated-start.sh" || fail "web runtime is not project-owned"
grep -Fq "model = \"$MODEL\"" "$PROJECT_ROOT/runtime/.codex/config.toml" || fail "wrong runtime model"
grep -Fq "\"model\": \"$MODEL\"" "$PROJECT_ROOT/runtime/.codex/webui-custom-providers.json" || fail "wrong provider model"
test -s "$PROJECT_ROOT/runtime/.codex/vault/broker.json" || fail "isolated vault reference is missing"
test -s "$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp/dist-cli/index.js" || fail "project web runtime is missing"
test -x "$PROJECT_ROOT/build-nvidia-autonomy.sh" || fail "project rebuild script is missing"
test -x "$PROJECT_ROOT/bin/codex-gallery" || fail "project gallery command is missing"
test -s "$PROJECT_ROOT/skills/android-local-device/SKILL.md" || fail "project Android local-device skill is missing"
test -x "$PROJECT_ROOT/sync-nvidia-web.sh" || fail "isolated web asset sync is missing"
test -s "$PROJECT_ROOT/web/nvidia-autonomy-progress.js" || fail "isolated progress source is missing"
test -s "$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp/dist/nvidia-autonomy-progress.js" || fail "isolated progress deployment is missing"
cmp -s "$PROJECT_ROOT/web/nvidia-autonomy-progress.js" "$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp/dist/nvidia-autonomy-progress.js" || fail "isolated progress deployment is stale"
grep -Fq '<script src="/nvidia-autonomy-progress.js?v=3.13.0"></script>' "$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp/dist/index.html" || fail "isolated progress script is not loaded"
test -x "$PROJECT_ROOT/vendor/termux-api-client/build-project-client.sh" || fail "project Termux API builder is missing"
test -x "$PROJECT_ROOT/vendor/termux-api-client/runtime/libexec/termux-api-broadcast" || fail "project Termux API client is missing"
test "$(find "$PROJECT_ROOT/bin" -maxdepth 1 -type l -name 'termux-*' | wc -l)" -eq 57 || fail "project Termux API command set is incomplete"
grep -Fq 'CODEXAPP_STRICT_PORT="1"' "$PROJECT_ROOT/nvidia-isolated-start.sh" || fail "strict NVIDIA GUI port is not enabled"
grep -Fq 'GUI_PID_FILE="$SUPERVISOR_DIR/codex-web.pid"' "$PROJECT_ROOT/nvidia-isolated-start.sh" || fail "NVIDIA GUI PID ownership is missing"
if grep -Fq 'localhost:5900' "$PROJECT_ROOT/bin/codex_runtime.py"; then fail "command runtime routes into the original GUI"; fi

if grep -Fq "$ORIGINAL_PACKAGE" "$PROJECT_ROOT/AndroidManifest.xml" "$PROJECT_ROOT/nvidia-isolated-start.sh" "$PROJECT_ROOT/nvidia_isolated_proxy.py" "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/MainActivity.java"; then
  fail "operational source references the original package"
fi
if grep -Fq "$ORIGINAL_GUI_PORT" "$PROJECT_ROOT/AndroidManifest.xml" "$PROJECT_ROOT/nvidia-isolated-start.sh" "$PROJECT_ROOT/nvidia_isolated_proxy.py" "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/MainActivity.java"; then
  fail "operational source references the original GUI port"
fi
if grep -Fq '/data/data/com.termux/files/home/.codex' "$PROJECT_ROOT/AndroidManifest.xml" "$PROJECT_ROOT/nvidia-isolated-start.sh" "$PROJECT_ROOT/nvidia_isolated_proxy.py" "$PROJECT_ROOT/src/com/michaelovsky/codexnvidia/isolated/MainActivity.java"; then
  fail "operational source references the original Codex state"
fi

printf 'ISOLATION_PREFLIGHT_OK\n'
