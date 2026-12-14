from pathlib import Path
import os
import subprocess
import tempfile
import unittest

from selfworkflow.ablation_bundle import load_pair


ENTRY = "WORKFLOW.md"
TARGET = "methods/check/METHOD.md"
RULE = "先核对输入。\r\n记录判断依据。\r\n".encode()
PREFIX = b"# Method\r\n\r\n"
SUFFIX = b"Read [notes](../../notes%20here.md#details).\r\n"


class AblationBundleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.keep, self.remove = (Path(folder.name) / name for name in ("a", "b"))
        self.roots = (self.keep, self.remove)
        for root in self.roots:
            (root / TARGET).parent.mkdir(parents=True)
            (root / ENTRY).write_bytes(b"See `methods/INDEX.md`.\n")
            (root / "methods/INDEX.md").write_bytes(b"[check](check/METHOD.md)\n")
            (root / TARGET).write_bytes(PREFIX + (RULE if root == self.keep else b"") + SUFFIX)
            (root / "notes here.md").write_bytes(
                b"[return](WORKFLOW.md)\n[remote](https://example.org/)\n"
                b"`[inline example](missing.md)`\n```\n[fenced](missing.md)\n```\n"
            )
            (root / "data.csv").write_bytes(b"name,value\r\nx,1\r\n")

    def load(self):
        return load_pair(*self.roots, ENTRY, TARGET)

    def test_freezes_closed_tree_and_exact_deleted_bytes(self):
        a, b, removed = self.load()
        (self.keep / TARGET).write_bytes(b"edited")
        self.assertEqual(removed, RULE)
        self.assertEqual(a[TARGET], PREFIX + RULE + SUFFIX)
        self.assertEqual(b[TARGET], PREFIX + SUFFIX)
        self.assertEqual(set(a), {ENTRY, TARGET, "methods/INDEX.md", "notes here.md", "data.csv"})
        self.assertEqual(set(a), set(b))
        self.assertEqual(a["data.csv"], b"name,value\r\nx,1\r\n")

    def test_keeps_bom_and_recognizes_a_rule_sharing_the_next_lines_prefix(self):
        bom = b"\xef\xbb\xbf"
        (self.keep / TARGET).write_bytes(bom + b"Require checks.\nRequire testing.\n")
        (self.remove / TARGET).write_bytes(bom + b"Require testing.\n")
        self.assertEqual(self.load()[2], b"Require checks.\n")

    def test_entry_can_itself_be_the_target(self):
        (self.keep / TARGET).write_bytes(PREFIX + SUFFIX)
        (self.keep / ENTRY).write_bytes((self.remove / ENTRY).read_bytes() + b"Unique last rule")
        self.assertEqual(load_pair(*self.roots, ENTRY, ENTRY)[2], b"Unique last rule")

    def test_requires_canonical_entry_and_target_in_the_bundle(self):
        for entry in ("../WORKFLOW.md", TARGET, "./WORKFLOW.md", "SKILL.md", "workflow.md"):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                load_pair(*self.roots, entry, TARGET)
        for target in ("/x.md", "C:x.md", "C:/x.md", "//host/x.md", "../x.md", "x/../" + TARGET,
                       TARGET.replace("/", "\\"), TARGET + ":stream", "data.csv", "missing.md"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                load_pair(*self.roots, ENTRY, target)

    def test_rejects_unusable_entry_and_unresolved_pointer(self):
        for content in (b"", b" \n", b"\xff", b"x\x00y", b"<!-- selfworkflow:documents -->\n[bound](notes%20here.md)\n"):
            for root in self.roots:
                (root / ENTRY).write_bytes(content)
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.load()
        for root in self.roots:
            (root / ENTRY).unlink()
        with self.assertRaises(ValueError):
            self.load()

    def test_missing_route_or_dependency_in_both_candidates(self):
        for target in ("methods/INDEX.md", "notes here.md"):
            data = (self.keep / target).read_bytes()
            for root in self.roots:
                (root / target).unlink()
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.load()
            for root in self.roots:
                (root / target).write_bytes(data)
        for root in self.roots:
            (root / "methods/INDEX.md").write_bytes(b"[missing method](absent/METHOD.md)")
        with self.assertRaises(ValueError):
            self.load()

    def test_both_link_graphs_are_checked_even_inside_changed_file(self):
        (self.keep / TARGET).write_bytes(PREFIX + b"[missing](unknown.md)\r\n" + SUFFIX)
        with self.assertRaises(ValueError):
            self.load()

        # Dropping a fence can also expose a broken link only in the second tree.
        example = b"[missing](unknown.md)\n```\n"
        (self.keep / TARGET).write_bytes(b"```\n" + example)
        (self.remove / TARGET).write_bytes(example)
        with self.assertRaises(ValueError):
            self.load()

    def test_rejects_escaping_references(self):
        for link in ("../outside.md", "%2E%2e%2Foutside.md", r"..\ext.md", "C:/x.md", "//host/x.md"):
            for root in self.roots:
                (root / "notes here.md").write_bytes(f"[outside]({link})".encode())
            with self.subTest(link=link), self.assertRaises(ValueError):
                self.load()

    def test_rejects_extra_file_or_undeclared_byte_change(self):
        extra = self.remove / "extra.txt"
        extra.write_bytes(b"extra")
        with self.assertRaises(ValueError):
            self.load()
        extra.unlink()
        (self.remove / "data.csv").write_bytes(b"name,value\nx,1\n")
        with self.assertRaises(ValueError):
            self.load()

    def test_only_one_nonempty_complete_rule_may_be_removed(self):
        for before, after in (
            (b"same", b"same"), (b"", b"added"), (b"old\n", b"new\n"), (b"  \n", b""),
            (b"Rule alone.\n", b"alone.\n"), (b"x\na\ny\n", b"a\n"),
            (b"rule one\n\nrule two\n", b""), (b"keep\r\ndrop\r\n", b"keep\n"),
        ):
            (self.keep / TARGET).write_bytes(before)
            (self.remove / TARGET).write_bytes(after)
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                self.load()

    def test_rejects_duplicate_in_target_or_other_input_even_with_changed_whitespace(self):
        (self.keep / TARGET).write_bytes(PREFIX + RULE + RULE + SUFFIX)
        (self.remove / TARGET).write_bytes(PREFIX + RULE + SUFFIX)
        with self.assertRaises(ValueError):
            self.load()
        for root in self.roots:
            (root / TARGET).write_bytes(PREFIX + (RULE if root == self.keep else b"") + SUFFIX)
            (root / "backup.txt").write_bytes(b"> " + RULE.replace(b"\r\n", b"\n  "))
        with self.assertRaises(ValueError):
            self.load()

    def test_rejects_extra_host_rules(self):
        for root in self.roots:
            (root / "AGENTS.md").write_bytes(b"Other instructions")
        with self.assertRaises(ValueError):
            self.load()

    def test_rejects_link_in_tree_or_root(self):
        external = self.keep.parent / "external"
        external.mkdir()
        for link, target in ((self.keep / "linked", external), (self.keep.parent / "alias", self.keep)):
            if os.name == "nt":
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
                               check=True, capture_output=True)
            else:
                link.symlink_to(target, target_is_directory=True)
            candidate = self.keep if link.parent == self.keep else link
            with self.subTest(link=link), self.assertRaises(ValueError):
                load_pair(candidate, self.remove, ENTRY, TARGET)
            if os.name == "nt":
                link.rmdir()
            else:
                link.unlink()
