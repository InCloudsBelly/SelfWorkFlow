"""Controller evidence. Event mappings are offline fixtures pending CLI calibration."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from selfworkflow.v3.hashing import canonical_relative_path


def file_digest(path: Path) -> str:
    """Hash an executable in chunks without the scenario/result size allowance."""
    if not path.is_file():
        raise ValueError("expected a regular file")
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def classify_read(receipts: list[dict], path: str, digest: str, complete: bool) -> str:
    """Use only controller delivery receipts, never tool requests or worker JSON."""
    try:
        canonical_relative_path(path)
    except ValueError:
        return "unknown"
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        return "unknown"
    for receipt in receipts:
        if not isinstance(receipt, dict):
            complete = False
            continue
        if receipt.get("kind") != "delivered":
            continue
        try:
            canonical_relative_path(receipt.get("path"))
        except ValueError:
            complete = False
            continue
        if receipt.get("path") != path:
            continue
        if receipt.get("digest") != digest or type(receipt.get("matched")) is not bool:
            complete = False
        elif receipt["matched"]:
            return "read"
    return "not_read" if complete is True else "unknown"


_TOKEN_KEYS = ("input_tokens", "cached_input_tokens", "output_tokens")
_TOOL_TYPES = {"command_execution", "mcp_tool_call", "file_change", "web_search", "collab_tool_call"}
_MESSAGE_TYPES = {"agent_message", "reasoning", "todo_list"}


def _identifier(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _token_totals(turns: list[dict]) -> dict:
    # A single turn has the same totals under both interpretations. Multi-turn
    # fixtures explicitly label their scope. Never infer it from rising numbers.
    scopes = [turn.get("usage_scope") for turn in turns]
    if not turns or any(scope != scopes[0] for scope in scopes):
        return {}
    scope = scopes[0]
    if scope not in ("incremental", "cumulative") and not (scope is None and len(turns) == 1):
        return {}
    usages = [turn.get("usage") for turn in turns]
    if not all(isinstance(usage, dict) for usage in usages):
        return {}
    totals = {}
    for key in _TOKEN_KEYS:
        values = [usage.get(key) for usage in usages]
        if any(type(value) is not int or value < 0 for value in values):
            continue
        if scope == "cumulative":
            if values == sorted(values):
                totals[key] = values[-1]
        else:
            totals[key] = sum(values)
    if "input_tokens" in totals and "cached_input_tokens" in totals:
        differences = [usage["input_tokens"] - usage["cached_input_tokens"] for usage in usages]
        if min(differences) < 0 or (scope == "cumulative" and differences != sorted(differences)):
            totals.pop("input_tokens")
            totals.pop("cached_input_tokens")
        else:
            totals["uncached"] = totals["input_tokens"] - totals["cached_input_tokens"]
    return totals


def _tool_summary(events: list[dict]) -> tuple[int | None, list[dict]]:
    operations = {}
    pending = set()
    known = True
    for event in events:
        if event["type"] not in ("item.started", "item.updated", "item.completed"):
            continue
        item = event.get("item")
        if not isinstance(item, dict) or not isinstance(item.get("type"), str):
            known = False
            continue
        if item["type"] in _MESSAGE_TYPES:
            continue
        key = _identifier(item.get("id"))
        if key is None or item["type"] not in _TOOL_TYPES:
            known = False
            continue
        if event["type"] != "item.completed":
            pending.add(key)
            continue
        operation = {"id": key, "type": item["type"], "status": _identifier(item.get("status"))}
        if operations.setdefault(key, operation) != operation:
            known = False
    count = len(operations) if known and pending.issubset(operations) else None
    return count, list(operations.values())


@dataclass
class _Turn:
    turn_id: str | None
    started: bool
    counters: dict
    events: list[dict]


def _turn_events(pending: list[dict], turn_id: str | None) -> list[dict] | None:
    """Check ownership before deduplicating completed items within a turn."""
    events = []
    completed = {}
    for event in pending:
        if "turn_id" in event and event["turn_id"] != turn_id:
            return None
        if event["type"] == "item.completed":
            item = event.get("item")
            if not isinstance(item, dict) or not _identifier(item.get("type")):
                return None
            key = _identifier(item.get("id"))
            if key in completed:
                if completed[key] != item:
                    return None
                continue
            if key is not None:
                completed[key] = item
        events.append(event)
    return events


def _completed_turns(events: list[dict]) -> list[_Turn]:
    """Group ordered item events. A broken boundary invalidates the whole run."""
    turns = []
    seen = {}
    started = False
    active_id = None
    pending = []
    for event in events:
        kind = event["type"]
        if kind not in ("turn.started", "turn.completed") and not kind.startswith("item."):
            continue
        key = _identifier(event.get("turn_id"))
        if key is None and "turn_id" in event:
            return []
        if kind == "turn.started":
            if started and key is not None and key == active_id:
                continue  # Replayed start of the open turn.
            if started or pending or key in seen:
                return []
            started, active_id = True, key
            continue
        if kind.startswith("item."):
            # Older single-turn fixtures may omit the first start. Once a turn
            # closes, no more items belong to the run until the next start.
            if turns and not started:
                return []
            pending.append(event)
            continue

        if active_id is not None and key != active_id:
            return []
        counters = {"usage": event.get("usage"), "usage_scope": event.get("usage_scope")}
        if key is not None and key in seen:
            if started or pending or seen[key] != counters:
                return []
            continue
        # Identified completion-only fixtures can report usage. Without an ID
        # or a new start, a second completion cannot establish a distinct turn.
        if turns and not started and (key is None or turns[-1].turn_id is None):
            return []
        turn_events = _turn_events(pending, key)
        if turn_events is None:
            return []
        if key is not None:
            seen[key] = counters
        turns.append(_Turn(key, started, counters, turn_events))
        started, active_id = False, None
        pending = []
    return [] if started or pending else turns


def _analyze_run(raw: bytes) -> tuple[dict, list[_Turn]]:
    events = []
    malformed = False
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            malformed = True
            continue
        if not isinstance(event, dict) or not _identifier(event.get("type")):
            malformed = True
            continue
        events.append(event)

    threads = {
        _identifier(event.get("thread_id")) for event in events
        if event["type"] == "thread.started" or "thread_id" in event
    }
    failed = any(event["type"] in ("turn.failed", "error") for event in events)
    turns = _completed_turns(events)
    complete = bool(turns) and not (malformed or failed or len(threads) > 1)
    totals = _token_totals([turn.counters for turn in turns]) if complete else {}
    # A later turn must not close a pending operation from an earlier turn.
    observed = True
    operations = []
    for turn in turns:
        count, group = _tool_summary(turn.events)
        if count is None or (count == 0 and not turn.started):
            observed = False
        operations.extend(group)
    if not turns:
        _, operations = _tool_summary(events)
    report = {
        "threadId": next(iter(threads)) if len(threads) == 1 else None,
        "turnIds": [turn.turn_id for turn in turns if turn.turn_id is not None],
        "turnCompleted": complete,
        "turnFailed": failed,
        "inputTokens": totals.get("input_tokens"),
        "cachedInputTokens": totals.get("cached_input_tokens"),
        "uncachedInputTokens": totals.get("uncached"),
        "outputTokens": totals.get("output_tokens"),
        "toolCalls": len(operations) if complete and observed else None,
        "toolOperations": operations,
    }
    return report, turns


def summarize_events(raw: bytes) -> dict:
    """Summarize a single JSONL run. None means unobserved or ambiguous."""
    return _analyze_run(raw)[0]


def completed_items(raw: bytes) -> list[dict]:
    """Preserve tool evidence across turns but only allow the last turn to answer."""
    report, turns = _analyze_run(raw)
    if not report["turnCompleted"]:
        raise ValueError("invalid or incomplete turn sequence")
    return [
        event["item"]
        for turn in turns
        for event in turn.events
        if event["type"] == "item.completed"
        and (turn is turns[-1] or event["item"]["type"] != "agent_message")
    ]
