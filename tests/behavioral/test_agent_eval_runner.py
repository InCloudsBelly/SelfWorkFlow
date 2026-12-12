import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from selfworkflow.agent_eval import AgentEvalError, _worker_scenario


ROOT = Path(__file__).resolve().parents[2]


class AgentEvalRunnerTests(unittest.TestCase):
    def _run(self, scenario_text, timeout=5, *, schema=None, response=None):
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            scenario = temporary_root / "scenario.yaml"
            scenario.write_bytes(scenario_text.encode("utf-8"))
            schema_path = ROOT / "schemas/agent-eval-result.schema.json"
            if schema is not None:
                schema_path = temporary_root / "schema.json"
                schema_path.write_text(json.dumps(schema), encoding="utf-8")
            agent = ROOT / "tests/fixtures/agent-eval/fake-agent.py"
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
                    "--agent-command",
                    str(agent),
                    "--scenario",
                    str(scenario),
                    "--schema",
                    str(schema_path),
                    "--output-root",
                    str(output),
                    "--timeout-seconds",
                    str(timeout),
                    "--model",
                    "gpt-5.6-sol",
                    "--reasoning-effort",
                    "xhigh",
                    "--mode",
                    "baseline",
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            evidence = None
            if result.returncode == 0:
                evidence = json.loads(Path(result.stdout.strip()).read_text(encoding="utf-8"))
            return result, evidence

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
