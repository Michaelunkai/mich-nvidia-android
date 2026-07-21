#!/data/data/com.termux/files/usr/bin/python
"""Concurrency-safe classifier and learning ledger for isolated NVIDIA sessions."""

import fcntl
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.request


PROJECT = Path(__file__).resolve().parent
ROOT = PROJECT / "runtime" / ".codex"
SESSIONS = ROOT / "sessions"
ARCHIVED_SESSIONS = ROOT / "archived_sessions"
STATE = ROOT / "supervisor" / "state.json"
LEDGER = ROOT / "memory" / "session-learning.jsonl"
LESSONS = ROOT / "memory" / "lessons.md"
LOCK = ROOT / "locks" / "session-supervisor.lock"
COMPLETION_EVENTS = ROOT / "supervisor" / "completion-events.jsonl"
MANUAL_STOPS = ROOT / "supervisor" / "manual-stops.jsonl"
RPC_URL = "http://127.0.0.1:5901/codex-api/rpc"
RAW_TOOL = re.compile(r"(?m)^\s*(?:update_plan|shell|exec_command|write_stdin)\s*\(")
TERMINAL_EVENTS = {"task_complete", "turn_aborted", "turn_cancelled", "turn_failed", "task_failed"}
ACTIVE_STATES = {"active", "inprogress", "in_progress", "running", "pending"}
COMPLETED_STATES = {"completed", "complete", "succeeded", "success"}
FAILED_STATES = {"failed", "error", "systemerror", "system_error"}
INTERRUPTED_STATES = {"interrupted", "cancelled", "canceled", "aborted"}
MAX_CONTINUATION_ATTEMPTS = 4
MAX_TEMPORARY_RECOVERIES = 6
MAX_FALSE_TERMINAL_RECOVERIES = 6
MAX_NONTERMINAL_STARTER_RECOVERIES = 12
ORPHAN_STALE_SECONDS = max(390, int(os.environ.get("NVIDIA_ORPHAN_STALE_SECONDS", "390")))
PENDING_CALL_STALE_SECONDS = max(900, int(os.environ.get("NVIDIA_PENDING_CALL_STALE_SECONDS", "1800")))
PROGRESS_TRACKING_VERSION = 2
PROTOCOL_FRAGMENT_ONLY = re.compile(
    r"^(?:\s|</?(?:tool_call|function(?:=[A-Za-z0-9_.:-]+)?|assistant|analysis|commentary|final)>)*$",
    re.I,
)
CONTINUATION_PROMPT = (
    "Automatic context-compaction recovery: continue the unfinished user request from the verified "
    "current state. Treat the internal checkpoint as continuity data, not a final answer. Do not repeat "
    "completed or mutating actions. Re-read current evidence, use structured tools, continue the existing "
    "plan, restore a concrete visible checklist if it is missing, and finish only after the requested "
    "outcome is verified."
)
ORPHAN_RECOVERY_PROMPT = (
    "Automatic stalled-turn recovery: the previous provider request ended or became unreachable, but "
    "the app-server left the turn in progress without a terminal event. Continue the unfinished user "
    "request in this same thread from the verified current state. Do not repeat completed or mutating "
    "actions. Re-read current evidence, restore a concrete visible checklist if it is missing, use "
    "structured tools, and finish only after verification."
)
TEMPORARY_RECOVERY_PROMPT = (
    "Automatic temporary-provider recovery: the previous turn ended without a usable answer because "
    "NVIDIA was rate-limited or temporarily unavailable. Continue the unfinished user request in this "
    "same thread from verified state. Do not repeat completed or mutating actions. Use structured tools "
    "restore a concrete visible checklist if it is missing, and finish only after the requested result "
    "is verified."
)
INTERRUPTED_RECOVERY_PROMPT = (
    "Automatic interrupted-turn recovery: the preceding turn stopped without a confirmed manual Stop "
    "request. Continue the unfinished user task in this same latest thread from verified state. Re-read "
    "all existing tool outputs before acting, do not repeat completed or mutating actions, restore and "
    "update a concrete visible checklist, preserve the exact selected effort level, and finish only after "
    "the requested result is verified."
)
TEMPORARY_FAILURE = re.compile(
    r"(?:429|rate.?limit|too many requests|server.?overloaded|timeout|temporar|unavailable|connection|502|503|504)",
    re.I,
)
FALSE_IDLE_COMPLETION = re.compile(
    r"(?:"
    r"\bi (?:do not|don't|cannot|can't) (?:see|have|find) (?:a |any )?(?:specific )?"
    r"(?:task|request|message)\b|"
    r"\byou (?:have not|haven't) (?:specified|provided|given) (?:a |any )?"
    r"(?:task|request)\b|"
    r"\bwhat (?:would|can) you like me to (?:work on|do)\b|"
    r"\bhow can i help (?:you )?(?:today)?\b"
    r")",
    re.I,
)
NONTERMINAL_STARTER = re.compile(
    r"(?:"
    r"\b(?:let me|i(?:'ll| will))\s+(?:start|begin)\b.{0,280}"
    r"\b(?:explor|scan|search|check|inspect|look)\w*\b|"
    r"\bi(?:'ll| will)\s+(?:scan|search|inspect|explore|check|look)\w*\b.{0,280}"
    r"\b(?:let me|i(?:'ll| will))\s+(?:start|begin)\b"
    r")",
    re.I | re.S,
)


def atomic_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".supervisor-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def atomic_write_lines(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".completion-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_state():
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"version": 1, "files": {}, "learned": []}
    state.setdefault("completionInitializedAt", time.time())
    state.setdefault("completionSequence", 0)
    state.setdefault("completionTurns", [])
    state.setdefault("sessionDiagnostics", {})
    state.setdefault("pendingContinuations", {})
    state.setdefault("continuationTurns", [])
    state.setdefault("orphanRecoveryTurns", [])
    state.setdefault("orphanRetryAfter", {})
    state.setdefault("suppressedTerminalTurns", [])
    state.setdefault("temporaryRecoveryCounts", {})
    state.setdefault("falseTerminalRecoveryCounts", {})
    state.setdefault("nonterminalStarterRecoveryCounts", {})
    state.setdefault("malformedTerminalRecoveryCounts", {})
    return state


def log_supervisor(message):
    path = ROOT / "logs" / "session-supervisor.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(f"{time.time()} {message}\n")


def rpc(method, params, timeout=8.0):
    body = json.dumps({"method": method, "params": params}, separators=(",", ":")).encode()
    request = urllib.request.Request(RPC_URL, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            envelope = json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as error:
        try:
            detail = error.read(4096).decode("utf-8", "replace")
        finally:
            error.close()
        raise RuntimeError(f"app-server RPC HTTP {error.code}: {detail[:300]}") from None
    if not isinstance(envelope, dict) or "result" not in envelope:
        error = envelope.get("error") if isinstance(envelope, dict) else None
        message = error.get("message") if isinstance(error, dict) else "invalid RPC response"
        raise RuntimeError(str(message)[:300])
    return envelope["result"]


def normalized_status(value):
    if isinstance(value, dict):
        value = value.get("type") or value.get("status") or next(iter(value), "")
    return str(value or "").strip().lower()


def thread_recovery_state(thread, source_turn_id):
    if not isinstance(thread, dict):
        return "unavailable"
    turns = thread.get("turns") if isinstance(thread.get("turns"), list) else []
    latest = turns[-1] if turns else {}
    latest_id = str(latest.get("id") or "") if isinstance(latest, dict) else ""
    if latest_id and latest_id != source_turn_id:
        return "superseded"
    if normalized_status(thread.get("status")) in ACTIVE_STATES:
        return "active"
    latest_status = normalized_status(latest.get("status")) if isinstance(latest, dict) else ""
    if latest_status in ACTIVE_STATES:
        return "active"
    if latest_id != source_turn_id:
        return "unavailable"
    if latest_status in COMPLETED_STATES:
        return "completed"
    if latest_status in FAILED_STATES:
        return "failed"
    if latest_status in INTERRUPTED_STATES:
        return "interrupted"
    return "unavailable"


def continuation_status_allowed(reason, status):
    if reason == "compaction":
        return status == "completed"
    if reason == "temporary-provider":
        return status == "failed"
    if reason == "orphan":
        return status in {"interrupted", "failed"}
    if reason == "false-terminal":
        return status == "completed"
    if reason == "nonterminal-starter":
        return status == "completed"
    if reason == "malformed-terminal":
        return status == "completed"
    if reason == "interrupted":
        return status in {"interrupted", "failed"}
    return False


def manual_stop_was_requested(thread_id, turn_id, event_time, now=None):
    """Recognize only a Stop action explicitly recorded by the NVIDIA frontend."""
    now = time.time() if now is None else float(now)
    if not thread_id or not turn_id or not MANUAL_STOPS.exists():
        return False
    try:
        with MANUAL_STOPS.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - 256 * 1024))
            lines = stream.read().splitlines()
    except OSError:
        return False
    for raw in reversed(lines):
        try:
            record = json.loads(raw)
            requested_at = float(record.get("requestedAt") or 0)
        except (TypeError, ValueError):
            continue
        if requested_at < now - 120:
            break
        if (
            str(record.get("threadId") or "") == thread_id
            and str(record.get("turnId") or "") == turn_id
            and abs(requested_at - float(event_time)) <= 30
        ):
            return True
    return False


def interrupted_recovery_prompt(user_text):
    authoritative = str(user_text or "").strip()
    if authoritative.startswith("<turn_aborted>"):
        authoritative = ""
    if len(authoritative) > 12000:
        authoritative = authoritative[:12000] + "\n[authoritative request truncated locally]"
    if not authoritative:
        return INTERRUPTED_RECOVERY_PROMPT
    return INTERRUPTED_RECOVERY_PROMPT + "\n\nAuthoritative unfinished user request:\n" + authoritative


def pending_call_is_recent(record, now=None):
    now = time.time() if now is None else float(now)
    if not isinstance(record, dict):
        return False
    try:
        started_at = float(record.get("startedAt") or 0)
    except (TypeError, ValueError):
        return False
    return started_at > 0 and now - started_at < PENDING_CALL_STALE_SECONDS


def has_recent_pending_calls(diagnostics, now=None):
    calls = diagnostics.get("pendingCalls") if isinstance(diagnostics, dict) else None
    return any(pending_call_is_recent(record, now=now) for record in (calls or {}).values())


def queue_continuation(state, session_id, turn_id, effort, source, prompt, reason, delay=0.0):
    if not session_id or not turn_id:
        return
    completed = set(state.setdefault("continuationTurns", []))
    pending = state.setdefault("pendingContinuations", {})
    if turn_id in completed or turn_id in pending:
        return
    pending[turn_id] = {
        "threadId": session_id,
        "sourceTurnId": turn_id,
        "effort": str(effort or "high"),
        "source": source,
        "prompt": str(prompt),
        "reason": str(reason),
        "attempts": 0,
        "nextAttemptAt": time.time() + max(0.0, float(delay)),
    }


def queue_compaction_continuation(state, session_id, turn_id, effort, source):
    queue_continuation(
        state, session_id, turn_id, effort, source, CONTINUATION_PROMPT, "compaction"
    )


def process_pending_continuations(state, rpc_call=rpc, now=None):
    now = time.time() if now is None else float(now)
    pending = state.setdefault("pendingContinuations", {})
    completed = set(state.setdefault("continuationTurns", []))
    for turn_id, item in list(pending.items()):
        if float(item.get("nextAttemptAt", 0)) > now:
            continue
        thread_id = str(item.get("threadId") or "")
        try:
            result = rpc_call("thread/read", {"threadId": thread_id, "includeTurns": True})
            thread = result.get("thread") if isinstance(result, dict) else None
            status = thread_recovery_state(thread, turn_id)
            if status == "active":
                item["nextAttemptAt"] = now + 2.0
                continue
            if status == "superseded":
                completed.add(turn_id)
                pending.pop(turn_id, None)
                log_supervisor(f"{item.get('reason', 'automatic')}-continuation superseded turn={turn_id}")
                continue
            reason = str(item.get("reason") or "")
            if status in COMPLETED_STATES | FAILED_STATES | INTERRUPTED_STATES:
                # Defensive compatibility if a caller supplied an un-normalized state.
                status = (
                    "completed" if status in COMPLETED_STATES
                    else "failed" if status in FAILED_STATES
                    else "interrupted"
                )
            if status != "unavailable" and not continuation_status_allowed(reason, status):
                completed.add(turn_id)
                pending.pop(turn_id, None)
                log_supervisor(f"{reason or 'automatic'}-continuation cancelled turn={turn_id} state={status}")
                continue
            if not continuation_status_allowed(reason, status):
                raise RuntimeError("thread state unavailable")
            rpc_call("turn/start", {
                "threadId": thread_id,
                "input": [{"type": "text", "text": str(item.get("prompt") or CONTINUATION_PROMPT)}],
                "effort": str(item.get("effort") or "high"),
            })
            completed.add(turn_id)
            pending.pop(turn_id, None)
            log_supervisor(f"{item.get('reason', 'automatic')}-continuation started turn={turn_id}")
        except Exception as error:
            attempts = int(item.get("attempts", 0)) + 1
            item["attempts"] = attempts
            item["nextAttemptAt"] = now + min(300.0, 2.0 ** min(attempts, 8))
            log_supervisor(f"{item.get('reason', 'automatic')}-continuation retry={attempts} turn={turn_id} error={type(error).__name__}")
            # A recoverable continuation remains durable until it starts, is superseded by a
            # newer turn, or a real manual Stop marker is observed. Network downtime must not
            # silently turn unfinished work into a terminal failure.
    state["continuationTurns"] = sorted(completed)[-4096:]


def append_completion(state, payload, source):
    event_type = str(payload.get("type") or "")
    turn_id = str(payload.get("turn_id") or "").strip()[:128]
    if event_type not in TERMINAL_EVENTS or not turn_id:
        return
    suppressed = set(state.setdefault("suppressedTerminalTurns", []))
    if turn_id in suppressed:
        suppressed.discard(turn_id)
        state["suppressedTerminalTurns"] = sorted(suppressed)[-4096:]
        log_supervisor(f"orphan-recovery terminal suppressed turn={turn_id} event={event_type}")
        return
    digest = hashlib.sha256(turn_id.encode()).hexdigest()
    seen = set(state.setdefault("completionTurns", []))
    if digest in seen:
        return
    initialized_at = float(state.setdefault("completionInitializedAt", time.time()))
    completed_at = payload.get("completed_at")
    try:
        completed_at = float(completed_at)
    except (TypeError, ValueError):
        completed_at = time.time()
    seen.add(digest)
    state["completionTurns"] = sorted(seen)[-4096:]
    if completed_at + 5.0 < initialized_at:
        return
    sequence = int(state.get("completionSequence", 0)) + 1
    state["completionSequence"] = sequence
    COMPLETION_EVENTS.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "sequence": sequence,
        "turnId": turn_id,
        "outcome": "completed" if event_type == "task_complete" else "stopped",
        "eventType": event_type,
        "completedAt": completed_at,
        "source": str(source),
    }
    with COMPLETION_EVENTS.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    if COMPLETION_EVENTS.stat().st_size > 4 * 1024 * 1024:
        lines = COMPLETION_EVENTS.read_text(encoding="utf-8", errors="replace").splitlines()[-2048:]
        atomic_write_lines(COMPLETION_EVENTS, lines)


def classify_failure(command, output):
    low = (command + "\n" + output).lower()
    if "requires an app name or package" in low or "requires a package" in low:
        return "Android app targets accept a positional value or one of --package, --label, --app, and --target; resolve once, then verify foreground after opening."
    if "process running with session id" in low or re.search(r"\bwait\s+\d+", command):
        return "A unified execution session ID is not a shell PID; poll the same tool session and never pass that ID to shell wait."
    if "pkill -f" in low:
        return "Do not use broad pkill -f patterns for scan recovery because they can match the controlling shell; use the exact stored PID or bounded job handle."
    if "codex-search" in low and ("not found" in low or "unavailable" in low):
        return "Before declaring web research unavailable, invoke project-local codex-research and then a refined codex-search fallback."
    if "timed out" in low or "timeout" in low or "connection refused" in low:
        return "Treat transport timeouts and connection refusal as recoverable infrastructure failures; retry with bounded backoff and verify before continuing."
    if "exit code" in low or "process exited" in low:
        family = command.strip().split(" ", 1)[0][:80] or "command"
        return f"The {family} command failed in this thread; inspect its exact exit output, change strategy once, and verify the correction rather than repeating it unchanged."
    return ""


def message_text(payload):
    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, list):
        return ""
    return "\n".join(str(item.get("text", "")) for item in content if isinstance(item, dict))


def append_learning(state, thread_id, lesson, source):
    normalized = " ".join(lesson.split())
    digest = hashlib.sha256(normalized.encode()).hexdigest()
    learned = set(state.setdefault("learned", []))
    if not normalized or digest in learned:
        return
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    record = {"hash": digest, "threadId": thread_id, "lesson": normalized, "source": source, "recordedAt": time.time()}
    with LEDGER.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    with LESSONS.open("a+", encoding="utf-8") as stream:
        stream.seek(0)
        line = "- " + normalized
        existing = {item.rstrip("\n") for item in stream}
        if line not in existing:
            stream.write(line + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    state["learned"] = sorted(learned | {digest})[-4096:]


def event_epoch(event, fallback):
    value = event.get("timestamp") if isinstance(event, dict) else None
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return float(fallback)


def event_is_progress(event):
    if not isinstance(event, dict):
        return False
    payload = event.get("payload")
    if not isinstance(payload, dict):
        return False
    outer_type = str(event.get("type") or "")
    if outer_type in {"turn_context", "compacted"}:
        return True
    if outer_type == "event_msg":
        return payload.get("type") == "task_started" or payload.get("type") in TERMINAL_EVENTS
    if outer_type == "response_item":
        return payload.get("type") in {"function_call", "function_call_output", "message"}
    return False


def latest_progress_epoch(path, max_bytes=8 * 1024 * 1024):
    """Ignore thread/read settings noise while migrating old supervisor state."""
    fallback = path.stat().st_mtime
    with path.open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        start = max(0, size - max_bytes)
        stream.seek(start)
        data = stream.read()
    for raw in reversed(data.splitlines()):
        try:
            event = json.loads(raw)
        except (UnicodeDecodeError, ValueError):
            continue
        if event_is_progress(event):
            return event_epoch(event, fallback)
    return fallback


def process_orphaned_turns(state, rpc_call=rpc, now=None):
    """Recover only turns stale beyond the proxy's complete request deadline."""
    now = time.time() if now is None else float(now)
    recovered = set(state.setdefault("orphanRecoveryTurns", []))
    suppressed = set(state.setdefault("suppressedTerminalTurns", []))
    pending = state.setdefault("pendingContinuations", {})
    retry_after = state.setdefault("orphanRetryAfter", {})
    for source, diagnostics in list(state.setdefault("sessionDiagnostics", {}).items()):
        path = Path(source)
        if SESSIONS not in path.parents or not path.exists():
            continue
        thread_id = str(diagnostics.get("sessionId") or "")
        turn_id = str(diagnostics.get("currentTurnId") or "")
        last_progress = float(diagnostics.get("lastProgressAt") or path.stat().st_mtime)
        terminal_turn = str(diagnostics.get("terminalTurnId") or "")
        if (
            not thread_id
            or not turn_id
            or turn_id == terminal_turn
            or turn_id in recovered
            or turn_id in pending
            or float(retry_after.get(turn_id) or 0) > now
            or has_recent_pending_calls(diagnostics, now=now)
            or now - last_progress < ORPHAN_STALE_SECONDS
        ):
            continue
        try:
            result = rpc_call("thread/read", {"threadId": thread_id, "includeTurns": True})
            thread = result.get("thread") if isinstance(result, dict) else None
            status = thread_recovery_state(thread, turn_id)
            if status == "superseded":
                recovered.add(turn_id)
                retry_after.pop(turn_id, None)
                log_supervisor(f"orphan-recovery superseded turn={turn_id}")
                continue
            if status != "active":
                continue
            rpc_call("turn/interrupt", {"threadId": thread_id, "turnId": turn_id})
            suppressed.add(turn_id)
            queue_continuation(
                state,
                thread_id,
                turn_id,
                diagnostics.get("effort") or "high",
                source,
                ORPHAN_RECOVERY_PROMPT,
                "orphan",
            )
            recovered.add(turn_id)
            retry_after.pop(turn_id, None)
            append_learning(
                state,
                turn_id,
                "If a provider request has exceeded its complete hard deadline plus grace while the app-server still reports the same turn in progress, interrupt only that orphaned turn and continue the same thread once without overlapping a newer turn.",
                source,
            )
            log_supervisor(f"orphan-recovery queued turn={turn_id} state={status}")
        except Exception as error:
            retry_after[turn_id] = now + 30.0
            log_supervisor(f"orphan-recovery deferred turn={turn_id} error={type(error).__name__}")
    state["orphanRecoveryTurns"] = sorted(recovered)[-4096:]
    state["suppressedTerminalTurns"] = sorted(suppressed)[-4096:]


def maybe_queue_temporary_recovery(state, session_id, turn_id, effort, source, event_time, rpc_call=rpc, now=None):
    now = time.time() if now is None else float(now)
    if not session_id or not turn_id or abs(now - float(event_time)) > 30.0:
        return False
    try:
        result = rpc_call("thread/read", {"threadId": session_id, "includeTurns": True})
    except Exception as error:
        log_supervisor(f"temporary-recovery read deferred turn={turn_id} error={type(error).__name__}")
        return False
    thread = result.get("thread") if isinstance(result, dict) else None
    turns = thread.get("turns") if isinstance(thread, dict) and isinstance(thread.get("turns"), list) else []
    latest = turns[-1] if turns else {}
    if not isinstance(latest, dict) or str(latest.get("id") or "") != turn_id:
        return False
    status = normalized_status(latest.get("status"))
    error_text = json.dumps(latest.get("error") or {}, sort_keys=True)
    if status not in {"failed", "error", "systemerror", "system_error"} or not TEMPORARY_FAILURE.search(error_text):
        state.setdefault("temporaryRecoveryCounts", {}).pop(session_id, None)
        return False
    counts = state.setdefault("temporaryRecoveryCounts", {})
    record = counts.get(session_id) if isinstance(counts.get(session_id), dict) else {}
    previous_at = float(record.get("lastAt") or 0)
    count = int(record.get("count") or 0) if now - previous_at < 900 else 0
    if count >= MAX_TEMPORARY_RECOVERIES:
        log_supervisor(f"temporary-recovery limit turn={turn_id} thread={session_id}")
        return False
    count += 1
    delay = min(90.0, 10.0 * (2 ** (count - 1)))
    queue_continuation(
        state,
        session_id,
        turn_id,
        effort,
        source,
        TEMPORARY_RECOVERY_PROMPT,
        "temporary-provider",
        delay=delay,
    )
    counts[session_id] = {"count": count, "lastAt": now, "lastTurnId": turn_id}
    append_learning(
        state,
        turn_id,
        "If a turn ends without a usable answer because NVIDIA returns a temporary 429, 5xx, timeout, or connection failure, withhold completion and retry the same latest thread with bounded exponential delay; never overlap a newer user turn.",
        source,
    )
    log_supervisor(f"temporary-recovery queued turn={turn_id} retry={count} delay={delay}")
    return True


def is_false_idle_completion(user_text, assistant_text, function_call_count):
    """Recognize a provider greeting that contradicts an already active tool-using turn."""
    user_text = " ".join(str(user_text or "").split())
    assistant_text = " ".join(str(assistant_text or "").split())
    try:
        function_call_count = int(function_call_count or 0)
    except (TypeError, ValueError):
        function_call_count = 0
    return bool(
        function_call_count > 0
        and len(user_text) >= 12
        and FALSE_IDLE_COMPLETION.search(assistant_text)
    )


def is_malformed_terminal_completion(user_text, assistant_text, function_call_count):
    """Reject protocol debris that cannot be a usable final answer."""
    user_text = " ".join(str(user_text or "").split())
    assistant_text = str(assistant_text or "").strip()
    try:
        function_call_count = int(function_call_count or 0)
    except (TypeError, ValueError):
        function_call_count = 0
    return bool(
        len(user_text) >= 12
        and function_call_count > 0
        and assistant_text
        and len(assistant_text) <= 500
        and PROTOCOL_FRAGMENT_ONLY.fullmatch(assistant_text)
    )


def malformed_terminal_prompt(user_text):
    authoritative = str(user_text or "").strip()
    if len(authoritative) > 12000:
        authoritative = authoritative[:12000] + "\n[authoritative request truncated locally]"
    return (
        "[NVIDIA internal malformed-response recovery]\n"
        "The preceding provider response ended with protocol markup instead of a usable answer after "
        "structured task work had started. Treat that response as unfinished. Continue this same latest "
        "thread from its verified current state at the exact selected effort. Inspect existing tool outputs "
        "before acting, do not replay completed or mutating actions, and finish only after the requested "
        "outcome is verified.\n\nAuthoritative latest user request:\n" + authoritative
    )


def maybe_queue_malformed_terminal_recovery(
    state, session_id, turn_id, effort, source, user_text, assistant_text,
    function_call_count, event_time, now=None,
):
    now = time.time() if now is None else float(now)
    if not session_id or not turn_id or abs(now - float(event_time)) > 30.0:
        return False
    if not is_malformed_terminal_completion(user_text, assistant_text, function_call_count):
        return False
    counts = state.setdefault("malformedTerminalRecoveryCounts", {})
    record = counts.get(session_id) if isinstance(counts.get(session_id), dict) else {}
    previous_at = float(record.get("lastAt") or 0)
    count = int(record.get("count") or 0) if now - previous_at < 1800 else 0
    count += 1
    delay = 0.0 if count <= 2 else min(60.0, float(2 ** min(count - 2, 6)))
    queue_continuation(
        state, session_id, turn_id, effort, source,
        malformed_terminal_prompt(user_text), "malformed-terminal", delay=delay,
    )
    counts[session_id] = {"count": count, "lastAt": now, "lastTurnId": turn_id}
    append_learning(
        state, turn_id,
        "A protocol-only assistant result such as </tool_call> after structured task work is never a valid completion; suppress it and continue the same latest thread from verified state.",
        source,
    )
    log_supervisor(
        f"malformed-terminal recovery queued turn={turn_id} thread={session_id} "
        f"retry={count} delay={delay}"
    )
    return True


def false_terminal_prompt(user_text):
    authoritative = str(user_text or "").strip()
    if len(authoritative) > 12000:
        authoritative = authoritative[:12000] + "\n[authoritative request truncated locally]"
    return (
        "Automatic false-terminal recovery: the preceding NVIDIA response incorrectly claimed that "
        "there was no task even though this same turn already had an authoritative user request and "
        "structured tool activity. Continue the existing latest user task in this same thread and at "
        "the selected effort level. Re-read all existing tool outputs and reconcile current state before "
        "acting so no completed or mutating action is repeated. Use bounded probes for unavailable external "
        "services. Restore a concrete visible checklist immediately if it is missing, and update it only "
        "from real tool evidence. Never replace this task with a greeting or ask what to work on. Finish only when the "
        "requested result is verified, or report the exact external blocker and preserved state honestly.\n\n"
        "Authoritative latest user request:\n" + authoritative
    )


def maybe_queue_false_terminal_recovery(
    state,
    session_id,
    turn_id,
    effort,
    source,
    user_text,
    assistant_text,
    function_call_count,
    event_time,
    now=None,
):
    now = time.time() if now is None else float(now)
    if not session_id or not turn_id or abs(now - float(event_time)) > 30.0:
        return False
    if not is_false_idle_completion(user_text, assistant_text, function_call_count):
        return False
    counts = state.setdefault("falseTerminalRecoveryCounts", {})
    record = counts.get(session_id) if isinstance(counts.get(session_id), dict) else {}
    previous_at = float(record.get("lastAt") or 0)
    count = int(record.get("count") or 0) if now - previous_at < 1800 else 0
    count += 1
    delay = 0.0 if count <= 2 else min(60.0, float(2 ** min(count - 2, 6)))
    queue_continuation(
        state,
        session_id,
        turn_id,
        effort,
        source,
        false_terminal_prompt(user_text),
        "false-terminal",
        delay=delay,
    )
    counts[session_id] = {"count": count, "lastAt": now, "lastTurnId": turn_id}
    append_learning(
        state,
        turn_id,
        "A provider greeting that claims there is no task after the same turn already received an authoritative user request and executed structured tools is a false terminal; suppress completion and continue the same latest thread without replaying completed mutations.",
        source,
    )
    log_supervisor(
        f"false-terminal recovery queued turn={turn_id} thread={session_id} "
        f"retry={count} delay={delay} calls={int(function_call_count or 0)}"
    )
    return True


def is_nonterminal_starter_completion(user_text, assistant_text, function_call_count):
    """Detect a short 'I will start' reply with no substantive task tool work."""
    user_text = " ".join(str(user_text or "").split())
    assistant_text = " ".join(str(assistant_text or "").split())
    try:
        function_call_count = int(function_call_count or 0)
    except (TypeError, ValueError):
        function_call_count = 0
    return bool(
        function_call_count == 0
        and len(user_text) >= 12
        and 12 <= len(assistant_text) <= 900
        and NONTERMINAL_STARTER.search(assistant_text)
    )


def nonterminal_starter_prompt(user_text):
    authoritative = str(user_text or "").strip()
    if len(authoritative) > 12000:
        authoritative = authoritative[:12000] + "\n[authoritative request truncated locally]"
    return (
        "[NVIDIA internal continuation]\n"
        "The previous NVIDIA reply only announced that it would start and did not perform a substantive "
        "task tool call (creating a checklist alone is not task execution), "
        "produce the requested result, or establish an external blocker. Continue the same latest user "
        "request now. Start with concrete, relevant tool work or a verified answer; do not repeat a plan, "
        "greeting, promise to begin, or this recovery message. Preserve completed work, use the selected "
        "effort level, keep any checklist truthful, and finish only after the requested outcome is verified.\n\n"
        "Authoritative latest user request:\n" + authoritative
    )


def maybe_queue_nonterminal_starter_recovery(
    state,
    session_id,
    turn_id,
    effort,
    source,
    user_text,
    assistant_text,
    function_call_count,
    event_time,
    now=None,
):
    now = time.time() if now is None else float(now)
    if not session_id or not turn_id or abs(now - float(event_time)) > 30.0:
        return False
    if not is_nonterminal_starter_completion(user_text, assistant_text, function_call_count):
        return False
    counts = state.setdefault("nonterminalStarterRecoveryCounts", {})
    record = counts.get(session_id) if isinstance(counts.get(session_id), dict) else {}
    previous_at = float(record.get("lastAt") or 0)
    count = int(record.get("count") or 0) if now - previous_at < 1800 else 0
    if count >= MAX_NONTERMINAL_STARTER_RECOVERIES:
        log_supervisor(f"nonterminal-starter recovery limit turn={turn_id} thread={session_id}")
        return False
    count += 1
    delay = 0.0 if count <= 2 else min(60.0, float(2 ** min(count - 2, 6)))
    queue_continuation(
        state,
        session_id,
        turn_id,
        effort,
        source,
        nonterminal_starter_prompt(user_text),
        "nonterminal-starter",
        delay=delay,
    )
    counts[session_id] = {"count": count, "lastAt": now, "lastTurnId": turn_id}
    append_learning(
        state,
        turn_id,
        "A short NVIDIA reply that only says it will start, with no structured tool call or verified answer, is nonterminal. Suppress completion and continue the same latest thread with bounded recovery instead of showing a false finished state.",
        source,
    )
    log_supervisor(
        f"nonterminal-starter recovery queued turn={turn_id} thread={session_id} "
        f"retry={count} delay={delay}"
    )
    return True


def scan_file(path, state):
    key = str(path)
    position = int(state.setdefault("files", {}).get(key, 0))
    if path.stat().st_size < position:
        position = 0
    diagnostics = state.setdefault("sessionDiagnostics", {}).setdefault(key, {})
    current_turn_id = str(diagnostics.get("currentTurnId") or "")
    session_id = str(diagnostics.get("sessionId") or "")
    effort = str(diagnostics.get("effort") or "high")
    latest_user_text = str(diagnostics.get("latestUserText") or "")
    latest_assistant_text = str(diagnostics.get("latestAssistantText") or "")
    function_call_count = int(diagnostics.get("functionCallCount") or 0)
    compacted_turns = set(diagnostics.get("compactedTurns") or [])
    calls = {}
    for call_id, record in dict(diagnostics.get("pendingCalls") or {}).items():
        if isinstance(record, dict):
            calls[str(call_id)] = {
                "turnId": str(record.get("turnId") or current_turn_id),
                "command": str(record.get("command") or ""),
                "startedAt": float(record.get("startedAt") or 0),
            }
        elif isinstance(record, list):
            # Version-1 state had no timestamp and must not suppress recovery forever.
            calls[str(call_id)] = {
                "turnId": str(record[0] if record else current_turn_id),
                "command": str(record[1] if len(record) > 1 else ""),
                "startedAt": 0.0,
            }
    if int(diagnostics.get("progressTrackingVersion") or 0) != PROGRESS_TRACKING_VERSION:
        last_progress_at = latest_progress_epoch(path)
    else:
        last_progress_at = float(diagnostics.get("lastProgressAt") or latest_progress_epoch(path))
    terminal_turn_id = str(diagnostics.get("terminalTurnId") or "")
    with path.open("r", encoding="utf-8", errors="replace") as stream:
        stream.seek(position)
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            payload = event.get("payload") if isinstance(event, dict) else {}
            if not isinstance(payload, dict):
                continue
            outer_type = str(event.get("type") or "")
            if outer_type == "session_meta":
                session_id = str(payload.get("id") or payload.get("session_id") or session_id)
            elif outer_type == "turn_context":
                current_turn_id = str(payload.get("turn_id") or current_turn_id)
                effort = str(payload.get("effort") or effort)
                terminal_turn_id = ""
                latest_user_text = ""
                latest_assistant_text = ""
                function_call_count = 0
                last_progress_at = event_epoch(event, path.stat().st_mtime)
            elif outer_type == "compacted" and current_turn_id:
                compacted_turns.add(current_turn_id)
                last_progress_at = event_epoch(event, path.stat().st_mtime)
            metadata = payload.get("internal_chat_message_metadata_passthrough") or {}
            turn_id = str(metadata.get("turn_id") or payload.get("turn_id") or current_turn_id or path.stem)
            if outer_type == "event_msg" and payload.get("type") == "task_started":
                current_turn_id = str(payload.get("turn_id") or current_turn_id)
                terminal_turn_id = ""
                latest_user_text = ""
                latest_assistant_text = ""
                function_call_count = 0
                last_progress_at = event_epoch(event, path.stat().st_mtime)
            elif outer_type == "event_msg" and payload.get("type") in TERMINAL_EVENTS:
                terminal_turn_id = turn_id
                last_progress_at = event_epoch(event, path.stat().st_mtime)
                if payload.get("type") in {"turn_aborted", "turn_cancelled"}:
                    if manual_stop_was_requested(session_id, turn_id, last_progress_at):
                        append_completion(state, payload, key)
                        log_supervisor(f"manual-stop honored turn={turn_id} thread={session_id}")
                    else:
                        queue_continuation(
                            state,
                            session_id,
                            turn_id,
                            effort,
                            key,
                            interrupted_recovery_prompt(latest_user_text),
                            "interrupted",
                        )
                        suppressed = set(state.setdefault("suppressedTerminalTurns", []))
                        suppressed.add(turn_id)
                        state["suppressedTerminalTurns"] = sorted(suppressed)[-4096:]
                        append_learning(
                            state,
                            turn_id,
                            "An interrupted NVIDIA turn is unfinished unless the frontend recorded the exact thread and turn as a recent manual Stop; keep a durable same-thread continuation and never infer user cancellation from the synthetic turn_aborted marker.",
                            key,
                        )
                        log_supervisor(f"interrupted-recovery queued turn={turn_id} thread={session_id}")
                elif payload.get("type") == "task_complete" and turn_id in compacted_turns:
                    queue_compaction_continuation(state, session_id, turn_id, effort, key)
                    append_learning(
                        state,
                        turn_id,
                        "After an internal context compaction, never accept the checkpoint or its immediate handoff as mission completion; automatically continue the same thread from verified state before emitting completion.",
                        key,
                    )
                    compacted_turns.discard(turn_id)
                elif payload.get("type") == "task_complete" and maybe_queue_temporary_recovery(
                    state,
                    session_id,
                    turn_id,
                    effort,
                    key,
                    last_progress_at,
                ):
                    pass
                elif payload.get("type") == "task_complete" and maybe_queue_malformed_terminal_recovery(
                    state,
                    session_id,
                    turn_id,
                    effort,
                    key,
                    latest_user_text,
                    latest_assistant_text,
                    function_call_count,
                    last_progress_at,
                ):
                    pass
                elif payload.get("type") == "task_complete" and maybe_queue_false_terminal_recovery(
                    state,
                    session_id,
                    turn_id,
                    effort,
                    key,
                    latest_user_text,
                    latest_assistant_text,
                    function_call_count,
                    last_progress_at,
                ):
                    pass
                elif payload.get("type") == "task_complete" and maybe_queue_nonterminal_starter_recovery(
                    state,
                    session_id,
                    turn_id,
                    effort,
                    key,
                    latest_user_text,
                    latest_assistant_text,
                    function_call_count,
                    last_progress_at,
                ):
                    pass
                else:
                    if payload.get("type") == "task_complete" and session_id:
                        state.setdefault("temporaryRecoveryCounts", {}).pop(session_id, None)
                        state.setdefault("falseTerminalRecoveryCounts", {}).pop(session_id, None)
                        state.setdefault("nonterminalStarterRecoveryCounts", {}).pop(session_id, None)
                        state.setdefault("malformedTerminalRecoveryCounts", {}).pop(session_id, None)
                    append_completion(state, payload, key)
                calls = {
                    call_id: record for call_id, record in calls.items()
                    if str(record.get("turnId") or "") != turn_id
                }
            elif outer_type == "response_item" and payload.get("type") == "function_call":
                last_progress_at = event_epoch(event, path.stat().st_mtime)
                # update_plan is presentation/state bookkeeping. It must not make a
                # starter-only answer look as though the requested task was executed.
                if str(payload.get("name") or "") != "update_plan":
                    function_call_count += 1
                arguments = payload.get("arguments", "")
                try:
                    parsed = json.loads(arguments) if isinstance(arguments, str) else arguments
                except ValueError:
                    parsed = {}
                command = str(parsed.get("cmd") or payload.get("name") or "") if isinstance(parsed, dict) else str(payload.get("name") or "")
                calls[str(payload.get("call_id"))] = {
                    "turnId": turn_id,
                    "command": command,
                    "startedAt": event_epoch(event, path.stat().st_mtime),
                }
            elif outer_type == "response_item" and payload.get("type") == "function_call_output":
                last_progress_at = event_epoch(event, path.stat().st_mtime)
                record = calls.pop(str(payload.get("call_id")), {})
                thread = str(record.get("turnId") or turn_id) if isinstance(record, dict) else turn_id
                command = str(record.get("command") or "") if isinstance(record, dict) else ""
                output = str(payload.get("output") or "")
                if re.search(r"(?:exit code [1-9]|process exited with code [1-9]|\"ok\"\s*:\s*false)", output, re.I):
                    append_learning(state, thread, classify_failure(command, output), key)
            elif outer_type == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
                candidate_user_text = message_text(payload)
                if not candidate_user_text.lstrip().startswith("<turn_aborted>"):
                    latest_user_text = candidate_user_text
            elif outer_type == "response_item" and payload.get("type") == "message" and payload.get("role") == "assistant":
                last_progress_at = event_epoch(event, path.stat().st_mtime)
                latest_assistant_text = message_text(payload)
                if RAW_TOOL.search(message_text(payload)):
                    append_learning(state, turn_id, "If assistant text contains pseudo tool calls, suppress it and route the validated calls through the structured tool protocol before displaying a response.", key)
        state["files"][key] = stream.tell()
    diagnostics["currentTurnId"] = current_turn_id
    diagnostics["sessionId"] = session_id
    diagnostics["effort"] = effort
    diagnostics["latestUserText"] = latest_user_text[-12000:]
    diagnostics["latestAssistantText"] = latest_assistant_text[-4000:]
    diagnostics["functionCallCount"] = function_call_count
    diagnostics["compactedTurns"] = sorted(compacted_turns)[-32:]
    calls = {
        call_id: record for call_id, record in calls.items()
        if pending_call_is_recent(record)
    }
    diagnostics["pendingCalls"] = dict(list(calls.items())[-128:])
    diagnostics["lastProgressAt"] = last_progress_at
    diagnostics["terminalTurnId"] = terminal_turn_id
    diagnostics["progressTrackingVersion"] = PROGRESS_TRACKING_VERSION


def scan_once():
    state = load_state()
    for session_root in (SESSIONS, ARCHIVED_SESSIONS):
        if session_root.exists():
            for path in sorted(session_root.rglob("*.jsonl")):
                scan_file(path, state)
    process_orphaned_turns(state)
    process_pending_continuations(state)
    state["lastScanAt"] = time.time()
    atomic_write(STATE, state)
    return state


def main():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        while True:
            try:
                scan_once()
            except Exception as error:
                log_supervisor(f"scan-error {type(error).__name__}: {str(error)[:300]}")
            time.sleep(2)


if __name__ == "__main__":
    raise SystemExit(main())
