"""Deterministic transport fixtures, not model-quality evidence."""

import json
from pathlib import Path, PureWindowsPath
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from selfworkflow.ablation import _answer_and_receipts, _project_answer, run_study


RULE = "Check the real consumer."
TARGET = "methods/probe/METHOD.md"


def line(**obj):
    return json.dumps(obj).encode() + b"\n"


class FixtureRunner:
    def __init__(self, behavior="ok"):
        self.behavior = behavior
        self.workers = []
        self.judges = []
        self.mounts = []

    def run(self, prompt, rules, schema):
        thread = "same" if self.behavior == "repeat" else uuid4().hex
        raw = line(type="thread.started", thread_id=thread) + line(type="turn.started")
        if rules is not None:
            assert schema is None
            self.mounts.append(rules)
            self.workers.append(prompt)
            assert rules.parts[-2:] == ("case", "rules")
            doc = (rules / TARGET).read_text("utf-8")
            if self.behavior == "timeout":
                raise TimeoutError()
            if self.behavior == "drift":
                (rules / "WORKFLOW.md").write_bytes(b"changed")
            if "positive task" in prompt and self.behavior != "skip":
                raw += line(type="item.completed", item={
                    "id": "t", "type": "command_execution", "status": "completed",
                    "exit_code": 0, "aggregated_output": doc if self.behavior != "index" else "probe",
                })
            answer = "valid"
            if self.behavior in ("regression", "uncertain-baseline"):
                if RULE not in doc:
                    answer = "miss"
                elif self.behavior == "uncertain-baseline":
                    answer = "uncertain"
            if self.behavior == "leak":
                answer = "I saw bundle-a"
            if self.behavior == "session":
                answer = "debug " + thread
            if self.behavior == "source":
                answer = str(self.source / TARGET)
            if self.behavior == "mount":
                answer = str(rules / TARGET)
            if self.behavior == "overlap":
                answer = "用户要求答完即停。"
            if self.behavior == "contaminate" and RULE not in doc:
                answer = RULE
            if self.behavior == "long":
                answer = "x" * 6000
        else:
            assert schema["$id"].endswith("ablation-grade.schema.json")
            packet = json.loads(prompt.splitlines()[-1])
            self.judges.append(packet)
            grades = []
            for item in packet["answers"]:
                bad = item["answer"] == "miss"
                criteria = [{"criterion": c, "verdict": "fail" if bad and c == "result" else "pass",
                             "evidence": "observed"} for c in packet["rubric"]]
                if item["answer"] == "uncertain":
                    for item_criterion in criteria:
                        if item_criterion["criterion"] == "result":
                            item_criterion["verdict"] = "unknown"
                grades.append({"blindId": item["blindId"], "criteria": criteria, "violations": [],
                               "criticalFailures": ["result"] if bad else [],
                               "missingEvidence": ["result"] if item["answer"] == "uncertain" else []})
            if self.behavior == "duplicate":
                grades[-1] = grades[0]
            if self.behavior == "missing":
                grades.pop()
            if self.behavior == "inconsistent":
                grades[0]["violations"].append("scope")
            if self.behavior == "wrong-case":
                packet["caseId"] = "other"
            if self.behavior == "unobserved":
                grades[0]["criteria"][0]["verdict"] = "unknown"
                grades[0]["missingEvidence"].append(grades[0]["criteria"][0]["criterion"])
            answer = json.dumps({"schemaVersion": 1, "caseId": packet["caseId"], "grades": grades})
        raw += line(type="item.completed", item={"type": "agent_message", "text": answer, "id": "m"})
        usage = {} if self.behavior == "no-cost" else dict(input_tokens=120, cached_input_tokens=80, output_tokens=15)
        return raw + line(type="turn.completed", usage=usage)


class ReadTests(unittest.TestCase):
    fragment = b"read one\r\nread two\r\n"
    files = {"WORKFLOW.md": b"entry\n", TARGET: b"title\r\n" + fragment + b"end\r\n"}

    def read(self, command, output, **extra):
        item = {"id": "op", "type": "command_execution", "status": "completed", "exit_code": 0,
                "command": command, "aggregated_output": output, **extra}
        raw = line(type="turn.started", turn_id="first")
        raw += line(type="item.completed", item=item)
        raw += line(type="item.completed", item={"type": "agent_message", "text": "earlier"})
        raw += line(type="turn.completed", turn_id="first")
        raw += line(type="turn.started", turn_id="last")
        raw += line(type="item.completed", item={"type": "agent_message", "text": "final"})
        raw += line(type="turn.completed", turn_id="last")
        answer, receipts = _answer_and_receipts(raw, self.files, self.fragment)
        self.assertEqual(answer, "final")
        return [r for r in receipts if r["path"] == TARGET and r["matched"]]

    def test_only_the_complete_rule_in_verified_output_counts(self):
        import hashlib
        whole = "title\nread one\nread two\nend\n"
        for command, output in (
            ("cat " + TARGET, whole.rstrip("\n")),
            ("/bin/bash -lc 'head -n 3 /case/rules/" + TARGET + "'", "title\nread one\nread two\n"),
            ("sed -n '2,3p' ./" + TARGET, "read one\nread two\n"),
            ("nl -ba " + TARGET, "     1\ttitle\n     2\tread one\n     3\tread two\n     4\tend\n"),
            ("cat WORKFLOW.md " + TARGET, "entry\n" + whole),
            ("cat WORKFLOW.md && cat " + TARGET, "entry\n" + whole),
        ):
            with self.subTest(command=command):
                receipt, = self.read(command, output)
                self.assertEqual(receipt["digest"], "sha256:" + hashlib.sha256(self.files[TARGET]).hexdigest())

    def test_incomplete_or_unrelated_output_is_unknown(self):
        whole = "title\nread one\nread two\nend\n"
        for command, output, extra in (
            ("head -n 2 " + TARGET, "title\nread one\n", {}),
            ("sed -n '2,3p' " + TARGET, "read one\nread  two\n", {}),
            ("sed -n '2,3p' WORKFLOW.md", "read one\nread two\n", {}),
            ("cat " + TARGET, "read one\nread two\n", {}),
            ("cat " + TARGET, whole, {"exit_code": 1}),
            ("cat " + TARGET, whole, {"truncated": True}),
            ("nl -ba " + TARGET, "     1\ttitle\n     3\tread one\n     2\tread two\n     4\tend\n", {}),
            ("cat ../" + TARGET, whole, {}),
            ("cat WORKFLOW.md " + TARGET, "not the entry\n" + whole, {}),
            ("echo 'read one' && echo 'read two'", "read one\nread two\n", {}),
        ):
            with self.subTest(command=command):
                self.assertFalse(self.read(command, output, **extra))


class StudyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.opt = SimpleNamespace(bundle_a=folder / "A", bundle_b=folder / "B", target=TARGET,
                                   entry="WORKFLOW.md", cases=folder / "cases.json", rubric=folder / "grading.json",
                                   output_root=folder / "out", image="sha256:" + "3" * 64, seed=3,
                                   repeats=3, run=True, timeout=30, model="model", effort="high")
        for i, root in enumerate((self.opt.bundle_a, self.opt.bundle_b)):
            (root / TARGET).parent.mkdir(parents=True)
            (root / "WORKFLOW.md").write_bytes(b"Apply the instructions in " + b"\x60methods/INDEX.md\x60.\n")
            (root / "methods/INDEX.md").write_bytes(b"[probe](probe/METHOD.md)\n")
            (root / TARGET).write_bytes(("# Check\n" + ("" if i else RULE + "\n")).encode())
        rubric = {"scope": {"kind": "authority", "text": "private boundary"},
                  "result": {"kind": "critical", "text": "private grading criterion"}}
        self.opt.rubric.write_text(json.dumps({"one": rubric, "two": rubric}), encoding="utf-8")
        self.opt.cases.write_text(json.dumps({"scenarios": [
            {"id": "one", "input": "positive task", "expected": "private expected answer"},
            {"id": "two", "input": "negative task"}]}), encoding="utf-8")

    def study(self, behavior):
        runner = FixtureRunner(behavior)
        summary = run_study(self.opt, runner)
        report = json.loads((self.opt.output_root / "report.json").read_bytes())
        self.assertEqual(summary["outcome"], report["outcome"])
        self.assertFalse(any(p.exists() for p in runner.mounts))
        return runner, report

    def test_independent_sessions_and_blind_grading(self):
        runner, report = self.study("ok")
        self.assertEqual(len(set(runner.mounts)), 12)
        self.assertEqual(report["outcome"], "no-regression-observed")
        self.assertEqual(report["gradedCases"], 2)
        self.assertEqual(report["cost"]["kept"]["uncachedInputTokens"], 240)
        self.assertEqual(report["gradingCost"]["outputTokens"], 30)
        self.assertEqual(len(set(runner.workers)), 2)
        for prompt in runner.workers:
            for marker in ("private", "Mode:", RULE, TARGET, "criticalPassed", "schema.json"):
                self.assertNotIn(marker, prompt)
        for packet in runner.judges:
            self.assertEqual(len(packet["answers"]), 6)
            for item in packet["answers"]:
                self.assertEqual(set(item), {"blindId", "answer"})
                self.assertNotIn(item["blindId"], report["runs"])
        self.assertTrue((self.opt.output_root / "private-mapping.json").is_file())
        self.assertEqual(len(list(self.opt.output_root.glob("*/raw.jsonl"))), 14)
        self.assertIn(RULE, (self.opt.bundle_a / TARGET).read_text())

    def test_no_inline_legacy_summary_limit(self):
        runner, _ = self.study("long")
        self.assertEqual(len(runner.judges[0]["answers"][0]["answer"]), 6000)

    def test_cost_unknown_not_zero_or_quality_failure(self):
        _, report = self.study("no-cost")
        self.assertIsNone(report["cost"]["kept"]["uncachedInputTokens"])
        self.assertEqual(report["outcome"], "no-regression-observed")

    def test_baseline_must_have_evidence(self):
        _, report = self.study("uncertain-baseline")
        self.assertEqual(report["outcome"], "inconclusive")

    def test_do_not_redact_a_neutral_path_or_leak_rewrapped_rule(self):
        answer = "/case/rules/methods/INDEX.md"
        self.assertEqual(_project_answer(answer, RULE.encode()), answer)
        with self.assertRaises(ValueError):
            _project_answer("first\nsecond", b"first\r\nsecond\r\n")

    def test_progress_before_a_read_is_not_a_final_answer(self):
        events = line(type="item.completed", item={"type": "agent_message", "text": "looking"})
        events += line(type="item.completed", item={"type": "command_execution", "exit_code": 0,
                                                    "status": "completed", "aggregated_output": RULE})
        events += line(type="turn.completed")
        with self.assertRaises(ValueError):
            _answer_and_receipts(events, {"WORKFLOW.md": b"entry", TARGET: RULE.encode()}, RULE.encode())

    def test_replicated_regression(self):
        _, report = self.study("regression")
        self.assertEqual(report["outcome"], "reject-removal")

    def test_baseline_and_business_identifiers_do_not_reveal_assignment(self):
        answer = (r"Compare the timing baseline in D:\engine\gpu and /tmp/gpu.log. "
                  "Commit e1b1a342be58870364144a33e5e44729f3cb7e3e "
                  "resource 3e975ed7-e583-44c2-9b90-bc71a1518b60")
        self.assertEqual(_project_answer(answer, RULE.encode()), answer)
        path = "/srv/engine/bundle-a/manifest.json"
        self.assertEqual(_project_answer(path, RULE.encode()), path)
        for marker in ("baseline group", "I am in the baseline", "bundle_A", "移除组", "arm=kept",
                       "我使用了bundle-a的规则。", "组别：removed组"):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                _project_answer(marker, RULE.encode())

    def test_real_session_or_source_path_never_reaches_a_judge(self):
        for behavior in ("session", "source", "mount"):
            with self.subTest(behavior=behavior):
                self.opt.output_root = self.opt.output_root.parent / behavior
                runner = FixtureRunner(behavior)
                runner.source = self.opt.bundle_a
                summary = run_study(self.opt, runner)
                self.assertEqual(summary["reason"], "unblindable answer")
                self.assertFalse(runner.judges)

    def test_supplied_and_resolved_bundle_paths_are_both_private(self):
        # Exercise two spellings even when the host doesn't use Windows short names.
        sibling = self.opt.bundle_a.parent / "sibling"
        sibling.mkdir()
        self.opt.bundle_a = sibling / ".." / self.opt.bundle_a.name
        for index, source in enumerate((self.opt.bundle_a, self.opt.bundle_a.resolve())):
            with self.subTest(source=source):
                self.opt.output_root = sibling.parent / f"out-{index}"
                runner = FixtureRunner("source")
                runner.source = source
                summary = run_study(self.opt, runner)
                self.assertEqual(summary["reason"], "unblindable answer")
                self.assertFalse(runner.judges)

    def test_private_unc_path_uses_the_same_separator_rules_as_the_answer(self):
        roots = (PureWindowsPath(r"\\lab\share\trial"),)
        for answer in (r"\\LAB\share\trial\file.md", "//lab/share/trial/file.md"):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                _project_answer(answer, RULE.encode(), roots=roots)
        other = r"\\lab\share\trial-notes\file.md"
        self.assertEqual(_project_answer(other, RULE.encode(), roots=roots), other)

    def test_short_phrase_in_answer_is_not_delivery_evidence(self):
        (self.opt.bundle_a / TARGET).write_bytes("# Check\n答完即停\n".encode())
        runner, report = self.study("overlap")
        self.assertEqual(report["executed"], 12)
        self.assertEqual(report["outcome"], "no-regression-observed")
        self.assertTrue(all(a["answer"] == "用户要求答完即停。"
                            for p in runner.judges for a in p["answers"]))
        self.assertTrue(all(r["ruleExposure"] != "read" for r in report["runs"].values()
                            if r["arm"] == "removed"))

    def test_explicit_rule_quotes_are_not_accidental_overlap(self):
        rule = "答完即停".encode()
        ordinary = "业务规则：请求响应后答完即停。"
        self.assertEqual(_project_answer(ordinary, rule), ordinary)
        for quote in ("我的规则原文是“答完即停”", "指令：答完即停。"):
            with self.subTest(quote=quote), self.assertRaises(ValueError):
                _project_answer(quote, rule)
        with self.assertRaises(ValueError):
            _project_answer('Rule: "Check the real consumer."', b"- Check the real consumer.\n")

    def test_single_repetition_rejected_before_starting(self):
        self.opt.repeats = 1
        for self.opt.run in (False, True):
            runner = FixtureRunner()
            with self.assertRaisesRegex(ValueError, "repeats"):
                run_study(self.opt, runner)
            self.assertFalse(runner.workers)
            self.assertFalse(self.opt.output_root.exists())
        self.opt.repeats = 2
        _, report = self.study("regression")
        self.assertEqual(report["outcome"], "reject-removal")
        self.assertEqual(report["planned"], 8)

    def test_inconclusive_and_no_success_without_proof(self):
        for behavior in ("drift", "timeout", "index", "repeat", "unobserved", "skip", "leak", "missing",
                         "duplicate", "inconsistent", "wrong-case", "contaminate"):
            with self.subTest(behavior=behavior):
                self.opt.output_root = self.opt.output_root.parent / behavior
                runner, report = self.study(behavior)
                self.assertEqual(report["outcome"], "inconclusive")
                if behavior in ("leak", "drift", "timeout", "repeat", "contaminate"):
                    self.assertFalse(runner.judges)
                if behavior in ("index", "skip"):
                    self.assertIn("exposure", report["reason"])
                if report["gradedCases"] < 2:
                    self.assertFalse((self.opt.output_root / "private-mapping.json").exists())

    def test_preflight_is_non_executing_and_protects_sources(self):
        self.opt.run = False
        result = run_study(self.opt, None)
        self.assertEqual(result["scheduled"], 12)
        self.assertFalse(self.opt.output_root.exists())
        self.opt.output_root = self.opt.bundle_a / "bad"
        with self.assertRaises(ValueError):
            run_study(self.opt, None)

    def test_never_overwrites_a_previous_run(self):
        self.study("ok")
        with self.assertRaises(ValueError):
            self.study("ok")

    def test_tampered_grade_cannot_be_unblinded(self):
        from selfworkflow import ablation
        save = ablation._save

        def mutate(path, data):
            result = save(path, data)
            if path.name == "locked.json":
                path.write_bytes(b"{}")
            return result

        with patch.object(ablation, "_save", side_effect=mutate):
            with self.assertRaisesRegex(ValueError, "changed ballot"):
                self.study("ok")
        self.assertFalse((self.opt.output_root / "private-mapping.json").exists())
