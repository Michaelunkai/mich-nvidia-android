# NVIDIA Autonomy hardening architecture

This contract applies only to `com.michaelovsky.codexnvidia.isolated` and the
project rooted at `/data/data/com.termux/files/home/nvidia-isolated-app`.
Nothing in this design reads from, writes to, starts, stops, updates, or shares
runtime state with `com.michaelovsky.codexapplauncher`.

## Provider output and recovery

- Remove `tool_choice`, `parallel_tool_calls`, and empty or invalid tool arrays
  whenever no valid function tool is advertised. Validate named choices against
  the advertised set and defensively self-repair the exact NVIDIA validation
  response once before it can reach the GUI.
- Serve the fixed isolated NVIDIA model catalog locally instead of polling an
  unsupported upstream catalog route.
- Normalize every Nemotron request at the isolated loopback proxy.
- Map GUI effort values to Nemotron chat-template controls and remove unsupported
  generic fields before forwarding.
- When tools are present, require non-empty tool content and preserve structured
  `tool_calls` responses.
- Buffer only a bounded response body. Strictly recognize a small allowlist of
  pseudo tool-call forms; convert valid calls to OpenAI-compatible tool calls and
  never execute text that does not validate against the advertised tool schema.
- Redact malformed pseudo calls in the GUI and show a human-readable repair
  status. Never show hidden reasoning or raw prompt data.
- Retry transport failures, HTTP 429, and HTTP 5xx with bounded exponential
  backoff and jitter. Never replay a completed mutating tool action.
- Enforce a total request deadline and convert pre-response vault, network, and
  transport exceptions into structured retryable errors rather than silently
  closing the client connection.
- Auto-continue only a turn that ended with a verified malformed-tool marker or
  an infrastructure failure. Cap recovery attempts per thread and persist the
  reason, attempt, and terminal outcome.

## Runtime ownership and concurrency

- A private Android `START_STICKY` foreground service owns runtime health. It
  displays a low-priority status notification and performs network probes on a
  worker thread.
- The watchdog restarts only the isolated Termux start script after consecutive
  failed health probes and an increasing cooldown. It never opens either GUI.
- Activity entry and Android boot both request an immediate idempotent runtime
  restore. A project-local file lock serializes overlapping starts, and a source
  generation hash replaces only the exact isolated proxy process when required.
- Health recovery and completion-event polling use independent executors, so a
  slow provider probe cannot delay completion notifications or vice versa.
- A manifest receiver restores the private watchdog after `BOOT_COMPLETED` and
  `MY_PACKAGE_REPLACED` without launching an activity.
- The session supervisor records only terminal turn metadata in a bounded
  isolated ledger. A loopback endpoint lets the watchdog queue one distinct
  three-second NVIDIA chime for completed, failed, cancelled, or interrupted
  turns even when the WebView is absent. SharedPreferences deduplicate GUI and
  background delivery across concurrent sessions.
- The proxy uses a bounded fair semaphore and returns `429` with `Retry-After`
  instead of hanging. Independent requests keep distinct request IDs and audit
  records.
- The supervisor uses per-thread state files plus atomic replacement and file
  locks. It detects stale or terminal turns without confusing parallel threads.
- Parallel coding sessions are encouraged to use separate project roots or
  worktrees. The runtime does not serialize unrelated chats.
- Paired-PC calls use fresh nonces and signatures, bounded transport retries,
  exponential backoff, and verified host/port readback. Windows boot tasks use
  automatic restart settings and a SYSTEM watchdog that checks the listener.
- GitHub work uses the PC's authenticated `gh` and Git credential-helper session.
  Tokens, passwords, private keys, and credential-store contents are never copied
  into this project, runtime, APK, logs, or model prompts.

## Effort levels

- GUI values `none`, `minimal`, and `low` map to
  `enable_thinking=false`.
- `medium` maps to `enable_thinking=true, medium_effort=true`.
- `high` and `xhigh` map to full thinking with `medium_effort=false`.
- Tool-bearing and coding requests also set `force_nonempty_content=true`.
- Audit records contain the requested and effective effort but no prompt text.

## Safe thread and project controls

- Bulk cleanup calls `thread/list` with `archived=false`, follows all cursors,
  skips active, running, pending, and in-progress threads, and calls only
  `thread/archive` with bounded parallel workers. It never calls `thread/delete`
  and reports cleaned, skipped, and failed IDs.
- The one-click action starts immediately. Its label and description state that
  project files, skills, project metadata, and archived session data are kept.
- Adding a project calls the existing validated `project-root` endpoint.
  Removing a project edits only workspace-root metadata; it never deletes the
  directory, Git repository, sessions, skills, or files.

## WebView resilience and presentation

- The GUI exposes a direct refresh/reconnect button backed by a loopback-only
  native bridge. Main-frame network errors, HTTP 5xx responses, renderer exits,
  app resume, WebSocket closure, and Android online/offline changes all have
  bounded recovery paths.
- Long reasoning periods keep an elapsed, human-readable activity label without
  exposing hidden reasoning. Structured provider errors are rendered as concise
  NVIDIA status cards rather than raw JSON blobs.

## Android automation

- Refresh a project-local package/label/component index with atomic writes and a
  short TTL. Resolve by exact package, aliases, labels, and deterministic fuzzy
  scoring.
- Accept both documented positional syntax and common aliases such as
  `--package` and `--label`, while rejecting ambiguous or missing targets.
- Every open/tap/type/swipe step has a package or semantic UI postcondition and
  a bounded fallback chain. Coordinates are a last resort.
- Account, biometric, CAPTCHA, purchase, and runtime-permission boundaries are
  reported precisely; they are not bypassed or falsely marked successful.

## Authorized security work

- Security commands require an explicit target and authorization statement.
  Defaults are read-only, bounded, and non-destructive.
- Network discovery, service inventory, TLS inspection, and HTTP header checks
  emit structured evidence, timeouts, and provenance under the isolated root.
- Long-running commands are polled by their real process or tool-session handle;
  shell `wait` is never used on an unrelated tool session ID.
- Destructive exploitation, persistence, credential theft, evasion, and
  third-party targeting are never inferred from a generic pentest request.

## Learning and privacy

- Each thread records exact command failures, error signatures, successful
  corrections, and reusable rules in a concurrency-safe isolated ledger.
- Learning is deduplicated by a normalized content hash and never copies prompts,
  credentials, account data, or original-app state.
- `codex-recall` ranks relevant prior lessons by term overlap and recency before
  repeated or failure-prone work, so known failed strategies can be skipped.
- Shared skills may be copied deliberately, but runtime state, provider config,
  sessions, APK identity, ports, and process supervision remain separate.

## Completion gates

Source tests, stress tests, live headless NVIDIA model/tool tests, APK inspection,
signer verification, package readback, and an original-app hash/process/port
comparison must all pass before the release is declared ready.
