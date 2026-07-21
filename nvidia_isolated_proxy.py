#!/data/data/com.termux/files/usr/bin/python
"""Isolated NVIDIA NIM proxy with effort mapping, repair, retries, and fairness."""

import ast
from datetime import datetime, timezone
import hashlib
import http.server
import json
import os
import pathlib
import random
import re
import select
import shlex
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


UPSTREAM = "https://integrate.api.nvidia.com/v1"
PORT = 18769
MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
CODEX_HOME = pathlib.Path(os.environ["CODEX_HOME"])
AUDIT_PATH = CODEX_HOME / "logs" / "nvidia-request-audit.jsonl"
COMPLETION_EVENTS = CODEX_HOME / "supervisor" / "completion-events.jsonl"
AUDIT_LOCK = threading.Lock()
REQUEST_SLOTS = threading.BoundedSemaphore(int(os.environ.get("NVIDIA_PROXY_CONCURRENCY", "2")))
AUXILIARY_REQUEST_SLOTS = threading.BoundedSemaphore(int(os.environ.get("NVIDIA_PROXY_AUXILIARY_CONCURRENCY", "1")))
MAX_REQUEST_BYTES = 16 * 1024 * 1024
MAX_BUFFERED_RESPONSE = 32 * 1024 * 1024
RETRYABLE = {429, 500, 502, 503, 504}
REQUEST_DEADLINE_SECONDS = int(os.environ.get("NVIDIA_REQUEST_DEADLINE_SECONDS", "360"))
UPSTREAM_ATTEMPT_TIMEOUT_SECONDS = int(os.environ.get("NVIDIA_UPSTREAM_ATTEMPT_TIMEOUT_SECONDS", "60"))
MAX_UPSTREAM_ATTEMPTS = max(8, int(os.environ.get("NVIDIA_MAX_UPSTREAM_ATTEMPTS", "24")))
RATE_LIMIT_LOCK = threading.Lock()
RATE_LIMIT_UNTIL = 0.0
ACTIVE_REQUESTS_LOCK = threading.Lock()
ACTIVE_REQUESTS = {}
REQUEST_CANCEL_LOCK = threading.Lock()
REQUEST_CANCEL_EVENTS = {}
CANCELLED_REQUEST_DIGESTS = {}
PSEUDO_CALL = re.compile(r"(?m)^\s*(update_plan|shell|exec_command|write_stdin)\s*\(")
XML_PSEUDO_CALL = re.compile(
    r"(?is)<function\s*=\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*>(.*?)</function\s*>\s*(?:</tool_call\s*>)?"
)
XML_PSEUDO_OPEN = re.compile(r"(?is)<function\s*=")
COMPACTION_MARKER = "NVIDIA_INTERNAL_CONTEXT_CHECKPOINT"
POST_COMPACTION_PREFIX = "Another language model started to solve this problem"
PLAN_DISPLAY_PROTOCOL_MARKER = "NVIDIA_PLAN_DISPLAY_PROTOCOL_V1"
PLAN_DISPLAY_PROTOCOL = """NVIDIA_PLAN_DISPLAY_PROTOCOL_V1
This is a user-interface continuity protocol, not a safety policy. For every actionable request requiring more than one meaningful action, call the real update_plan function before other task functions when update_plan is available. Include every concrete step already identifiable; for complex work use at least eight request-specific steps rather than a generic template. Keep exactly one step in_progress. Call update_plan again after every material result so completed work is marked completed and the next exact step becomes in_progress. Add newly discovered work to the same plan. During long work, send a concise truthful progress message at least every 120 seconds based on the latest verified event or state check. Never print pseudo function syntax or claim a step completed before its postcondition is verified."""


def update_request_progress(request_id, started, phase, attempt=0, **details):
    """Publish sanitized request liveness; never retain prompts, URLs, or credentials."""
    with ACTIVE_REQUESTS_LOCK:
        previous = ACTIVE_REQUESTS.get(request_id, {})
        ACTIVE_REQUESTS[request_id] = {
            **previous,
            "started": float(started),
            "startedAtEpochMs": previous.get("startedAtEpochMs", int(time.time() * 1000)),
            "updated": time.monotonic(),
            "updatedAtEpochMs": int(time.time() * 1000),
            "phase": str(phase),
            "attempt": max(0, int(attempt)),
            **{key: value for key, value in details.items() if value is not None},
        }


def remove_request_progress(request_id):
    with ACTIVE_REQUESTS_LOCK:
        ACTIVE_REQUESTS.pop(request_id, None)


class ClientDisconnected(RuntimeError):
    pass


def register_request_cancellation(request_digest, cancel_event, now_fn=time.monotonic):
    if not request_digest:
        return
    now = now_fn()
    with REQUEST_CANCEL_LOCK:
        expired = [digest for digest, expires_at in CANCELLED_REQUEST_DIGESTS.items() if expires_at <= now]
        for digest in expired:
            CANCELLED_REQUEST_DIGESTS.pop(digest, None)
        REQUEST_CANCEL_EVENTS.setdefault(request_digest, []).append((now, cancel_event))
        if CANCELLED_REQUEST_DIGESTS.pop(request_digest, 0) > now:
            cancel_event.set()


def unregister_request_cancellation(request_digest, cancel_event):
    if not request_digest:
        return
    with REQUEST_CANCEL_LOCK:
        events = REQUEST_CANCEL_EVENTS.get(request_digest)
        if not events:
            return
        remaining = [entry for entry in events if entry[1] is not cancel_event]
        if remaining:
            REQUEST_CANCEL_EVENTS[request_digest] = remaining
        else:
            REQUEST_CANCEL_EVENTS.pop(request_digest, None)


def cancel_request_digest(request_digest, now_fn=time.monotonic):
    normalized = str(request_digest or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{16}", normalized):
        return 0
    with REQUEST_CANCEL_LOCK:
        candidates = [entry for entry in REQUEST_CANCEL_EVENTS.get(normalized, []) if not entry[1].is_set()]
        if candidates:
            _, event = max(enumerate(candidates), key=lambda indexed: (indexed[1][0], indexed[0]))[1]
        else:
            event = None
            # One-shot pre-cancellation covers a request that is still queued between
            # the bridge marker and proxy registration. It is consumed by register.
            CANCELLED_REQUEST_DIGESTS[normalized] = now_fn() + 600.0
    if event is None:
        return 0
    event.set()
    return 1


def raise_if_cancelled(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise ClientDisconnected("downstream request was cancelled")


def downstream_closed(connection):
    try:
        readable, _, _ = select.select([connection], [], [], 0)
        if not readable:
            return False
        return connection.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b""
    except BlockingIOError:
        return False
    except OSError:
        return True


def monitor_downstream(connection, cancel_event, finished_event):
    while not finished_event.wait(0.2):
        if downstream_closed(connection):
            cancel_event.set()
            return


def request_progress_snapshot(now_fn=time.monotonic):
    now = now_fn()
    with ACTIVE_REQUESTS_LOCK:
        records = list(ACTIVE_REQUESTS.items())
    requests = []
    for request_id, record in records:
        requests.append({
            "requestId": request_id[:12],
            "ageSeconds": max(0, int(now - record["started"])),
            "signalAgeSeconds": max(0, int(now - record["updated"])),
            "startedAtEpochMs": record.get("startedAtEpochMs"),
            "updatedAtEpochMs": record.get("updatedAtEpochMs"),
            "phase": record["phase"],
            "attempt": record["attempt"],
            "model": record.get("model") or MODEL,
            "requestedEffort": record.get("requestedEffort"),
            "effectiveEffort": record.get("effectiveEffort"),
            "bytesReceived": max(0, int(record.get("bytesReceived") or 0)),
        })
    requests.sort(key=lambda item: (-item["ageSeconds"], item["requestId"]))
    return {"ok": True, "activeCount": len(requests), "requests": requests}


def completion_events_after(after, path=COMPLETION_EVENTS):
    events, latest = [], after
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-4096:]
    except OSError:
        lines = []
    for line in lines:
        try:
            event = json.loads(line)
            sequence = int(event.get("sequence", 0))
        except (ValueError, TypeError):
            continue
        latest = max(latest, sequence)
        if sequence <= after or len(events) >= 100:
            continue
        events.append({
            "sequence": sequence,
            "turnId": str(event.get("turnId") or "")[:128],
            "outcome": "completed" if event.get("outcome") == "completed" else "stopped",
            "completedAt": event.get("completedAt"),
        })
    return events, latest


def audit(**values):
    """Record routing evidence only; never persist credentials or prompt content."""
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "provider": "NVIDIA",
        **values,
    }
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_LOCK, AUDIT_PATH.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, separators=(",", ":"), sort_keys=True) + "\n")


def key_from_vault():
    environment_value = os.environ.get("NVIDIA_API_KEY", "").strip()
    if environment_value:
        return environment_value
    cfg = json.loads((CODEX_HOME / "vault" / "broker.json").read_text("utf-8"))
    request = {"token": str(cfg["token"]), "action": "get", "key": "nvidia-api-key"}
    with socket.create_connection((str(cfg["host"]), int(cfg["port"])), timeout=4) as client:
        client.sendall((json.dumps(request, separators=(",", ":")) + "\n").encode())
        with client.makefile("rb") as reader:
            response = json.loads(reader.readline(65537).decode())
    value = response.get("value") if response.get("ok") else None
    if not isinstance(value, str) or not value:
        raise RuntimeError("NVIDIA credential unavailable")
    return value


def effective_effort(value):
    normalized = str(value or "high").strip().lower()
    aliases = {"off": "none", "light": "low", "extra high": "xhigh", "extra-high": "xhigh", "extra_high": "xhigh", "max": "xhigh", "ultra": "xhigh"}
    normalized = aliases.get(normalized, normalized)
    return normalized if normalized in {"none", "minimal", "low", "medium", "high", "xhigh"} else "high"


def requested_effort_from_runtime_identity(payload):
    """Recover the exact per-turn UI selection when the chat wire omits reasoning_effort."""
    match = re.search(
        r"(?mi)^reasoning_effort\s*:\s*(none|minimal|low|medium|high|xhigh|max|ultra)\s*$",
        payload_text(payload),
    )
    return match.group(1).lower() if match else None


def inject_plan_display_protocol(payload, tool_names):
    """Add the owner-requested checklist protocol only when update_plan is callable."""
    if "update_plan" not in tool_names:
        return False
    source_messages = payload.get("messages")
    messages = [dict(message) if isinstance(message, dict) else message for message in source_messages] if isinstance(source_messages, list) else []
    if any(PLAN_DISPLAY_PROTOCOL_MARKER in message_content_text(message) for message in messages if isinstance(message, dict)):
        return False
    for index, message in enumerate(messages):
        if not isinstance(message, dict) or message.get("role") != "system" or not isinstance(message.get("content"), str):
            continue
        next_message = dict(message)
        next_message["content"] = f"{message['content'].rstrip()}\n\n{PLAN_DISPLAY_PROTOCOL}"
        messages[index] = next_message
        payload["messages"] = messages
        return True
    messages.insert(0, {"role": "system", "content": PLAN_DISPLAY_PROTOCOL})
    payload["messages"] = messages
    return True


REASONING_BUDGET_BY_EFFORT = {
    "none": 0,
    "minimal": 256,
    "low": 1024,
    "medium": 4096,
    "high": 8192,
    "xhigh": 16384,
}


def message_content_text(message):
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            item["text"] for item in content
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        )
    return ""


def payload_text(payload):
    """Extract request text for routing classification only; callers must never audit it."""
    return "\n".join(
        message_content_text(message)
        for message in payload.get("messages", []) if isinstance(payload, dict)
        if isinstance(message, dict)
    )


def continuity_metadata(payload):
    """Return non-reversible context evidence without logging user content."""
    messages = payload.get("messages", []) if isinstance(payload, dict) else []
    latest_user = ""
    for message in reversed(messages if isinstance(messages, list) else []):
        if isinstance(message, dict) and message.get("role") == "user":
            latest_user = message_content_text(message)
            break
    encoded = latest_user.encode("utf-8")
    return {
        "messageCount": len(messages) if isinstance(messages, list) else 0,
        "latestUserChars": len(latest_user),
        "latestUserDigest": hashlib.sha256(encoded).hexdigest()[:16] if encoded else "",
    }


def compaction_phase(payload):
    text = payload_text(payload)
    if COMPACTION_MARKER in text:
        return "summary"
    if POST_COMPACTION_PREFIX in text:
        return "continuation"
    return "none"


def normalize_payload(payload):
    if not isinstance(payload, dict):
        return payload, {"model": None, "requestedModel": None, "requestedEffort": None, "effectiveEffort": None, "toolCount": 0, "payloadRepairs": 0, "compactionPhase": "none", "messageCount": 0, "latestUserChars": 0, "latestUserDigest": ""}
    result = dict(payload)
    repairs = 0
    requested_model = result.get("model")
    if requested_model != MODEL:
        result["model"] = MODEL
        repairs += 1
    requested = result.pop("reasoning_effort", None)
    if requested is None and isinstance(result.get("reasoning"), dict):
        requested = result["reasoning"].get("effort")
    if requested is None:
        requested = requested_effort_from_runtime_identity(result)
    effort = effective_effort(requested)
    supplied_tools = result.get("tools") if isinstance(result.get("tools"), list) else []
    tools = []
    tool_names = set()
    for entry in supplied_tools:
        function = entry.get("function") if isinstance(entry, dict) else None
        name = function.get("name") if isinstance(function, dict) else None
        if isinstance(entry, dict) and entry.get("type") == "function" and isinstance(name, str) and name.strip():
            tools.append(entry)
            tool_names.add(name)
    if tools:
        if tools != supplied_tools:
            result["tools"] = tools
            repairs += 1
        choice = result.get("tool_choice")
        if isinstance(choice, dict):
            function = choice.get("function") if isinstance(choice.get("function"), dict) else {}
            if function.get("name") not in tool_names:
                result["tool_choice"] = "auto"
                repairs += 1
        elif choice is not None and choice not in {"auto", "none", "required"}:
            result["tool_choice"] = "auto"
            repairs += 1
    else:
        for field in ("tools", "tool_choice", "parallel_tool_calls"):
            if field in result:
                result.pop(field, None)
                repairs += 1
    plan_protocol_injected = inject_plan_display_protocol(result, tool_names)
    kwargs = dict(result.get("chat_template_kwargs") or {})
    if effort == "none":
        kwargs["enable_thinking"] = False
        kwargs.pop("medium_effort", None)
        result.pop("reasoning_budget", None)
    else:
        kwargs["enable_thinking"] = True
        kwargs["medium_effort"] = effort == "medium"
        result["reasoning_budget"] = REASONING_BUDGET_BY_EFFORT[effort]
    if tools:
        kwargs["force_nonempty_content"] = True
    else:
        kwargs.pop("force_nonempty_content", None)
    result["chat_template_kwargs"] = kwargs
    metadata = {
        "model": MODEL,
        "requestedModel": requested_model,
        "requestedEffort": requested,
        "effectiveEffort": effort,
        "toolCount": len(tools),
        "payloadRepairs": repairs,
        "planProtocolInjected": plan_protocol_injected,
        "compactionPhase": compaction_phase(result),
    }
    metadata.update(continuity_metadata(result))
    return result, metadata


def model_catalog():
    return {
        "object": "list",
        "data": [{
            "id": MODEL,
            "object": "model",
            "created": 0,
            "owned_by": "nvidia",
            "context_window": 1000000,
            "supports_tools": True,
            "supports_streaming": True,
        }],
    }


def repair_tool_choice_validation(payload, body):
    if not isinstance(payload, dict):
        return False
    message = body.decode("utf-8", "replace").lower()
    if "when using tool_choice, tools must be set" not in message:
        return False
    changed = False
    for field in ("tool_choice", "parallel_tool_calls"):
        if field in payload:
            payload.pop(field, None)
            changed = True
    return changed


def advertised_tools(payload):
    tools = {}
    for entry in payload.get("tools", []) if isinstance(payload, dict) else []:
        function = entry.get("function") if isinstance(entry, dict) else None
        if isinstance(function, dict) and isinstance(function.get("name"), str):
            tools[function["name"]] = function.get("parameters") or {}
    return tools


def balanced_call(text, start):
    open_at = text.find("(", start)
    if open_at < 0:
        return "", start
    depth, quote, escaped = 0, "", False
    for index in range(open_at, len(text)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in {"'", '"'}:
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[start:index + 1], index + 1
    return "", start


def literal_call(source):
    try:
        expression = ast.parse(source.strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return None
    if not isinstance(expression, ast.Call) or not isinstance(expression.func, ast.Name):
        return None
    try:
        positional = [ast.literal_eval(item) for item in expression.args]
        keywords = {item.arg: ast.literal_eval(item.value) for item in expression.keywords if item.arg}
    except (ValueError, TypeError, SyntaxError):
        return None
    return expression.func.id, positional, keywords


def type_matches(value, expected):
    mapping = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "array": list,
        "object": dict,
        "null": type(None),
    }
    if isinstance(expected, list):
        return any(type_matches(value, item) for item in expected)
    target = mapping.get(expected)
    return True if target is None else isinstance(value, target) and not (expected in {"integer", "number"} and isinstance(value, bool))


def schema_valid(arguments, schema):
    if not isinstance(arguments, dict) or not isinstance(schema, dict):
        return False
    for required in schema.get("required", []):
        if required not in arguments:
            return False
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    if schema.get("additionalProperties") is False and any(key not in properties for key in arguments):
        return False
    for key, value in arguments.items():
        rule = properties.get(key)
        if not isinstance(rule, dict):
            continue
        if "type" in rule and not type_matches(value, rule["type"]):
            return False
        if isinstance(value, dict) and rule.get("type") == "object" and not schema_valid(value, rule):
            return False
        if isinstance(value, list) and isinstance(rule.get("items"), dict):
            for item in value:
                item_rule = rule["items"]
                if "type" in item_rule and not type_matches(item, item_rule["type"]):
                    return False
                if isinstance(item, dict) and item_rule.get("type") == "object" and not schema_valid(item, item_rule):
                    return False
    return True


def sanitize_schema_value(value, schema):
    if not isinstance(schema, dict):
        return value, 0
    changes = 0
    if isinstance(value, dict) and schema.get("type") == "object":
        result = dict(value)
        properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        if schema.get("additionalProperties") is False:
            for key in list(result):
                if key not in properties:
                    result.pop(key)
                    changes += 1
        for key, rule in properties.items():
            if key in result and isinstance(rule, dict):
                result[key], nested = sanitize_schema_value(result[key], rule)
                changes += nested
        return result, changes
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        result = []
        for item in value:
            cleaned, nested = sanitize_schema_value(item, schema["items"])
            result.append(cleaned)
            changes += nested
        return result, changes
    return value, changes


def sanitize_structured_tool_calls(calls, payload):
    tools = advertised_tools(payload)
    repaired = 0
    for call in calls if isinstance(calls, list) else []:
        function = call.get("function") if isinstance(call, dict) else None
        name = function.get("name") if isinstance(function, dict) else None
        source = function.get("arguments") if isinstance(function, dict) else None
        if name not in tools or not isinstance(source, str):
            continue
        try:
            arguments = json.loads(source)
        except ValueError:
            continue
        if name == "update_plan" and isinstance(arguments, dict):
            arguments = normalize_legacy_plan(arguments)
        cleaned, changes = sanitize_schema_value(arguments, tools[name])
        if changes and schema_valid(cleaned, tools[name]):
            function["arguments"] = json.dumps(cleaned, separators=(",", ":"))
            repaired += 1
    return repaired


def normalize_legacy_plan(arguments):
    plan = arguments.get("plan")
    step = arguments.pop("step", None)
    if isinstance(plan, list) and all(isinstance(item, str) for item in plan):
        active = step if isinstance(step, int) and 0 <= step < len(plan) else 0
        arguments["plan"] = [
            {"step": text, "status": "in_progress" if index == active else "pending"}
            for index, text in enumerate(plan)
        ]
    return arguments


def normalize_xml_command_body(body):
    """Turn Nemotron's line-oriented command body into one shell command."""
    source = str(body or "").strip()
    if not source:
        return ""
    lines = [line.strip() for line in source.splitlines() if line.strip()]
    if len(lines) > 1 and re.fullmatch(r"[A-Za-z0-9_./:-]+", lines[0]):
        return " ".join([lines[0], *(shlex.quote(line) for line in lines[1:])])
    return source


def parse_xml_tool_calls(content, payload):
    """Repair strict XML-like tool blocks emitted by NVIDIA chat models."""
    if not isinstance(content, str) or not XML_PSEUDO_OPEN.search(content):
        return []
    matches = list(XML_PSEUDO_CALL.finditer(content))
    if not matches or len(matches) != len(XML_PSEUDO_OPEN.findall(content)) or len(matches) > 32:
        return []
    tools = advertised_tools(payload)
    calls = []
    aliases = {"command": "exec_command", "shell": "exec_command", "bash": "exec_command"}
    for match in matches:
        emitted_name, body = match.group(1), match.group(2).strip()
        name = aliases.get(emitted_name.lower(), emitted_name)
        if name not in tools or not body or XML_PSEUDO_OPEN.search(body):
            return []
        arguments = None
        if body.startswith("{"):
            try:
                decoded = json.loads(body)
            except (ValueError, TypeError):
                return []
            if isinstance(decoded, dict):
                arguments = decoded
        if arguments is None and name == "exec_command":
            command = normalize_xml_command_body(body)
            if command:
                arguments = {"cmd": command}
        if not isinstance(arguments, dict):
            return []
        if name == "update_plan":
            arguments = normalize_legacy_plan(arguments)
        if not schema_valid(arguments, tools[name]):
            return []
        calls.append({
            "id": "call_repaired_" + uuid.uuid4().hex,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments, separators=(",", ":"))},
        })
    return calls


def parse_pseudo_tool_calls(content, payload):
    if not isinstance(content, str):
        return []
    xml_calls = parse_xml_tool_calls(content, payload)
    if xml_calls or XML_PSEUDO_OPEN.search(content):
        return xml_calls
    if not PSEUDO_CALL.search(content):
        return []
    tools = advertised_tools(payload)
    calls = []
    cursor = 0
    while True:
        match = PSEUDO_CALL.search(content, cursor)
        if not match:
            break
        source, cursor = balanced_call(content, match.start(1))
        if not source:
            return []
        parsed = literal_call(source)
        if not parsed:
            return []
        name, positional, arguments = parsed
        if name == "shell" and "exec_command" in tools:
            name = "exec_command"
        if name not in tools:
            return []
        if positional:
            if name == "exec_command" and len(positional) == 1 and isinstance(positional[0], str) and "cmd" not in arguments:
                arguments["cmd"] = positional[0]
            elif name == "write_stdin" and len(positional) <= 2:
                if len(positional) >= 1: arguments.setdefault("session_id", positional[0])
                if len(positional) == 2: arguments.setdefault("chars", positional[1])
            else:
                return []
        if name == "update_plan":
            arguments = normalize_legacy_plan(arguments)
        if not schema_valid(arguments, tools[name]):
            return []
        calls.append({
            "id": "call_repaired_" + uuid.uuid4().hex,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments, separators=(",", ":"))},
        })
        if len(calls) > 32:
            return []
    return calls


def repair_json_response(body, payload):
    try:
        envelope = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return body, 0
    repaired = 0
    for choice in envelope.get("choices", []) if isinstance(envelope, dict) else []:
        message = choice.get("message") if isinstance(choice, dict) else None
        if not isinstance(message, dict):
            continue
        if message.get("tool_calls"):
            repaired += sanitize_structured_tool_calls(message["tool_calls"], payload)
            continue
        calls = parse_pseudo_tool_calls(message.get("content"), payload)
        if calls:
            message["content"] = None
            message["tool_calls"] = calls
            choice["finish_reason"] = "tool_calls"
            repaired += len(calls)
    if not repaired:
        return body, 0
    return json.dumps(envelope, separators=(",", ":")).encode(), repaired


def parse_sse_content(body):
    content, structured, first = [], False, None
    for line in body.decode("utf-8", "replace").splitlines():
        if not line.startswith("data:"):
            continue
        value = line[5:].strip()
        if value == "[DONE]":
            continue
        try:
            event = json.loads(value)
        except ValueError:
            continue
        if first is None:
            first = event
        for choice in event.get("choices", []):
            delta = choice.get("delta") or {}
            if delta.get("tool_calls"):
                structured = True
            if isinstance(delta.get("content"), str):
                content.append(delta["content"])
    return "".join(content), structured, first


def protocol_fragment_only_response(body, content_type):
    """Recognize only a successful assistant body made entirely of protocol debris."""
    content = ""
    if "text/event-stream" in str(content_type or ""):
        content, structured, _ = parse_sse_content(body)
        if structured:
            return False
    else:
        try:
            envelope = json.loads(body)
        except (TypeError, ValueError, UnicodeDecodeError):
            return False
        parts = []
        for choice in envelope.get("choices", []) if isinstance(envelope, dict) else []:
            message = choice.get("message") if isinstance(choice, dict) else None
            if not isinstance(message, dict) or message.get("tool_calls"):
                return False
            if isinstance(message.get("content"), str):
                parts.append(message["content"])
        content = "".join(parts)
    value = str(content or "").strip()
    if not value or len(value) > 500:
        return False
    stripped = re.sub(
        r"</?(?:tool_call|function(?:=[A-Za-z0-9_.:-]+)?|assistant|analysis|commentary|final)>",
        "", value, flags=re.I,
    )
    return not stripped.strip()


def parse_sse_tool_calls(body):
    calls = {}
    for line in body.decode("utf-8", "replace").splitlines():
        if not line.startswith("data:"):
            continue
        value = line[5:].strip()
        if value == "[DONE]":
            continue
        try:
            event = json.loads(value)
        except ValueError:
            continue
        for choice in event.get("choices", []) if isinstance(event, dict) else []:
            delta = choice.get("delta") if isinstance(choice, dict) else None
            for fragment in delta.get("tool_calls", []) if isinstance(delta, dict) else []:
                if not isinstance(fragment, dict):
                    continue
                index = int(fragment.get("index", 0))
                call = calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                if isinstance(fragment.get("id"), str):
                    call["id"] += fragment["id"]
                function = fragment.get("function") if isinstance(fragment.get("function"), dict) else {}
                if isinstance(function.get("name"), str):
                    call["function"]["name"] += function["name"]
                if isinstance(function.get("arguments"), str):
                    call["function"]["arguments"] += function["arguments"]
    return [calls[index] for index in sorted(calls)]


def repair_sse_response(body, payload):
    content, structured, first = parse_sse_content(body)
    if structured:
        calls = parse_sse_tool_calls(body)
        repaired = sanitize_structured_tool_calls(calls, payload)
        if not repaired:
            return body, 0
        base = {key: value for key, value in (first or {}).items() if key not in {"choices", "usage"}}
        start = dict(base)
        start["choices"] = [{"index": 0, "delta": {"role": "assistant", "content": None, "tool_calls": [{"index": index, **call} for index, call in enumerate(calls)]}, "finish_reason": None}]
        finish = dict(base)
        finish["choices"] = [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]
        lines = ["data: " + json.dumps(start, separators=(",", ":")), "", "data: " + json.dumps(finish, separators=(",", ":")), "", "data: [DONE]", ""]
        return "\n".join(lines).encode(), repaired
    calls = parse_pseudo_tool_calls(content, payload)
    if not calls:
        return body, 0
    base = {key: value for key, value in (first or {}).items() if key not in {"choices", "usage"}}
    start = dict(base)
    start["choices"] = [{"index": 0, "delta": {"role": "assistant", "content": None, "tool_calls": [{"index": index, **call} for index, call in enumerate(calls)]}, "finish_reason": None}]
    finish = dict(base)
    finish["choices"] = [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]
    lines = ["data: " + json.dumps(start, separators=(",", ":")), "", "data: " + json.dumps(finish, separators=(",", ":")), "", "data: [DONE]", ""]
    return "\n".join(lines).encode(), len(calls)


def retry_delay(response, attempt, status=None):
    header = response.headers.get("Retry-After") if response else None
    try:
        return min(90.0, max(1.0, float(header)))
    except (TypeError, ValueError):
        if status == 429:
            return min(60.0, (2.0 * (1.8 ** attempt)) + random.uniform(0.25, 1.0))
        return min(15.0, (0.75 * (2 ** attempt)) + random.uniform(0.05, 0.35))


def extend_rate_limit_cooldown(delay, now_fn=time.monotonic):
    global RATE_LIMIT_UNTIL
    with RATE_LIMIT_LOCK:
        RATE_LIMIT_UNTIL = max(RATE_LIMIT_UNTIL, now_fn() + max(0.0, float(delay)))


def wait_for_rate_limit(deadline, now_fn=time.monotonic, sleep_fn=time.sleep, cancel_event=None):
    while True:
        raise_if_cancelled(cancel_event)
        with RATE_LIMIT_LOCK:
            delay = RATE_LIMIT_UNTIL - now_fn()
        if delay <= 0:
            return
        remaining = deadline - now_fn()
        if remaining <= 0:
            raise TimeoutError("NVIDIA request deadline exceeded during rate-limit cooldown")
        sleep_fn(min(delay, remaining, 0.5 if cancel_event is not None else remaining))


def remaining_deadline_seconds(deadline, now_fn=None):
    """Return time left in an absolute request budget or fail immediately."""
    now_fn = now_fn or time.monotonic
    remaining = deadline - now_fn()
    if remaining <= 0:
        raise TimeoutError("NVIDIA request deadline exceeded")
    return remaining


def _response_socket(response):
    """Best-effort access to urllib's live socket across Python implementations."""
    candidates = (
        ("fp", "raw", "_sock"),
        ("fp", "fp", "raw", "_sock"),
        ("fp", "_sock"),
        ("_sock",),
    )
    for path in candidates:
        value = response
        try:
            for name in path:
                value = getattr(value, name)
        except (AttributeError, TypeError):
            continue
        if hasattr(value, "settimeout"):
            return value
    return None


def arm_response_deadline(response, deadline, now_fn=None):
    """Bound the next blocking read by the request's remaining wall-clock budget."""
    now_fn = now_fn or time.monotonic
    remaining = remaining_deadline_seconds(deadline, now_fn=now_fn)
    connection = _response_socket(response)
    if connection is not None:
        connection.settimeout(max(0.05, remaining))
    return remaining


def read_response_with_deadline(response, limit, deadline, chunk_size=65536, on_chunk=None, cancel_event=None):
    """Read a bounded response without allowing a slow stream to reset the deadline."""
    chunks = []
    total = 0
    while total <= limit:
        raise_if_cancelled(cancel_event)
        arm_response_deadline(response, deadline)
        chunk = response.read(min(chunk_size, (limit + 1) - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if on_chunk is not None:
            on_chunk(total)
    remaining_deadline_seconds(deadline)
    return b"".join(chunks)


def stream_response_with_deadline(response, output, deadline, chunk_size=65536, on_chunk=None, cancel_event=None):
    """Forward streaming bytes while enforcing one absolute end-to-end deadline."""
    total = 0
    while True:
        raise_if_cancelled(cancel_event)
        arm_response_deadline(response, deadline)
        chunk = response.read(chunk_size)
        if not chunk:
            remaining_deadline_seconds(deadline)
            return
        output.write(chunk)
        output.flush()
        total += len(chunk)
        if on_chunk is not None:
            on_chunk(total)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def send_json(self, status, payload, headers=None):
        body = (json.dumps(payload, separators=(",", ":")) + "\n").encode()
        self.response_committed = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:5901")
        self.send_header("Vary", "Origin")
        for name, value in (headers or {}).items(): self.send_header(name, value)
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_OPTIONS(self):
        self.response_committed = True
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:5901")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/vault-health":
            try:
                key_from_vault()
                self.send_json(200, {"ok": True, "isolated": True, "provider": "NVIDIA", "model": MODEL})
            except Exception:
                self.send_json(503, {"ok": False, "isolated": True})
            return
        if parsed.path in {"/models", "/v1/models"}:
            self.send_json(200, model_catalog())
            return
        if parsed.path == "/completion-events":
            self.send_completion_events(parsed)
            return
        if parsed.path in {"/request-progress", "/v1/request-progress"}:
            self.send_json(200, request_progress_snapshot())
            return
        self.forward("GET")

    def send_completion_events(self, parsed):
        query = urllib.parse.parse_qs(parsed.query)
        try:
            after = max(0, int((query.get("after") or ["0"])[0]))
        except ValueError:
            self.send_json(400, {"ok": False, "error": "invalid completion cursor"})
            return
        events, latest = completion_events_after(after)
        self.send_json(200, {"ok": True, "events": events, "latestSequence": latest})

    def do_POST(self):
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/cancel-request":
            size = int(self.headers.get("Content-Length", "0") or "0")
            if size <= 0 or size > 4096:
                self.send_json(400, {"ok": False, "error": "invalid cancellation payload"})
                return
            try:
                payload = json.loads(self.rfile.read(size))
            except (UnicodeDecodeError, ValueError):
                self.send_json(400, {"ok": False, "error": "invalid cancellation payload"})
                return
            request_digest = str(payload.get("requestDigest") or "") if isinstance(payload, dict) else ""
            cancelled = cancel_request_digest(request_digest)
            self.send_json(200, {"ok": True, "cancelled": cancelled})
            return
        self.forward("POST")

    def forward(self, method):
        request_id = uuid.uuid4().hex
        started = time.monotonic()
        self.response_committed = False
        size = int(self.headers.get("Content-Length", "0") or "0")
        if size > MAX_REQUEST_BYTES:
            self.send_json(413, {"error": {"message": "request body exceeds isolated proxy limit"}})
            return
        body = self.rfile.read(size) if size else None
        payload, metadata = None, {"model": None, "requestedModel": None, "requestedEffort": None, "effectiveEffort": None, "toolCount": 0, "payloadRepairs": 0, "compactionPhase": "none", "messageCount": 0, "latestUserChars": 0, "latestUserDigest": ""}
        if body:
            try:
                payload = json.loads(body)
                payload, metadata = normalize_payload(payload)
                body = json.dumps(payload, separators=(",", ":")).encode()
            except (UnicodeDecodeError, ValueError):
                payload = None
        cancel_event = threading.Event()
        finished_event = threading.Event()
        request_digest = str(metadata.get("latestUserDigest") or "")
        register_request_cancellation(request_digest, cancel_event)
        monitor = threading.Thread(
            target=monitor_downstream,
            args=(self.connection, cancel_event, finished_event),
            daemon=True,
        )
        monitor.start()
        update_request_progress(
            request_id,
            started,
            "queued",
            model=metadata["model"] or MODEL,
            requestedEffort=metadata["requestedEffort"],
            effectiveEffort=metadata["effectiveEffort"],
        )
        acquired = False
        request_slots = (
            AUXILIARY_REQUEST_SLOTS
            if metadata.get("requestedModel") not in {None, "", MODEL}
            else REQUEST_SLOTS
        )
        try:
            queue_deadline = started + max(1, REQUEST_DEADLINE_SECONDS - 5)
            while not acquired:
                raise_if_cancelled(cancel_event)
                remaining = queue_deadline - time.monotonic()
                if remaining <= 0:
                    audit(requestId=request_id, method=method, status=503, failure="queue_timeout")
                    self.send_json(503, {"error": {"message": "NVIDIA is finishing queued sessions; this request can be resumed safely.", "type": "temporary_provider_error"}}, {"Retry-After": "5"})
                    return
                acquired = request_slots.acquire(timeout=min(0.25, remaining))
            try:
                self._forward_acquired(method, request_id, started, body, payload, metadata, cancel_event)
            except (BrokenPipeError, ConnectionResetError, ClientDisconnected):
                audit(requestId=request_id, method=method, status=499, failure="client_disconnected")
            except Exception as error:
                audit(
                    requestId=request_id,
                    method=method,
                    status=504,
                    failure=type(error).__name__,
                    durationMs=round((time.monotonic() - started) * 1000),
                )
                if not self.response_committed:
                    self.send_json(504, {
                        "error": {
                            "message": "NVIDIA connectivity was interrupted; the request can be retried safely.",
                            "type": "temporary_provider_error",
                        }
                    }, {"Retry-After": "1"})
        finally:
            finished_event.set()
            unregister_request_cancellation(request_digest, cancel_event)
            if acquired:
                request_slots.release()
            remove_request_progress(request_id)

    def _forward_acquired(self, method, request_id, started, body, payload, metadata, cancel_event):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path[3:] if parsed.path.startswith("/v1/") else ("" if parsed.path == "/v1" else parsed.path)
        target = UPSTREAM + path + (("?" + parsed.query) if parsed.query else "")
        raise_if_cancelled(cancel_event)
        update_request_progress(
            request_id,
            started,
            "preparing_request",
            model=metadata["model"] or MODEL,
            requestedEffort=metadata["requestedEffort"],
            effectiveEffort=metadata["effectiveEffort"],
        )
        headers = {"Authorization": "Bearer " + key_from_vault()}
        for name in ("Content-Type", "Accept", "User-Agent"):
            if self.headers.get(name): headers[name] = self.headers[name]
        response, response_body, attempts = None, None, 0
        deadline = started + REQUEST_DEADLINE_SECONDS
        for attempt in range(MAX_UPSTREAM_ATTEMPTS):
            update_request_progress(
                request_id,
                started,
                "waiting_for_first_response",
                attempt + 1,
                model=metadata["model"] or MODEL,
                requestedEffort=metadata["requestedEffort"],
                effectiveEffort=metadata["effectiveEffort"],
            )
            wait_for_rate_limit(deadline, cancel_event=cancel_event)
            raise_if_cancelled(cancel_event)
            remaining = remaining_deadline_seconds(deadline)
            attempts = attempt + 1
            response_body = None
            request = urllib.request.Request(target, data=body, headers=headers, method=method)
            try:
                response = urllib.request.urlopen(
                    request,
                    timeout=max(1.0, min(float(UPSTREAM_ATTEMPT_TIMEOUT_SECONDS), remaining)),
                )
                raise_if_cancelled(cancel_event)
            except urllib.error.HTTPError as error:
                response = error
            except (urllib.error.URLError, TimeoutError, OSError):
                if attempt + 1 < MAX_UPSTREAM_ATTEMPTS:
                    update_request_progress(request_id, started, "retrying_upstream", attempt + 1)
                    remaining = remaining_deadline_seconds(deadline)
                    time.sleep(min(remaining, 8.0, (0.5 * (2 ** attempt)) + random.uniform(0.05, 0.35)))
                    continue
                raise
            status = response.getcode()
            update_request_progress(request_id, started, "response_headers_received", attempts)
            if status == 400 and attempt + 1 < MAX_UPSTREAM_ATTEMPTS:
                response_body = read_response_with_deadline(response, MAX_BUFFERED_RESPONSE, deadline, cancel_event=cancel_event)
                response.close()
                if repair_tool_choice_validation(payload, response_body):
                    metadata["payloadRepairs"] += 1
                    body = json.dumps(payload, separators=(",", ":")).encode()
                    time.sleep(min(0.15, remaining_deadline_seconds(deadline)))
                    continue
            if status in RETRYABLE and attempt + 1 < MAX_UPSTREAM_ATTEMPTS:
                update_request_progress(request_id, started, "retrying_upstream", attempt + 1)
                response_body = read_response_with_deadline(response, MAX_BUFFERED_RESPONSE, deadline, cancel_event=cancel_event)
                response.close()
                delay = retry_delay(response, attempt, status)
                if status == 429:
                    extend_rate_limit_cooldown(delay)
                else:
                    time.sleep(min(delay, max(0.0, deadline - time.monotonic())))
                continue
            break
        status = response.getcode()
        content_type = response.headers.get("Content-Type", "application/octet-stream")
        should_buffer = metadata["toolCount"] > 0 or "text/event-stream" not in content_type
        repaired = 0
        if should_buffer:
            update_request_progress(request_id, started, "receiving_response", attempts)
            if response_body is None:
                response_body = read_response_with_deadline(
                    response,
                    MAX_BUFFERED_RESPONSE,
                    deadline,
                    on_chunk=lambda total: update_request_progress(
                        request_id,
                        started,
                        "receiving_response",
                        attempts,
                        bytesReceived=total,
                    ),
                    cancel_event=cancel_event,
                )
            response.close()
            if len(response_body) > MAX_BUFFERED_RESPONSE:
                raise RuntimeError("upstream response exceeds isolated proxy buffer limit")
            if status < 400 and payload:
                if "text/event-stream" in content_type:
                    response_body, repaired = repair_sse_response(response_body, payload)
                elif "json" in content_type:
                    response_body, repaired = repair_json_response(response_body, payload)
            if status < 400 and metadata["toolCount"] > 0 and protocol_fragment_only_response(response_body, content_type):
                status = 503
                content_type = "application/json"
                response_body = json.dumps({
                    "error": {
                        "message": "NVIDIA returned an incomplete tool-protocol fragment; the same turn will be continued safely.",
                        "type": "temporary_provider_error",
                    }
                }, separators=(",", ":")).encode()
                audit(requestId=request_id, status=503, failure="protocol_fragment_only")
            self.response_committed = True
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(response_body)))
            self.send_header("X-NVIDIA-Request-Id", request_id)
            self.send_header("X-NVIDIA-Requested-Effort", metadata["requestedEffort"] or "")
            self.send_header("X-NVIDIA-Effective-Effort", metadata["effectiveEffort"] or "")
            self.send_header("X-NVIDIA-Tool-Repairs", str(repaired))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(response_body)
        else:
            update_request_progress(request_id, started, "streaming_response", attempts)
            self.response_committed = True
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("X-NVIDIA-Request-Id", request_id)
            self.send_header("X-NVIDIA-Requested-Effort", metadata["requestedEffort"] or "")
            self.send_header("X-NVIDIA-Effective-Effort", metadata["effectiveEffort"] or "")
            self.send_header("Connection", "close")
            self.end_headers()
            stream_response_with_deadline(
                response,
                self.wfile,
                deadline,
                on_chunk=lambda total: update_request_progress(
                    request_id,
                    started,
                    "streaming_response",
                    attempts,
                    bytesReceived=total,
                ),
                cancel_event=cancel_event,
            )
            response.close()
        self.close_connection = True
        audit(
            requestId=request_id,
            method=method,
            upstream=urllib.parse.urlsplit(target).netloc,
            path=urllib.parse.urlsplit(target).path,
            model=metadata["model"],
            requestedModel=metadata["requestedModel"],
            requestedEffort=metadata["requestedEffort"],
            effectiveEffort=metadata["effectiveEffort"],
            toolCount=metadata["toolCount"],
            compactionPhase=metadata["compactionPhase"],
            messageCount=metadata["messageCount"],
            latestUserChars=metadata["latestUserChars"],
            latestUserDigest=metadata["latestUserDigest"],
            repairedToolCalls=repaired,
            payloadRepairs=metadata["payloadRepairs"],
            attempts=attempts,
            durationMs=round((time.monotonic() - started) * 1000),
            status=status,
        )


class Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Server(("127.0.0.1", PORT), Handler).serve_forever()
