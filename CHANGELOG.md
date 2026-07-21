# Changelog

## 4.14.0 — 2026-07-21

- Rejects successful-looking responses that contain only malformed tool-protocol fragments instead of treating them as completed work.
- Continues an interrupted tool turn in the same thread with the exact selected effort and current task state.
- Replaces stale running supervisor generations whenever the supervisor source hash changes.
- Binds native plans and live activity to the active turn, preserves transient recovery across duplicate completion events, and renders current plus completed actions from real events.
- Adds privacy-filtered command-output summaries and retains up to twenty real action steps for detailed human-readable progress.
- Removes the duplicate synthetic bottom plan; the native event-driven timeline is the only visible progress owner.
- Replaces the complete packaged frontend atomically so obsolete hashed bundles cannot remain active.
- Adds `USER_UNLOCKED` recovery alongside boot and package-replaced handling for credential-encrypted Termux storage.
- Verified 151 Python tests, 192 TypeScript/UI tests, production type-check/build, APK alignment/signatures, silent in-place installation, exact installed hash, NVIDIA 550B catalog, paired Windows gateway, and protected-original hash/port isolation without launching either app.

## 4.8.0 — 2026-07-20

- Keys every visible checklist to the exact route thread and turn so navigation cannot leak a stale plan from another session.
- Generates detailed request-specific fallback plans and replaces them with authoritative `turn/plan/updated` steps when available.
- Promotes real item start/completion events into the visible checklist and marks each exact item complete in real time.
- Adds truthful, human-readable progress verification at most 90 seconds apart while a turn remains active.
- Adds the guarded **Delete all sessions and threads** Settings control backed by transactional backup, active-work refusal, verification, and rollback while preserving projects and project data.
- Preserves all six GUI effort choices as distinct NVIDIA reasoning budgets: 0, 256, 1024, 4096, 8192, and 16384.
- Verified 131 Python tests, the JavaScript state suite, package/signature identity, headless boot service, NVIDIA 550B catalog, cleanup rejection guard, original-app isolation, and no activity launch during installation.

## 4.7.0 — 2026-07-20

- Detects the observed false terminal where a tool-using turn forgets the accepted request and asks for a new task.
- Suppresses false completion and its ringtone, then continues the same latest thread with the authoritative user request.
- Preserves the selected effort level and blocks stale recovery from overwriting a newer turn.
- Adds bounded continuation retries, repeated-false-terminal backoff, and orphan RPC backoff without silently accepting failure.
- Makes paired-Windows probes short and serialized so an offline PC cannot consume the whole turn with stacked waits.
- Adds privacy-safe continuity audit metadata without logging user message text.
- Verified 129 Python tests, the JavaScript progress suite, exact screenshot-derived recovery, live NVIDIA 550B routing, selected effort, installed package identity, and original-app isolation.

## 4.6.0 — 2026-07-20

- Made the live checklist visible for every active turn even when the upstream UI also renders a Plan heading.
- Restored a five-stage checklist from active command/stop state when a page reconnects after submission.
- Removed empty `Running command` and `Planning` placeholders without hiding actual command output.
- Added strict conversion of NVIDIA XML-like pseudo-tool calls into advertised structured tool calls.
- Added a renderer backstop so malformed control tags cannot appear as assistant prose.
- Added version-coupled native/web injection and one-time stale-asset replacement while preserving the current route.
- Kept all six effort selections mapped to their exact NVIDIA reasoning budgets.
- Verified 122 tests, live NVIDIA routing, installed APK identity, and original-app hash preservation.

## 4.4.0 — 2026-07-20

- Removed the duplicated `NVIDIA WORKING` card and frozen elapsed timer entirely.
- Added a singleton, request-specific five-stage checklist immediately for every submitted turn.
- Replaced the baseline checklist with native detailed plans and preserved completed/current/pending transitions.
- Fixed duplicate script injection with a loading lock, one DOM identity, and stale duplicate cleanup.
- Routed all six GUI effort choices to distinct NVIDIA reasoning controls and verified each against the live provider.
- Corrected provider-progress polling to the isolated JSON endpoint with loopback-only CORS.

## 4.3.0 — 2026-07-20

- Replaced the obstructive floating progress overlay with one authoritative native Plan surface.
- Added a non-floating five-line deduplicated English fallback for sessions without a native plan.
- Preserved completed plan items across incremental updates and marked current work in place.
- Suppressed empty standalone Planning and Running command placeholders without hiding command output.

## 4.2.0 — 2026-07-20

- Removed every custom full-page reload recovery path to preserve active routes, drafts, and turns.
- Added in-place WebSocket/SSE restart plus authoritative thread reconciliation after transport failures.
- Added malformed assistant/control-token and transport-error sanitation.
- Added keyboard visual-viewport handling and promotion/composer collision prevention.
- Added regression gates for reload prohibition, fetch/reconnect recovery, release coupling, and small-screen layout.

## 4.1.0 — 2026-07-20

- Replaced stale generic Thinking output with generation-safe submit, steer, stop, item, provider-handoff, retry, and terminal progress states.
- Added a privacy-safe live provider heartbeat and ignored delayed terminal events from superseded turns.
- Added public GitHub account/repository discovery plus paired-PC authenticated `gh` routing without copying credentials.
- Preserved the 4.0 watchdog WebView loader, branded icon, boot receiver, distinct completion chime, NVIDIA-only model route, and original-app isolation.
- Verified 113 Python tests, the JavaScript state suite, a live Nemotron 550B request, silent install, boot recovery, and original APK hash preservation.

## 3.9.2

- Added a shared provider cooldown, two-request upstream limit, full-deadline queuing, and bounded NVIDIA `429`/temporary-error retries.
- Added same-thread recovery for terminal temporary-provider failures, with newer-turn and duplicate-retry guards.
- Sanitized structured JSON and split SSE tool arguments against advertised schemas, including the observed invalid `activeForm` field.
- Prevented transient provider recovery from displaying or chiming as a completed turn.
- Expanded deterministic coverage to 79 tests and verified a live pinned 550B NVIDIA tool call.

## 3.9.1

- Detected app-server turns orphaned by provider client disconnects and safely continued only the same latest turn.
- Closed inherited launcher lock descriptors in every detached runtime process.

## 3.9.0

- Added same-thread context-compaction continuation and hid internal checkpoint output.
- Added exact historical pseudo-tool-call parsing and stricter NVIDIA model pinning.
- Coalesced Android watchdog startup to avoid duplicate process trees.

## 3.8.0

- Removed duplicate whole-page reconnect reloads that caused GUI blinking.
- Added live-event-socket-only connection monitoring with in-place reconnect status.
- Ignored harmless aborted/unknown navigation events in native recovery.
- Opened healthy GUI launches and manual refreshes without intermediate-page flashes.
- Removed pulsing progress animation and narrowed/batched streamed DOM maintenance.
- Made watchdog notifications silent, non-vibrating, alert-once, and status-deduplicated.
- Added environment-key fallback for clean-device NVIDIA setup while preserving broker support.
- Expanded regression coverage to 63 tests.

## 3.7.0

- Added strict `tool_choice`/tools normalization and self-repair.
- Added local NVIDIA-only model catalog and structured transient failure handling.
- Added startup locking, source-generation proxy replacement, renderer recovery, refresh controls, human-readable errors, and independent completion monitoring.
