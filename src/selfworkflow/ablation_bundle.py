"""Freeze two resolved document trees for a single-rule ablation."""

from codecs import BOM_UTF8
from pathlib import Path
import re
import shlex

from .documents import DocumentError, _MARKER, _read_release, _validate_links
from .v3.hashing import canonical_relative_path


_HOST_INPUTS = {".agents", ".codex", ".git", "agents.md", "agents.override.md", "skill.md"}


def _load_bundle(root: Path) -> dict[str, bytes]:
    try:
        # Use the publisher's non-reparse traversal and validate the same bytes
        # that the controller will deliver, without following a release pointer.
        files = _read_release(root.absolute())
        entry = files.get("WORKFLOW.md", b"").decode("utf-8-sig")
        if not entry.strip() or _MARKER in entry:
            raise ValueError("expected a resolved WORKFLOW.md entry")
        if "`methods/INDEX.md`" in entry and not files.get("methods/INDEX.md", b"").strip():
            raise ValueError("missing method index")
        names = set()
        for name, data in files.items():
            key = canonical_relative_path(name).casefold()
            if key in names:
                raise ValueError("ambiguous document path")
            names.add(key)
            if key.endswith(".md") and b"\0" in data:
                raise ValueError("invalid Markdown document")
            if key.startswith("releases/") or _HOST_INPUTS.intersection(key.split("/")):
                raise ValueError("expected a neutral document tree")
        _validate_links(files)
    except DocumentError as exc:
        raise ValueError(str(exc)) from exc
    return files


def _removed_rule(before: bytes, after: bytes) -> bytes:
    # Compare whole lines, including their terminators. Byte-prefix diffs can
    # split a rule in the middle when the following line has the same prefix.
    if before.startswith(BOM_UTF8) != after.startswith(BOM_UTF8):
        raise ValueError("unexpected encoding change")
    old = before.removeprefix(BOM_UTF8).splitlines(keepends=True)
    new = after.removeprefix(BOM_UTF8).splitlines(keepends=True)
    length = len(old) - len(new)
    start = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), len(new))
    if length <= 0 or old[start + length:] != new[start:]:
        raise ValueError("expected a single deletion of whole lines")
    removed = b"".join(old[start:start + length])
    paragraph = removed.decode("utf-8").strip()
    if not paragraph or any(not line.strip() for line in paragraph.splitlines()):
        raise ValueError("expected one nonempty rule line or paragraph")
    return removed


def load_pair(
    bundle_a: Path, bundle_b: Path, entry: str, target: str,
) -> tuple[dict[str, bytes], dict[str, bytes], bytes]:
    """Return retained and ablated files plus the exact deleted rule bytes."""
    if entry != "WORKFLOW.md" or not canonical_relative_path(target).endswith(".md"):
        raise ValueError("expected WORKFLOW.md and a relative Markdown target")
    kept = _load_bundle(bundle_a)
    ablated = _load_bundle(bundle_b)
    if target not in kept or kept.keys() != ablated.keys():
        raise ValueError("expected identical file sets including the target")
    if any(kept[name] != ablated[name] for name in kept if name != target):
        raise ValueError("unexpected change outside target")
    removed = _removed_rule(kept[target], ablated[target])
    # Also catch a stale copy with different wrapping, indentation, or EOLs.
    rule = b" ".join(removed.split())
    if any(rule in b" ".join(data.split()) for data in ablated.values()):
        raise ValueError("removed rule remains in candidate")
    return kept, ablated, removed


def _read_segments(words, files):
    """Reconstruct a narrow subset of read commands from frozen bytes, without running a shell."""
    if not words:
        raise ValueError("missing command")
    tool, *args = words
    tool = tool.removeprefix("/usr/bin/").removeprefix("/bin/")
    start, stop = 0, None
    if tool == "head":
        stop = 10
        if args[:1] == ["-n"] and len(args) >= 2 and args[1].isdecimal():
            stop, args = int(args[1]), args[2:]
        elif args and (count := re.fullmatch(r"-n?(\d+)", args[0])):
            stop, args = int(count[1]), args[1:]
    elif tool == "sed" and args[:1] == ["-n"] and len(args) >= 2:
        selection = re.fullmatch(r"([1-9]\d*)(?:,([1-9]\d*|\$))?p", args[1])
        if not selection:
            raise ValueError("unsupported line selection")
        first, last = selection.groups()
        start, stop = int(first) - 1, None if last == "$" else int(last or first)
        args = args[2:]
    elif tool == "nl" and args[:1] == ["-ba"]:
        args = args[1:]
    elif tool != "cat":
        raise ValueError("unsupported read")
    if args[:1] == ["--"]:
        args = args[1:]
    if not args or (tool != "cat" and len(args) != 1):
        raise ValueError("unsupported arguments")
    for arg in args:
        name = arg.removeprefix("/case/rules/").removeprefix("./")
        if name not in files or arg.startswith("-"):
            raise ValueError("unbound document")
        lines = files[name].splitlines(keepends=True)[start:stop]
        source = b"".join(lines)
        display = source
        if tool == "nl":
            display = b"".join(f"{i:6d}\t".encode() + line for i, line in enumerate(lines, 1))
        yield name, source, display


def _transport_text(data):
    # Permit only newline conversion and one missing final line terminator.
    return data.replace(b"\r\n", b"\n").removesuffix(b"\n")


def verified_reads(command, output: bytes, files: dict[str, bytes]) -> list[tuple[str, bytes]]:
    """Bind a successful tool result to its candidate paths and their actual delivered slices."""
    if not output.strip():
        return []
    if command is None:
        # Some transports omit the command. A partial or ambiguous result cannot prove origin.
        matches = [(path, body) for path, body in files.items() if body == output]
        return matches if len(matches) == 1 else []
    if not isinstance(command, str):
        return []
    try:
        words = shlex.split(command)
        if (len(words) == 3 and words[0] in ("sh", "bash", "/bin/sh", "/bin/bash", "/usr/bin/bash")
                and words[1] in ("-lc", "-c")):
            command = words[2]
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        lexer.commenters = ""
        segments, words = [], []
        for word in lexer:
            if word in ("&&", ";"):
                segments.extend(_read_segments(words, files))
                words = []
            else:
                words.append(word)
        segments.extend(_read_segments(words, files))
    except ValueError:
        return []
    expected = b"".join(display for _, _, display in segments)
    if _transport_text(output) != _transport_text(expected):
        return []
    return [(name, source) for name, source, _ in segments if source.strip()]
