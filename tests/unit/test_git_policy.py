import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


def _git(root, *args, input_bytes=None):
    return subprocess.run(["git", *args], cwd=root, input=input_bytes, capture_output=True, check=True)


def _init(root):
    _git(root, "init", "-q")
    (root / "README.md").write_text("fixture\n", encoding="utf-8")
    _git(root, "add", "README.md")
    _git(root, "-c", "user.name=Tests", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "base")


class GitPolicyTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[2]

    def test_forbidden_runtime_sensitive_database_and_size_rules(self):
        from selfworkflow.git_policy import check_repository

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            _init(root)
            files = {
                ".env.example": b"TOKEN=redacted\n",
                ".env.local": b"TOKEN=not-a-real-secret\n",
                "runtime/cache.txt": b"generated\n",
                "data/state.sqlite": b"SQLite format 3\x00",
                "large.bin": b"x" * (1024 * 1024 + 1),
            }
            for relative, content in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            _git(root, "add", "-f", *files)
            report = check_repository(root, self.ROOT / "workflow/git-policy.yaml")
            by_path = {(item["path"], item["code"]) for item in report["findings"]}
            self.assertNotIn((".env.example", "sensitive-path"), by_path)
            self.assertIn((".env.local", "sensitive-path"), by_path)
            self.assertIn(("runtime/cache.txt", "runtime-root"), by_path)
            self.assertIn(("data/state.sqlite", "database-file"), by_path)
            self.assertIn(("large.bin", "large-file-warning"), by_path)
            self.assertEqual(report["status"], "failed")

    def test_secret_binary_symlink_submodule_and_redaction(self):
        from selfworkflow.git_policy import check_repository

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            _init(root)
            secret_marker = b"-----BEGIN " + b"PRIVATE KEY-----\n"
            (root / "secret.txt").write_bytes(secret_marker)
            (root / "binary.dat").write_bytes(b"a\x00b")
            _git(root, "add", "secret.txt", "binary.dat")
            link_blob = _git(root, "hash-object", "-w", "--stdin", input_bytes=b"README.md").stdout.decode().strip()
            _git(root, "update-index", "--add", "--cacheinfo", f"120000,{link_blob},link")
            head = _git(root, "rev-parse", "HEAD").stdout.decode().strip()
            _git(root, "update-index", "--add", "--cacheinfo", f"160000,{head},vendor")
            report = check_repository(root, self.ROOT / "workflow/git-policy.yaml")
            codes = {item["code"] for item in report["findings"]}
            self.assertTrue({"known-secret-pattern", "binary-file", "symlink", "submodule"} <= codes)
            rendered = json.dumps(report)
            self.assertNotIn("BEGIN PRIVATE KEY", rendered)

    def test_document_url_is_not_a_secret_and_cannot_mask_other_matches(self):
        from selfworkflow.git_policy import check_repository

        url = (b"https://learn.microsoft.com/en-us/dotnet/standard/parallel-programming/"
               b"task-" b"based-asynchronous-programming")
        key = b"sk-" + b"x" * 24
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            _init(root)
            for name in ("old/winui.csv", "new/wpf.csv"):
                path = root / name
                path.parent.mkdir()
                path.write_bytes(b"link," + url + b",docs\n")
            _git(root, "add", "old", "new")
            policy = self.ROOT / "workflow/git-policy.yaml"
            self.assertEqual(check_repository(root, policy)["status"], "passed")

            samples = {
                "bare": key, "quoted": b'"' + key + b'"', "assigned": b"key=" + key,
                "letter": b"a" + key, "digit": b"2" + key, "underscore": b"_" + key,
                "other-site": url.replace(b"learn.microsoft.com", b"example.org"),
                "longer": url + b"-extra", "query": url + b"?key=" + key,
                "before": key + b"," + url, "after": url + b"," + key,
            }
            for name, data in samples.items():
                (root / name).write_bytes(data)
            _git(root, "add", *samples)
            report = check_repository(root, policy)
            self.assertEqual(report["status"], "failed")
            self.assertCountEqual(
                [(f["path"], f["code"], f["severity"]) for f in report["findings"]],
                [(name, "known-secret-pattern", "failure") for name in samples],
            )
            self.assertNotIn(key.decode(), json.dumps(report))

    def test_repeated_blob_is_inspected_once_but_reported_at_every_path(self):
        from selfworkflow import git_policy

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            _init(root)
            for name in ("first", "second"):
                (root / name).write_bytes(b"sk-" + b"x" * 24)
            _git(root, "add", "first", "second")
            with patch.object(git_policy, "_run", wraps=git_policy._run) as run:
                report = git_policy.check_repository(root, self.ROOT / "workflow/git-policy.yaml")
            findings = report["findings"]
            self.assertEqual([(f["path"], f["scope"]) for f in findings],
                             [("first", "staged"), ("second", "staged")])
            reads = [call.args[2] for call in run.call_args_list
                     if call.args[1] == "cat-file" and call.args[3] == findings[0]["objectHash"]]
            self.assertCountEqual(reads, ["-s", "blob"])

    def test_over_limit_blob_fails_and_hash_bound_allowlist_can_exempt_it(self):
        from selfworkflow.git_policy import check_repository, load_git_policy

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            _init(root)
            huge = root / "approved-model.bin"
            huge.write_bytes(b"z" * (5 * 1024 * 1024 + 1))
            _git(root, "add", "approved-model.bin")
            failed = check_repository(root, self.ROOT / "workflow/git-policy.yaml")
            finding = next(item for item in failed["findings"] if item["code"] == "large-file-failure")
            policy = load_git_policy(self.ROOT / "workflow/git-policy.yaml")
            policy["allowlist"] = [{
                "path": "approved-model.bin", "objectHash": finding["objectHash"],
                "reason": "test fixture", "owner": "tests", "expires": "2099-01-01",
            }]
            allowed = check_repository(root, policy)
            self.assertFalse(any(item["code"] == "large-file-failure" for item in allowed["findings"]))

    @classmethod
    def _repository_report(cls):
        from selfworkflow.git_policy import check_repository

        # Both repository assertions inspect the same snapshot. Fixture tests
        # operate on their own temporary repositories and need no full scan.
        if not hasattr(cls, "_snapshot"):
            cls._snapshot = check_repository(cls.ROOT, cls.ROOT / "workflow/git-policy.yaml")
            cls.addClassCleanup(delattr, cls, "_snapshot")
        return cls._snapshot

    def test_current_repository_has_no_known_secret_patterns(self):
        findings = self._repository_report()["findings"]
        self.assertEqual([f for f in findings if f["code"] == "known-secret-pattern"], [])

    def test_current_repository_has_no_policy_failure_or_frozen_c7_feature_diff(self):
        from selfworkflow.git_policy import load_git_policy

        report = self._repository_report()
        self.assertNotEqual(report["status"], "failed", report)
        policy = load_git_policy(self.ROOT / "workflow/git-policy.yaml")
        self.assertEqual(policy["allowlist"], [
            {
                "path": "dependencies/upstream/anthropic-skills",
                "objectHash": "ca45fc496a3436251f191354091d557da31c15b5",
                "reason": "Pinned official Anthropic skill-creator reference for workflow maintenance",
                "owner": "SelfWorkFlow maintainers",
                "expires": "2030-12-31",
            },
            {
                "path": "dependencies/upstream/matt-pocock-skills",
                "objectHash": "4ae2317ddb22b046e26455e4f9c9b3aaaf62212d",
                "reason": "Pinned Matt Pocock engineering skills foundation used by SelfWorkFlow",
                "owner": "SelfWorkFlow maintainers",
                "expires": "2030-12-31",
            },
            {
                "path": "dependencies/upstream/tea",
                "objectHash": "a2819f62fc1b56486d223895eaa50578b490f2f5",
                "reason": "Pinned official TEA source used by the optional V3 test-quality adapter",
                "owner": "SelfWorkFlow maintainers",
                "expires": "2030-12-31",
            },
            {
                "path": "dependencies/upstream/ponytail",
                "objectHash": "96608e078b2d5ea607c5c3b8b5a54d1c1fba6846",
                "reason": "Pinned official Ponytail source used by the code-task workflow adapter",
                "owner": "SelfWorkFlow maintainers",
                "expires": "2030-12-31",
            },
            {
                "path": "dependencies/upstream/ui-ux-pro-max",
                "objectHash": "3a13158ff1f32156cbe144108de48eda2ecaed9a",
                "reason": "Pinned UI UX Pro Max methods and search resources for interface design",
                "owner": "SelfWorkFlow maintainers",
                "expires": "2030-12-31",
            },
            {
                "path": "dependencies/upstream/composio-skills",
                "objectHash": "be2a406907dbc61b73e6827ded415c96139d13a2",
                "reason": "Pinned Composio content research writer reference",
                "owner": "SelfWorkFlow maintainers",
                "expires": "2030-12-31",
            },
            {
                "path": "dependencies/upstream/obsidian-skills",
                "objectHash": "3ccff5338ea700537839b21900aa5358a0402c98",
                "reason": "Pinned Obsidian Markdown Bases and JSON Canvas format references",
                "owner": "SelfWorkFlow maintainers",
                "expires": "2030-12-31",
            },
        ])


if __name__ == "__main__":
    unittest.main()
