"""One disposable Docker Desktop Linux container per worker or blind review."""

from dataclasses import dataclass
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid

from .ablation_bundle import _load_bundle


class ContainerError(ValueError):
    """Preserve partial CLI events without exposing Docker diagnostics."""

    def __init__(self, message: str, raw: bytes = b""):
        super().__init__(message)
        self.raw = raw


class IsolationError(ContainerError):
    """The image or container failed the isolation checks."""


class ContainerTimeout(ContainerError):
    """The controller stopped waiting for the Docker client."""


def _inside_container():
    """Sent as source to the pinned image. No controller code or files mounted."""
    import hashlib
    import json
    import os
    from pathlib import Path
    import pwd
    import subprocess
    import sys

    def require(condition):
        if not condition:
            sys.exit(78)

    job = json.load(sys.stdin.buffer)
    worker = job["schema"] is None
    root = Path("/case")
    rules = root / "rules"
    cwd = rules if worker else root
    require(os.getuid() == os.getgid() == 10001 and Path.cwd() == cwd)
    require(os.statvfs("/").f_flag & os.ST_RDONLY)
    require(set(root.iterdir()) == ({root / ".git", rules} if worker else {root / ".git"}))
    require(not any((root / ".git").iterdir()) and not any(Path("/tmp").iterdir()))
    if worker:
        require(os.statvfs(rules).f_flag & os.ST_RDONLY)
        files = {}
        for path in rules.rglob("*"):
            require(not path.is_symlink())
            if path.is_file():
                files[str(path.relative_to(rules))] = hashlib.sha256(path.read_bytes()).hexdigest()
        require(files == job["files"])

    os.environ.clear()
    os.environ.update(job["env"])
    for path in job["directories"]:
        Path(path).mkdir(mode=0o700)
    require(str(Path.home()) == pwd.getpwuid(os.getuid()).pw_dir == os.environ["HOME"])
    for path in job["probes"] + ["/etc/codex", "/etc/agents", "/var/run/docker.sock"]:
        require(not os.path.lexists(path))
    for base in (cwd, *cwd.parents, Path.home(), Path(os.environ["CODEX_HOME"])):
        for name in ("AGENTS.md", "AGENTS.override.md", ".agents", ".codex", ".mcp.json"):
            require(not os.path.lexists(base / name))

    subprocess.run(["git", "init", "-q", "--template=", "/case"], check=True)
    if not worker:
        Path("/tmp/schema.json").write_text(json.dumps(job["schema"]), encoding="utf-8")
    # Only the CLI needs the key. git, Docker and the tool environment do not.
    result = subprocess.run(job["command"], input=job["prompt"].encode("utf-8"),
                            env={**os.environ, "CODEX_API_KEY": job["key"]})
    sys.exit(result.returncode)


_DIRS = {
    "HOME": "/tmp/home", "CODEX_HOME": "/tmp/codex", "USERPROFILE": "/tmp/profile",
    "APPDATA": "/tmp/roaming", "LOCALAPPDATA": "/tmp/local", "TMPDIR": "/tmp/tmpdir",
    "TMP": "/tmp/tmp", "TEMP": "/tmp/temp",
}
_ENV = {**_DIRS, "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_DISCOVERY_ACROSS_FILESYSTEM": "1"}


def _controls(stage: Path) -> list[str]:
    # The profile and sibling are real host controls, never part of the bind.
    probes = []
    for name in ("home/.codex/AGENTS.md", "other-run/control"):
        marker = stage / name
        marker.parent.mkdir(parents=True)
        marker.write_text("isolation control", encoding="ascii")
        probes.extend(("/tmp/" + name, "/case/" + name))
        relative = marker.drive[:1].lower() + marker.as_posix()[2:]
        for prefix in ("/mnt/", "/host_mnt/", "/run/desktop/mnt/host/"):
            probes.append(prefix + relative)
    return probes


def _prepare_rules(rules: Path, stage: Path) -> tuple[list[str], dict[str, str]]:
    # A neutral host path also keeps run names out of Linux mount metadata.
    source = stage / "rules"
    if "," in str(source) or source.drive.startswith("\\\\"):
        raise ValueError("expected a local Docker Desktop staging directory")
    hashes = {}
    for name, data in _load_bundle(rules).items():
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    return ["--mount", f"type=bind,src={source},dst=/case/rules,readonly,bind-recursive=disabled"], hashes


@dataclass(frozen=True)
class DockerRunner:
    image: str
    model: str
    effort: str
    timeout: int

    def __post_init__(self):
        if not re.fullmatch("sha256:[0-9a-f]{64}", self.image):
            raise ValueError("expected a trusted local Docker image ID")
        if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]*", self.model) or not re.fullmatch("[a-z]+", self.effort):
            raise ValueError("invalid model or effort")
        if type(self.timeout) is not int or self.timeout <= 0:
            raise ValueError("expected a positive timeout")

    def _command(self, review: bool) -> list[str]:
        settings = ", ".join(f'{k}="{v}"' for k, v in _ENV.items())
        command = [
            "/usr/local/bin/codex", "--ask-for-approval", "never", "exec", "--ephemeral",
            "--json", "--sandbox", "read-only", "--ignore-user-config", "--model", self.model,
            "-c", f'model_reasoning_effort="{self.effort}"', "-c", 'web_search="disabled"',
            "-c", "features.apps=false", "-c", "features.multi_agent=false",
            "-c", "features.plugins=false", "-c", "skills.bundled.enabled=false",
            "-c", "mcp_servers={}", "-c", "project_doc_max_bytes=0",
            "-c", 'shell_environment_policy.inherit="none"', "-c", "shell_environment_policy.set={" + settings + "}",
        ]
        if review:
            command.extend(["-c", "features.shell_tool=false", "--output-schema", "/tmp/schema.json"])
        return [*command, "-"]

    def run(self, prompt: str, rules: Path | None, schema: dict | None) -> bytes:
        if (rules is None) == (schema is None) or (schema is not None and not isinstance(schema, dict)):
            raise ValueError("expected either worker rules or a blind review schema")
        key = os.environ.get("CODEX_API_KEY")
        if not key or not key.strip():
            raise ValueError("CODEX_API_KEY required for isolated execution")
        with tempfile.TemporaryDirectory() as folder:
            stage = Path(folder)
            mount, files = _prepare_rules(rules, stage) if rules is not None else ([], {})
            job = {
                "env": _ENV, "directories": list(_DIRS.values()), "probes": _controls(stage),
                "files": files, "command": self._command(schema is not None),
                "prompt": prompt, "schema": schema, "key": key,
            }
            config = stage / "docker"
            config.mkdir()
            docker = ["docker.exe", "--host=npipe:////./pipe/dockerDesktopLinuxEngine", "--config", str(config)]
            env = {k: os.environ[k] for k in ("SystemRoot", "PATH") if k in os.environ}
            name = "sw-" + uuid.uuid4().hex
            tmpfs = "rw,noexec,nosuid,nodev,uid=10001,gid=10001,mode=0700"
            command = [
                *docker, "run", "--name", name, "--rm", "--pull=never", "--interactive",
                "--entrypoint", "/usr/bin/python3", "--user", "10001:10001", "--read-only",
                "--cap-drop=ALL", "--security-opt=no-new-privileges", "--no-healthcheck",
                "--log-driver=none", "--network=sw-ablation-api", "--tmpfs", f"/tmp:{tmpfs}",
                "--tmpfs", f"/case/.git:{tmpfs}", "--workdir", "/case/rules" if mount else "/case",
                *mount, self.image, "-ISc", inspect.getsource(_inside_container) + "\n_inside_container()",
            ]
            try:
                check = subprocess.run(
                    [*docker, "image", "inspect", "--format",
                     "{{.Id}} {{.Os}}{{if .Config.Volumes}} volumes{{end}}", self.image],
                    capture_output=True, env=env, timeout=self.timeout,
                )
            except subprocess.TimeoutExpired:
                raise TimeoutError("Docker image inspection timed out") from None
            if check.returncode or check.stdout.strip() != f"{self.image} linux".encode():
                raise IsolationError("expected the pinned local Linux image without volumes")
            try:
                result = subprocess.run(command, input=json.dumps(job).encode(), env=env,
                                        capture_output=True, timeout=self.timeout)
            except subprocess.TimeoutExpired as exc:
                # Killing the client alone does not terminate a running container.
                raw = exc.stdout or b""
                message = "container timed out"
                try:
                    cleanup = subprocess.run([*docker, "rm", "--force", name], env=env,
                                             capture_output=True, timeout=30)
                    if cleanup.returncode:
                        message += ", cleanup unconfirmed"
                except (OSError, subprocess.TimeoutExpired):
                    message += ", cleanup unconfirmed"
                raise ContainerTimeout(message, b"" if key.encode() in raw else raw) from None
            if key.encode() in result.stdout:
                raise IsolationError("credential in CLI output, events withheld")
            if result.returncode in (78, 125, 126, 127):
                raise IsolationError("container or isolation preflight failed", result.stdout)
            if result.returncode:
                raise ContainerError("isolated execution failed", result.stdout)
            return result.stdout
