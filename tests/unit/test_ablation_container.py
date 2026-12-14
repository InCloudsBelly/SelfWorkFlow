import hashlib
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from selfworkflow.ablation_container import (
    ContainerError, ContainerTimeout, DockerRunner, IsolationError, _inside_container,
)


IMAGE = "sha256:" + "a" * 64
KEY = "fixture-key-not-a-real-credential"
SCHEMA = {"type": "object", "properties": {"score": {"type": "integer"}}}
RAW = b'{"type":"thread.started"}\r\n\xff'


def _result(stdout=RAW, code=0):
    return subprocess.CompletedProcess([], code, stdout, KEY.encode())


class ContainerTests(unittest.TestCase):
    def setUp(self):
        host = patch.dict(os.environ, {
            "CODEX_API_KEY": KEY, "CODEX_HOME": "private", "DOCKER_HOST": "tcp://remote",
            "DOCKER_CONTEXT": "other", "HTTPS_PROXY": "private",
        })
        host.start()
        self.addCleanup(host.stop)
        docker = patch("subprocess.run")
        self.docker = docker.start()
        self.addCleanup(docker.stop)
        self.pinned = _result(f"{IMAGE} linux\n".encode())
        self.docker.side_effect = [self.pinned, _result()]
        self.runner = DockerRunner(IMAGE, "test-model", "high", 42)

    def review(self):
        return self.runner.run("匿名评分", None, SCHEMA)

    def test_invalid_configuration_stops_before_docker(self):
        for image in ("latest", "name@" + IMAGE, IMAGE[:-1], IMAGE.upper()):
            with self.assertRaises(ValueError):
                DockerRunner(image, "m", "high", 1)
        for args in (("--option", "high", 1), ("model", "x,extra", 1), ("model", "high", 0)):
            with self.assertRaises(ValueError):
                DockerRunner(IMAGE, *args)
        for rules, schema in ((None, None), (Path.cwd(), SCHEMA)):
            with self.assertRaises(ValueError):
                self.runner.run("prompt", rules, schema)
        del os.environ["CODEX_API_KEY"]
        with self.assertRaises(ValueError):
            self.review()
        self.docker.assert_not_called()

    def test_missing_or_untrusted_image_never_falls_back(self):
        for response in (_result(b"", 1), _result(b"another linux"), _result(f"{IMAGE} linux volumes".encode()),
                         _result(f"{IMAGE} windows".encode()), FileNotFoundError()):
            self.docker.reset_mock()
            self.docker.side_effect = [response]
            with self.assertRaises((IsolationError, FileNotFoundError)):
                self.review()
            self.docker.assert_called_once()
            self.assertIn("inspect", self.docker.call_args.args[0])
            self.assertNotIn(KEY, str(self.docker.call_args))

    def test_worker_receives_only_neutral_read_only_bundle_and_preserves_stdout(self):
        with tempfile.TemporaryDirectory(prefix="kept-") as folder:
            rules = Path(folder)
            data = "测试规则\r\n".encode()
            (rules / "WORKFLOW.md").write_bytes(data)

            def fake_docker(cmd, **kwargs):
                if "inspect" in cmd:
                    return self.pinned
                self.assertNotIn(folder, str(cmd))
                self.assertEqual(cmd.count("--mount"), 1)
                mount = cmd[cmd.index("--mount") + 1]
                self.assertIn("dst=/case/rules,readonly", mount)
                source = Path(mount.split("src=")[1].split(",")[0])
                self.assertEqual((source / "WORKFLOW.md").read_bytes(), data)
                self.assertEqual(list(source.iterdir()), [source / "WORKFLOW.md"])
                self.assertTrue((source.parent / "home/.codex/AGENTS.md").is_file())
                self.assertTrue((source.parent / "other-run/control").is_file())
                return _result()

            self.docker.side_effect = fake_docker
            self.assertEqual(self.runner.run("仅执行", rules, None), RAW)
        cmd = self.docker.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--workdir") + 1], "/case/rules")
        self.assertFalse(Path(cmd[cmd.index("--config") + 1]).exists())
        job = json.loads(self.docker.call_args.kwargs["input"])
        self.assertEqual(job["files"], {"WORKFLOW.md": hashlib.sha256(data).hexdigest()})
        self.assertEqual(job["prompt"], "仅执行")
        self.assertNotIn("--output-schema", job["command"])
        self.assertNotIn("kept-", str(job))

    def test_worker_preflight_rejects_changed_input_or_writable_mount(self):
        with tempfile.TemporaryDirectory() as folder:
            rules = Path(folder)
            (rules / "WORKFLOW.md").write_bytes(b"fixture")
            self.runner.run("prompt", rules, None)
        job = self.docker.call_args.kwargs["input"]
        for content, readonly in ((b"changed", True), (b"fixture", False)):
            self.docker.reset_mock()
            with self.assertRaises(SystemExit) as caught:
                _simulate_bootstrap(job, worker_data=content, readonly=readonly)
            self.assertEqual(caught.exception.code, 78)
            self.docker.assert_not_called()

    def test_review_fresh_each_time_without_worker_mount_or_host_configuration(self):
        self.docker.side_effect = [self.pinned, _result()] * 2
        names = set()
        for _ in range(2):
            self.assertEqual(self.review(), RAW)
            cmd = self.docker.call_args.args[0]
            options = self.docker.call_args.kwargs
            names.add(cmd[cmd.index("--name") + 1])
            self.assertEqual(cmd[0], "docker.exe")
            self.assertIn("--host=npipe:////./pipe/dockerDesktopLinuxEngine", cmd)
            self.assertFalse(set(options["env"]) - {"SystemRoot", "PATH"})
            self.assertNotIn("--mount", cmd)
            self.assertEqual(cmd[cmd.index("--workdir") + 1], "/case")
            self.assertEqual(cmd[cmd.index("--user") + 1], "10001:10001")
            self.assertEqual(cmd.count("--tmpfs"), 2)
            for option in ("--pull=never", "--rm", "--read-only", "--cap-drop=ALL", "--log-driver=none",
                           "--security-opt=no-new-privileges", "--network=sw-ablation-api", IMAGE):
                self.assertIn(option, cmd)
            self.assertEqual(options["timeout"], 42)
            self.assertNotIn(KEY, str(cmd))
            self.assertNotIn("匿名评分", str(cmd))
            self.assertNotIn("private", str(options))
            self.assertNotIn("text", options)
            job = json.loads(options["input"])
            self.assertEqual(job["key"], KEY)
            self.assertEqual(job["schema"], SCHEMA)
            self.assertFalse(job["files"])
            self.assertEqual(len(set(job["directories"])), 8)
            cli = job["command"]
            self.assertEqual(cli[1:6], ["--ask-for-approval", "never", "exec", "--ephemeral", "--json"])
            self.assertEqual(cli[-3:], ["--output-schema", "/tmp/schema.json", "-"])
            self.assertIn('shell_environment_policy.inherit="none"', cli)
            self.assertIn("features.shell_tool=false", cli)
            self.assertNotIn(KEY, str(cli))
        self.assertEqual(len(names), 2)

    def test_timeout_removes_only_its_container_and_retains_safe_partial_events(self):
        for raw in (RAW, KEY.encode()):
            expired = subprocess.TimeoutExpired([], 42, output=raw)
            self.docker.side_effect = [self.pinned, expired, _result(b"")]
            with self.assertRaises(ContainerTimeout) as caught:
                self.review()
            self.assertEqual(caught.exception.raw, RAW if raw == RAW else b"")
            start, cleanup = self.docker.call_args_list[-2:]
            cmd = start.args[0]
            self.assertEqual(cleanup.args[0][-3:], ["rm", "--force", cmd[cmd.index("--name") + 1]])
            self.assertNotIn(KEY, str(cleanup))

    def test_failure_preserves_raw_but_never_credential_or_diagnostics(self):
        for code, output, error in ((78, b"", IsolationError), (1, RAW, ContainerError),
                                    (0, KEY.encode(), IsolationError)):
            self.docker.side_effect = [self.pinned, _result(output, code)]
            with self.assertRaises(error) as caught:
                self.review()
            self.assertEqual(caught.exception.raw, RAW if output == RAW else b"")
            self.assertNotIn(KEY, str(caught.exception))

    def test_bootstrap_rejects_visible_marker_or_wrong_system_home_before_invoking_git_or_cli(self):
        self.review()
        job = self.docker.call_args.kwargs["input"]
        marker = json.loads(job)["probes"][0]
        for home, visible in (("/tmp/home", marker), ("/wrong", ""), ("/tmp/home", "")):
            self.docker.reset_mock()
            self.docker.side_effect = [_result(b""), _result()]
            with self.assertRaises(SystemExit) as caught:
                _simulate_bootstrap(job, home, visible)
            if visible or home != "/tmp/home":
                self.assertEqual(caught.exception.code, 78)
                self.docker.assert_not_called()
            else:
                self.assertEqual(caught.exception.code, 0)
                git, cli = self.docker.call_args_list
                self.assertEqual(git.args[0][:2], ["git", "init"])
                self.assertEqual(cli.kwargs["input"], "匿名评分".encode())
                self.assertEqual(cli.kwargs["env"]["CODEX_API_KEY"], KEY)


def _simulate_bootstrap(job, home="/tmp/home", visible="", worker_data=None, readonly=True):
    class CasePath(PurePosixPath):
        @classmethod
        def cwd(cls):
            return cls("/case" if worker_data is None else "/case/rules")

        @classmethod
        def home(cls):
            return cls("/tmp/home")

        def iterdir(self):
            if str(self) == "/case":
                yield self / ".git"
                if worker_data is not None:
                    yield self / "rules"

        def rglob(self, _pattern):
            yield self / "WORKFLOW.md"

        def is_symlink(self):
            return False

        def is_file(self):
            return True

        def read_bytes(self):
            return worker_data

        def mkdir(self, mode):
            assert self.is_relative_to("/tmp") and mode == 0o700

        def write_text(self, data, encoding):
            assert str(self) == "/tmp/schema.json" and json.loads(data) == SCHEMA

    pwd = SimpleNamespace(getpwuid=lambda uid: SimpleNamespace(pw_dir=home))
    with (
        patch.dict("sys.modules", {"pwd": pwd}),
        patch.dict(os.environ),
        patch("sys.stdin", SimpleNamespace(buffer=BytesIO(job))),
        patch("pathlib.Path", CasePath),
        patch("os.path.lexists", lambda path: str(path) == visible),
        patch.multiple(os, create=True, getuid=lambda: 10001, getgid=lambda: 10001,
                       ST_RDONLY=1, statvfs=lambda p: SimpleNamespace(f_flag=int(p == "/" or readonly))),
    ):
        _inside_container()
