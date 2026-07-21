#!/data/data/com.termux/files/usr/bin/bash
set -eu
set -o pipefail
TERMUX_HOME="/data/data/com.termux/files/home"
APP_HOME="$TERMUX_HOME/nvidia-isolated-app"
ISOLATED_CODEX_ROOT="$APP_HOME/runtime/.codex"
ISOLATED_WORKSPACE="$APP_HOME/workspace"
ISOLATED_HOME="$APP_HOME/runtime/home"
export PATH="$APP_HOME/bin:/data/data/com.termux/files/usr/bin:$TERMUX_HOME/.local/bin:$PATH"
PORT=5901
PROXY_PORT=18769
LOG_DIR="$ISOLATED_CODEX_ROOT/logs"
LOCK_DIR="$ISOLATED_CODEX_ROOT/locks"
SUPERVISOR_DIR="$ISOLATED_CODEX_ROOT/supervisor"
PYTHON_BIN="/data/data/com.termux/files/usr/bin/python"
PROXY_SOURCE="$APP_HOME/nvidia_isolated_proxy.py"
PROXY_HASH_FILE="$SUPERVISOR_DIR/nvidia-proxy-source.sha256"
SUPERVISOR_SOURCE="$APP_HOME/nvidia_session_supervisor.py"
SUPERVISOR_HASH_FILE="$SUPERVISOR_DIR/nvidia-supervisor-source.sha256"
GUI_SOURCE="$APP_HOME/vendor/codexapp-native-npm/node_modules/codexapp/dist-cli/index.js"
GUI_PID_FILE="$SUPERVISOR_DIR/codex-web.pid"
mkdir -p "$ISOLATED_CODEX_ROOT/vault" "$ISOLATED_CODEX_ROOT/skills" "$ISOLATED_CODEX_ROOT/memories" "$ISOLATED_CODEX_ROOT/sessions" "$LOG_DIR" "$LOCK_DIR" "$SUPERVISOR_DIR" "$ISOLATED_WORKSPACE" "$ISOLATED_HOME"

gui_health_ready() {
  curl -fsS --connect-timeout 1 --max-time 3 "http://127.0.0.1:$PORT/codex-api/meta/methods" >/dev/null 2>&1 || return 1
  curl -fsS --connect-timeout 1 --max-time 4 \
    -H 'Content-Type: application/json' \
    --data '{"method":"thread/list","params":{"archived":false,"limit":1,"sortKey":"updated_at","modelProviders":[]}}' \
    "http://127.0.0.1:$PORT/codex-api/rpc" 2>/dev/null \
    | "$PYTHON_BIN" -c 'import json,sys; value=json.load(sys.stdin); raise SystemExit(0 if isinstance(value,dict) and "result" in value else 1)'
}

gui_port_open() {
  curl -sS --connect-timeout 1 --max-time 2 -o /dev/null "http://127.0.0.1:$PORT/" >/dev/null 2>&1
}

gui_pid_is_expected() {
  [ -s "$GUI_PID_FILE" ] || return 1
  gui_pid=$(sed -n '1p' "$GUI_PID_FILE")
  case "$gui_pid" in *[!0-9]*|'') return 1;; esac
  [ -r "/proc/$gui_pid/cmdline" ] || return 1
  gui_cmdline=$(tr '\000' ' ' < "/proc/$gui_pid/cmdline")
  case "$gui_cmdline" in
    *"$GUI_SOURCE"*" -p $PORT "*) return 0;;
    *) return 1;;
  esac
}

stop_expected_gui_group() {
  gui_pid_is_expected || return 1
  gui_pgid=$(awk '{print $5}' "/proc/$gui_pid/stat" 2>/dev/null || true)
  [ "$gui_pgid" = "$gui_pid" ] || return 1
  kill -TERM "-$gui_pgid" 2>/dev/null || return 1
  for _ in 1 2 3 4 5; do
    [ ! -r "/proc/$gui_pid/cmdline" ] && return 0
    sleep 1
  done
  if gui_pid_is_expected; then kill -KILL "-$gui_pgid" 2>/dev/null || true; fi
  for _ in 1 2 3; do
    [ ! -r "/proc/$gui_pid/cmdline" ] && return 0
    sleep 1
  done
  return 1
}

wait_for_gui() {
  gui_wait_attempts=${1:-45}
  while [ "$gui_wait_attempts" -gt 0 ]; do
    if gui_health_ready; then return 0; fi
    gui_wait_attempts=$((gui_wait_attempts - 1))
    sleep 1
  done
  return 1
}
NVIDIA_ENV_FILE="$ISOLATED_CODEX_ROOT/nvidia.env"
if [ -s "$NVIDIA_ENV_FILE" ]; then
  chmod 600 "$NVIDIA_ENV_FILE"
  NVIDIA_API_KEY=$(sed -n 's/^NVIDIA_API_KEY=//p' "$NVIDIA_ENV_FILE" | head -n 1)
  if [ -n "$NVIDIA_API_KEY" ]; then export NVIDIA_API_KEY; fi
fi
exec 9>"$LOCK_DIR/runtime-start.lock"
if ! flock -n 9; then exit 0; fi
"$APP_HOME/isolation-preflight.sh"
"$APP_HOME/sync-nvidia-web.sh"
"$APP_HOME/sync-capabilities.sh" >> "$LOG_DIR/capability-sync.log" 2>&1
cp "$APP_HOME/capabilities/NVIDIA_AGENT_CONTRACT.md" "$ISOLATED_HOME/AGENTS.md"
if [ ! -f "$ISOLATED_CODEX_ROOT/config.toml" ]; then cp "$APP_HOME/runtime-template/.codex/config.toml" "$ISOLATED_CODEX_ROOT/config.toml"; fi
if [ ! -f "$ISOLATED_CODEX_ROOT/webui-custom-providers.json" ]; then cp "$APP_HOME/runtime-template/.codex/webui-custom-providers.json" "$ISOLATED_CODEX_ROOT/webui-custom-providers.json"; fi
if [ -z "${NVIDIA_API_KEY:-}" ] && [ ! -s "$ISOLATED_CODEX_ROOT/vault/broker.json" ]; then
  printf 'isolated NVIDIA credential source missing\n' >> "$LOG_DIR/startup-error.log"
  exit 78
fi
if [ -s "$ISOLATED_CODEX_ROOT/vault/broker.json" ]; then chmod 600 "$ISOLATED_CODEX_ROOT/vault/broker.json"; fi
proxy_source_hash=$(sha256sum "$PROXY_SOURCE" | awk '{print $1}')
proxy_running_hash=""
if [ -s "$PROXY_HASH_FILE" ]; then proxy_running_hash=$(sed -n '1p' "$PROXY_HASH_FILE"); fi
if curl -fsS --connect-timeout 1 --max-time 2 "http://127.0.0.1:$PROXY_PORT/vault-health" >/dev/null 2>&1 \
    && [ "$proxy_running_hash" != "$proxy_source_hash" ]; then
  for process in /proc/[0-9]*; do
    [ -r "$process/cmdline" ] || continue
    executable=$(tr '\000' '\n' < "$process/cmdline" | sed -n '1p')
    script=$(tr '\000' '\n' < "$process/cmdline" | sed -n '2p')
    if [ "$executable" = "$PYTHON_BIN" ] && [ "$script" = "$PROXY_SOURCE" ]; then
      kill "${process##*/}" 2>/dev/null || true
    fi
  done
  for _ in 1 2 3 4 5; do
    if ! curl -fsS --connect-timeout 1 --max-time 1 "http://127.0.0.1:$PROXY_PORT/vault-health" >/dev/null 2>&1; then break; fi
    sleep 1
  done
fi
if ! curl -fsS --connect-timeout 1 --max-time 2 "http://127.0.0.1:$PROXY_PORT/vault-health" >/dev/null 2>&1; then
  setsid -f env HOME="$ISOLATED_HOME" CODEX_HOME="$ISOLATED_CODEX_ROOT" CODEX_RUNTIME_ROOT="$ISOLATED_CODEX_ROOT" "$PYTHON_BIN" "$PROXY_SOURCE" >> "$LOG_DIR/nvidia-proxy.log" 2>&1 9>&-
fi
proxy_ready=0
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS --connect-timeout 1 --max-time 2 "http://127.0.0.1:$PROXY_PORT/vault-health" >/dev/null 2>&1; then proxy_ready=1; break; fi
  sleep 1
done
if [ "$proxy_ready" -ne 1 ]; then printf 'isolated NVIDIA proxy unavailable\n' >> "$LOG_DIR/startup-error.log"; exit 70; fi
printf '%s\n' "$proxy_source_hash" > "$PROXY_HASH_FILE"
supervisor_source_hash=$(sha256sum "$SUPERVISOR_SOURCE" | awk '{print $1}')
supervisor_running_hash=""
if [ -s "$SUPERVISOR_HASH_FILE" ]; then supervisor_running_hash=$(sed -n '1p' "$SUPERVISOR_HASH_FILE"); fi
if [ "$supervisor_running_hash" != "$supervisor_source_hash" ]; then
  for process in /proc/[0-9]*; do
    [ -r "$process/cmdline" ] || continue
    executable=$(tr '\000' '\n' < "$process/cmdline" | sed -n '1p')
    script=$(tr '\000' '\n' < "$process/cmdline" | sed -n '2p')
    if [ "$executable" = "$PYTHON_BIN" ] && [ "$script" = "$SUPERVISOR_SOURCE" ]; then
      kill "${process##*/}" 2>/dev/null || true
    fi
  done
  for _ in 1 2 3 4 5; do
    supervisor_alive=0
    for process in /proc/[0-9]*; do
      [ -r "$process/cmdline" ] || continue
      script=$(tr '\000' '\n' < "$process/cmdline" | sed -n '2p')
      if [ "$script" = "$SUPERVISOR_SOURCE" ]; then supervisor_alive=1; break; fi
    done
    [ "$supervisor_alive" -eq 0 ] && break
    sleep 1
  done
fi
if ! gui_health_ready; then
  gui_started_here=0
  if gui_pid_is_expected; then
    for _ in 1 2 3; do
      sleep 1
      if gui_health_ready; then exit 0; fi
    done
    printf 'GUI owner pid %s failed bounded RPC liveness; restarting its verified process group\n' "$gui_pid" >> "$LOG_DIR/codex-web.log"
    if ! stop_expected_gui_group; then
      printf 'GUI owner pid %s could not be stopped safely\n' "$gui_pid" >> "$LOG_DIR/startup-error.log"
      exit 70
    fi
  fi
  if gui_port_open; then
    printf 'GUI port %s is already occupied; refusing fallback launch\n' "$PORT" >> "$LOG_DIR/codex-web.log"
  else
    rm -f "$GUI_PID_FILE"
    setsid -f /data/data/com.termux/files/usr/bin/bash -c '
      pid_file=$1
      shift
      umask 077
      printf "%s\n" "$$" > "$pid_file"
      exec "$@"
    ' nvidia-gui "$GUI_PID_FILE" env HOME="$ISOLATED_HOME" CODEX_HOME="$ISOLATED_CODEX_ROOT" CODEX_RUNTIME_ROOT="$ISOLATED_CODEX_ROOT" CODEXAPP_GUI_OWNER_MODE="nvidia-isolated" CODEXAPP_STRICT_PORT="1" /data/data/com.termux/files/usr/bin/node "$GUI_SOURCE" "$ISOLATED_WORKSPACE" -p "$PORT" --no-open --no-login --no-tunnel --approval-policy never --sandbox-mode danger-full-access >> "$LOG_DIR/codex-web.log" 2>&1 9>&-
    gui_started_here=1
  fi
  if ! wait_for_gui 45; then
    if [ "$gui_started_here" -eq 1 ] && gui_pid_is_expected; then
      kill "$gui_pid" 2>/dev/null || true
    fi
    printf 'isolated NVIDIA GUI unavailable on strict port %s\n' "$PORT" >> "$LOG_DIR/startup-error.log"
    exit 70
  fi
fi
setsid -f env HOME="$ISOLATED_HOME" CODEX_HOME="$ISOLATED_CODEX_ROOT" CODEX_RUNTIME_ROOT="$ISOLATED_CODEX_ROOT" "$PYTHON_BIN" "$SUPERVISOR_SOURCE" >> "$LOG_DIR/session-supervisor.log" 2>&1 9>&-
printf '%s\n' "$supervisor_source_hash" > "$SUPERVISOR_HASH_FILE"
