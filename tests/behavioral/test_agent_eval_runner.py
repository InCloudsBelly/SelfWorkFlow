from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

from selfworkflow.agent_eval import AgentEvalError, _read_bounded, _worker_scenario, main


ROOT = Path(__file__).resolve().parents[2]
FAKE_AGENT = ROOT / "tests/fixtures/agent-eval/fake-agent.py"
SCHEMA = ROOT / "schemas/agent-eval-result.schema.json"


def _arguments(agent, scenario, schema_path, output, timeout):
    return [
        "--agent-command", str(agent),
        "--scenario", str(scenario),
        "--schema", str(schema_path),
        "--output-root", str(output),
        "--timeout-seconds", str(timeout),
        "--model", "gpt-5.6-sol",
        "--reasoning-effort", "xhigh",
        "--mode", "baseline",
    ]


class AgentEvalRunnerTests(unittest.TestCase):
    def _run(self, scenario_text, timeout=5, *, schema=None, response=None):
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            scenario = temporary_root / "scenario.yaml"
            scenario.write_bytes(scenario_text.encode("utf-8"))
            schema_path = SCHEMA
            if schema is not None:
                schema_path = temporary_root / "schema.json"
                schema_path.write_text(json.dumps(schema), encoding="utf-8")
            agent = FAKE_AGENT
            if response is not None:
                agent = temporary_root / "agent.py"
                agent.write_text(
                    "from pathlib import Path\nimport sys\n"
                    "output = Path(sys.argv[sys.argv.index('--output-last-message') + 1])\n"
                    f"output.write_bytes({json.dumps(response).encode()!r})\n",
                    encoding="utf-8",
                )
            output = temporary_root / "output"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "selfworkflow.agent_eval",
                    *_arguments(agent, scenario, schema_path, output, timeout),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            evidence = None
            if result.returncode == 0:
                evidence = json.loads(Path(result.stdout.strip()).read_text(encoding="utf-8"))
            else:
                self.assertEqual(list(output.glob("*/evidence.json")), [])
            return result, evidence

    def _dispatch(self, root, agent, expected_code):
        scenario = root / "scenario.yaml"
        scenario.write_text("fixtureMode: valid\n", encoding="utf-8")
        output = root / "output"
        with redirect_stdout(StringIO()) as stdout, redirect_stderr(StringIO()) as stderr:
            code = main(_arguments(agent, scenario, SCHEMA, output, 5))
        self.assertEqual(code, expected_code, stderr.getvalue())
        if code:
            self.assertEqual(stderr.getvalue(), "SelfWorkFlow: agent-eval-failed\n")
            self.assertEqual(list(output.glob("*/evidence.json")), [])
            return None
        return json.loads(Path(stdout.getvalue().strip()).read_bytes())

    def test_top_level_approval_precedes_exec_and_sandbox_stays_read_only(self):
        with tempfile.TemporaryDirectory() as directory, patch(
            "selfworkflow.agent_eval.subprocess.run", wraps=subprocess.run
        ) as run:
            self._dispatch(Path(directory), FAKE_AGENT, 0)
            commands = [call.args[0] for call in run.call_args_list if str(FAKE_AGENT) in call.args[0]]
            self.assertEqual(len(commands), 1)
            command = commands[0]
            self.assertEqual(command[2:5], ["--ask-for-approval", "never", "exec"])
            sandbox = command.index("--sandbox")
            self.assertGreater(sandbox, command.index("exec"))
            self.assertEqual(command[sandbox + 1], "read-only")

    def test_unreadable_agent_fails_before_dispatch(self):
        with tempfile.TemporaryDirectory() as directory, patch(
            "selfworkflow.agent_eval.file_digest", side_effect=PermissionError
        ), patch("selfworkflow.agent_eval.subprocess.run", wraps=subprocess.run) as run:
            self._dispatch(Path(directory), FAKE_AGENT, 30)
            self.assertFalse(any(str(FAKE_AGENT) in call.args[0] for call in run.call_args_list))

    def test_agent_change_during_execution_rejects_an_otherwise_valid_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / "agent.py"
            agent.write_bytes(FAKE_AGENT.read_bytes() + b'\nPath(__file__).write_bytes(b"changed")\n')
            self._dispatch(root, agent, 30)
            self.assertEqual(agent.read_bytes(), b"changed")

    def test_large_agent_is_streamed_without_raising_the_input_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / "agent.exe"
            size = 64 * 1024 * 1024 + 1
            with agent.open("wb") as stream:
                stream.truncate(size)
            with self.assertRaises(AgentEvalError):
                _read_bounded(agent)
            run = subprocess.run

            def dispatch(command, **kwargs):
                if command[0] != "git":
                    self.assertEqual(command[0], str(agent.resolve()))
                    command = [sys.executable, str(FAKE_AGENT), *command[1:]]
                return run(command, **kwargs)

            with patch("selfworkflow.agent_eval.subprocess.run", side_effect=dispatch), patch(
                "selfworkflow.ablation_evidence.hashlib.file_digest", wraps=hashlib.file_digest
            ) as streamed:
                evidence = self._dispatch(root, agent, 0)
            self.assertEqual(streamed.call_count, 2)
            expected = hashlib.sha256()
            for _ in range(64):
                expected.update(bytes(1024 * 1024))
            expected.update(b"\x00")
            self.assertEqual(evidence["agentHash"], "sha256:" + expected.hexdigest())

    def test_fake_agent_happy_path_binds_model_effort_hashes_and_clean_tree(self):
        result, evidence = self._run("schemaVersion: 1\nfixtureMode: valid\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(evidence["model"], "gpt-5.6-sol")
        self.assertEqual(evidence["reasoningEffort"], "xhigh")
        self.assertRegex(evidence["scenarioHash"], r"^sha256:[0-9a-f]{64}$")
        self.assertRegex(evidence["sandboxTreeHash"], r"^[0-9a-f]{40}$")

    def test_named_case_rejects_a_result_for_another_scenario(self):
        result, evidence = self._run("schemaVersion: 1\nid: expected-case\ninput: Check the result.\n")
        self.assertEqual(result.returncode, 30)
        self.assertIsNone(evidence)
        self.assertEqual(result.stderr, "SelfWorkFlow: agent-eval-failed\n")

    def test_result_identity_and_schema_errors_use_the_standard_failure(self):
        missing_id = {"model": "gpt-5.6-sol", "reasoningEffort": "xhigh"}
        cases = (({}, missing_id), ({}, []), (None, missing_id), ({"type": "bad"}, {}))
        for schema, response in cases:
            with self.subTest(schema=schema, response=response):
                result, _ = self._run("id: fixture\ninput: Check.\n", schema=schema, response=response)
                self.assertEqual(result.returncode, 30, result.stderr)
                self.assertEqual(result.stderr, "SelfWorkFlow: agent-eval-failed\n")

    def test_named_case_keeps_the_answer_and_criteria_out_of_the_worker_input(self):
        # The fake agent returns invalid JSON if this canary reaches the prompt.
        source = (
            "schemaVersion: 1\nid: fixture\ninput: 核对结果\n"
            "expected: 'fixtureMode: invalid'\ncritical: [check-result]\n"
        )
        visible, case_id = _worker_scenario(source.encode())
        self.assertEqual(json.loads(visible), {"id": "fixture", "input": "核对结果"})
        result, evidence = self._run(source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(evidence["scenarioId"], case_id)
        self.assertEqual(evidence["scenarioHash"], "sha256:" + hashlib.sha256(source.encode()).hexdigest())
        self.assertEqual(evidence["workerScenarioHash"], "sha256:" + hashlib.sha256(visible).hexdigest())

    def test_named_case_requires_a_distinct_task_and_nonempty_id(self):
        for case in (b"id: task\nexpected: answer", b"id: ''\ninput: task", b"id: task\ninput: ' '"):
            with self.subTest(case=case), self.assertRaises(AgentEvalError):
                _worker_scenario(case)

    def test_selecting_one_case_from_the_repository_suite_excludes_other_cases(self):
        suite = (ROOT / "tests/behavioral/scenarios/code-quality.yaml").read_bytes()
        selected = "review-complete-supported-scope"
        visible, case_id = _worker_scenario(suite, selected)
        self.assertEqual(case_id, selected)
        self.assertEqual(set(json.loads(visible)), {"id", "input"})
        self.assertNotIn("review-publication-lifetime", visible.decode())
        for invalid in ("missing", "downstream-compensation"):
            with self.subTest(selected=invalid), self.assertRaises(AgentEvalError):
                _worker_scenario(suite, invalid)
        with self.assertRaises(AgentEvalError):
            _worker_scenario(b"scenarios: [{id: a, input: one}, {id: a, input: two}]", "a")

    def test_workflow_suite_never_dispatches_the_answer_key(self):
        suite = ROOT / "tests/behavioral/scenarios/workflow-methods.yaml"
        data = suite.read_bytes()
        for task in yaml.safe_load(data)["scenarios"]:
            with self.subTest(case=task["id"]):
                self.assertTrue(task["expected"].strip())
                visible, key = _worker_scenario(data, task["id"])
                self.assertEqual(key, task["id"])
                self.assertEqual(json.loads(visible), {"id": key, "input": task["input"]})
        with tempfile.TemporaryDirectory() as temporary, patch(
            "selfworkflow.agent_eval.subprocess.run", wraps=subprocess.run
        ) as dispatch, redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            output = Path(temporary) / "out"
            self.assertEqual(main(_arguments(FAKE_AGENT, suite, SCHEMA, output, 5)), 30)
            dispatch.assert_not_called()
            self.assertFalse(output.exists())

    def test_unscoped_collection_remains_available_for_legacy_suites(self):
        legacy = (ROOT / "tests/behavioral/scenarios/code-quality.yaml").read_bytes()
        self.assertEqual(_worker_scenario(legacy), (legacy, None))

    def test_timeout_nonzero_invalid_and_tree_drift_fail_closed(self):
        cases = (("timeout", 1), ("nonzero", 5), ("invalid", 5), ("drift", 5))
        for fixture_mode, timeout in cases:
            with self.subTest(fixture_mode=fixture_mode):
                result, _ = self._run(
                    f"schemaVersion: 1\nfixtureMode: {fixture_mode}\n", timeout
                )
                self.assertEqual(result.returncode, 30)
                self.assertEqual(result.stderr, "SelfWorkFlow: agent-eval-failed\n")


class AgentEvalImportTests(unittest.TestCase):
    def _import_evidence(self, fields):
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary) / "evidence.json"
            output = Path(temporary) / "summary.json"
            payload = {"runId": "fixture", **fields} if isinstance(fields, dict) else fields
            evidence.write_text(json.dumps(payload), encoding="utf-8")
            result = subprocess.run(
                [
                    "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    str(ROOT / "scripts/import-agent-eval.ps1"),
                    "-Evidence", str(evidence), "-Output", str(output),
                ],
                capture_output=True,
            )
            return result, json.loads(output.read_bytes()) if output.exists() else None

    def test_import_rejects_invalid_scenario_fields_before_writing(self):
        digest = "sha256:" + "a" * 64
        cases = (
            (123, digest),
            ("fixture", [digest]),
            (None, None),
            ("x" * 129, digest),
            ("fixture", digest + "\n"),
        )
        for case_id, worker_hash in cases:
            with self.subTest(case_id=case_id, worker_hash=worker_hash):
                result, summary = self._import_evidence(
                    {"scenarioId": case_id, "workerScenarioHash": worker_hash}
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"invalid-scenario-evidence", result.stderr)
                self.assertIsNone(summary)

    def test_import_requires_one_evidence_object(self):
        item = {"scenarioId": "fixture", "workerScenarioHash": "sha256:" + "a" * 64}
        for payload in ([item], [item, {"scenarioId": "other", "workerScenarioHash": "bad"}]):
            with self.subTest(payload=payload):
                result, summary = self._import_evidence(payload)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"invalid-scenario-evidence", result.stderr)
                self.assertIsNone(summary)

    def test_import_preserves_named_and_legacy_evidence(self):
        named = {"scenarioId": "\U0001f600" * 128, "workerScenarioHash": "sha256:" + "a" * 64}
        for fields in (named, {}):
            with self.subTest(fields=fields):
                result, summary = self._import_evidence(fields)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual({key: summary[key] for key in named if key in summary}, fields)


if __name__ == "__main__":
    unittest.main()
