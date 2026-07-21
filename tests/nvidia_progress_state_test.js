"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const sourcePath = path.join(__dirname, "..", "web", "nvidia-autonomy-progress.js");
const source = fs.readFileSync(sourcePath, "utf8");
let fetchHandler = async () => response({ result: {} });
let timerId = 0;
const windowListeners = new Map();
const documentListeners = new Map();

function response(payload, status = 200) {
  const text = JSON.stringify(payload);
  return {
    ok: status >= 200 && status < 300,
    status,
    async text() { return text; },
    async json() { return JSON.parse(text); },
    clone() { return response(payload, status); },
  };
}

class TestCustomEvent {
  constructor(type, options = {}) {
    this.type = type;
    this.detail = options.detail;
  }
}

const fakeWindow = {
  location: { href: "http://127.0.0.1:5901/#/thread/thread-one", hash: "#/thread/thread-one" },
  fetch(...args) { return fetchHandler(...args); },
  setTimeout() { timerId += 1; return timerId; },
  clearTimeout() {},
  setInterval() { timerId += 1; return timerId; },
  clearInterval() {},
  requestAnimationFrame() { timerId += 1; return timerId; },
  addEventListener(type, listener) { windowListeners.set(type, listener); },
  dispatchEvent(event) {
    const listener = windowListeners.get(event.type);
    if (listener) listener(event);
    return true;
  },
  prompt() { return ""; },
  confirm() { return false; },
};
fakeWindow.window = fakeWindow;

const fakeDocument = {
  readyState: "loading",
  visibilityState: "visible",
  documentElement: null,
  body: null,
  addEventListener(type, listener) { documentListeners.set(type, listener); },
  querySelectorAll() { return []; },
};

const context = {
  window: fakeWindow,
  document: fakeDocument,
  console,
  URL,
  Date,
  Math,
  JSON,
  Object,
  Array,
  Set,
  Map,
  Number,
  String,
  RegExp,
  Promise,
  AbortController,
  CustomEvent: TestCustomEvent,
  Event: TestCustomEvent,
  MutationObserver: undefined,
  Node: { TEXT_NODE: 3 },
  NodeFilter: { SHOW_TEXT: 4 },
};

vm.runInNewContext(source, context, { filename: sourcePath });

const api = fakeWindow.NvidiaAutonomyProgress;
const test = api.__test;
vm.runInNewContext(source, context, { filename: sourcePath });
assert.strictEqual(fakeWindow.NvidiaAutonomyProgress, api, "duplicate injection must preserve one singleton API");

async function flushMicrotasks() {
  await Promise.resolve();
  await Promise.resolve();
}

async function main() {
  assert.equal(api.VERSION, "3.13.0");
  assert.equal(fakeWindow.__NVIDIA_AUTONOMY_PROGRESS__.ready, true);
  assert.equal(fakeWindow.__NVIDIA_AUTONOMY_PROGRESS__.apiVersion, 10);
  assert.equal(api.friendlyTransportText("Failed to fetch"), "Connection interrupted — restoring this same task without reloading the page.");
  assert.match(api.friendlyTransportText("Reconnecting... 5/5"), /recovery and progress verification are continuing/u);
  assert.doesNotMatch(api.friendlyTransportText("The provided functions are insufficient for me to complete this task.ablytypedassistant"), /typedassistant/u);
  assert.equal(
    api.friendlyTransportText("<function=command>\ncat secret\n</function>\n</tool_call>"),
    "A malformed internal tool instruction was hidden by the repaired NVIDIA runtime.",
  );

  test.setNow(100000);
  fetchHandler = async () => response({
    result: { turn: { id: "turn-one", status: "inProgress", items: [] } },
  });
  const request = fakeWindow.fetch("/codex-api/rpc", {
    method: "POST",
    body: JSON.stringify({
      method: "turn/start",
      params: {
        threadId: "thread-one",
        effort: "high",
        input: [{ type: "text", text: "Connect to my Windows PC, inspect C:\\Users\\micha\\.CODEX and C:\\Users\\micha\\Documents, clean only proven disposable files, then report exact space recovered." }],
      },
    }),
  });
  let snapshot = test.snapshot();
  assert.equal(snapshot.active, true);
  assert.equal(snapshot.submissionPending, true);
  assert.equal(snapshot.selectedEffort, "high");
  assert.match(snapshot.currentLabel, /Sending your request/u);
  assert.equal(snapshot.activitySteps.find((step) => step.key === "request:submit").status, "active");
  assert.equal(snapshot.planSteps.length, 0, "no checklist may be fabricated from prompt text");
  await request;
  await flushMicrotasks();
  snapshot = test.snapshot();
  assert.equal(snapshot.turnId, "turn-one");
  assert.equal(snapshot.submissionPending, false);
  assert.equal(snapshot.activitySteps.find((step) => step.key === "request:submit").status, "completed");

  api.handleEvent({
    method: "item/started",
    params: { threadId: "thread-one", turnId: "turn-one", item: { id: "baseline-command", type: "commandExecution", command: "codex-win status", status: "inProgress" } },
  });
  snapshot = test.snapshot();
  assert.equal(snapshot.planSteps.length, 0, "real command events must not fabricate a plan");
  assert.match(snapshot.progressNarrative, /Windows gateway/u);
  api.handleEvent({
    method: "item/completed",
    params: { threadId: "thread-one", turnId: "turn-one", item: { id: "baseline-command", type: "commandExecution", command: "codex-win status", status: "completed" } },
  });
  snapshot = test.snapshot();
  assert.equal(snapshot.planSteps.length, 0, "only turn/plan/updated may create checklist entries");

  api.handleEvent({
    method: "turn/plan/updated",
    params: {
      threadId: "thread-one",
      turnId: "turn-one",
      explanation: "Verify each boundary before moving on.",
      plan: [
        { step: "Inspect the source", status: "completed" },
        { step: "Implement keyed progress", status: "inProgress" },
        { step: "Run verification", status: "pending" },
      ],
    },
  });
  snapshot = test.snapshot();
  assert.equal(snapshot.planSteps.length, 3);
  assert.equal(snapshot.planSteps.map((step) => step.status).join(","), "completed,active,pending");

  api.handleEvent({
    method: "item/started",
    params: { threadId: "thread-one", turnId: "turn-one", item: { id: "command-one", type: "commandExecution", command: "npm test", status: "inProgress" } },
  });
  api.handleEvent({
    method: "item/started",
    params: { threadId: "thread-one", turnId: "turn-one", item: { id: "search-one", type: "webSearch", status: "inProgress" } },
  });
  api.handleEvent({
    method: "item/completed",
    params: { threadId: "thread-one", turnId: "turn-one", item: { id: "command-one", type: "commandExecution", status: "failed" } },
  });
  snapshot = test.snapshot();
  assert.equal(snapshot.activitySteps.find((step) => step.key.endsWith(":command-one")).status, "failed");
  assert.equal(snapshot.activitySteps.find((step) => step.key.endsWith(":search-one")).status, "active");

  api.handleEvent({
    method: "item/completed",
    params: { threadId: "thread-one", turnId: "turn-one", item: { id: "search-one", type: "webSearch", status: "completed" } },
  });
  snapshot = test.snapshot();
  assert.equal(snapshot.activitySteps.find((step) => step.key.endsWith(":search-one")).status, "completed");
  assert.equal(snapshot.activitySteps.find((step) => step.key === "provider:handoff").status, "active");

  fetchHandler = async () => response({
    ok: true,
    activeCount: 2,
    requests: [{ requestId: "sanitized", ageSeconds: 73, signalAgeSeconds: 0, phase: "retrying_upstream", attempt: 2 }],
  });
  assert.equal(await test.pollProviderProgress(), true);
  snapshot = test.snapshot();
  assert.equal(snapshot.providerActiveCount, 2);
  assert.match(snapshot.activitySteps.find((step) => step.key === "provider:request").label, /previous NVIDIA attempt did not answer.*2 active sessions.*1:13.*attempt 2/iu);

  api.handleEvent({
    method: "turn/plan/updated",
    params: {
      threadId: "thread-one",
      turnId: "turn-one",
      plan: [
        { step: "Inspect the source", status: "completed" },
        { step: "Implement keyed progress", status: "completed" },
        { step: "Run verification", status: "inProgress" },
      ],
    },
  });
  snapshot = test.snapshot();
  assert.equal(snapshot.planSteps[1].status, "completed");
  assert.equal(snapshot.planSteps[2].status, "active");

  const itemTypes = [
    "agentMessage", "collabAgentToolCall", "commandExecution", "contextCompaction",
    "dynamicToolCall", "enteredReviewMode", "exitedReviewMode", "fileChange",
    "hookPrompt", "imageGeneration", "imageView", "mcpToolCall", "plan", "reasoning",
    "sleep", "subAgentActivity", "userMessage", "webSearch",
  ];
  for (const type of itemTypes) {
    assert.ok(api.humanizeItem({ type }).length > 4, `missing human label for ${type}`);
  }

  api.handleEvent({
    method: "item/started",
    params: { threadId: "thread-one", turnId: "turn-one", item: { id: "reason-one", type: "reasoning" } },
  });
  api.handleEvent({
    method: "turn/completed",
    params: { threadId: "thread-one", turn: { id: "turn-one", status: "failed", error: { message: "fatal verification error" } } },
  });
  snapshot = test.snapshot();
  assert.equal(snapshot.failed, true);
  assert.equal(snapshot.completed, false);
  assert.equal(snapshot.activitySteps.find((step) => step.key.endsWith(":reason-one")).status, "failed");

  test.setNow(200000);
  test.startSubmission("thread-one");
  assert.equal(test.snapshot().liveness, "working");
  test.setNow(213000);
  assert.equal(test.snapshot().liveness, "quiet");
  test.setNow(246000);
  assert.equal(test.snapshot().liveness, "stalled");

  test.startTurn("turn-two", "thread-one");
  fetchHandler = async (_url, init) => {
    const body = JSON.parse(init.body);
    assert.equal(body.method, "thread/read");
    return response({ result: { thread: {
      id: "thread-one",
      status: { type: "active", activeFlags: [] },
      turns: [{ id: "turn-two", status: "inProgress", items: [] }],
    } } });
  };
  assert.equal(await test.reconcileThreadState("behavior test", true), true);
  snapshot = test.snapshot();
  assert.equal(snapshot.active, true);
  assert.equal(snapshot.lastVerifiedAt, 246000);

  test.setNow(336001);
  assert.equal(await test.ensureUserProgressCadence("ninety-second behavior test"), true);
  snapshot = test.snapshot();
  assert.match(snapshot.progressNarrative, /authoritative NVIDIA turn was verified active|authoritative turn state was verified/u);
  assert.equal(snapshot.lastUserFacingUpdateAt, 336001);

  fetchHandler = async () => response({ result: { thread: {
    id: "thread-one",
    status: { type: "idle" },
    turns: [{ id: "turn-two", status: "completed", items: [] }],
  } } });
  assert.equal(await test.reconcileThreadState("terminal verification", true), true);
  snapshot = test.snapshot();
  assert.equal(snapshot.completed, true);
  assert.equal(snapshot.active, false);

  test.startTurn("turn-three", "thread-one");
  api.handleEvent({
    method: "item/started",
    params: { threadId: "thread-one", turnId: "turn-three", item: { id: "compact-one", type: "contextCompaction" } },
  });
  api.handleEvent({
    method: "item/completed",
    params: { threadId: "thread-one", turnId: "turn-three", item: { id: "compact-one", type: "contextCompaction" } },
  });
  const compactedTurn = {
    method: "turn/completed",
    params: { threadId: "thread-one", turn: { id: "turn-three", status: "completed" } },
  };
  api.handleEvent(compactedTurn);
  assert.equal(test.snapshot().awaitingContinuation, true);
  api.handleEvent({ ...compactedTurn, atIso: "2026-07-20T12:00:00Z" });
  assert.equal(test.snapshot().awaitingContinuation, true);
  api.handleEvent({
    method: "turn/started",
    params: { threadId: "thread-one", turn: { id: "turn-four", status: "inProgress" } },
  });
  snapshot = test.snapshot();
  assert.equal(snapshot.awaitingContinuation, false);
  assert.equal(snapshot.turnId, "turn-four");
  assert.equal(snapshot.activitySteps.find((step) => step.key === "continuation:wait").status, "completed");

  const detail = {};
  assert.equal(api.softRefresh(detail), true);
  assert.equal(detail.handled, true);
  assert.equal(detail.progressVersion, "3.13.0");
  assert.equal(api.resynchronizeWorkspace("behavior test"), true);

  test.setNow(300000);
  test.startTurn("turn-steer", "thread-one");
  fetchHandler = async () => response({ result: {} });
  const steer = fakeWindow.fetch("/codex-api/rpc", {
    method: "POST",
    body: JSON.stringify({ method: "turn/steer", params: { threadId: "thread-one", turnId: "turn-steer", input: [{ type: "text", text: "Use PowerShell 5 syntax" }] } }),
  });
  assert.match(test.snapshot().currentLabel, /New direction received/u);
  await steer;
  await flushMicrotasks();
  assert.match(test.snapshot().currentLabel, /new direction/u);

  test.setNow(301000);
  test.startSubmission("thread-one");
  api.handleEvent({ method: "turn/completed", params: { threadId: "thread-one", turn: { id: "turn-steer", status: "completed" } } });
  snapshot = test.snapshot();
  assert.equal(snapshot.submissionPending, true);
  assert.equal(snapshot.completed, false);

  test.startTurn("turn-stop", "thread-one");
  const stopRequests = [];
  fetchHandler = async (url, init) => {
    stopRequests.push({ url, body: init && init.body ? JSON.parse(init.body) : null });
    if (url === "/codex-api/nvidia/manual-stop") return response({ ok: true });
    return response({ result: {} });
  };
  const interrupt = fakeWindow.fetch("/codex-api/rpc", {
    method: "POST",
    body: JSON.stringify({ method: "turn/interrupt", params: { threadId: "thread-one", turnId: "turn-stop" } }),
  });
  assert.match(test.snapshot().currentLabel, /Stopping the current task/u);
  await interrupt;
  await flushMicrotasks();
  assert.equal(stopRequests.length, 2);
  assert.equal(stopRequests[0].url, "/codex-api/nvidia/manual-stop");
  assert.deepEqual(stopRequests[0].body, { threadId: "thread-one", turnId: "turn-stop" });
  assert.equal(stopRequests[1].url, "/codex-api/rpc");
  assert.equal(stopRequests[1].body.method, "turn/interrupt");
  snapshot = test.snapshot();
  assert.equal(snapshot.active, false);
  assert.equal(snapshot.activitySteps.find((step) => step.key === "request:interrupt").status, "interrupted");

  test.setNow(400000);
  fakeWindow.location.hash = "#/thread/thread-one";
  test.startTurn("turn-stale", "thread-one", "Old thread request");
  api.handleEvent({
    method: "turn/plan/updated",
    params: { threadId: "thread-one", turnId: "turn-stale", plan: [{ step: "STALE PLAN MUST DISAPPEAR", status: "inProgress" }] },
  });
  fakeWindow.location.hash = "#/thread/thread-two";
  fetchHandler = async (_url, init) => {
    const body = JSON.parse(init.body);
    assert.equal(body.method, "thread/read");
    assert.equal(body.params.threadId, "thread-two");
    return response({ result: { thread: {
      id: "thread-two",
      preview: "Inspect the Android package and verify the final state",
      status: { type: "active", activeFlags: [] },
      turns: [{
        id: "turn-route-two",
        status: "inProgress",
        items: [{ type: "userMessage", content: [{ type: "input_text", text: "Inspect the Android package and verify the final state" }] }],
      }],
    } } });
  };
  assert.equal(await test.discoverRouteActivity("route regression", true), true);
  snapshot = test.snapshot();
  assert.equal(snapshot.currentThreadId, "thread-two");
  assert.equal(snapshot.turnId, "turn-route-two");
  assert.equal(snapshot.active, true);
  assert.equal(snapshot.planSteps.length, 0, "route hydration must not invent a checklist from the thread preview");
  assert.ok(!snapshot.planSteps.some((step) => step.label.includes("STALE PLAN")));

  await assert.rejects(api.deleteAllSessionsAndThreads("DELETE"), /Type DELETE ALL SESSIONS/u);
  fetchHandler = async (url, init) => {
    assert.equal(url, "/codex-api/threads/delete-all");
    assert.equal(init.method, "POST");
    assert.deepEqual(JSON.parse(init.body), { confirmation: "DELETE ALL SESSIONS" });
    return response({ data: {
      deletedThreadCount: 7,
      deletedSessionFileCount: 9,
      preserved: ["project directories and files", "plugins and skills", "models and settings"],
    } });
  };
  const cleanup = await api.deleteAllSessionsAndThreads("DELETE ALL SESSIONS");
  assert.equal(cleanup.deletedThreadCount, 7);
  snapshot = test.snapshot();
  assert.match(snapshot.sessionCleanupResult, /7 threads and 9 session files deleted/u);
  assert.equal(snapshot.active, false);

  process.stdout.write("nvidia progress state tests passed\n");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
