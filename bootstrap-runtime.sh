#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

PROJECT_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
EXPECTED_ROOT="/data/data/com.termux/files/home/nvidia-isolated-app"
RUNTIME_ROOT="$PROJECT_ROOT/runtime/.codex"

if [ "$PROJECT_ROOT" != "$EXPECTED_ROOT" ]; then
  printf 'Clone or move this project to %s before setup.\n' "$EXPECTED_ROOT" >&2
  exit 78
fi

missing=""
for command_name in node npm python curl flock clang; do
  command -v "$command_name" >/dev/null 2>&1 || missing="$missing $command_name"
done
if [ -n "$missing" ]; then
  pkg update -y
  pkg install -y nodejs-lts python curl coreutils util-linux clang
fi

npm ci --prefix "$PROJECT_ROOT/vendor/codexapp-native-npm"
"$PROJECT_ROOT/sync-nvidia-web.sh"
"$PROJECT_ROOT/vendor/termux-api-client/build-project-client.sh"

mkdir -p "$RUNTIME_ROOT/vault" "$RUNTIME_ROOT/logs" "$RUNTIME_ROOT/locks" \
  "$RUNTIME_ROOT/supervisor" "$RUNTIME_ROOT/sessions" "$PROJECT_ROOT/runtime/home" \
  "$PROJECT_ROOT/workspace"
cp "$PROJECT_ROOT/capabilities/NVIDIA_AGENT_CONTRACT.md" "$PROJECT_ROOT/runtime/home/AGENTS.md"
if [ ! -f "$RUNTIME_ROOT/config.toml" ]; then
  cp "$PROJECT_ROOT/runtime-template/.codex/config.toml" "$RUNTIME_ROOT/config.toml"
fi
if [ ! -f "$RUNTIME_ROOT/webui-custom-providers.json" ]; then
  cp "$PROJECT_ROOT/runtime-template/.codex/webui-custom-providers.json" "$RUNTIME_ROOT/webui-custom-providers.json"
fi

if [ -n "${NVIDIA_API_KEY:-}" ]; then
  umask 077
  printf 'NVIDIA_API_KEY=%s\n' "$NVIDIA_API_KEY" > "$RUNTIME_ROOT/nvidia.env"
fi
if [ ! -s "$RUNTIME_ROOT/nvidia.env" ] && [ ! -s "$RUNTIME_ROOT/vault/broker.json" ]; then
  printf 'Set NVIDIA_API_KEY once and rerun this script; credentials are written only to runtime/.codex/nvidia.env.\n' >&2
  exit 78
fi
chmod 600 "$RUNTIME_ROOT/nvidia.env" 2>/dev/null || true

TERMUX_PROPERTIES="/data/data/com.termux/files/home/.termux/termux.properties"
mkdir -p "${TERMUX_PROPERTIES%/*}"
if ! grep -Eq '^[[:space:]]*allow-external-apps[[:space:]]*=[[:space:]]*true[[:space:]]*$' "$TERMUX_PROPERTIES" 2>/dev/null; then
  printf '\nallow-external-apps=true\n' >> "$TERMUX_PROPERTIES"
fi

"$PROJECT_ROOT/sync-capabilities.sh"
printf 'NVIDIA_RUNTIME_READY project=%s\n' "$PROJECT_ROOT"
