import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
os.environ.setdefault("CODEX_HOME", str(PROJECT_ROOT / "runtime" / ".codex"))
SPEC = importlib.util.spec_from_file_location("nvidia_proxy", PROJECT_ROOT / "nvidia_isolated_proxy.py")
PROXY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROXY)


TOOLS = [
    {"type": "function", "function": {"name": "update_plan", "parameters": {"type": "object", "required": ["plan"], "properties": {"plan": {"type": "array"}}}}},
    {"type": "function", "function": {"name": "exec_command", "parameters": {"type": "object", "required": ["cmd"], "properties": {"cmd": {"type": "string"}}}}},
]


class ProxyHardeningTests(unittest.TestCase):
    def test_protocol_fragment_only_success_is_rejected_but_real_text_is_not(self):
        sse = b'data: {"choices":[{"delta":{"content":"</tool_call>"}}]}\n\ndata: [DONE]\n'
        body = json.dumps({"choices": [{"message": {"content": "</tool_call>"}}]}).encode()
        real = json.dumps({"choices": [{"message": {"content": "The task is verified complete."}}]}).encode()
        self.assertTrue(PROXY.protocol_fragment_only_response(sse, "text/event-stream"))
        self.assertTrue(PROXY.protocol_fragment_only_response(body, "application/json"))
        self.assertFalse(PROXY.protocol_fragment_only_response(real, "application/json"))

    def test_user_supplied_environment_key_is_supported_without_a_broker_file(self):
        original = os.environ.get("NVIDIA_API_KEY")
        try:
            os.environ["NVIDIA_API_KEY"] = "test-only-environment-key"
            self.assertEqual(PROXY.key_from_vault(), "test-only-environment-key")
        finally:
            if original is None:
                os.environ.pop("NVIDIA_API_KEY", None)
            else:
                os.environ["NVIDIA_API_KEY"] = original

    def test_all_gui_efforts_map_to_nemotron_controls(self):
        expected = {
            "none": (False, None, None), "minimal": (True, False, 256), "low": (True, False, 1024),
            "medium": (True, True, 4096), "high": (True, False, 8192), "xhigh": (True, False, 16384),
        }
        for effort, values in expected.items():
            with self.subTest(effort=effort):
                payload, metadata = PROXY.normalize_payload({"model": PROXY.MODEL, "reasoning_effort": effort, "tools": TOOLS})
                kwargs = payload["chat_template_kwargs"]
                self.assertEqual(kwargs["enable_thinking"], values[0])
                self.assertEqual(kwargs.get("medium_effort"), values[1])
                self.assertEqual(payload.get("reasoning_budget"), values[2])
                self.assertTrue(kwargs["force_nonempty_content"])
                self.assertEqual(metadata["effectiveEffort"], effort)
                self.assertEqual(metadata["requestedEffort"], effort)
                self.assertNotIn("reasoning_effort", payload)

    def test_extra_high_gui_label_is_forwarded_as_distinct_xhigh_budget(self):
        payload, metadata = PROXY.normalize_payload({"model": PROXY.MODEL, "reasoning_effort": "extra high"})
        self.assertEqual(metadata["effectiveEffort"], "xhigh")
        self.assertEqual(payload["reasoning_budget"], 16384)
        self.assertTrue(payload["chat_template_kwargs"]["enable_thinking"])

    def test_all_six_efforts_have_distinct_upstream_budgets_or_off(self):
        observed = []
        for effort in ("none", "minimal", "low", "medium", "high", "xhigh"):
            payload, metadata = PROXY.normalize_payload({"model": PROXY.MODEL, "reasoning_effort": effort})
            observed.append(payload.get("reasoning_budget", 0))
            self.assertEqual(metadata["effectiveEffort"], effort)
        self.assertEqual(observed, [0, 256, 1024, 4096, 8192, 16384])
        self.assertEqual(len(set(observed)), 6)

    def test_response_diagnostics_include_requested_and_effective_effort(self):
        source = (PROJECT_ROOT / "nvidia_isolated_proxy.py").read_text()
        self.assertEqual(source.count('self.send_header("X-NVIDIA-Requested-Effort"'), 2)
        self.assertEqual(source.count('self.send_header("X-NVIDIA-Effective-Effort"'), 2)
        self.assertIn('self.send_header("Access-Control-Allow-Origin", "http://127.0.0.1:5901")', source)
        self.assertIn("def do_OPTIONS(self):", source)

    def test_every_request_is_pinned_to_the_isolated_nvidia_model(self):
        payload, metadata = PROXY.normalize_payload({"model": "gpt-5.4-mini", "messages": []})
        self.assertEqual(payload["model"], PROXY.MODEL)
        self.assertEqual(metadata["model"], PROXY.MODEL)
        self.assertEqual(metadata["requestedModel"], "gpt-5.4-mini")
        self.assertGreaterEqual(metadata["payloadRepairs"], 1)

    def test_compaction_and_post_compaction_requests_are_classified_without_logging_text(self):
        summary, summary_metadata = PROXY.normalize_payload({
            "model": PROXY.MODEL,
            "messages": [{"role": "user", "content": "NVIDIA_INTERNAL_CONTEXT_CHECKPOINT\nSummarize."}],
        })
        continuation, continuation_metadata = PROXY.normalize_payload({
            "model": PROXY.MODEL,
            "messages": [{"role": "user", "content": "Another language model started to solve this problem and produced a summary."}],
        })
        self.assertEqual(summary_metadata["compactionPhase"], "summary")
        self.assertEqual(continuation_metadata["compactionPhase"], "continuation")
        self.assertEqual(summary["model"], PROXY.MODEL)
        self.assertEqual(continuation["model"], PROXY.MODEL)

    def test_context_continuity_audit_uses_only_length_and_digest(self):
        request = "Connect to my PC and continue the exact requested task."
        _, metadata = PROXY.normalize_payload({
            "model": PROXY.MODEL,
            "messages": [
                {"role": "system", "content": "system"},
                {"role": "user", "content": request},
            ],
        })
        self.assertEqual(metadata["messageCount"], 2)
        self.assertEqual(metadata["latestUserChars"], len(request))
        self.assertEqual(len(metadata["latestUserDigest"]), 16)
        self.assertNotIn(request, json.dumps(metadata))

    def test_real_update_plan_tool_injects_detailed_live_checklist_protocol_once(self):
        payload, metadata = PROXY.normalize_payload({
            "model": PROXY.MODEL,
            "messages": [
                {"role": "system", "content": "base system guidance"},
                {"role": "user", "content": "Complete a complex verified task."},
            ],
            "tools": TOOLS,
        })
        system = payload["messages"][0]["content"]
        self.assertTrue(metadata["planProtocolInjected"])
        self.assertIn(PROXY.PLAN_DISPLAY_PROTOCOL_MARKER, system)
        self.assertIn("call the real update_plan function before other task functions", system)
        self.assertIn("exactly one step in_progress", system)
        self.assertIn("at least every 120 seconds", system)

        second, second_metadata = PROXY.normalize_payload(payload)
        self.assertFalse(second_metadata["planProtocolInjected"])
        self.assertEqual(second["messages"][0]["content"].count(PROXY.PLAN_DISPLAY_PROTOCOL_MARKER), 1)

    def test_plan_protocol_is_not_injected_when_update_plan_is_unavailable(self):
        payload, metadata = PROXY.normalize_payload({
            "model": PROXY.MODEL,
            "messages": [{"role": "user", "content": "Answer a question."}],
            "tools": [TOOLS[1]],
        })
        self.assertFalse(metadata["planProtocolInjected"])
        self.assertNotIn(PROXY.PLAN_DISPLAY_PROTOCOL_MARKER, json.dumps(payload))

    def test_tool_choice_is_never_forwarded_without_valid_tools(self):
        payload, metadata = PROXY.normalize_payload({
            "model": PROXY.MODEL,
            "tool_choice": "required",
            "parallel_tool_calls": True,
            "tools": [],
            "chat_template_kwargs": {"force_nonempty_content": True},
        })
        self.assertNotIn("tools", payload)
        self.assertNotIn("tool_choice", payload)
        self.assertNotIn("parallel_tool_calls", payload)
        self.assertNotIn("force_nonempty_content", payload["chat_template_kwargs"])
        self.assertEqual(metadata["toolCount"], 0)
        self.assertGreaterEqual(metadata["payloadRepairs"], 3)

    def test_invalid_named_tool_choice_falls_back_to_auto(self):
        payload, metadata = PROXY.normalize_payload({
            "model": PROXY.MODEL,
            "tools": TOOLS,
            "tool_choice": {"type": "function", "function": {"name": "missing_tool"}},
        })
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual(metadata["toolCount"], len(TOOLS))
        self.assertEqual(metadata["payloadRepairs"], 1)

    def test_exact_upstream_tool_choice_validation_can_self_repair_once(self):
        payload = {"model": PROXY.MODEL, "tool_choice": "required"}
        body = b'{"error":{"message":"Validation: When using tool_choice, tools must be set"}}'
        self.assertTrue(PROXY.repair_tool_choice_validation(payload, body))
        self.assertNotIn("tool_choice", payload)
        self.assertFalse(PROXY.repair_tool_choice_validation(payload, body))

    def test_local_catalog_is_valid_and_contains_only_nvidia_default(self):
        catalog = PROXY.model_catalog()
        self.assertEqual(catalog["object"], "list")
        self.assertEqual([model["id"] for model in catalog["data"]], [PROXY.MODEL])
        self.assertTrue(catalog["data"][0]["supports_tools"])

    def test_parallel_payload_normalization_keeps_sessions_isolated(self):
        def normalize(index):
            has_tools = index % 2 == 0
            payload, metadata = PROXY.normalize_payload({
                "model": PROXY.MODEL,
                "tools": TOOLS if has_tools else [],
                "tool_choice": "required",
                "reasoning_effort": "high" if index % 3 else "medium",
            })
            return has_tools, payload, metadata

        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(normalize, range(256)))
        for has_tools, payload, metadata in results:
            self.assertEqual(metadata["toolCount"], len(TOOLS) if has_tools else 0)
            if has_tools:
                self.assertEqual(payload["tool_choice"], "required")
            else:
                self.assertNotIn("tool_choice", payload)
                self.assertNotIn("tools", payload)

    def test_proxy_has_bounded_deadline_and_structured_exception_recovery(self):
        source = (PROJECT_ROOT / "nvidia_isolated_proxy.py").read_text()
        self.assertIn("REQUEST_DEADLINE_SECONDS", source)
        self.assertIn("stream_response_with_deadline(", source)
        self.assertIn("read_response_with_deadline(", source)
        self.assertIn("UPSTREAM_ATTEMPT_TIMEOUT_SECONDS", source)
        self.assertIn('status=504', source)
        self.assertIn('"temporary_provider_error"', source)
        self.assertIn("request_queue_size = 128", source)

    def test_each_response_read_is_armed_with_the_absolute_remaining_budget(self):
        class FakeSocket:
            def __init__(self):
                self.timeouts = []

            def settimeout(self, value):
                self.timeouts.append(value)

        class FakeRaw:
            def __init__(self, connection):
                self._sock = connection

        class FakeFp:
            def __init__(self, connection):
                self.raw = FakeRaw(connection)

        class FakeResponse:
            def __init__(self, chunks):
                self.connection = FakeSocket()
                self.fp = FakeFp(self.connection)
                self.chunks = list(chunks)

            def read(self, _):
                return self.chunks.pop(0)

        response = FakeResponse([b"abc", b"def", b""])
        clock = iter([10.0, 10.5, 11.0, 11.5])
        with mock.patch.object(PROXY.time, "monotonic", side_effect=lambda: next(clock)):
            body = PROXY.read_response_with_deadline(response, 20, 15.0)
        self.assertEqual(body, b"abcdef")
        self.assertEqual(response.connection.timeouts, [5.0, 4.5, 4.0])

    def test_expired_absolute_budget_fails_before_another_blocking_read(self):
        response = mock.Mock()
        with self.assertRaisesRegex(TimeoutError, "deadline exceeded"):
            PROXY.arm_response_deadline(response, 20.0, now_fn=lambda: 20.0)
        response.read.assert_not_called()

    def test_strict_pseudo_calls_become_structured_tool_calls(self):
        content = 'Checking first.\nupdate_plan(plan=["Inspect", "Fix"], step=0)\nshell("ls -la")'
        calls = PROXY.parse_pseudo_tool_calls(content, {"tools": TOOLS})
        self.assertEqual([call["function"]["name"] for call in calls], ["update_plan", "exec_command"])
        plan = json.loads(calls[0]["function"]["arguments"])["plan"]
        self.assertEqual(plan[0]["status"], "in_progress")
        self.assertEqual(plan[1]["status"], "pending")

    def test_historical_multiline_call_print_regression_is_fully_structured(self):
        content = '''I'll inspect the workspace.
update_plan(
  plan=["Check workspace context", "Verify correction", "Finish"],
  step=0
)
update_plan(step=1, plan=["Check workspace context", "Verify correction", "Finish"])
shell("ls -la /tmp/example")
update_plan(step=2, plan=["Check workspace context", "Verify correction", "Finish"])
'''
        calls = PROXY.parse_pseudo_tool_calls(content, {"tools": TOOLS})
        self.assertEqual(
            [call["function"]["name"] for call in calls],
            ["update_plan", "update_plan", "exec_command", "update_plan"],
        )

    def test_invalid_or_unadvertised_calls_are_never_repaired(self):
        self.assertEqual(PROXY.parse_pseudo_tool_calls('shell(123)', {"tools": TOOLS}), [])
        self.assertEqual(PROXY.parse_pseudo_tool_calls('delete_everything("/")', {"tools": TOOLS}), [])
        self.assertEqual(PROXY.parse_pseudo_tool_calls('shell(open("secret"))', {"tools": TOOLS}), [])

    def test_json_and_sse_repair_hide_raw_syntax(self):
        content = 'shell("pwd")'
        body = json.dumps({"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}).encode()
        repaired, count = PROXY.repair_json_response(body, {"tools": TOOLS})
        envelope = json.loads(repaired)
        self.assertEqual(count, 1)
        self.assertIsNone(envelope["choices"][0]["message"]["content"])
        self.assertEqual(envelope["choices"][0]["finish_reason"], "tool_calls")
        sse = ('data: {"id":"one","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"shell(\\"pwd\\")"},"finish_reason":null}]}\n\ndata: [DONE]\n').encode()
        repaired_sse, sse_count = PROXY.repair_sse_response(sse, {"tools": TOOLS})
        self.assertEqual(sse_count, 1)
        self.assertIn(b'"tool_calls"', repaired_sse)
        self.assertNotIn(b'shell(', repaired_sse)

    def test_screenshot_xml_command_regression_becomes_exec_command(self):
        content = '''<function=command>
cat
/data/data/com.termux/files/home/.codex/vault/windows-gateway.json
</function>
</tool_call>'''
        calls = PROXY.parse_pseudo_tool_calls(content, {"tools": TOOLS})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["function"]["name"], "exec_command")
        self.assertEqual(
            json.loads(calls[0]["function"]["arguments"]),
            {"cmd": "cat /data/data/com.termux/files/home/.codex/vault/windows-gateway.json"},
        )

    def test_xml_command_is_repaired_in_json_and_split_sse_without_visible_markup(self):
        content = '<function=command>\npwd\n</function>\n</tool_call>'
        body = json.dumps({"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}).encode()
        repaired, count = PROXY.repair_json_response(body, {"tools": TOOLS})
        self.assertEqual(count, 1)
        self.assertNotIn(b'<function=', repaired)
        envelope = json.loads(repaired)
        self.assertIsNone(envelope["choices"][0]["message"]["content"])

        pieces = [content[:17], content[17:36], content[36:]]
        events = [
            "data: " + json.dumps({"id": "xml", "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]})
            for piece in pieces
        ]
        sse = ("\n\n".join(events) + "\n\ndata: [DONE]\n").encode()
        repaired_sse, sse_count = PROXY.repair_sse_response(sse, {"tools": TOOLS})
        self.assertEqual(sse_count, 1)
        self.assertIn(b'"tool_calls"', repaired_sse)
        self.assertNotIn(b'<function=', repaired_sse)
        self.assertNotIn(b'</tool_call>', repaired_sse)

    def test_xml_tool_repair_requires_an_advertised_schema_and_complete_tags(self):
        content = '<function=command>pwd</function></tool_call>'
        self.assertEqual(PROXY.parse_pseudo_tool_calls(content, {"tools": []}), [])
        self.assertEqual(PROXY.parse_pseudo_tool_calls('<function=command>pwd', {"tools": TOOLS}), [])
        invalid = '<function=exec_command>{"cmd":"pwd","unknown":true}</function>'
        strict = [{"type": "function", "function": {"name": "exec_command", "parameters": {
            "type": "object", "required": ["cmd"], "additionalProperties": False,
            "properties": {"cmd": {"type": "string"}},
        }}}]
        self.assertEqual(PROXY.parse_pseudo_tool_calls(invalid, {"tools": strict}), [])

    def test_structured_update_plan_drops_unadvertised_active_form(self):
        strict_tools = [{"type": "function", "function": {
            "name": "update_plan",
            "parameters": {
                "type": "object", "required": ["plan"], "additionalProperties": False,
                "properties": {"plan": {"type": "array", "items": {
                    "type": "object", "required": ["step", "status"], "additionalProperties": False,
                    "properties": {"step": {"type": "string"}, "status": {"type": "string"}},
                }}},
            },
        }}]
        arguments = {"plan": [{"step": "Inspect", "status": "in_progress", "activeForm": "Inspecting"}]}
        body = json.dumps({"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call-one", "type": "function",
            "function": {"name": "update_plan", "arguments": json.dumps(arguments)},
        }]}, "finish_reason": "tool_calls"}]}).encode()
        repaired, count = PROXY.repair_json_response(body, {"tools": strict_tools})
        call = json.loads(repaired)["choices"][0]["message"]["tool_calls"][0]
        cleaned = json.loads(call["function"]["arguments"])
        self.assertEqual(count, 1)
        self.assertEqual(cleaned, {"plan": [{"step": "Inspect", "status": "in_progress"}]})

    def test_split_sse_structured_arguments_are_sanitized(self):
        strict_tools = [{"type": "function", "function": {
            "name": "update_plan",
            "parameters": {"type": "object", "required": ["plan"], "additionalProperties": False,
                "properties": {"plan": {"type": "array", "items": {"type": "object",
                    "required": ["step", "status"], "additionalProperties": False,
                    "properties": {"step": {"type": "string"}, "status": {"type": "string"}}}}}},
        }}]
        chunks = [
            {"id": "one", "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "call-", "type": "function", "function": {"name": "update_", "arguments": '{"plan":[{"step":"Fix",'}}]}, "finish_reason": None}]},
            {"id": "one", "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "one", "function": {"name": "plan", "arguments": '"status":"in_progress","activeForm":"Fixing"}]}'}}]}, "finish_reason": None}]},
        ]
        body = ("\n\n".join("data: " + json.dumps(chunk) for chunk in chunks) + "\n\ndata: [DONE]\n").encode()
        repaired, count = PROXY.repair_sse_response(body, {"tools": strict_tools})
        calls = PROXY.parse_sse_tool_calls(repaired)
        self.assertEqual(count, 1)
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]), {"plan": [{"step": "Fix", "status": "in_progress"}]})

    def test_global_429_cooldown_is_shared_and_bounded(self):
        clock = {"now": 100.0}
        sleeps = []
        original = PROXY.RATE_LIMIT_UNTIL
        try:
            PROXY.RATE_LIMIT_UNTIL = 0.0
            PROXY.extend_rate_limit_cooldown(5.0, now_fn=lambda: clock["now"])

            def sleep_for(value):
                sleeps.append(value)
                clock["now"] += value

            PROXY.wait_for_rate_limit(110.0, now_fn=lambda: clock["now"], sleep_fn=sleep_for)
        finally:
            PROXY.RATE_LIMIT_UNTIL = original
        self.assertEqual(sum(sleeps), 5.0)
        self.assertGreater(PROXY.retry_delay(None, 3, 429), 5.0)
        self.assertLessEqual(PROXY.retry_delay(None, 30, 429), 61.0)

    def test_proxy_serializes_upstream_pressure_and_retries_429_sustainably(self):
        source = (PROJECT_ROOT / "nvidia_isolated_proxy.py").read_text()
        self.assertIn('NVIDIA_PROXY_CONCURRENCY", "2"', source)
        self.assertIn("MAX_UPSTREAM_ATTEMPTS", source)
        self.assertIn("extend_rate_limit_cooldown", source)
        self.assertIn("wait_for_rate_limit(deadline, cancel_event=cancel_event)", source)

    def test_proxy_audit_contract_excludes_sensitive_content(self):
        source = (PROJECT_ROOT / "nvidia_isolated_proxy.py").read_text()
        self.assertIn("requestedEffort=metadata", source)
        self.assertIn("requestedModel=metadata", source)
        self.assertIn("compactionPhase=metadata", source)
        self.assertIn("repairedToolCalls=repaired", source)
        self.assertIn("payloadRepairs=metadata", source)
        self.assertNotIn("prompt=", source)
        self.assertNotIn("messages=", source)

    def test_completion_feed_is_cursor_based_bounded_and_sanitized(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = pathlib.Path(temporary) / "events.jsonl"
            records = [
                {"sequence": 1, "turnId": "one", "outcome": "completed", "completedAt": 10},
                {"sequence": 2, "turnId": "two", "outcome": "stopped", "completedAt": 11},
            ]
            path.write_text("\n".join(json.dumps(item) for item in records) + "\n")
            events, latest = PROXY.completion_events_after(1, path)
        self.assertEqual(latest, 2)
        self.assertEqual(events, [{"sequence": 2, "turnId": "two", "outcome": "stopped", "completedAt": 11}])

    def test_request_progress_is_bounded_sanitized_and_removable(self):
        original = dict(PROXY.ACTIVE_REQUESTS)
        try:
            PROXY.ACTIVE_REQUESTS.clear()
            PROXY.update_request_progress(
                "abcdef1234567890",
                100.0,
                "waiting_for_first_response",
                2,
                model=PROXY.MODEL,
                requestedEffort="max",
                effectiveEffort="xhigh",
                bytesReceived=4096,
            )
            snapshot = PROXY.request_progress_snapshot(now_fn=lambda: 173.9)
            self.assertEqual(snapshot["activeCount"], 1)
            request = snapshot["requests"][0]
            self.assertEqual(request["requestId"], "abcdef123456")
            self.assertEqual(request["ageSeconds"], 73)
            self.assertEqual(request["signalAgeSeconds"], 0)
            self.assertEqual(request["phase"], "waiting_for_first_response")
            self.assertEqual(request["attempt"], 2)
            self.assertEqual(request["model"], PROXY.MODEL)
            self.assertEqual(request["requestedEffort"], "max")
            self.assertEqual(request["effectiveEffort"], "xhigh")
            self.assertEqual(request["bytesReceived"], 4096)
            self.assertIsInstance(request["startedAtEpochMs"], int)
            self.assertIsInstance(request["updatedAtEpochMs"], int)
            encoded = json.dumps(snapshot)
            self.assertNotIn("prompt", encoded)
            self.assertNotIn("messages", encoded)
            self.assertNotIn("credential", encoded)
            PROXY.remove_request_progress("abcdef1234567890")
            self.assertEqual(PROXY.request_progress_snapshot(now_fn=lambda: 174.0)["activeCount"], 0)
        finally:
            PROXY.ACTIVE_REQUESTS.clear()
            PROXY.ACTIVE_REQUESTS.update(original)

    def test_runtime_identity_recovers_effort_when_custom_wire_omits_it(self):
        payload = {
            "model": PROXY.MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": "provider: nvidia\nreasoning_effort: max\nmodel: " + PROXY.MODEL,
                },
                {"role": "user", "content": "Reply OK"},
            ],
        }
        normalized, metadata = PROXY.normalize_payload(payload)
        self.assertEqual(metadata["requestedEffort"], "max")
        self.assertEqual(metadata["effectiveEffort"], "xhigh")
        self.assertEqual(normalized["reasoning_budget"], 16384)

    def test_request_progress_endpoint_accepts_direct_and_v1_proxy_paths(self):
        source = (PROJECT_ROOT / "nvidia_isolated_proxy.py").read_text(encoding="utf-8")
        self.assertIn('{"/request-progress", "/v1/request-progress"}', source)

    def test_manual_stop_digest_cancels_only_matching_requests(self):
        original_events = dict(PROXY.REQUEST_CANCEL_EVENTS)
        original_cancelled = dict(PROXY.CANCELLED_REQUEST_DIGESTS)
        first = __import__('threading').Event()
        second = __import__('threading').Event()
        try:
            PROXY.REQUEST_CANCEL_EVENTS.clear()
            PROXY.CANCELLED_REQUEST_DIGESTS.clear()
            PROXY.register_request_cancellation("1111111111111111", first, now_fn=lambda: 10.0)
            PROXY.register_request_cancellation("2222222222222222", second, now_fn=lambda: 10.0)
            self.assertEqual(PROXY.cancel_request_digest("1111111111111111", now_fn=lambda: 11.0), 1)
            self.assertTrue(first.is_set())
            self.assertFalse(second.is_set())
        finally:
            PROXY.REQUEST_CANCEL_EVENTS.clear()
            PROXY.REQUEST_CANCEL_EVENTS.update(original_events)
            PROXY.CANCELLED_REQUEST_DIGESTS.clear()
            PROXY.CANCELLED_REQUEST_DIGESTS.update(original_cancelled)

    def test_pre_cancelled_queued_request_is_cancelled_when_registered(self):
        original_events = dict(PROXY.REQUEST_CANCEL_EVENTS)
        original_cancelled = dict(PROXY.CANCELLED_REQUEST_DIGESTS)
        event = __import__('threading').Event()
        try:
            PROXY.REQUEST_CANCEL_EVENTS.clear()
            PROXY.CANCELLED_REQUEST_DIGESTS.clear()
            self.assertEqual(PROXY.cancel_request_digest("aaaaaaaaaaaaaaaa", now_fn=lambda: 20.0), 0)
            PROXY.register_request_cancellation("aaaaaaaaaaaaaaaa", event, now_fn=lambda: 21.0)
            self.assertTrue(event.is_set())
        finally:
            PROXY.REQUEST_CANCEL_EVENTS.clear()
            PROXY.REQUEST_CANCEL_EVENTS.update(original_events)
            PROXY.CANCELLED_REQUEST_DIGESTS.clear()
            PROXY.CANCELLED_REQUEST_DIGESTS.update(original_cancelled)

    def test_repeated_prompt_cancellation_targets_only_newest_active_request(self):
        original_events = dict(PROXY.REQUEST_CANCEL_EVENTS)
        original_cancelled = dict(PROXY.CANCELLED_REQUEST_DIGESTS)
        older = __import__('threading').Event()
        newer = __import__('threading').Event()
        try:
            PROXY.REQUEST_CANCEL_EVENTS.clear()
            PROXY.CANCELLED_REQUEST_DIGESTS.clear()
            PROXY.register_request_cancellation("bbbbbbbbbbbbbbbb", older, now_fn=lambda: 30.0)
            PROXY.register_request_cancellation("bbbbbbbbbbbbbbbb", newer, now_fn=lambda: 31.0)
            self.assertEqual(PROXY.cancel_request_digest("bbbbbbbbbbbbbbbb", now_fn=lambda: 32.0), 1)
            self.assertFalse(older.is_set())
            self.assertTrue(newer.is_set())
        finally:
            PROXY.REQUEST_CANCEL_EVENTS.clear()
            PROXY.REQUEST_CANCEL_EVENTS.update(original_events)
            PROXY.CANCELLED_REQUEST_DIGESTS.clear()
            PROXY.CANCELLED_REQUEST_DIGESTS.update(original_cancelled)

    def test_internal_auxiliary_requests_have_a_separate_capacity_pool(self):
        source = (PROJECT_ROOT / "nvidia_isolated_proxy.py").read_text(encoding="utf-8")
        self.assertIn("AUXILIARY_REQUEST_SLOTS", source)
        self.assertIn('metadata.get("requestedModel") not in {None, "", MODEL}', source)
        self.assertIn('parsed.path == "/cancel-request"', source)


if __name__ == "__main__":
    unittest.main()
