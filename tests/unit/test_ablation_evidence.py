"""Synthetic JSONL and controller receipts, independent of any installed CLI."""

import json
from pathlib import Path
import tempfile
import unittest

from selfworkflow.ablation_evidence import classify_read, completed_items, file_digest, summarize_events


def _events(*events):
    return b"\n".join(json.dumps(event).encode() for event in events)


def _completion(**fields):
    usage = {"input_tokens": 120, "cached_input_tokens": 80, "output_tokens": 15}
    return {"type": "turn.completed", "usage": usage, **fields}


def _item(kind, **fields):
    return {"type": "item.completed", "item": {"type": kind, **fields}}


class EventTests(unittest.TestCase):
    def test_single_unidentified_turn_still_has_usage(self):
        event = _completion()
        event["usage"]["reasoning_output_tokens"] = 9
        report = summarize_events(_events(event))
        self.assertEqual(report["inputTokens"], 120)
        self.assertEqual(report["cachedInputTokens"], 80)
        self.assertEqual(report["uncachedInputTokens"], 40)
        self.assertEqual(report["outputTokens"], 15)
        self.assertIsNone(report["threadId"])
        self.assertEqual(report["turnIds"], [])
        self.assertIsNone(report["toolCalls"])

    def test_observed_turn_with_no_tools_reports_zero(self):
        report = summarize_events(_events({"type": "turn.started"}, _completion()))
        self.assertEqual(report["toolCalls"], 0)

    def test_only_last_turn_answers_but_all_turns_supply_tools(self):
        read = _item("command_execution", id="read", aggregated_output="document")
        search = _item("web_search", id="search")
        final = _item("agent_message", id="m", text="final")
        first = _completion(turn_id="a", usage_scope="incremental")
        raw = _events(
            {"type": "turn.started", "turn_id": "a"},
            read, read, _item("agent_message", id="m", text="old"), first, first,
            {"type": "turn.started", "turn_id": "b"},
            search, final, _completion(turn_id="b", usage_scope="incremental"),
        )
        self.assertEqual(completed_items(raw), [read["item"], search["item"], final["item"]])
        report = summarize_events(raw)
        self.assertEqual(report["turnIds"], ["a", "b"])
        self.assertEqual(report["toolCalls"], 2)
        self.assertEqual(report["inputTokens"], 240)

    def test_explicit_anonymous_turns_do_not_invent_ids_or_usage_scope(self):
        start = {"type": "turn.started"}
        final = _item("agent_message", text="final")
        raw = _events(start, _item("agent_message", text="old"), _completion(),
                      start, final, _completion())
        self.assertEqual(completed_items(raw), [final["item"]])
        report = summarize_events(raw)
        self.assertTrue(report["turnCompleted"])
        self.assertEqual(report["turnIds"], [])
        self.assertIsNone(report["inputTokens"])
        self.assertEqual(report["toolCalls"], 0)

    def test_empty_last_turn_does_not_inherit_an_answer(self):
        raw = _events(_item("agent_message", text="old"), _completion(turn_id="a"),
                      {"type": "turn.started", "turn_id": "b"}, _completion(turn_id="b"))
        self.assertEqual(completed_items(raw), [])

    def test_lone_tool_update_cannot_prove_a_tool_free_judge(self):
        update = dict(_item("command_execution", id="op"), type="item.updated")
        raw = _events({"type": "turn.started"}, update, _completion(turn_id="a"),
                      {"type": "turn.started"}, _item("agent_message", text="verdict"),
                      _completion(turn_id="b"))
        self.assertIsNone(summarize_events(raw)["toolCalls"])

    def test_tool_evidence_cannot_fill_in_an_unobserved_or_pending_previous_turn(self):
        tool = _item("command_execution", id="op")
        for prefix in ([], [{"type": "turn.started"}, dict(tool, type="item.started")]):
            with self.subTest(prefix=prefix):
                raw = _events(*prefix, _completion(turn_id="a"),
                              {"type": "turn.started"}, tool, _completion(turn_id="b"))
                self.assertEqual(completed_items(raw), [tool["item"]])
                self.assertIsNone(summarize_events(raw)["toolCalls"])

    def test_items_outside_a_turn_and_incomplete_turns_are_rejected(self):
        start = {"type": "turn.started", "turn_id": "a"}
        other = dict(start, turn_id="b")
        message = _item("agent_message", text="old")
        first = _completion(turn_id="a")
        second = _completion(turn_id="b")
        for events in (
            [start, message, first, message],
            [start, message, first, dict(message, type="item.started")],
            [start, message, first, message, second],
            [start, message, first, other],
            [start, message, first, start],
            [start, other, message, first, second],
            [start, message, second],
            [start, dict(message, turn_id="b"), first],
            [start, {"type": "item.completed", "item": None}, first],
            [start, _item("agent_message", id="m", text="first"),
             _item("agent_message", id="m", text="conflict"), first],
            [message, _completion(), _completion()],
        ):
            with self.subTest(events=events):
                raw = _events(*events)
                report = summarize_events(raw)
                self.assertFalse(report["turnCompleted"])
                self.assertIsNone(report["inputTokens"])
                self.assertIsNone(report["toolCalls"])
                with self.assertRaises(ValueError):
                    completed_items(raw)

    def test_replayed_turn_and_tool_completion_are_counted_once(self):
        turn = _completion(turn_id="t1")
        item = {"type": "command_execution", "id": "op1", "status": "failed"}
        failed = {"type": "item.completed", "item": item}
        retry = {"type": "item.completed", "item": dict(item, id="op2", status="completed")}
        report = summarize_events(_events(
            {"type": "thread.started", "thread_id": "thread1"},
            {"type": "turn.started", "turn_id": "t1"},
            {"type": "turn.started", "turn_id": "t1"},
            {"type": "item.started", "item": item},
            failed, failed, retry, {"type": "item.completed", "item": {"type": "agent_message"}},
            turn, dict(turn, timestamp=1234),
        ))
        self.assertEqual(report["threadId"], "thread1")
        self.assertEqual(report["turnIds"], ["t1"])
        self.assertEqual(report["inputTokens"], 120)
        self.assertEqual(report["toolCalls"], 2)
        self.assertEqual([op["status"] for op in report["toolOperations"]], ["failed", "completed"])

    def test_distinct_turns_require_an_unambiguous_scope(self):
        second = {"input_tokens": 140, "cached_input_tokens": 90, "output_tokens": 16}
        for scope, total in (("incremental", 90), ("cumulative", 50), (None, None), ("other", None)):
            with self.subTest(scope=scope):
                report = summarize_events(_events(
                    _completion(turn_id="a", usage_scope=scope),
                    _completion(turn_id="b", usage_scope=scope, usage=second),
                ))
                self.assertEqual(report["uncachedInputTokens"], total)

    def test_cumulative_totals_cannot_decrease(self):
        second = {"input_tokens": 140, "cached_input_tokens": 110, "output_tokens": 1}
        report = summarize_events(_events(
            _completion(turn_id="a", usage_scope="cumulative"),
            _completion(turn_id="b", usage_scope="cumulative", usage=second),
        ))
        self.assertIsNone(report["uncachedInputTokens"])
        self.assertIsNone(report["outputTokens"])

    def test_missing_or_contradictory_counters_never_become_zero(self):
        for cached in (None, True, -1, 121, 80.0, "80"):
            with self.subTest(cached=cached):
                usage = {"input_tokens": 120}
                if cached is not None:
                    usage["cached_input_tokens"] = cached
                report = summarize_events(_events(_completion(usage=usage)))
                self.assertIsNone(report["cachedInputTokens"])
                self.assertIsNone(report["uncachedInputTokens"])
                self.assertIsNone(report["outputTokens"])
        report = summarize_events(_events(_completion(usage={"input_tokens": 0, "cached_input_tokens": 0})))
        self.assertEqual(report["uncachedInputTokens"], 0)

    def test_old_agent_missing_terminal_event_and_conflicts_are_unknown(self):
        samples = (
            b'{"type":"completed"}\n',
            _events({"type": "turn.started"}),
            _events(_completion(), {"type": "turn.failed"}),
            _events(_completion()) + b"\nnot-json",
            _events(_completion(turn_id="a"), _completion(turn_id="a", usage={})),
            _events({"type": "thread.started", "thread_id": "one"},
                    {"type": "thread.started", "thread_id": "two"}, _completion()),
        )
        for raw in samples:
            with self.subTest(raw=raw):
                report = summarize_events(raw)
                self.assertFalse(report["turnCompleted"])
                with self.assertRaises(ValueError):
                    completed_items(raw)
                for field in ("inputTokens", "cachedInputTokens", "uncachedInputTokens",
                              "outputTokens", "toolCalls"):
                    self.assertIsNone(report[field])

    def test_incomplete_missing_or_conflicting_operation_ids_are_unknown(self):
        item = {"type": "command_execution", "id": "one"}
        for items in (
            [{"type": "item.started", "item": item}],
            [{"type": "item.completed", "item": {"type": "web_search"}}],
            [{"type": "item.completed", "item": item},
             {"type": "item.completed", "item": dict(item, type="mcp_tool_call")}],
        ):
            with self.subTest(items=items):
                self.assertIsNone(summarize_events(_events(*items, _completion()))["toolCalls"])


class ReadEvidenceTests(unittest.TestCase):
    path = "methods/in-your-own-words/METHOD.md"
    digest = "sha256:" + "a" * 64
    receipt = {"kind": "delivered", "path": path, "digest": digest, "matched": True}

    def test_only_verified_delivery_of_the_fragment_counts(self):
        for other in (
            dict(self.receipt, kind="read_failed"),
            dict(self.receipt, kind="command"),
            dict(self.receipt, path="methods/INDEX.md"),
            dict(self.receipt, matched=False),
        ):
            with self.subTest(other=other):
                self.assertEqual(classify_read([other], self.path, self.digest, False), "unknown")
                self.assertEqual(classify_read([other], self.path, self.digest, True), "not_read")
        self.assertEqual(classify_read([self.receipt], self.path, self.digest, False), "read")
        self.assertEqual(classify_read([], self.path, self.digest, True), "not_read")

    def test_wrong_digest_malformed_receipt_or_noncanonical_target_cannot_prove_read(self):
        for invalid in (dict(self.receipt, digest="sha256:" + "b" * 64),
                        dict(self.receipt, path="../bad"), dict(self.receipt, matched=1)):
            self.assertEqual(classify_read([invalid], self.path, self.digest, True), "unknown")
        path = "../" + self.path
        self.assertEqual(classify_read([dict(self.receipt, path=path)], path, self.digest, True), "unknown")

    def test_worker_cannot_supply_delivery_receipts_in_jsonl(self):
        event = {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(self.receipt)}}
        report = summarize_events(_events(self.receipt, event, _completion()))
        self.assertNotIn("delivered", json.dumps(report))
        self.assertEqual(classify_read([], self.path, self.digest, False), "unknown")

    def test_file_digest_rejects_nonfiles(self):
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
            file_digest(Path(directory))
