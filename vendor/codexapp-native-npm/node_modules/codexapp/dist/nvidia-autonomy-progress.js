(function nvidiaAutonomyProgressBootstrap() {
  "use strict";

  const API_VERSION = 10;
  const existingMarker = window.__NVIDIA_AUTONOMY_PROGRESS__;
  if (existingMarker && existingMarker.ready && existingMarker.apiVersion >= API_VERSION && window.NvidiaAutonomyProgress) return;
  if (window.__NVIDIA_AUTONOMY_PROGRESS_LOADING__) return;
  window.__NVIDIA_AUTONOMY_PROGRESS_LOADING__ = true;

  const VERSION = "3.13.0";
  const BOOT_MARKER = { version: VERSION, apiVersion: API_VERSION, ready: false };
  window.__NVIDIA_AUTONOMY_PROGRESS__ = BOOT_MARKER;
  const PANEL_ID = "nvidia-autonomy-progress";
  const NativeWebSocket = window.WebSocket;
  const NativeEventSource = window.EventSource;
  const NativeFetch = window.fetch.bind(window);
  const completedTurns = new Set();
  const manuallyStoppedTurns = new Set();
  const seenEvents = new Set();
  const QUIET_SIGNAL_MS = 12000;
  const STALLED_SIGNAL_MS = 45000;
  const RECONCILE_INTERVAL_MS = 12000;
  const RECONCILE_TIMEOUT_MS = 8000;
  const STREAM_RESTART_MS = 50000;
  const PROVIDER_PROGRESS_INTERVAL_MS = 1500;
  const USER_PROGRESS_INTERVAL_MS = 90000;
  const MAX_GENERATED_PLAN_STEPS = 48;
  let liveSocketGeneration = 0;
  let liveSocketWarningTimer = null;
  let progressStreamGeneration = 0;
  let progressStream = null;
  let progressStreamRetryTimer = null;
  let progressStreamWatchdogTimer = null;
  let progressStreamAttempts = 0;
  let pageUnloading = false;
  let toolbarFrame = 0;
  let testNow = null;
  let documentObserver = null;
  let discoveryInFlight = false;
  let viewportFrame = 0;
  const state = {
    active: false,
    completed: false,
    failed: false,
    collapsed: false,
    hidden: true,
    startedAt: 0,
    turnId: "",
    submissionStartedAt: 0,
    submissionPending: false,
    awaitingContinuation: false,
    recoveryPending: false,
    planExplanation: "",
    planSteps: [],
    planIsBaseline: false,
    activitySteps: [],
    panel: null,
    hideTimer: null,
    currentThreadId: "",
    selectedEffort: "high",
    lastCompletedAt: 0,
    lastSignalAt: 0,
    lastTransportAt: 0,
    lastVerifiedAt: 0,
    lastReconcileAt: 0,
    lastReconcileError: "",
    reconcileInFlight: false,
    quietState: "idle",
    waitingForUser: "",
    toolbar: null,
    toolbarStatus: "Ready",
    compactionPending: false,
    compactionRecoveryTimer: null,
    generation: 0,
    providerProgressInFlight: false,
    providerActiveCount: 0,
    requestSummary: "",
    progressNarrative: "",
    lastUserFacingUpdateAt: 0,
    resumePlanKey: "",
    baselineMatchByActivityKey: {},
    sessionCleanupInFlight: false,
    sessionCleanupResult: "",
    sessionCleanupError: "",
  };

  function nowMs() {
    return testNow == null ? Date.now() : testNow;
  }

  function clean(value) {
    return String(value == null ? "" : value).replace(/\s+/gu, " ").trim();
  }

  function escapeHtml(value) {
    return clean(value)
      .replace(/&/gu, "&amp;")
      .replace(/</gu, "&lt;")
      .replace(/>/gu, "&gt;")
      .replace(/"/gu, "&quot;")
      .replace(/'/gu, "&#39;");
  }

  function formatDuration(milliseconds) {
    const seconds = Math.max(0, Math.floor(milliseconds / 1000));
    const minutes = Math.floor(seconds / 60);
    return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
  }

  function formatAge(timestamp) {
    if (!timestamp) return "not yet";
    const seconds = Math.max(0, Math.floor((nowMs() - timestamp) / 1000));
    if (seconds < 60) return `${seconds}s ago`;
    const minutes = Math.floor(seconds / 60);
    return `${minutes}m ${seconds % 60}s ago`;
  }

  function eventParams(event) {
    return event && event.params && typeof event.params === "object" ? event.params : {};
  }

  function eventItem(event) {
    const params = eventParams(event);
    return params.item && typeof params.item === "object" ? params.item : {};
  }

  function eventThreadId(event) {
    const params = eventParams(event);
    const thread = params.thread && typeof params.thread === "object" ? params.thread : {};
    const turn = params.turn && typeof params.turn === "object" ? params.turn : {};
    const requestParams = params.params && typeof params.params === "object" ? params.params : {};
    return clean(
      params.threadId || params.thread_id || params.conversationId || params.conversation_id
      || requestParams.threadId || requestParams.thread_id || thread.id || turn.threadId || turn.thread_id,
    );
  }

  function routeThreadId() {
    const hash = clean(window.location && window.location.hash);
    const match = hash.match(/^#\/thread\/([^/?#]+)/u);
    if (!match) return "";
    try { return decodeURIComponent(match[1]); } catch (_) { return match[1]; }
  }

  function normalizedStatus(value, fallback = "pending") {
    if (value && typeof value === "object") {
      const keys = Object.keys(value);
      value = value.type || value.status || (keys.length === 1 ? keys[0] : "");
    }
    const status = clean(value).toLowerCase().replace(/[_\s-]+/gu, "");
    if (status === "completed" || status === "complete" || status === "success" || status === "succeeded") return "completed";
    if (status === "inprogress" || status === "active" || status === "running") return "active";
    if (status === "failed" || status === "error" || status === "errored" || status === "systemerror") return "failed";
    if (status === "declined") return "declined";
    if (status === "interrupted" || status === "cancelled" || status === "canceled" || status === "stopped") return "interrupted";
    if (status === "pending" || status === "queued" || status === "pendinginit") return "pending";
    return fallback;
  }

  function humanizeIdentifier(value) {
    const result = clean(value)
      .replace(/([a-z0-9])([A-Z])/gu, "$1 $2")
      .replace(/[_./:-]+/gu, " ")
      .replace(/\s+/gu, " ")
      .trim();
    if (!result) return "the requested tool";
    return result.replace(/\b\w/gu, (letter) => letter.toUpperCase()).slice(0, 90);
  }

  function stepKey(prefix, value, fallback) {
    const id = clean(value || fallback).toLowerCase().replace(/[^a-z0-9._:-]+/gu, "-").slice(0, 160);
    return `${prefix}:${id || "unknown"}`;
  }

  function eventFingerprint(event) {
    let serialized = "";
    try { serialized = JSON.stringify({ method: event && event.method, params: eventParams(event) }); }
    catch (_) { serialized = clean(event && event.method); }
    let hash = 2166136261;
    for (let index = 0; index < serialized.length; index += 1) {
      hash ^= serialized.charCodeAt(index);
      hash = Math.imul(hash, 16777619);
    }
    return `${clean(event && event.method)}|${eventThreadId(event)}|${eventTurnId(event)}|${(hash >>> 0).toString(16)}`;
  }

  function rememberEvent(event) {
    const fingerprint = eventFingerprint(event);
    if (!fingerprint.replace(/\|/gu, "")) return true;
    if (seenEvents.has(fingerprint)) return false;
    seenEvents.add(fingerprint);
    if (seenEvents.size > 1024) seenEvents.delete(seenEvents.values().next().value);
    return true;
  }

  function humanizeCommand(command) {
    const source = clean(command);
    const value = source.toLowerCase();
    if (!value) return "Running the next verified task step";
    if (/codex-win\s+(?:status|diagnostics)\b/u.test(value)) {
      return "Verify the paired Windows gateway and transport";
    }
    if (/codex-win\b/u.test(value)) {
      if (/(get-psdrive|win32_logicaldisk|logicaldisk|freespace)/u.test(value)) return "Measure the Windows drive capacity and free space";
      if (/(get-childitem|measure-object|directory|folder|inventory|scan)/u.test(value)) return "Inventory the requested Windows paths and sizes";
      return "Run the current verified command on the paired Windows PC";
    }
    if (/(codex-research|codex-search|search_query|duckduckgo|google search)/u.test(value)) {
      return "Searching online and comparing current sources";
    }
    if (/(codex-fetch|fetch_url|curl\s|read.*https?:\/\/)/u.test(value)) {
      return "Reading and verifying source details";
    }
    if (/(codex-download|wget\s|download)/u.test(value)) {
      return "Downloading and verifying the requested files";
    }
    if (/(codex-install|pm\s+install|install-multiple)/u.test(value)) {
      return "Installing and independently verifying the app";
    }
    if (/(apksigner|zipalign|\baapt\b|\bd8\b|\bjavac\b)/u.test(value)) {
      return "Building and signing the Android release";
    }
    if (/(python.*unittest|pytest|vitest|npm\s+test|pnpm\s+test|gradle.*test)/u.test(value)) {
      return "Running automated verification checks";
    }
    if (/(codex-identity|vault-health|custom-proxy.*models)/u.test(value)) {
      return "Verifying the NVIDIA provider and model";
    }
    if (/(codex-android|\bam\s+(start|force-stop)|uiautomator|ui automation)/u.test(value)) {
      return "Automating and verifying the requested Android step";
    }
    if (/(apply_patch|git\s+(apply|diff)|patch\s)/u.test(value)) {
      return "Applying the verified project changes";
    }
    if (/(grep\s|find\s|sed\s|ls\s|stat\s|sha256sum|dumpsys|pm\s+path|\bcat\s)/u.test(value)) {
      const path = source.match(/(?:\/[^\s'"]+)+/u);
      return path ? `Inspect ${path[0].slice(0, 110)}` : "Inspect the relevant files and device state";
    }
    return "Running the next verified task step";
  }

  function humanizeItem(item) {
    const value = item && typeof item === "object" ? item : {};
    const type = clean(value.type).toLowerCase();
    if (type === "reasoning") return "Planning and checking the next verified step";
    if (type === "commandexecution") return humanizeCommand(value.command);
    if (type === "filechange") return "Applying the verified project changes";
    if (type === "agentmessage") return "Writing the clear response";
    if (type === "contextcompaction") return "Saving a private context checkpoint";
    if (type === "websearch") return "Searching online and comparing current sources";
    if (type === "mcptoolcall") {
      const name = value.tool || value.toolName || value.tool_name || value.name;
      return `Using ${humanizeIdentifier(name)} to complete this step`;
    }
    if (type === "dynamictoolcall") {
      const name = value.tool || value.toolName || value.tool_name || value.name;
      return `Using ${humanizeIdentifier(name)} to complete this step`;
    }
    if (type === "collabagenttoolcall") return "Coordinating a specialist agent for this step";
    if (type === "subagentactivity") return "Waiting for the specialist agent’s verified result";
    if (type === "imagegeneration") return "Generating the requested image";
    if (type === "imageview") return "Inspecting the image carefully";
    if (type === "sleep") return "Waiting for the scheduled continuation";
    if (type === "hookprompt") return "Running the project’s automatic workflow hook";
    if (type === "plan") return "Creating the detailed execution plan";
    if (type === "enteredreviewmode") return "Reviewing the changes before continuing";
    if (type === "exitedreviewmode") return "Finishing the review and continuing the task";
    if (type === "usermessage") return "Request received";
    return `Working through ${humanizeIdentifier(value.type || "the next task step")}`;
  }

  function itemType(event) {
    return clean(eventItem(event).type).toLowerCase();
  }

  function eventTurnId(event) {
    const params = eventParams(event);
    const turn = params.turn && typeof params.turn === "object" ? params.turn : {};
    return clean(turn.id || params.turnId || params.turn_id || state.turnId || "unknown-turn");
  }

  function explicitEventTurnId(event) {
    const params = eventParams(event);
    const turn = params.turn && typeof params.turn === "object" ? params.turn : {};
    return clean(turn.id || params.turnId || params.turn_id);
  }

  function terminalEventBelongsToCurrentTurn(event) {
    const explicit = explicitEventTurnId(event);
    if (!explicit) return !state.submissionPending;
    if (state.submissionPending || state.turnId.startsWith("pending-")) return false;
    return !state.turnId || explicit === state.turnId;
  }

  function injectStyle() {
    if (document.getElementById(`${PANEL_ID}-style`)) return;
    const style = document.createElement("style");
    style.id = `${PANEL_ID}-style`;
    style.textContent = `
      #${PANEL_ID} { list-style:none; width:100%; max-width:min(45rem,calc(100vw - 20px)); margin:12px auto; padding:0 10px; box-sizing:border-box; font-family:Inter,system-ui,-apple-system,sans-serif; }
      #${PANEL_ID}.na-hidden { display:none !important; }
      #${PANEL_ID}.na-floating { position:static !important; inset:auto !important; transform:none !important; z-index:auto !important; pointer-events:auto; }
      #${PANEL_ID} .na-plan { overflow:hidden; border:1px solid rgba(20,126,180,.8); border-radius:18px; background:#081224; color:#f4f7fb; padding:16px; }
      #${PANEL_ID} .na-plan-title { display:flex; align-items:center; justify-content:space-between; margin:0 0 12px; font-size:18px; font-weight:750; }
      #${PANEL_ID} .na-plan-state { color:#55baf3; font-size:12px; font-weight:700; }
      #${PANEL_ID} .na-explanation { margin:0 0 12px; color:#b9c8da; font-size:13px; line-height:1.45; }
      #${PANEL_ID} .na-live-update { display:flex; flex-direction:column; gap:3px; margin:0 0 12px; padding:10px 12px; border:1px solid rgba(57,230,197,.28); border-radius:13px; background:rgba(7,31,32,.78); color:#e8fffa; font-size:13px; line-height:1.4; }
      #${PANEL_ID} .na-live-update strong { color:#39e6c5; font-size:11px; letter-spacing:.08em; text-transform:uppercase; }
      #${PANEL_ID} .na-live-update small { color:#91aaa5; font-size:11px; }
      #${PANEL_ID} .na-steps { display:flex; flex-direction:column; gap:9px; margin:0; padding:0; list-style:none; }
      #${PANEL_ID} .na-step { display:grid; grid-template-columns:22px 1fr; gap:10px; align-items:start; padding:11px 12px; border:1px solid #3b414d; border-radius:14px; background:#20232a; color:#c4cad3; font-size:14px; line-height:1.4; }
      #${PANEL_ID} .na-step[data-status="active"] { color:#effff4; }
      #${PANEL_ID} .na-step[data-status="failed"] { color:#ffb4b4; }
      #${PANEL_ID} .na-step[data-status="declined"],#${PANEL_ID} .na-step[data-status="interrupted"] { color:#ffd58a; }
      #${PANEL_ID} .na-mark { color:#39e6c5; font-weight:900; text-align:center; }
      #${PANEL_ID} .na-step[data-status="active"] .na-mark { color:#9cff47; }
      #${PANEL_ID} .na-step[data-status="failed"] .na-mark { color:#ff7474; }
      #${PANEL_ID} .na-step[data-status="pending"] .na-mark { color:#718078; }
      #${PANEL_ID} .na-step[data-status="declined"] .na-mark,#${PANEL_ID} .na-step[data-status="interrupted"] .na-mark { color:#ffbd45; }
      #${PANEL_ID} .na-step[data-status="active"] { border-color:#9a4b12; background:#2a170f; }
      #${PANEL_ID} .na-step[data-status="completed"] { border-color:#075c49; background:#09261f; }
      #nvidia-autonomy-tools { position:fixed; right:10px; top:76px; z-index:2147482999; display:flex; flex-wrap:wrap; justify-content:flex-end; gap:6px; max-width:calc(100vw - 20px); font-family:Inter,system-ui,sans-serif; }
      #nvidia-autonomy-tools button,#nvidia-autonomy-tools .na-tool-status { border:1px solid rgba(118,185,0,.42); border-radius:999px; padding:7px 10px; background:rgba(5,16,12,.92); color:#eaffdf; font-size:11px; font-weight:700; box-shadow:0 7px 20px rgba(0,0,0,.28); backdrop-filter:blur(14px); }
      #nvidia-autonomy-tools button:disabled { opacity:.48; }
      #nvidia-autonomy-tools .na-tool-status { border-color:rgba(57,230,197,.35); color:#9fe9dc; }
      .na-repaired-notice { margin:8px 0; padding:10px 12px; border:1px solid rgba(118,185,0,.35); border-radius:12px; background:rgba(12,25,16,.88); color:#ccefb6; font-size:13px; }
      .na-provider-error { display:block; margin:10px 0; padding:12px 14px; border:1px solid rgba(255,153,102,.38); border-radius:14px; background:linear-gradient(145deg,rgba(41,18,15,.92),rgba(20,12,18,.94)); color:#ffd8c8; font-size:14px; line-height:1.45; white-space:normal; }
      .conversation-item.na-internal-compaction { display:none !important; }
      html { --na-visual-height:100dvh; --na-keyboard-inset:0px; }
      body.na-keyboard-open #nvidia-autonomy-tools { display:none !important; }
      body.na-keyboard-open [data-na-promotion-collision="true"] { display:none !important; }
      .na-transport-recovery { display:block; margin:10px 0; padding:12px 14px; border:1px solid rgba(255,189,69,.38); border-radius:14px; background:linear-gradient(145deg,rgba(39,29,10,.93),rgba(18,15,12,.95)); color:#ffe4aa; font-size:14px; line-height:1.45; white-space:normal; }
      .na-empty-command-heading { display:none !important; }
      .na-session-danger { margin:14px 18px; padding:14px; border:1px solid rgba(218,0,59,.72); border-radius:16px; background:rgba(68,12,28,.72); color:#ffeaf0; font-family:Inter,system-ui,-apple-system,sans-serif; }
      .na-session-danger-copy { display:flex; flex-direction:column; gap:7px; margin-bottom:12px; font-size:13px; line-height:1.48; }
      .na-session-danger-copy strong { font-size:16px; }
      .na-session-danger button { width:100%; border:1px solid rgba(255,255,255,.18); border-radius:12px; padding:12px 14px; background:#d9003b; color:#fff; font-weight:800; font-size:14px; }
      .na-session-danger button:disabled { opacity:.5; }
      .na-session-danger-confirm { display:flex; flex-direction:column; gap:10px; }
      .na-session-danger-confirm label { color:#ffd4df; font-size:12px; line-height:1.4; }
      .na-session-danger-confirm input { width:100%; box-sizing:border-box; border:1px solid #704050; border-radius:10px; padding:10px; background:#21151a; color:#fff; font:inherit; }
      .na-session-danger-actions { display:grid; grid-template-columns:1fr 1.5fr; gap:8px; }
      .na-session-danger-actions button:first-child { background:#28242a; }
      .na-session-danger-result { margin-top:10px; color:#9ff3ce; font-size:12px; line-height:1.4; }
      .na-session-danger-error { margin-top:10px; color:#ffb4c5; font-size:12px; line-height:1.4; }
    `;
    (document.head || document.documentElement).appendChild(style);
  }

  function ensurePanel() {
    injectStyle();
    const matches = [...document.querySelectorAll(`[id="${PANEL_ID}"]`)];
    if (!state.panel || !state.panel.isConnected) state.panel = matches[0] || null;
    matches.forEach((candidate) => {
      if (candidate !== state.panel && candidate.parentNode) candidate.parentNode.removeChild(candidate);
    });
    if (!state.panel) {
      state.panel = document.createElement("section");
      state.panel.id = PANEL_ID;
      state.panel.setAttribute("role", "status");
      state.panel.setAttribute("aria-live", "polite");
      state.panel.className = "na-hidden";
    }
    const anchor = document.querySelector(".conversation-bottom-anchor,[data-testid='conversation-bottom-anchor']");
    if (anchor && anchor.parentNode) {
      if (state.panel.parentNode !== anchor.parentNode || state.panel.nextSibling !== anchor) {
        anchor.parentNode.insertBefore(state.panel, anchor);
      }
      state.panel.classList.remove("na-floating");
    } else {
      const inlineHost = document.querySelector("[role='log'],.conversation-list,main");
      if (inlineHost && state.panel.parentNode !== inlineHost) inlineHost.appendChild(state.panel);
      else if (document.body && state.panel.parentNode !== document.body) document.body.appendChild(state.panel);
      state.panel.classList.add("na-floating");
    }
    return state.panel;
  }

  function activeActivityStep() {
    return [...state.activitySteps].reverse().find((step) => step.status === "active") || null;
  }

  function livenessState() {
    if (state.completed) return "complete";
    if (state.failed) return "failed";
    if (state.waitingForUser) return "waiting";
    if (!state.active) return "idle";
    if (state.reconcileInFlight) return "checking";
    const baseline = state.lastSignalAt || state.submissionStartedAt || state.startedAt;
    const signalAge = baseline ? nowMs() - baseline : 0;
    if (signalAge <= QUIET_SIGNAL_MS) return "working";
    const verifiedAge = state.lastVerifiedAt ? nowMs() - state.lastVerifiedAt : Number.POSITIVE_INFINITY;
    if (signalAge >= STALLED_SIGNAL_MS && verifiedAge >= STALLED_SIGNAL_MS) return "stalled";
    return "quiet";
  }

  function currentLabel() {
    const liveState = livenessState();
    if (state.completed) return "Mission complete";
    if (state.failed) return "The turn stopped before completion";
    if (state.waitingForUser) return state.waitingForUser;
    if (state.awaitingContinuation) {
      if (liveState === "stalled") return "The context checkpoint is saved; continuation has not been verified yet";
      return "Context checkpoint saved — waiting for the verified continuation";
    }
    if (state.recoveryPending) {
      if (liveState === "stalled") return "The interruption is recorded; a recovered turn has not been verified yet";
      return "Temporary interruption recorded — checking for the verified recovery";
    }
    if (state.submissionPending) return "Sending your request to the local agent";
    const active = activeActivityStep();
    if (liveState === "checking") return "Checking the authoritative turn state";
    if (liveState === "stalled") return "Live progress is delayed — reconnecting and checking the turn";
    if (liveState === "quiet") {
      if (state.lastVerifiedAt) {
        return `${active ? active.label : "The turn is still running"} — verified ${formatAge(state.lastVerifiedAt)}`;
      }
      return "No new agent event yet — checking the authoritative turn state";
    }
    if (active) return active.label;
    if (state.active) return "Request accepted — waiting for the next verified event";
    return "Ready";
  }

  function stepMarkup(step) {
    const marks = { completed: "✓", failed: "!", declined: "×", interrupted: "—", pending: "○", active: "●" };
    const status = normalizedStatus(step.status, "pending");
    return `<li class="na-step" data-status="${status}"><span class="na-mark">${marks[status] || "○"}</span><span>${escapeHtml(step.label)}</span></li>`;
  }

  function render() {
    state.quietState = livenessState();
    if (!document.documentElement) return;
    const panel = ensurePanel();
    // The native Vue turn-progress card owns all visible progress. Keep the
    // transport/recovery observer active, but never render a second synthetic
    // plan below the conversation.
    panel.classList.add("na-hidden");
    panel.innerHTML = "";
  }

  function upsertActivityStep(key, label, status = "active") {
    const safeLabel = clean(label);
    const safeKey = clean(key);
    if (!safeLabel || !safeKey) return null;
    const normalized = normalizedStatus(status, "active");
    let existing = state.activitySteps.find((step) => step.key === safeKey);
    if (!existing) existing = [...state.activitySteps].reverse().find((step) => step.label === safeLabel && step.status === normalized);
    if (existing) {
      existing.label = safeLabel;
      existing.status = normalized;
      existing.updatedAt = nowMs();
    } else {
      state.activitySteps.push({ key: safeKey, label: safeLabel, status: normalized, updatedAt: nowMs() });
      if (state.activitySteps.length > 64) state.activitySteps = state.activitySteps.slice(-64);
    }
    state.hidden = false;
    state.completed = false;
    state.failed = false;
    return existing || state.activitySteps[state.activitySteps.length - 1];
  }

  function markActivityStep(key, status, label) {
    const existing = state.activitySteps.find((step) => step.key === clean(key));
    if (!existing) return label ? upsertActivityStep(key, label, status) : null;
    if (label) existing.label = clean(label);
    existing.status = normalizedStatus(status, existing.status);
    existing.updatedAt = nowMs();
    return existing;
  }

  function addStep(label, key = stepKey("activity", label, state.activitySteps.length), status = "active") {
    upsertActivityStep(key, label, status);
    render();
  }

  function resetTurnState() {
    state.planExplanation = "";
    state.planSteps = [];
    state.planIsBaseline = false;
    state.activitySteps = [];
    state.waitingForUser = "";
    state.lastVerifiedAt = 0;
    state.lastReconcileAt = 0;
    state.lastReconcileError = "";
    state.reconcileInFlight = false;
    state.awaitingContinuation = false;
    state.recoveryPending = false;
    state.compactionPending = false;
    state.providerActiveCount = 0;
    state.requestSummary = "";
    state.progressNarrative = "";
    state.lastUserFacingUpdateAt = 0;
    state.resumePlanKey = "";
    state.baselineMatchByActivityKey = {};
  }

  function requestText(params) {
    const input = params && Array.isArray(params.input) ? params.input : [];
    const text = input.map((item) => item && typeof item === "object" ? item.text : "").filter(Boolean).join(" ");
    return clean(text).slice(0, 12000);
  }

  function uniqueLabels(labels) {
    const seen = new Set();
    return labels.filter((label) => {
      const normalized = clean(label);
      const key = normalized.toLowerCase();
      if (!normalized || seen.has(key)) return false;
      seen.add(key);
      return true;
    }).slice(0, MAX_GENERATED_PLAN_STEPS);
  }

  function windowsTargets(request) {
    const source = String(request || "");
    const matches = source.match(/[A-Za-z]:\\.*?(?=\s+[A-Za-z]:\\|\s+[.;](?:\s|$)|$)/gu) || [];
    return uniqueLabels(matches.map((value) => clean(value).replace(/[.,;]+$/u, ""))).slice(0, 24);
  }

  function requestClauses(request) {
    return uniqueLabels(String(request || "")
      .split(/(?:\n+|\s+\d+[.)]\s+|[;]+|\s+and\s+then\s+)/iu)
      .map((value) => clean(value))
      .filter((value) => value.length >= 18 && value.length <= 180))
      .slice(0, 12);
  }

  function generatedPlanLabels(request = "") {
    const full = clean(request);
    const summary = full.replace(/[.!?]+$/u, "").slice(0, 150);
    const lower = full.toLowerCase();
    const targets = windowsTargets(full);
    const labels = [
      summary ? `Confirm the objective and success criteria: ${summary}` : "Confirm the request and its success criteria",
      "Load the required capabilities and inspect the current state",
    ];
    if (/(windows|\bpc\b|[a-z]:\\)/iu.test(full)) {
      labels.push(
        "Verify the paired Windows gateway identity and transport",
        "Capture the starting drive capacity and free-space baseline",
      );
      targets.forEach((target) => labels.push(`Inventory ${target} without changing its contents`));
      labels.push(
        "Classify candidates by safety, ownership, age, and recoverability",
        "Exclude active, protected, credential, project, and user data",
      );
      if (/(delete|remove|clean|free\s+space)/u.test(lower)) {
        labels.push(
          "Prepare recoverable deletion evidence before changing data",
          "Remove only candidates proven unnecessary, one guarded target at a time",
          "Verify every requested path still retains required files and functionality",
        );
      }
      labels.push(
        "Measure the final drive free space using the same baseline method",
        "Calculate and report the exact verified space difference",
      );
    } else if (/(android|\bapp\b|apk|package)/u.test(lower)) {
      labels.push(
        "Resolve the exact Android package and installed identity",
        "Inspect permissions, runtime state, and required device capabilities",
        "Perform the requested Android actions through verified interfaces",
        "Verify the final foreground, package, and data state",
      );
    } else if (/(code|project|repository|repo|build|compile|test|fix|bug)/u.test(lower)) {
      labels.push(
        "Inspect the relevant project files and governing instructions",
        "Reproduce the reported behavior and capture concrete evidence",
        "Identify the root cause and affected code paths",
        "Implement the smallest complete correction",
        "Add focused regression coverage for the observed failure",
        "Run focused checks, then the complete relevant test suite",
        "Build the final artifact and verify it independently",
      );
    } else if (/(search|online|website|download|research)/u.test(lower)) {
      labels.push(
        "Search current sources without opening visible applications",
        "Read and compare the strongest primary sources",
        "Verify the selected result against the request",
        "Download and validate any requested artifact",
      );
    } else {
      requestClauses(full).forEach((clause) => labels.push(`Complete: ${clause}`));
      labels.push(
        "Execute each required action through the available capability surface",
        "Check each result before moving to the next action",
      );
    }
    labels.push(
      "Run an end-to-end verification against every requested outcome",
      "Deliver the verified result, evidence, and any remaining external blocker",
    );
    while (labels.length < 8) labels.splice(labels.length - 2, 0, `Verify implementation checkpoint ${labels.length - 1}`);
    return uniqueLabels(labels);
  }

  function createBaselinePlan(request = "") {
    state.requestSummary = clean(request || state.requestSummary);
    state.planIsBaseline = false;
    state.planExplanation = "";
    state.planSteps = [];
  }

  function planStepByKey(key) {
    return state.planSteps.find((step) => step.key === clean(key)) || null;
  }

  function activateOnlyPlanStep(key) {
    const target = planStepByKey(key);
    if (!target || target.status === "completed") return null;
    state.planSteps.forEach((step) => {
      if (step.status === "active" && step.key !== target.key) step.status = "pending";
    });
    target.status = "active";
    target.updatedAt = nowMs();
    return target;
  }

  function appendLivePlanStep(key, label, status = "active") {
    if (!state.planIsBaseline) return null;
    const safeKey = `live:${clean(key)}`;
    let step = planStepByKey(safeKey);
    if (!step) {
      step = { key: safeKey, label: clean(label), status: "pending", updatedAt: nowMs(), live: true };
      const finalIndex = Math.max(0, state.planSteps.length - 2);
      state.planSteps.splice(finalIndex, 0, step);
      if (state.planSteps.length > MAX_GENERATED_PLAN_STEPS) {
        const removable = state.planSteps.findIndex((entry) => entry.live && entry.status === "completed");
        if (removable >= 0) state.planSteps.splice(removable, 1);
      }
    }
    if (label) step.label = clean(label);
    if (normalizedStatus(status, "active") === "active") {
      const currentGoal = state.planSteps.find((entry) => entry.status === "active" && !entry.live);
      state.resumePlanKey = currentGoal ? currentGoal.key : state.resumePlanKey;
      activateOnlyPlanStep(step.key);
    } else {
      step.status = normalizedStatus(status, step.status);
    }
    step.updatedAt = nowMs();
    return step;
  }

  function completeLivePlanStep(key, label, status = "completed") {
    if (!state.planIsBaseline) return null;
    const step = appendLivePlanStep(key, label, "pending");
    if (!step) return null;
    step.status = normalizedStatus(status, "completed");
    step.updatedAt = nowMs();
    const resume = planStepByKey(state.resumePlanKey);
    if (resume && resume.status !== "completed") activateOnlyPlanStep(resume.key);
    else {
      const pending = state.planSteps.find((entry) => !entry.live && entry.status === "pending");
      if (pending) activateOnlyPlanStep(pending.key);
    }
    return step;
  }

  function noteProgress(label) {
    const value = clean(label);
    if (!value) return;
    state.progressNarrative = value.slice(0, 260);
    state.lastUserFacingUpdateAt = nowMs();
  }

  function semanticStepTokens(value) {
    const aliases = {
      connected: "connect", connecting: "connect", connection: "connect", connectivity: "connect",
      checked: "check", checking: "check", verified: "verify", verifying: "verify",
      windows: "windows", gateway: "gateway", transport: "transport", paired: "paired",
      scanned: "scan", scanning: "scan", inspected: "inspect", inspecting: "inspect",
      built: "build", building: "build", tested: "test", testing: "test",
      installed: "install", installing: "install", downloaded: "download", downloading: "download",
    };
    const ignored = new Set(["the", "a", "an", "and", "or", "to", "for", "of", "on", "in", "with", "this", "that", "current", "requested", "verified", "step"]);
    return new Set(clean(value).toLowerCase().replace(/[^a-z0-9]+/gu, " ").split(" ")
      .map((token) => aliases[token] || token.replace(/(?:ing|ed)$/u, ""))
      .filter((token) => token.length >= 3 && !ignored.has(token)));
  }

  function matchBaselineStep(activityKey, label, status) {
    if (!state.planIsBaseline) return null;
    const key = clean(activityKey);
    let matchedKey = state.baselineMatchByActivityKey[key];
    let target = matchedKey ? planStepByKey(matchedKey) : null;
    if (!target) {
      const actionTokens = semanticStepTokens(label);
      let bestScore = 0;
      state.planSteps.filter((step) => !step.live && step.status !== "completed").forEach((step) => {
        const stepTokens = semanticStepTokens(step.label);
        let score = 0;
        actionTokens.forEach((token) => { if (stepTokens.has(token)) score += 1; });
        if (score > bestScore) {
          bestScore = score;
          target = step;
        }
      });
      if (!target || bestScore < 2) return null;
      state.baselineMatchByActivityKey[key] = target.key;
    }
    const normalized = normalizedStatus(status, "active");
    target.status = normalized;
    target.updatedAt = nowMs();
    if (normalized === "active") {
      state.planSteps.forEach((step) => {
        if (!step.live && step.key !== target.key && step.status === "active") step.status = "pending";
      });
    } else if (normalized === "completed") {
      const next = state.planSteps.find((step) => !step.live && step.status === "pending");
      if (next) {
        next.status = "active";
        next.updatedAt = nowMs();
      }
    }
    return target;
  }

  function advanceBaseline(index) {
    if (!state.planIsBaseline) return;
    const baselineSteps = state.planSteps.filter((step) => !step.live);
    baselineSteps.forEach((step, stepIndex) => {
      if (stepIndex < index) step.status = "completed";
      else if (stepIndex === index) step.status = "active";
      else if (step.status !== "completed" && step.status !== "failed" && step.status !== "interrupted") step.status = "pending";
      step.updatedAt = nowMs();
    });
  }

  function startSubmission(threadId, request = "") {
    if (state.hideTimer) window.clearTimeout(state.hideTimer);
    if (state.compactionRecoveryTimer) window.clearTimeout(state.compactionRecoveryTimer);
    resetTurnState();
    const started = nowMs();
    state.generation += 1;
    state.active = true;
    state.completed = false;
    state.failed = false;
    state.hidden = false;
    state.collapsed = false;
    state.startedAt = started;
    state.submissionStartedAt = started;
    state.submissionPending = true;
    state.awaitingContinuation = false;
    state.recoveryPending = false;
    state.compactionPending = false;
    state.turnId = `pending-${started}`;
    state.currentThreadId = clean(threadId || state.currentThreadId || routeThreadId());
    state.lastSignalAt = started;
    createBaselinePlan(request);
    upsertActivityStep("request:submit", "Sending your request to the local agent", "active");
    noteProgress("Request accepted by the NVIDIA app and sent to the isolated local agent");
    render();
  }

  function finishBaselineSteps(status = "completed") {
    state.activitySteps.forEach((step) => {
      if ((step.key.startsWith("turn:") || step.key === "provider:handoff" || step.key === "provider:request") && step.status === "active") {
        step.status = normalizedStatus(status, "completed");
        step.updatedAt = nowMs();
      }
    });
  }

  function beginSteer(threadId) {
    const owner = clean(threadId || state.currentThreadId || routeThreadId());
    if (owner) state.currentThreadId = owner;
    state.generation += 1;
    state.active = true;
    state.completed = false;
    state.failed = false;
    state.hidden = false;
    state.collapsed = false;
    state.submissionPending = false;
    state.waitingForUser = "";
    state.activitySteps.forEach((step) => {
      if (step.status === "active") step.status = "interrupted";
    });
    upsertActivityStep("request:steer", "New direction received — updating the current work", "active");
    state.lastSignalAt = nowMs();
    render();
  }

  function finishSteer() {
    markActivityStep("request:steer", "completed", "New direction applied to the current work");
    upsertActivityStep(stepKey("turn", state.turnId, "steered"), "Planning the next verified step from your new direction", "active");
    state.lastSignalAt = nowMs();
    render();
  }

  function beginInterrupt() {
    state.generation += 1;
    state.hidden = false;
    state.collapsed = false;
    state.activitySteps.forEach((step) => {
      if (step.status === "active") step.status = "interrupted";
    });
    upsertActivityStep("request:interrupt", "Stopping the current task safely", "active");
    state.lastSignalAt = nowMs();
    render();
  }

  function finishInterrupt() {
    markActivityStep("request:interrupt", "interrupted", "Current task stopped safely");
    state.active = false;
    state.completed = false;
    state.failed = true;
    state.submissionPending = false;
    state.lastSignalAt = nowMs();
    render();
  }

  function startTurn(turnId, threadId, request = "") {
    if (state.hideTimer) window.clearTimeout(state.hideTimer);
    if (state.compactionRecoveryTimer) window.clearTimeout(state.compactionRecoveryTimer);
    state.compactionRecoveryTimer = null;
    const id = clean(turnId) || `turn-${nowMs()}`;
    const owner = clean(threadId || state.currentThreadId || routeThreadId());
    const wasAwaitingContinuation = state.awaitingContinuation;
    const wasRecovering = state.recoveryPending;
    const ownerChanged = Boolean(owner && state.currentThreadId && owner !== state.currentThreadId);
    const continuing = !ownerChanged && state.active && owner && owner === state.currentThreadId
      && (state.submissionPending || wasAwaitingContinuation || wasRecovering || state.compactionPending || state.turnId === id);
    if (!continuing) {
      resetTurnState();
      state.startedAt = nowMs();
    }
    state.active = true;
    state.completed = false;
    state.failed = false;
    state.hidden = false;
    state.collapsed = false;
    state.submissionPending = false;
    state.awaitingContinuation = false;
    state.recoveryPending = false;
    state.waitingForUser = "";
    state.compactionPending = false;
    state.turnId = id;
    if (owner) state.currentThreadId = owner;
    state.lastSignalAt = nowMs();
    if (!state.planSteps.length) createBaselinePlan(request);
    advanceBaseline(1);
    markActivityStep("request:submit", "completed", "Request accepted by the local agent");
    if (wasAwaitingContinuation) {
      markActivityStep("continuation:wait", "completed", "Verified continuation started");
    }
    if (wasRecovering) {
      markActivityStep("recovery:wait", "completed", "Verified recovery turn started");
    }
    upsertActivityStep(stepKey("turn", id, "active"), "Planning and checking the next verified step", "active");
    noteProgress(wasAwaitingContinuation
      ? "The verified continuation started and work is proceeding from the saved checkpoint"
      : wasRecovering
        ? "The recovered turn is active and continuing the same task"
        : "The NVIDIA turn started and is planning the first verified action");
    render();
  }

  function notifyCompletion(turnId) {
    const id = clean(turnId || state.turnId || "unknown-turn");
    if (completedTurns.has(id)) return;
    completedTurns.add(id);
    if (completedTurns.size > 64) completedTurns.delete(completedTurns.values().next().value);
    try {
      if (window.NvidiaAutonomy && typeof window.NvidiaAutonomy.missionComplete === "function") {
        window.NvidiaAutonomy.missionComplete(id);
      }
    } catch (_) { }
    window.dispatchEvent(new CustomEvent("nvidia-autonomy:mission-complete", { detail: { turnId: id } }));
  }

  function completeTurn(turnId) {
    if (state.planIsBaseline) state.planSteps.forEach((step) => { step.status = "completed"; step.updatedAt = nowMs(); });
    state.activitySteps.forEach((step) => {
      if (step.status === "active") step.status = "completed";
    });
    state.active = false;
    state.completed = true;
    state.failed = false;
    state.submissionPending = false;
    state.awaitingContinuation = false;
    state.recoveryPending = false;
    state.waitingForUser = "";
    state.lastCompletedAt = nowMs();
    state.lastSignalAt = nowMs();
    state.hidden = false;
    noteProgress("Every turn step reached a terminal result and the mission completed");
    render();
    notifyCompletion(turnId);
    if (state.hideTimer) window.clearTimeout(state.hideTimer);
    state.hideTimer = window.setTimeout(() => { state.collapsed = true; render(); }, 12000);
  }

  function failTurn(turnId, label = "The task stopped before completion", status = "failed") {
    if (state.planIsBaseline) {
      const active = state.planSteps.find((step) => step.status === "active");
      if (active) active.status = normalizedStatus(status, "failed");
    }
    state.activitySteps.forEach((step) => {
      if (step.status === "active") step.status = normalizedStatus(status, "failed");
    });
    state.active = false;
    state.completed = false;
    state.failed = true;
    state.submissionPending = false;
    state.awaitingContinuation = false;
    state.recoveryPending = false;
    state.waitingForUser = "";
    state.hidden = false;
    upsertActivityStep(stepKey("terminal", turnId, nowMs()), label, status);
    state.failed = true;
    state.lastSignalAt = nowMs();
    noteProgress(label);
    render();
  }

  async function rpc(method, params, timeoutMs = RECONCILE_TIMEOUT_MS) {
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const timer = controller ? window.setTimeout(() => controller.abort(), Math.max(1000, timeoutMs)) : null;
    try {
      const response = await NativeFetch("/codex-api/rpc", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ method, params }),
        ...(controller ? { signal: controller.signal } : {}),
      });
      const text = await response.text();
      let envelope = null;
      try { envelope = JSON.parse(text); } catch (_) { }
      if (!response.ok || !envelope || !("result" in envelope)) {
        throw new Error((envelope && envelope.error && envelope.error.message) || text.slice(0, 300) || `RPC ${method} failed`);
      }
      return envelope.result;
    } catch (error) {
      if (error && error.name === "AbortError") throw new Error(`RPC ${method} timed out`);
      throw error;
    } finally {
      if (timer) window.clearTimeout(timer);
    }
  }

  function setToolbarStatus(value) {
    state.toolbarStatus = clean(value) || "Ready";
    const status = state.toolbar && state.toolbar.querySelector(".na-tool-status");
    if (status) status.textContent = state.toolbarStatus;
  }

  function threadIsActive(thread) {
    const status = thread && thread.status;
    const activeStates = new Set(["active", "inprogress", "in_progress", "running", "pending"]);
    if (activeStates.has(clean(status).toLowerCase())) return true;
    if (status && typeof status === "object") {
      return activeStates.has(clean(status.type || status.status || Object.keys(status)[0]).toLowerCase());
    }
    const turns = Array.isArray(thread && thread.turns) ? thread.turns : [];
    return turns.some((turn) => activeStates.has(clean(turn && turn.status).toLowerCase()));
  }

  async function archiveIdleThreads() {
    const button = state.toolbar && state.toolbar.querySelector('[data-action="archive"]');
    if (button) button.disabled = true;
    try {
      setToolbarStatus("Inventory…");
      const all = [];
      let cursor = null;
      do {
        const page = await rpc("thread/list", { archived: false, limit: 100, sortKey: "updated_at", modelProviders: [], cursor });
        all.push(...(Array.isArray(page.data) ? page.data : []));
        cursor = typeof page.nextCursor === "string" && page.nextCursor ? page.nextCursor : null;
      } while (cursor);
      const skipped = all.filter(threadIsActive);
      const candidates = all.filter((thread) => thread && thread.id && !threadIsActive(thread));
      if (!candidates.length) { setToolbarStatus(`0 cleaned · ${skipped.length} active`); return; }
      let next = 0, archived = 0, failed = 0;
      async function worker() {
        while (next < candidates.length) {
          const item = candidates[next++];
          try { await rpc("thread/archive", { threadId: item.id }); archived += 1; }
          catch (_) { failed += 1; }
          setToolbarStatus(`${archived}/${candidates.length} cleaned`);
        }
      }
      await Promise.all([worker(), worker(), worker(), worker(), worker(), worker(), worker(), worker()]);
      setToolbarStatus(`${archived} cleaned · ${skipped.length} active · ${failed} failed`);
      resynchronizeWorkspace("idle threads cleaned");
    } catch (error) {
      setToolbarStatus(`Archive error: ${clean(error.message).slice(0, 80)}`);
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function deleteAllSessionsAndThreads(confirmation) {
    if (clean(confirmation) !== "DELETE ALL SESSIONS") {
      throw new Error("Type DELETE ALL SESSIONS exactly to continue");
    }
    if (state.sessionCleanupInFlight) throw new Error("Session cleanup is already running");
    state.sessionCleanupInFlight = true;
    state.sessionCleanupResult = "";
    state.sessionCleanupError = "";
    try {
      const response = await NativeFetch("/codex-api/threads/delete-all", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation: "DELETE ALL SESSIONS" }),
      });
      const envelope = await response.json().catch(() => ({}));
      if (!response.ok || !envelope || !envelope.data) {
        throw new Error(clean(envelope && (envelope.error || envelope.message)) || "Failed to delete sessions safely");
      }
      const result = envelope.data;
      const deletedThreads = Math.max(0, Number(result.deletedThreadCount) || 0);
      const deletedFiles = Math.max(0, Number(result.deletedSessionFileCount) || 0);
      state.sessionCleanupResult = `${deletedThreads} threads and ${deletedFiles} session files deleted; projects and reusable data were preserved.`;
      setToolbarStatus(`${deletedThreads} sessions deleted safely`);
      resetTurnState();
      state.active = false;
      state.completed = false;
      state.failed = false;
      state.hidden = true;
      state.turnId = "";
      state.currentThreadId = "";
      return result;
    } catch (error) {
      state.sessionCleanupError = clean(error && error.message) || "Failed to delete sessions safely";
      setToolbarStatus(`Session cleanup refused: ${state.sessionCleanupError.slice(0, 64)}`);
      throw error;
    } finally {
      state.sessionCleanupInFlight = false;
      ensureSessionCleanupPanel(true);
    }
  }

  function renderSessionCleanupPanel(section, forceConfirmation = false) {
    if (!section) return;
    const confirmationOpen = forceConfirmation || section.dataset.confirmationOpen === "true";
    section.dataset.confirmationOpen = confirmationOpen ? "true" : "false";
    const resultMarkup = state.sessionCleanupResult ? `<div class="na-session-danger-result" role="status">${escapeHtml(state.sessionCleanupResult)}</div>` : "";
    const errorMarkup = state.sessionCleanupError ? `<div class="na-session-danger-error" role="alert">${escapeHtml(state.sessionCleanupError)}</div>` : "";
    const actionMarkup = confirmationOpen
      ? `<div class="na-session-danger-confirm"><label>Type DELETE ALL SESSIONS to confirm. Deletion is refused while any work or approval is active.</label><input type="text" autocomplete="off" spellcheck="false" placeholder="DELETE ALL SESSIONS" ${state.sessionCleanupInFlight ? "disabled" : ""}><div class="na-session-danger-actions"><button type="button" data-cleanup-cancel ${state.sessionCleanupInFlight ? "disabled" : ""}>Cancel</button><button type="button" data-cleanup-confirm disabled>${state.sessionCleanupInFlight ? "Deleting safely…" : "Permanently delete sessions"}</button></div></div>`
      : `<button type="button" data-cleanup-open>Delete all sessions and threads</button>`;
    section.innerHTML = `<div class="na-session-danger-copy"><strong>Clean sessions and threads</strong><span>Deletes every chat session and thread. Projects, project files, plugins, skills, accounts, settings, models, memories, and project automations stay intact.</span></div>${actionMarkup}${resultMarkup}${errorMarkup}`;
    const open = section.querySelector("[data-cleanup-open]");
    if (open) open.addEventListener("click", () => {
      state.sessionCleanupError = "";
      renderSessionCleanupPanel(section, true);
    });
    const cancel = section.querySelector("[data-cleanup-cancel]");
    if (cancel) cancel.addEventListener("click", () => {
      state.sessionCleanupError = "";
      section.dataset.confirmationOpen = "false";
      renderSessionCleanupPanel(section, false);
    });
    const input = section.querySelector("input");
    const confirm = section.querySelector("[data-cleanup-confirm]");
    if (input && confirm) {
      const updateConfirm = () => { confirm.disabled = state.sessionCleanupInFlight || input.value !== "DELETE ALL SESSIONS"; };
      input.addEventListener("input", updateConfirm);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !confirm.disabled) confirm.click();
      });
      confirm.addEventListener("click", async () => {
        if (confirm.disabled) return;
        confirm.disabled = true;
        input.disabled = true;
        confirm.textContent = "Deleting safely…";
        try {
          await deleteAllSessionsAndThreads(input.value);
          if (window.location && typeof window.location.assign === "function") window.location.assign("/");
        } catch (_) {
          renderSessionCleanupPanel(section, true);
        }
      });
    }
  }

  function ensureSessionCleanupPanel(forceRender = false) {
    if (!document.querySelector) return null;
    const settings = document.querySelector(".sidebar-settings-panel");
    if (!settings) return null;
    const nativeSection = settings.querySelector(".sidebar-session-danger");
    if (nativeSection) {
      const injectedSection = settings.querySelector(".na-session-danger");
      if (injectedSection && injectedSection.parentNode) injectedSection.parentNode.removeChild(injectedSection);
      return nativeSection;
    }
    let section = settings.querySelector(".na-session-danger");
    if (!section) {
      section = document.createElement("section");
      section.className = "na-session-danger";
      section.setAttribute("aria-label", "Clean sessions and threads");
      const anchor = settings.querySelector(".sidebar-settings-rate-limits,.sidebar-settings-build-label");
      settings.insertBefore(section, anchor || null);
      renderSessionCleanupPanel(section, false);
    } else if (forceRender) {
      renderSessionCleanupPanel(section, section.dataset.confirmationOpen === "true");
    }
    return section;
  }

  async function addProject() {
    const path = clean(window.prompt("Absolute folder path to add as a project. Existing folders only; no files will be changed.") || "");
    if (!path) return;
    if (!path.startsWith("/data/data/com.termux/files/home/")) {
      setToolbarStatus("Project must be an absolute Termux-home folder"); return;
    }
    try {
      const response = await NativeFetch("/codex-api/project-root", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path, createIfMissing: false, label: "" }) });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "project validation failed");
      setToolbarStatus("Project added");
      resynchronizeWorkspace("project added");
    } catch (error) { setToolbarStatus(`Project error: ${clean(error.message).slice(0, 80)}`); }
  }

  async function removeProject() {
    try {
      const response = await NativeFetch("/codex-api/workspace-roots-state");
      const envelope = await response.json();
      const roots = envelope && envelope.data && Array.isArray(envelope.data.order) ? envelope.data.order : [];
      const path = clean(window.prompt(`Exact project path to remove from the GUI only (no files will be deleted):\n${roots.join("\n")}`) || "");
      if (!path) return;
      if (!roots.includes(path)) throw new Error("path is not an active GUI project");
      if (!window.confirm(`Remove ${path} from the project list? Its folder, Git data, sessions, skills, and files will remain untouched.`)) return;
      const data = envelope.data;
      const labels = { ...(data.labels || {}) }; delete labels[path];
      const next = {
        order: roots.filter((item) => item !== path),
        labels,
        active: (data.active || []).filter((item) => item !== path),
        projectOrder: (data.projectOrder || []).filter((item) => item !== path),
        remoteProjects: data.remoteProjects || [],
      };
      const saved = await NativeFetch("/codex-api/workspace-roots-state", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(next) });
      if (!saved.ok) throw new Error("workspace metadata update failed");
      setToolbarStatus("Project removed from GUI");
      resynchronizeWorkspace("project removed");
    } catch (error) { setToolbarStatus(`Project error: ${clean(error.message).slice(0, 80)}`); }
  }

  function refreshWorkspace() {
    resynchronizeWorkspace("manual refresh");
  }

  function resynchronizeWorkspace(reason = "workspace update") {
    setToolbarStatus(`Resynchronizing · ${clean(reason).slice(0, 44)}`);
    restartProgressTransport(reason);
    scheduleReconciliation(reason, 0);
    discoverRouteActivity(reason, true).catch(() => {});
    try { window.dispatchEvent(new Event("focus")); } catch (_) { }
    try { window.dispatchEvent(new Event("hashchange")); } catch (_) { }
    scheduleToolbarEnsure();
    return true;
  }

  function ensureToolbar() {
    if (!document.body) return;
    if (!state.toolbar) {
      state.toolbar = document.createElement("div");
      state.toolbar.id = "nvidia-autonomy-tools";
      state.toolbar.innerHTML = '<button type="button" data-action="refresh" title="Reconnect and reload the isolated NVIDIA workspace">↻ Refresh</button><button type="button" data-action="archive" title="Immediately remove every non-running thread from the GUI while preserving projects, files, skills, and archived session data">Force-clean idle threads</button><button type="button" data-action="add">+ Project</button><button type="button" data-action="remove">− Project</button><span class="na-tool-status">Ready</span>';
      state.toolbar.querySelector('[data-action="refresh"]').addEventListener("click", refreshWorkspace);
      state.toolbar.querySelector('[data-action="archive"]').addEventListener("click", archiveIdleThreads);
      state.toolbar.querySelector('[data-action="add"]').addEventListener("click", addProject);
      state.toolbar.querySelector('[data-action="remove"]').addEventListener("click", removeProject);
    }
    if (!state.toolbar.isConnected) document.body.appendChild(state.toolbar);
    ensureSessionCleanupPanel(false);
  }

  function transientFailure(value) {
    return /(serveroverloaded|overloaded|429|connectionfailed|streamdisconnected|timeout|temporar|unavailable|tool_choice|tools must be set|502|503|504)/iu.test(clean(value));
  }

  function isLiveEventSocket(url) {
    try {
      return new URL(String(url), window.location.href).pathname === "/codex-api/ws";
    } catch (_) {
      return false;
    }
  }

  function scheduleLiveSocketWarning(generation) {
    if (liveSocketWarningTimer) window.clearTimeout(liveSocketWarningTimer);
    liveSocketWarningTimer = window.setTimeout(() => {
      liveSocketWarningTimer = null;
      if (!pageUnloading && generation === liveSocketGeneration) {
        setToolbarStatus("Live updates reconnecting · Refresh available");
      }
    }, 30000);
  }

  function friendlyProviderError(value) {
    const text = String(value == null ? "" : value).trim();
    if (!text.startsWith("{") || text.length > 4000) return "";
    try {
      const parsed = JSON.parse(text);
      const message = clean(parsed && parsed.error && parsed.error.message);
      if (!message) return "";
      if (/when using tool_choice, tools must be set/iu.test(message)) {
        return "NVIDIA encountered a temporary tool-routing mismatch. The repaired runtime will retry with a valid tool configuration.";
      }
      return `NVIDIA request paused: ${message}`;
    } catch (_) {
      return "";
    }
  }

  function friendlyTransportText(value) {
    const text = String(value == null ? "" : value).trim();
    if (!text) return "";
    if (/<function\s*=|<\/?tool_call\b|<\/function\s*>/iu.test(text)) {
      return "A malformed internal tool instruction was hidden by the repaired NVIDIA runtime.";
    }
    if (/^failed to fetch$/iu.test(text)) return "Connection interrupted — restoring this same task without reloading the page.";
    if (/^reconnecting(?:\.{3}|…)?\s*\d+\/\d+$/iu.test(text)) return "Live connection interrupted — recovery and progress verification are continuing.";
    if (/the provided functions are insufficient for me to complete this task/iu.test(text)) {
      return "The current tool route was incomplete — checking the connected device and PC capabilities before continuing.";
    }
    if (/(?:^|\s)(?:analysis|assistant|tool|functions)\s*type(?:d)?(?:assistant|analysis|tool)?\s*$/iu.test(text)
        || /(?:ably)?type(?:d)?assistant/iu.test(text)) {
      return text.replace(/\s*(?:ably)?type(?:d)?assistant\s*/giu, " ").trim();
    }
    return "";
  }

  function repairVisibleTextNode(node) {
    if (!node || node.nodeType !== Node.TEXT_NODE) return;
    const parent = node.parentElement;
    if (!parent || /^(SCRIPT|STYLE|TEXTAREA|INPUT)$/u.test(parent.tagName)) return;
    const rawToolMarkup = /<function\s*=|<\/?tool_call\b|<\/function\s*>/iu.test(String(node.nodeValue || ""));
    if (rawToolMarkup && !parent.closest('.conversation-item[data-role="assistant"],.message-row[data-role="assistant"],.message-body[data-role="assistant"]')) return;
    const repaired = friendlyTransportText(node.nodeValue);
    if (!repaired || repaired === String(node.nodeValue).trim()) return;
    node.nodeValue = repaired;
    parent.classList.add("na-transport-recovery");
    if (/connection interrupted|tool route was incomplete/iu.test(repaired)) {
      setToolbarStatus("Recovery active · verifying the current task");
      if (state.active || state.submissionPending) scheduleReconciliation("visible transport recovery", 0);
    }
  }

  function repairVisibleText(root) {
    if (!root || !document.createTreeWalker) return;
    if (root.nodeType === Node.TEXT_NODE) return repairVisibleTextNode(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) repairVisibleTextNode(node);
  }

  function nativePlanVisible() {
    if (!document.querySelectorAll) return false;
    const nativeProgress = document.querySelector(".turn-progress-card");
    if (nativeProgress && (!state.panel || !state.panel.contains(nativeProgress))) return true;
    return [...document.querySelectorAll("h1,h2,h3,h4,[role='heading']")].some((element) => {
      if (!element || (state.panel && state.panel.contains && state.panel.contains(element))) return false;
      const value = clean(element.textContent).toLowerCase();
      if (!(value === "plan" || value === "task plan" || value.startsWith("plan updating"))) return false;
      if (typeof element.getBoundingClientRect !== "function") return false;
      const rect = element.getBoundingClientRect();
      const viewportHeight = Math.max(window.innerHeight || 0, document.documentElement && document.documentElement.clientHeight || 0);
      return rect.bottom >= 0 && rect.top <= viewportHeight;
    });
  }

  function syncInjectedPanelVisibility() {
    if (!state.panel || !state.panel.classList) return;
    state.panel.classList.toggle("na-hidden", state.hidden || nativePlanVisible());
  }

  function suppressEmptyCommandPlaceholders(root) {
    if (!root) return;
    const elements = [];
    if (root.nodeType === Node.TEXT_NODE && root.parentElement) {
      const heading = root.parentElement.closest && root.parentElement.closest("h1,h2,h3,h4,h5,h6,[role='heading']");
      elements.push(heading || root.parentElement);
    }
    if (root.nodeType === Node.ELEMENT_NODE) elements.push(root);
    if (root.querySelectorAll) elements.push(...root.querySelectorAll("h1,h2,h3,h4,h5,h6,[role='heading'],p,span,div"));
    elements.forEach((element) => {
      if (!element || /^(TEXTAREA|INPUT)$/u.test(element.tagName)) return;
      const label = clean(element.textContent).toLowerCase();
      if ((label === "running command" || label === "planning") && element.querySelectorAll("textarea,input,button").length === 0) {
        element.classList.add("na-empty-command-heading");
        if (label === "running command") recoverActiveProgressFromDom();
      }
    });
  }

  function visibleStopControl() {
    if (!document.querySelectorAll) return false;
    return [...document.querySelectorAll("button")].some((button) => {
      const label = clean(`${button.getAttribute && button.getAttribute("aria-label") || ""} ${button.getAttribute && button.getAttribute("title") || ""} ${button.textContent || ""}`).toLowerCase();
      if (!/(?:stop|interrupt|cancel)/u.test(label)) return false;
      if (typeof button.getBoundingClientRect !== "function") return true;
      const rect = button.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0 && rect.bottom >= 0;
    });
  }

  function recoverActiveProgressFromDom() {
    if (!state.hidden || !visibleStopControl()) return false;
    resetTurnState();
    const started = nowMs();
    state.active = true;
    state.completed = false;
    state.failed = false;
    state.hidden = false;
    state.collapsed = false;
    state.startedAt = started;
    state.lastSignalAt = started;
    state.currentThreadId = clean(routeThreadId() || state.currentThreadId);
    state.turnId = `visible-${started}`;
    createBaselinePlan();
    advanceBaseline(2);
    upsertActivityStep("visible:command", "Running the current verified command", "active");
    setToolbarStatus("Active task detected · live checklist restored");
    render();
    scheduleReconciliation("visible active work", 0);
    return true;
  }

  function updateViewportState() {
    viewportFrame = 0;
    if (!document.documentElement || !document.body) return;
    const viewport = window.visualViewport;
    const fullHeight = Math.max(window.innerHeight || 0, document.documentElement.clientHeight || 0);
    const visibleHeight = viewport && Number.isFinite(viewport.height) ? viewport.height : fullHeight;
    const inset = Math.max(0, fullHeight - visibleHeight - (viewport && Number.isFinite(viewport.offsetTop) ? viewport.offsetTop : 0));
    document.documentElement.style.setProperty("--na-visual-height", `${Math.max(1, visibleHeight)}px`);
    document.documentElement.style.setProperty("--na-keyboard-inset", `${inset}px`);
    document.body.classList.toggle("na-keyboard-open", inset > 120);
    const text = document.body.textContent || "";
    const promotion = /Plugins are here/u.test(text)
      ? [...document.querySelectorAll("body *")].find((element) => clean(element.textContent) === "Plugins are here")
      : null;
    const card = promotion && promotion.closest("section,article,[role='dialog'],div");
    if (card) card.setAttribute("data-na-promotion-collision", inset > 120 ? "true" : "false");
  }

  function scheduleViewportUpdate() {
    if (viewportFrame) return;
    viewportFrame = window.requestAnimationFrame(updateViewportState);
  }

  function humanizeProviderErrorTextNode(node) {
    if (!node || node.nodeType !== Node.TEXT_NODE) return;
    const parent = node.parentElement;
    if (!parent || /^(SCRIPT|STYLE|TEXTAREA|INPUT)$/u.test(parent.tagName)) return;
    const friendly = friendlyProviderError(node.nodeValue);
    if (!friendly) return;
    node.nodeValue = friendly;
    parent.classList.add("na-provider-error");
  }

  function humanizeProviderErrors(root) {
    if (!root || !document.createTreeWalker) return;
    if (root.nodeType === Node.TEXT_NODE) {
      humanizeProviderErrorTextNode(root);
      return;
    }
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) humanizeProviderErrorTextNode(node);
  }

  function internalCompactionText(value) {
    return /(NVIDIA_INTERNAL_CONTEXT_CHECKPOINT|Context Checkpoint Handoff Summary|^\s*#{0,3}\s*(?:Context\s+)?(?:Checkpoint\s+)?Handoff\s+Summary|Another language model started to solve this problem)/imu.test(String(value == null ? "" : value));
  }

  function hideInternalCompactionTextNode(node) {
    if (!node || node.nodeType !== Node.TEXT_NODE || !internalCompactionText(node.nodeValue)) return;
    const parent = node.parentElement;
    const item = parent && parent.closest('.conversation-item[data-role="assistant"]');
    if (!item) return;
    item.classList.add("na-internal-compaction");
    item.setAttribute("aria-hidden", "true");
    state.compactionPending = true;
    if (state.active) addStep("Context checkpoint saved internally — waiting for verified continuation", "compaction:checkpoint", "completed");
  }

  function hideInternalCompaction(root) {
    if (!root || !document.createTreeWalker) return;
    if (root.nodeType === Node.TEXT_NODE) {
      hideInternalCompactionTextNode(root);
      return;
    }
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) hideInternalCompactionTextNode(node);
  }

  function hideIncompleteCompactionTail() {
    const items = document.querySelectorAll('.conversation-item[data-role="assistant"]:not(.na-internal-compaction)');
    const item = items.length ? items[items.length - 1] : null;
    if (!item) return;
    const value = clean(item.textContent);
    if (!value || value.length > 400 || /[.!?…)\]}'"]$/u.test(value)) return;
    item.classList.add("na-internal-compaction");
    item.setAttribute("aria-hidden", "true");
  }

  function scheduleToolbarEnsure() {
    if (toolbarFrame) return;
    toolbarFrame = window.requestAnimationFrame(() => {
      toolbarFrame = 0;
      ensureToolbar();
    });
  }

  function turnStatus(turn) {
    return normalizedStatus(turn && turn.status, "pending");
  }

  function latestTurn(thread) {
    const turns = Array.isArray(thread && thread.turns) ? thread.turns : [];
    return turns.length ? turns[turns.length - 1] : null;
  }

  function threadWaitingLabel(status) {
    if (!status || typeof status !== "object") return "";
    const flags = Array.isArray(status.activeFlags) ? status.activeFlags : [];
    if (flags.includes("waitingOnUserInput")) return "Waiting for your answer before continuing";
    if (flags.includes("waitingOnApproval")) return "Waiting for your approval before continuing";
    return "";
  }

  function itemEventKey(event) {
    const params = eventParams(event);
    const item = eventItem(event);
    const id = item.id || params.itemId || params.item_id || params.callId || params.call_id;
    const fallback = `${clean(item.type || params.type || "activity")}-${state.activitySteps.length}`;
    return stepKey(`item:${eventTurnId(event)}`, id, fallback);
  }

  function contentText(value) {
    if (typeof value === "string") return clean(value);
    if (!value || typeof value !== "object") return "";
    if (typeof value.text === "string") return clean(value.text);
    if (typeof value.input_text === "string") return clean(value.input_text);
    const content = Array.isArray(value.content) ? value.content : [];
    return clean(content.map(contentText).filter(Boolean).join(" "));
  }

  function authoritativeRequest(thread, latest) {
    const items = Array.isArray(latest && latest.items) ? latest.items : [];
    const userItems = items.filter((item) => clean(item && item.type).toLowerCase() === "usermessage");
    const itemRequest = clean(userItems.map(contentText).filter(Boolean).join(" "));
    const preview = clean(thread && (thread.preview || thread.title || thread.name));
    return (itemRequest || preview || state.requestSummary).slice(0, 12000);
  }

  function resetRouteOwnership(threadId) {
    const nextThreadId = clean(threadId);
    if (!nextThreadId || nextThreadId === state.currentThreadId) return false;
    if (state.hideTimer) window.clearTimeout(state.hideTimer);
    if (state.compactionRecoveryTimer) window.clearTimeout(state.compactionRecoveryTimer);
    resetTurnState();
    state.generation += 1;
    state.active = false;
    state.completed = false;
    state.failed = false;
    state.hidden = true;
    state.collapsed = false;
    state.turnId = "";
    state.currentThreadId = nextThreadId;
    state.startedAt = 0;
    state.submissionStartedAt = 0;
    state.submissionPending = false;
    return true;
  }

  function shouldTrackEvent(event) {
    const id = eventThreadId(event);
    if (!id) return true;
    const route = routeThreadId();
    if (route && route !== id) return false;
    if (route && state.currentThreadId && state.currentThreadId !== route) resetRouteOwnership(route);
    if (state.currentThreadId && state.currentThreadId !== id) return false;
    if (!state.currentThreadId) {
      if (route && route !== id) return false;
      state.currentThreadId = id;
    }
    return true;
  }

  function scheduleReconciliation(reason = "periodic", delayMs = 0) {
    if (state.compactionRecoveryTimer) window.clearTimeout(state.compactionRecoveryTimer);
    state.compactionRecoveryTimer = window.setTimeout(() => {
      state.compactionRecoveryTimer = null;
      reconcileThreadState(reason, true).catch(() => {});
    }, Math.max(0, delayMs));
  }

  async function reconcileThreadState(reason = "periodic", force = false) {
    if ((!state.active && !state.submissionPending && !state.awaitingContinuation && !state.recoveryPending) || state.reconcileInFlight) return false;
    const id = clean(state.currentThreadId || routeThreadId());
    if (!id) {
      state.lastReconcileError = "the active thread is not identified yet";
      render();
      return false;
    }
    if (!force && state.lastReconcileAt && nowMs() - state.lastReconcileAt < RECONCILE_INTERVAL_MS) return false;
    const expectedThreadId = id;
    state.reconcileInFlight = true;
    state.lastReconcileAt = nowMs();
    state.lastReconcileError = "";
    render();
    try {
      const result = await rpc("thread/read", { threadId: id, includeTurns: true }, RECONCILE_TIMEOUT_MS);
      if (state.currentThreadId && state.currentThreadId !== expectedThreadId) return false;
      const thread = result && result.thread;
      if (!thread || clean(thread.id) !== expectedThreadId) throw new Error("thread/read returned a different thread");
      const verifiedAt = nowMs();
      state.lastVerifiedAt = verifiedAt;
      state.lastTransportAt = verifiedAt;
      state.lastReconcileError = "";
      state.waitingForUser = threadWaitingLabel(thread.status);
      const latest = latestTurn(thread);
      const latestId = clean(latest && latest.id);
      const status = turnStatus(latest);
      const request = authoritativeRequest(thread, latest);
      const pendingTurn = state.turnId.startsWith("pending-");
      const sameTurn = latestId && latestId === state.turnId;
      const continuationCandidate = latestId && !sameTurn && (state.awaitingContinuation || state.recoveryPending);

      if (latest && status === "active") {
        if (pendingTurn || continuationCandidate) startTurn(latestId, id, request);
        else if (sameTurn) {
          if (state.recoveryPending) {
            state.recoveryPending = false;
            markActivityStep("recovery:wait", "completed", "The current turn recovered and is active");
          }
          state.active = true;
        }
        if (nowMs() - state.lastUserFacingUpdateAt >= USER_PROGRESS_INTERVAL_MS) {
          const active = activeActivityStep();
          noteProgress(`${active ? active.label : "The task is still running"}. The authoritative NVIDIA turn was verified active.`);
        }
      } else if (latest && (sameTurn || continuationCandidate)) {
        if (continuationCandidate) startTurn(latestId, id, request);
        if (status === "completed") {
          if (!state.awaitingContinuation) completeTurn(latestId);
        } else if (status === "failed" || status === "interrupted") {
          const encoded = JSON.stringify(latest);
          if (transientFailure(encoded) && !state.recoveryPending) {
            pauseForTransientRecovery({ method: "turn/completed", params: { threadId: id, turn: latest } }, id, "temporary provider failure");
          } else if (!state.recoveryPending) {
            failTurn(latestId, status === "interrupted" ? "The turn was interrupted before completion" : "The turn failed before completion", status);
          }
        }
      }
      setToolbarStatus(`Progress verified · ${clean(reason).slice(0, 36)}`);
      return true;
    } catch (error) {
      state.lastReconcileError = clean(error && error.message) || "authoritative state check failed";
      setToolbarStatus(`Progress check delayed: ${state.lastReconcileError.slice(0, 65)}`);
      return false;
    } finally {
      state.reconcileInFlight = false;
      render();
    }
  }

  async function discoverRouteActivity(reason = "page resume", force = false) {
    if (discoveryInFlight) return false;
    const id = routeThreadId();
    if (!id) return false;
    const ownerChanged = resetRouteOwnership(id);
    if (!force && !ownerChanged && (state.active || state.submissionPending)) return false;
    discoveryInFlight = true;
    try {
      const result = await rpc("thread/read", { threadId: id, includeTurns: true }, RECONCILE_TIMEOUT_MS);
      if (routeThreadId() !== id) return false;
      const thread = result && result.thread;
      const latest = latestTurn(thread);
      if (!thread || clean(thread.id) !== id) return false;
      if (!latest || turnStatus(latest) !== "active") {
        if (ownerChanged || force) {
          state.active = false;
          state.completed = false;
          state.failed = false;
          state.hidden = true;
          state.turnId = clean(latest && latest.id);
          render();
        }
        return false;
      }
      state.currentThreadId = id;
      startTurn(clean(latest.id), id, authoritativeRequest(thread, latest));
      if (typeof latest.startedAt === "number" && Number.isFinite(latest.startedAt)) {
        state.startedAt = latest.startedAt * 1000;
      }
      state.lastVerifiedAt = nowMs();
      state.lastTransportAt = nowMs();
      state.waitingForUser = threadWaitingLabel(thread.status);
      upsertActivityStep("reconnect:verified", `Reconnected to the active task after ${clean(reason).slice(0, 48)}`, "completed");
      noteProgress(`Reconnected to the exact active thread and verified turn ${clean(latest.id).slice(0, 12)} is still running`);
      setToolbarStatus("Active task restored and verified");
      render();
      return true;
    } catch (_) {
      return false;
    } finally {
      discoveryInFlight = false;
    }
  }

  function pauseForTransientRecovery(event, threadId, reason) {
    state.activitySteps.forEach((step) => {
      if (step.status === "active" && step.key !== "recovery:wait") step.status = "interrupted";
    });
    state.active = true;
    state.completed = false;
    state.failed = false;
    state.submissionPending = false;
    state.recoveryPending = true;
    state.hidden = false;
    if (threadId) state.currentThreadId = clean(threadId);
    upsertActivityStep("recovery:wait", `Temporary interruption recorded — verifying recovery after ${clean(reason).slice(0, 70)}`, "active");
    setToolbarStatus("Temporary interruption · verifying recovery");
    render();
    scheduleReconciliation("temporary interruption", 0);
  }

  function awaitCompactionContinuation(threadId, sourceTurnId) {
    const id = clean(threadId || state.currentThreadId);
    state.activitySteps.forEach((step) => {
      if (step.status === "active" && step.key !== "continuation:wait") step.status = "interrupted";
    });
    markActivityStep(stepKey("turn", sourceTurnId || state.turnId, "active"), "completed", "Context checkpoint turn completed");
    state.compactionPending = false;
    state.awaitingContinuation = true;
    state.recoveryPending = false;
    state.active = true;
    state.completed = false;
    state.failed = false;
    state.hidden = false;
    hideIncompleteCompactionTail();
    upsertActivityStep("continuation:wait", "Context checkpoint saved — waiting for a verified continuation", "active");
    setToolbarStatus("Context checkpoint saved · verifying continuation");
    render();
    scheduleReconciliation("context checkpoint", 0);
  }

  function handlePlan(event) {
    const params = eventParams(event);
    const plan = Array.isArray(params.plan) ? params.plan : [];
    state.planExplanation = clean(params.explanation);
    state.planIsBaseline = false;
    const prior = new Map(state.planSteps.map((step) => [clean(step.label).toLowerCase(), step]));
    state.planSteps = plan.map((entry, index) => {
      const value = entry && typeof entry === "object" ? entry : {};
      const label = clean(value.step) || `Task step ${index + 1}`;
      const previous = prior.get(label.toLowerCase());
      const nextStatus = normalizedStatus(value.status, "pending");
      return {
        key: stepKey(`plan:${eventTurnId(event)}:${index}`, value.id, label),
        label,
        status: previous && previous.status === "completed" && nextStatus === "pending" ? "completed" : nextStatus,
        updatedAt: nowMs(),
      };
    });
    state.hidden = false;
    const active = state.planSteps.find((step) => step.status === "active");
    noteProgress(active ? `Plan updated: ${active.label}` : "The detailed plan was updated from the current NVIDIA turn");
    render();
  }

  function requestWaitingLabel(event) {
    const request = eventParams(event);
    const method = clean(request.method).toLowerCase();
    if (method === "item/tool/requestuserinput" || method === "mcpserver/elicitation/request") {
      return "Waiting for your answer before continuing";
    }
    if (method.includes("requestapproval")) return "Waiting for your approval before continuing";
    return "";
  }

  function deltaActivityLabel(method) {
    const value = clean(method).toLowerCase();
    if (value.includes("reasoning")) return "Evaluating the latest evidence";
    if (value.includes("agentmessage")) return "Writing the clear response";
    if (value.includes("commandexecution")) return "Running the current verified command";
    if (value.includes("filechange")) return "Applying the verified project changes";
    if (value.includes("websearch")) return "Searching online and comparing current sources";
    return "Receiving live progress from the current step";
  }

  function handleEvent(event) {
    if (!event || typeof event !== "object") return;
    const method = clean(event.method);
    if (!method) return;
    state.lastTransportAt = nowMs();
    if (method === "ready" || method === "heartbeat" || method === "ping") {
      render();
      return;
    }
    if (!shouldTrackEvent(event)) return;
    state.lastSignalAt = nowMs();
    if (!rememberEvent(event)) return;

    if (method === "turn/started") {
      startTurn(eventTurnId(event), eventThreadId(event));
      return;
    }
    if (method === "thread/status/changed") {
      const params = eventParams(event);
      state.waitingForUser = threadWaitingLabel(params.status);
      if (normalizedStatus(params.status, "pending") === "failed" && state.active) {
        failTurn(state.turnId, "The local runtime reported a system error", "failed");
      } else render();
      return;
    }
    if (method === "server/request") {
      const label = requestWaitingLabel(event);
      if (label) {
        state.waitingForUser = label;
        upsertActivityStep("user:wait", label, "active");
        noteProgress(label);
        render();
      }
      return;
    }
    if (method === "server/request/resolved") {
      state.waitingForUser = "";
      markActivityStep("user:wait", "completed", "Your response was received");
      noteProgress("Your response was received and the same task is continuing");
      render();
      return;
    }
    if (method === "thread/compacted") {
      state.compactionPending = true;
      upsertActivityStep("compaction:checkpoint", "Context checkpoint saved internally", "completed");
      render();
      return;
    }
    if (!state.active && method.startsWith("item/")) startTurn(eventTurnId(event), eventThreadId(event));
    if (method === "turn/plan/updated") {
      handlePlan(event);
      return;
    }
    if (method === "item/started") {
      const item = eventItem(event);
      const type = itemType(event);
      const status = normalizedStatus(item.status, "active");
      finishBaselineSteps("completed");
      const key = itemEventKey(event);
      const label = humanizeItem(item);
      upsertActivityStep(key, label, status === "pending" ? "active" : status);
      appendLivePlanStep(key, label, status === "pending" ? "active" : status);
      matchBaselineStep(key, label, status === "pending" ? "active" : status);
      noteProgress(label);
      if (type === "contextcompaction") state.compactionPending = true;
      render();
      return;
    }
    if (method === "item/completed") {
      const item = eventItem(event);
      const type = itemType(event);
      const status = normalizedStatus(item.status, "completed");
      const key = itemEventKey(event);
      const label = humanizeItem(item);
      markActivityStep(key, status, label);
      completeLivePlanStep(key, label, status);
      matchBaselineStep(key, label, status);
      noteProgress(`${label} — ${status === "completed" ? "completed" : status}`);
      if (type === "contextcompaction") {
        state.compactionPending = true;
        upsertActivityStep("compaction:checkpoint", "Context checkpoint saved internally", "completed");
      }
      if (state.active && !activeActivityStep()) {
        upsertActivityStep("provider:handoff", "Processing this result and choosing the next verified step", "active");
      }
      render();
      return;
    }
    if (/^item\/.+(?:delta|progress|updated|partadded)$/iu.test(method)) {
      const key = itemEventKey(event);
      const existing = state.activitySteps.find((step) => step.key === key);
      if (existing) {
        existing.updatedAt = nowMs();
        if (existing.status === "pending") existing.status = "active";
      } else upsertActivityStep(key, deltaActivityLabel(method), "active");
      if (nowMs() - state.lastUserFacingUpdateAt >= 10000) {
        noteProgress(existing ? existing.label : deltaActivityLabel(method));
      }
      render();
      return;
    }
    if (method === "turn/completed") {
      const params = eventParams(event);
      const turn = params.turn && typeof params.turn === "object" ? params.turn : {};
      const id = eventTurnId(event);
      if (!terminalEventBelongsToCurrentTurn(event)) return;
      if (state.turnId && !state.turnId.startsWith("pending-") && id !== state.turnId && !state.awaitingContinuation && !state.recoveryPending) return;
      if (state.awaitingContinuation && id === state.turnId && !state.compactionPending) return;
      const status = normalizedStatus(turn.status || params.status, "completed");
      const encoded = JSON.stringify(params);
      if (state.compactionPending) {
        awaitCompactionContinuation(eventThreadId(event) || state.currentThreadId, id);
        return;
      }
      if (status === "failed" || status === "interrupted") {
        if (status === "interrupted" && manuallyStoppedTurns.has(id)) {
          manuallyStoppedTurns.delete(id);
          finishInterrupt();
        } else if (status === "interrupted" || transientFailure(encoded)) pauseForTransientRecovery(event, eventThreadId(event), "recoverable turn interruption");
        else {
          const error = clean(turn.error && turn.error.message);
          failTurn(id, error ? `The turn failed: ${error}` : "The turn stopped before completion", status);
        }
      } else completeTurn(id);
      return;
    }
    if (method === "turn/failed" || method === "turn/interrupted" || method === "turn/cancelled" || method === "error") {
      if (!terminalEventBelongsToCurrentTurn(event)) return;
      const encoded = JSON.stringify(eventParams(event));
      const eventTurn = eventTurnId(event);
      if ((method === "turn/interrupted" || method === "turn/cancelled") && manuallyStoppedTurns.has(eventTurn)) {
        manuallyStoppedTurns.delete(eventTurn);
        finishInterrupt();
      } else if (method === "turn/interrupted" || method === "turn/cancelled" || transientFailure(encoded)) pauseForTransientRecovery(event, eventThreadId(event) || state.currentThreadId, "recoverable runtime interruption");
      else failTurn(eventTurnId(event));
    }
  }

  async function pollProviderProgress() {
    if (!state.active || state.providerProgressInFlight) return false;
    state.providerProgressInFlight = true;
    try {
      const response = await NativeFetch("http://127.0.0.1:18769/v1/request-progress", { cache: "no-store", mode: "cors" });
      if (!response.ok) return false;
      const payload = await response.json();
      const requests = payload && Array.isArray(payload.requests) ? payload.requests : [];
      const count = Number(payload && payload.activeCount) || requests.length;
      try {
        window.dispatchEvent(new CustomEvent("michnvidiaandroid:provider-progress", {
          detail: { activeCount: count, requests },
        }));
      } catch (_) { }
      state.providerActiveCount = count;
      if (!count) {
        if (state.activitySteps.some((step) => step.key === "provider:request")) {
          markActivityStep("provider:request", "completed", "NVIDIA finished generating the provider response");
        }
        return true;
      }
      const oldest = requests[0] || {};
      const age = Math.max(0, Number(oldest.ageSeconds) || 0);
      const attempt = Math.max(0, Number(oldest.attempt) || 0);
      const phase = clean(oldest.phase);
      const sessionText = count === 1 ? "this session" : `${count} active sessions`;
      const attemptText = attempt > 1 ? ` · attempt ${attempt}` : "";
      const phaseLabels = {
        queued: "Waiting for an available NVIDIA request slot",
        preparing_request: "Preparing the NVIDIA model context and tools",
        waiting_for_first_response: "NVIDIA is processing the request; no first response token has arrived yet",
        retrying_upstream: "The previous NVIDIA attempt did not answer; a bounded retry is running",
        response_headers_received: "NVIDIA answered; validating the response headers",
        receiving_response: "Receiving and validating the NVIDIA response",
        streaming_response: "Streaming the NVIDIA response into this turn",
      };
      const phaseText = phaseLabels[phase] || "Tracking the active NVIDIA provider request";
      upsertActivityStep("provider:request", `${phaseText} · ${sessionText} · ${formatDuration(age * 1000)}${attemptText}`, "active");
      state.lastSignalAt = nowMs();
      render();
      return true;
    } catch (_) {
      return false;
    } finally {
      state.providerProgressInFlight = false;
    }
  }

  async function ensureUserProgressCadence(reason = "scheduled progress update") {
    if (!state.active || state.reconcileInFlight) return false;
    const previousUpdateAt = state.lastUserFacingUpdateAt;
    if (previousUpdateAt && nowMs() - previousUpdateAt < USER_PROGRESS_INTERVAL_MS) return false;
    const verified = await reconcileThreadState(reason, true);
    if (!state.active) return verified;
    if (state.lastUserFacingUpdateAt === previousUpdateAt) {
      const active = activeActivityStep();
      if (verified) {
        noteProgress(`${active ? active.label : "The task remains active"}. The authoritative turn state was verified just now.`);
      } else {
        const detail = state.lastReconcileError || "the authoritative state check did not respond yet";
        noteProgress(`${active ? active.label : "The task is still being tracked"}. Live verification is delayed: ${detail}. Reconnection remains active.`);
      }
      render();
    }
    return verified;
  }

  function consume(value) {
    if (Array.isArray(value)) {
      value.forEach(consume);
      return;
    }
    if (!value || typeof value !== "object") return;
    if (value.method) handleEvent(value);
    if (value.event && value.event !== value) consume(value.event);
    if (value.message && typeof value.message === "object" && value.message !== value) consume(value.message);
  }

  function closeProgressStream() {
    progressStreamGeneration += 1;
    if (progressStream) {
      try { progressStream.close(); } catch (_) { }
      progressStream = null;
    }
  }

  function scheduleProgressStreamReconnect(reason) {
    if (pageUnloading || typeof NativeEventSource !== "function") return;
    if (progressStreamRetryTimer) window.clearTimeout(progressStreamRetryTimer);
    progressStreamAttempts += 1;
    const delay = Math.min(15000, 750 * (2 ** Math.min(progressStreamAttempts - 1, 5)));
    progressStreamRetryTimer = window.setTimeout(() => {
      progressStreamRetryTimer = null;
      connectProgressStream();
    }, delay);
    if (state.active) {
      setToolbarStatus(`Live progress reconnecting · ${clean(reason).slice(0, 45)}`);
      scheduleReconciliation("stream reconnect", Math.min(1000, delay));
    }
  }

  function connectProgressStream(force = false) {
    if (pageUnloading || typeof NativeEventSource !== "function") return false;
    if (progressStream && !force) return true;
    closeProgressStream();
    const generation = ++progressStreamGeneration;
    let stream;
    try { stream = new NativeEventSource("/codex-api/events"); }
    catch (error) {
      scheduleProgressStreamReconnect(error && error.message);
      return false;
    }
    progressStream = stream;
    stream.onopen = () => {
      if (generation !== progressStreamGeneration) return;
      progressStreamAttempts = 0;
      state.lastTransportAt = nowMs();
      if (/reconnect|interrupt|delayed/iu.test(state.toolbarStatus)) setToolbarStatus("Live progress connected");
    };
    stream.onmessage = (message) => {
      if (generation !== progressStreamGeneration) return;
      state.lastTransportAt = nowMs();
      try { consume(JSON.parse(message.data)); } catch (_) { }
    };
    const transportSignal = (method) => (message) => {
      if (generation !== progressStreamGeneration) return;
      state.lastTransportAt = nowMs();
      let params = {};
      try { params = JSON.parse(message.data); } catch (_) { }
      handleEvent({ method, params });
    };
    if (typeof stream.addEventListener === "function") {
      stream.addEventListener("ready", transportSignal("ready"));
      stream.addEventListener("heartbeat", transportSignal("heartbeat"));
    }
    stream.onerror = () => {
      if (pageUnloading || generation !== progressStreamGeneration) return;
      closeProgressStream();
      scheduleProgressStreamReconnect("event stream interrupted");
    };
    return true;
  }

  function ensureProgressStreamWatchdog() {
    if (progressStreamWatchdogTimer) return;
    const tick = () => {
      progressStreamWatchdogTimer = null;
      if (pageUnloading) return;
      if (state.active) {
        const transportAge = state.lastTransportAt ? nowMs() - state.lastTransportAt : Number.POSITIVE_INFINITY;
        const verifiedAge = state.lastVerifiedAt ? nowMs() - state.lastVerifiedAt : Number.POSITIVE_INFINITY;
        if (transportAge >= STREAM_RESTART_MS && verifiedAge >= RECONCILE_INTERVAL_MS) {
          connectProgressStream(true);
          scheduleReconciliation("transport watchdog", 0);
        }
      }
      progressStreamWatchdogTimer = window.setTimeout(tick, 10000);
    };
    progressStreamWatchdogTimer = window.setTimeout(tick, 10000);
  }

  function restartProgressTransport(reason = "manual refresh") {
    if (progressStreamRetryTimer) window.clearTimeout(progressStreamRetryTimer);
    progressStreamRetryTimer = null;
    progressStreamAttempts = 0;
    connectProgressStream(true);
    if (state.active) scheduleReconciliation(reason, 0);
    return true;
  }

  function softRefresh(detail) {
    if (detail && typeof detail === "object") {
      detail.handled = true;
      detail.progressVersion = VERSION;
    }
    setToolbarStatus("Refreshing live progress…");
    restartProgressTransport("native soft refresh");
    discoverRouteActivity("native soft refresh", true).catch(() => {});
    scheduleToolbarEnsure();
    return true;
  }

  function observeSocket(socket, url) {
    socket.addEventListener("message", (message) => {
      state.lastTransportAt = nowMs();
      const processText = (text) => {
        try { consume(JSON.parse(text)); } catch (_) { }
      };
      if (typeof message.data === "string") processText(message.data);
      else if (message.data && typeof message.data.text === "function") message.data.text().then(processText).catch(() => {});
    });
    if (!isLiveEventSocket(url)) return;
    const generation = ++liveSocketGeneration;
    socket.addEventListener("open", () => {
      if (generation !== liveSocketGeneration) return;
      state.lastTransportAt = nowMs();
      if (liveSocketWarningTimer) window.clearTimeout(liveSocketWarningTimer);
      liveSocketWarningTimer = null;
      if (/reconnect|interrupt/iu.test(state.toolbarStatus)) setToolbarStatus("Connected");
    });
    socket.addEventListener("close", () => {
      if (pageUnloading || generation !== liveSocketGeneration) return;
      setToolbarStatus("Reconnecting live updates…");
      scheduleLiveSocketWarning(generation);
      if (state.active) scheduleReconciliation("websocket closed", 1000);
    });
    socket.addEventListener("error", () => {
      if (!pageUnloading && generation === liveSocketGeneration) {
        setToolbarStatus("Live updates reconnecting…");
        if (state.active) scheduleReconciliation("websocket error", 1000);
      }
    });
  }

  function installSocketTap() {
    if (typeof NativeWebSocket !== "function") return;
    function NvidiaObservedWebSocket(url, protocols) {
      const socket = protocols === undefined ? new NativeWebSocket(url) : new NativeWebSocket(url, protocols);
      observeSocket(socket, url);
      return socket;
    }
    NvidiaObservedWebSocket.prototype = NativeWebSocket.prototype;
    try { Object.setPrototypeOf(NvidiaObservedWebSocket, NativeWebSocket); } catch (_) { }
    ["CONNECTING", "OPEN", "CLOSING", "CLOSED"].forEach((key) => {
      if (key in NativeWebSocket) NvidiaObservedWebSocket[key] = NativeWebSocket[key];
    });
    window.WebSocket = NvidiaObservedWebSocket;
  }

  function installFetchTap() {
    window.fetch = async function nvidiaObservedFetch(input, init) {
      const url = typeof input === "string" ? input : clean(input && input.url);
      let rpcRequest = null;
      let submissionToken = 0;
      let actionGeneration = state.generation;
      if (url.includes("/codex-api/rpc") && init && typeof init.body === "string") {
        try { rpcRequest = JSON.parse(init.body); } catch (_) { }
        if (rpcRequest && rpcRequest.method === "turn/start") {
          state.currentThreadId = clean(rpcRequest.params && rpcRequest.params.threadId);
          state.selectedEffort = clean(rpcRequest.params && rpcRequest.params.effort) || state.selectedEffort;
          startSubmission(state.currentThreadId, requestText(rpcRequest.params));
          submissionToken = state.submissionStartedAt;
          actionGeneration = state.generation;
          setToolbarStatus(`Effort: ${state.selectedEffort}`);
        } else if (rpcRequest && rpcRequest.method === "turn/steer") {
          beginSteer(rpcRequest.params && rpcRequest.params.threadId);
          actionGeneration = state.generation;
        } else if (rpcRequest && rpcRequest.method === "turn/interrupt") {
          beginInterrupt();
          actionGeneration = state.generation;
        }
      }
      try {
        if (rpcRequest && rpcRequest.method === "turn/interrupt") {
          const markerParams = rpcRequest.params && typeof rpcRequest.params === "object" ? rpcRequest.params : {};
          const threadId = clean(markerParams.threadId);
          const turnId = clean(markerParams.turnId);
          const markerResponse = await NativeFetch("/codex-api/nvidia/manual-stop", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ threadId, turnId }),
          });
          if (!markerResponse.ok) throw new Error(`Manual Stop marker was refused with HTTP ${markerResponse.status}`);
          manuallyStoppedTurns.add(turnId);
        }
        const response = await NativeFetch(input, init);
        if (rpcRequest && rpcRequest.method === "turn/start") {
          const copy = typeof response.clone === "function" ? response.clone() : null;
          if (!response.ok) {
            if (state.submissionStartedAt === submissionToken && (state.submissionPending || state.turnId.startsWith("pending-"))) {
              if (response.status >= 500) {
                pauseForTransientRecovery({ method: "error", params: { threadId: state.currentThreadId, message: `HTTP ${response.status}` } }, state.currentThreadId, "turn submission interruption");
              } else failTurn(state.turnId, `The request was rejected with HTTP ${response.status}`, "failed");
            }
          } else if (copy) {
            copy.text().then((text) => {
              let envelope = null;
              try { envelope = JSON.parse(text); } catch (_) { }
              const result = envelope && envelope.result;
              const turn = result && result.turn;
              if (turn && clean(turn.id) && state.submissionStartedAt === submissionToken && !state.completed && !state.failed) {
                startTurn(turn.id, state.currentThreadId);
              } else if (state.submissionStartedAt === submissionToken) {
                scheduleReconciliation("turn/start response", 250);
              }
            }).catch(() => scheduleReconciliation("turn/start response", 250));
          }
        }
        if (rpcRequest && rpcRequest.method === "turn/steer" && actionGeneration === state.generation) {
          if (response.ok) finishSteer();
          else failTurn(state.turnId, `The new direction was rejected with HTTP ${response.status}`, "failed");
          scheduleReconciliation("turn/steer response", 250);
        }
        if (rpcRequest && rpcRequest.method === "turn/interrupt" && actionGeneration === state.generation) {
          if (response.ok) finishInterrupt();
          else failTurn(state.turnId, `Stop request failed with HTTP ${response.status}`, "failed");
          scheduleReconciliation("turn/interrupt response", 250);
        }
        if (url.includes("/codex-api/") && response.status >= 500) {
          setToolbarStatus("Runtime recovering…");
        }
        return response;
      } catch (error) {
        if (rpcRequest && rpcRequest.method === "turn/start" && state.submissionStartedAt === submissionToken) {
          pauseForTransientRecovery({ method: "error", params: { threadId: state.currentThreadId, message: clean(error && error.message) } }, state.currentThreadId, "turn submission connection interruption");
        }
        if (rpcRequest && (rpcRequest.method === "turn/steer" || rpcRequest.method === "turn/interrupt") && actionGeneration === state.generation) {
          pauseForTransientRecovery({ method: "error", params: { threadId: state.currentThreadId, message: clean(error && error.message) } }, state.currentThreadId, `${rpcRequest.method} connection interruption`);
        }
        if (url.includes("/codex-api/")) setToolbarStatus("Connection interrupted · progress verification active");
        throw error;
      }
    };
  }

  function snapshot() {
    return {
      version: VERSION,
      apiVersion: API_VERSION,
      active: state.active,
      completed: state.completed,
      failed: state.failed,
      hidden: state.hidden,
      turnId: state.turnId,
      currentThreadId: state.currentThreadId,
      submissionPending: state.submissionPending,
      awaitingContinuation: state.awaitingContinuation,
      recoveryPending: state.recoveryPending,
      generation: state.generation,
      providerActiveCount: state.providerActiveCount,
      selectedEffort: state.selectedEffort,
      waitingForUser: state.waitingForUser,
      currentLabel: currentLabel(),
      liveness: livenessState(),
      lastSignalAt: state.lastSignalAt,
      lastTransportAt: state.lastTransportAt,
      lastVerifiedAt: state.lastVerifiedAt,
      lastReconcileAt: state.lastReconcileAt,
      lastReconcileError: state.lastReconcileError,
      requestSummary: state.requestSummary,
      progressNarrative: state.progressNarrative,
      lastUserFacingUpdateAt: state.lastUserFacingUpdateAt,
      sessionCleanupInFlight: state.sessionCleanupInFlight,
      sessionCleanupResult: state.sessionCleanupResult,
      sessionCleanupError: state.sessionCleanupError,
      planExplanation: state.planExplanation,
      planSteps: state.planSteps.map((step) => ({ ...step })),
      activitySteps: state.activitySteps.map((step) => ({ ...step })),
    };
  }

  function initializeDocument() {
    if (!document.body) {
      window.setTimeout(initializeDocument, 50);
      return;
    }
    ensureToolbar();
    humanizeProviderErrors(document.body);
    repairVisibleText(document.body);
    suppressEmptyCommandPlaceholders(document.body);
    hideInternalCompaction(document.body);
    scheduleViewportUpdate();
    ensureSessionCleanupPanel(false);
    if (!state.hidden) render();
    if (!documentObserver && typeof MutationObserver === "function") {
      documentObserver = new MutationObserver((records) => {
        scheduleToolbarEnsure();
        let nativeProgressSurfaceChanged = false;
        records.forEach((record) => {
          const changedNodes = [...(record.addedNodes || []), ...(record.removedNodes || [])];
          if (changedNodes.some((node) => (
            node && node.nodeType === Node.ELEMENT_NODE
            && (
              (node.matches && node.matches(".turn-progress-card"))
              || (node.querySelector && node.querySelector(".turn-progress-card"))
            )
          ))) nativeProgressSurfaceChanged = true;
          if (record.type === "characterData") {
            humanizeProviderErrorTextNode(record.target);
            repairVisibleTextNode(record.target);
            suppressEmptyCommandPlaceholders(record.target);
            hideInternalCompactionTextNode(record.target);
          }
          else record.addedNodes.forEach((added) => {
            humanizeProviderErrors(added);
            repairVisibleText(added);
            suppressEmptyCommandPlaceholders(added);
            hideInternalCompaction(added);
          });
          ensureSessionCleanupPanel(false);
        });
        if (nativeProgressSurfaceChanged) syncInjectedPanelVisibility();
      });
      documentObserver.observe(document.body, { childList: true, subtree: true, characterData: true });
    }
    discoverRouteActivity("page load").catch(() => {});
  }

  installFetchTap();
  installSocketTap();
  const loadedAtIso = new Date().toISOString();
  const publicApi = Object.freeze({
    VERSION,
    API_VERSION,
    loadedAtIso,
    humanizeCommand,
    humanizeItem,
    handleEvent,
    softRefresh,
    reconcileThreadState,
    archiveIdleThreads,
    deleteAllSessionsAndThreads,
    addProject,
    removeProject,
    refreshWorkspace,
    resynchronizeWorkspace,
    friendlyProviderError,
    friendlyTransportText,
    nativePlanVisible,
    recoverActiveProgressFromDom,
    getSnapshot: snapshot,
    __test: Object.freeze({
      snapshot,
      startSubmission,
      startTurn,
      completeTurn,
      failTurn,
      handlePlan,
      handleEvent,
      reconcileThreadState,
      discoverRouteActivity,
      pollProviderProgress,
      ensureUserProgressCadence,
      resetRouteOwnership,
      authoritativeRequest,
      generatedPlanLabels,
      resynchronizeWorkspace,
      nativePlanVisible,
      recoverActiveProgressFromDom,
      setNow(value) { testNow = value == null ? null : Number(value); },
    }),
  });
  window.NvidiaAutonomyProgress = publicApi;
  const READY_MARKER = Object.freeze({ version: VERSION, apiVersion: API_VERSION, ready: true, loadedAtIso });
  Object.assign(BOOT_MARKER, READY_MARKER);
  window.__NVIDIA_AUTONOMY_PROGRESS__ = READY_MARKER;
  window.__NVIDIA_AUTONOMY_PROGRESS_LOADING__ = false;

  const handleHandshake = (event) => {
    const detail = event && event.detail;
    if (detail && typeof detail === "object") {
      detail.ready = true;
      detail.version = VERSION;
      detail.apiVersion = API_VERSION;
    }
    connectProgressStream();
    discoverRouteActivity("native resume", true).catch(() => {});
  };
  window.addEventListener("michnvidiaandroid:soft-refresh", (event) => softRefresh(event && event.detail));
  window.addEventListener("michnvidiaandroid:progress-handshake", handleHandshake);
  window.addEventListener("resize", scheduleViewportUpdate, { passive: true });
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", scheduleViewportUpdate, { passive: true });
    window.visualViewport.addEventListener("scroll", scheduleViewportUpdate, { passive: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initializeDocument, { once: true });
  else initializeDocument();
  connectProgressStream();
  ensureProgressStreamWatchdog();
  window.addEventListener("beforeunload", () => {
    pageUnloading = true;
    closeProgressStream();
    if (progressStreamRetryTimer) window.clearTimeout(progressStreamRetryTimer);
    if (progressStreamWatchdogTimer) window.clearTimeout(progressStreamWatchdogTimer);
    if (state.compactionRecoveryTimer) window.clearTimeout(state.compactionRecoveryTimer);
  });
  window.addEventListener("offline", () => setToolbarStatus("Device offline"));
  window.addEventListener("online", () => {
    setToolbarStatus("Device online · reconnecting");
    restartProgressTransport("device online");
  });
  window.addEventListener("hashchange", () => {
    discoverRouteActivity("thread navigation", true).catch(() => {});
  });
  window.addEventListener("popstate", () => {
    discoverRouteActivity("history navigation", true).catch(() => {});
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") return;
    restartProgressTransport("page resumed");
    discoverRouteActivity("page resumed", true).catch(() => {});
  });
  window.setInterval(() => {
    const route = routeThreadId();
    if (route && state.currentThreadId && route !== state.currentThreadId) {
      discoverRouteActivity("route ownership check", true).catch(() => {});
      return;
    }
    if (!state.active) return;
    const baseline = state.lastSignalAt || state.submissionStartedAt || state.startedAt;
    if (baseline && nowMs() - baseline >= QUIET_SIGNAL_MS) {
      reconcileThreadState("quiet progress", false).catch(() => {});
    }
    ensureUserProgressCadence("scheduled user progress verification").catch(() => {});
    if (!state.hidden) render();
  }, 1000);
  window.setInterval(() => {
    if (state.active) pollProviderProgress().catch(() => {});
  }, PROVIDER_PROGRESS_INTERVAL_MS);
  try {
    window.dispatchEvent(new CustomEvent("michnvidiaandroid:progress-ready", { detail: READY_MARKER }));
  } catch (_) { }
})();
