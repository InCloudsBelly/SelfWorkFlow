import io
import json
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from selfworkflow import documents, skill_bundle
from selfworkflow.cli import main
from selfworkflow.documents import _publication_lock, document_binding, publish_documents
from selfworkflow.skill_bundle import _check_retained_releases
from tests.unit.test_documents import source_tree


ROOT = Path(__file__).resolve().parents[2]
BUNDLE = Path("skills/selfworkflow/references/public")
ENTRY = """---
name: selfworkflow
description: Use the selected SelfWorkflow engineering process.
---

# SelfWorkflow

Read the [public entry](skills/selfworkflow/references/public/WORKFLOW.md).
"""


def invoke(*arguments):
    output, errors = io.StringIO(), io.StringIO()
    with redirect_stdout(output), redirect_stderr(errors):
        try:
            code = main(list(arguments))
        except SystemExit as error:
            code = error.code
    return code, output.getvalue() + errors.getvalue()


def repository(folder):
    source = source_tree(Path(folder))
    (source / "SKILL.md").write_text(ENTRY, encoding="utf-8")
    (source / ".gitattributes").write_bytes((ROOT / ".gitattributes").read_bytes())
    return source


class SkillBundleTests(unittest.TestCase):
    def sync(self, source):
        code, output = invoke("skill", "sync", "--repository", str(source))
        self.assertEqual(code, 0, output)
        return json.loads(output)

    def test_consumer_skill_contains_bound_core_and_direct_method_routes(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            (source / "WORKFLOW.md").write_text(
                "# Consumer core\n\nUse [Example](skills/example/SKILL.md).\nSee `methods/INDEX.md`.\n", encoding="utf-8",
            )
            result = self.sync(source)
            root_entry = (source / "SKILL.md").read_text(encoding="utf-8")
            portable = (source / "skills/selfworkflow/SKILL.md").read_text(encoding="utf-8")
            self.assertIn("# Consumer core", portable)
            self.assertIn("`methods/example/METHOD.md`", portable)
            self.assertIn("`methods/INDEX.md`", portable)
            for entry, text in ((source / "SKILL.md", root_entry),
                                (source / "skills/selfworkflow/SKILL.md", portable)):
                binding = re.search(r"\[绑定规则源\]\(([^)]+)\)", text)[1]
                directory = (entry.parent / binding).parent
                self.assertTrue((directory / "methods/example/METHOD.md").is_file())
                self.assertTrue((directory / "methods/INDEX.md").is_file())
                self.assertLessEqual(text.count(result["revision"]), 2)
            self.assertIn("无需再读公共转发页", portable)
            self.assertEqual(invoke("skill", "check", "--repository", str(source))[0], 0)

    def test_check_rejects_tampered_inline_core_even_when_both_entries_match(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            (source / "WORKFLOW.md").write_text("# Canonical core\n", encoding="utf-8")
            self.sync(source)
            for relative in ("SKILL.md", "skills/selfworkflow/SKILL.md"):
                entry = source / relative
                text = entry.read_text(encoding="utf-8")
                self.assertIn("# Canonical core", text)
                entry.write_text(text.replace("# Canonical core", "# Changed core"), encoding="utf-8")
            code, output = invoke("skill", "check", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertIn("skill-core-stale", output)

    def test_reserved_core_markers_fail_before_replacing_any_published_entry(self):
        for marker in ("<!-- selfworkflow:core -->", "<!-- /selfworkflow:core -->"):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as folder:
                source = repository(folder)
                self.sync(source)
                entries = [source / "SKILL.md", source / "skills/selfworkflow/SKILL.md",
                           source / BUNDLE / "WORKFLOW.md", source / "public/WORKFLOW.md"]
                before = [entry.read_bytes() for entry in entries]
                (source / "WORKFLOW.md").write_text(f"# Invalid core\n{marker}\n", encoding="utf-8")
                code, output = invoke("skill", "sync", "--repository", str(source))
                self.assertNotEqual(code, 0, output)
                self.assertIn("skill-core-invalid", output)
                self.assertEqual([entry.read_bytes() for entry in entries], before)

    def test_sync_rejects_a_non_skill_directory_before_creating_outputs(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)
            code, output = invoke("skill", "sync", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertEqual(list(source.iterdir()), [])

    def test_sync_updates_the_repository_skill_and_compatibility_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            result = self.sync(source)
            self.assertEqual(document_binding(source / BUNDLE)["revision"], result["revision"])
            self.assertEqual(document_binding(source / "public")["revision"], result["revision"])
            self.assertEqual(document_binding(source / "public")["documentRoot"], result["documentRoot"])
            self.assertFalse((source / "public/releases").exists())
            portable = (source / "skills/selfworkflow/SKILL.md").read_text(encoding="utf-8")
            self.assertIn("(references/public/WORKFLOW.md)", portable)
            self.assertNotIn("(skills/selfworkflow/", portable)
            self.assertEqual(invoke("skill", "check", "--repository", str(source))[0], 0)

    def test_shared_release_is_read_once_per_operation_and_noop_sync_does_not_stage(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            release = Path(self.sync(source)["documentRoot"])
            for operation in ("check", "sync"):
                with self.subTest(operation=operation), mock.patch.object(
                    documents, "_read_release", wraps=documents._read_release,
                ) as read, mock.patch.object(documents, "_stage_release", wraps=documents._stage_release) as stage:
                    code, output = invoke("skill", operation, "--repository", str(source))
                    self.assertEqual(code, 0, output)
                    read.assert_called_once_with(release)
                    stage.assert_not_called()

    def test_compatibility_pointer_and_separate_legacy_copy_are_independently_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            result = self.sync(source)
            entry = source / "public/WORKFLOW.md"
            legacy = entry.parent / "releases" / result["revision"]
            shutil.copytree(result["documentRoot"], legacy)
            (legacy / "WORKFLOW.md").write_text("Changed copy", encoding="utf-8")
            for pointer, error in (
                (entry.read_bytes() + b"extra", "document-entry-invalid"),
                (documents._entry(result["revision"]).encode(), "document-release-drift"),
            ):
                entry.write_bytes(pointer)
                for operation in ("check", "sync"):
                    with self.subTest(operation=operation, error=error):
                        code, output = invoke("skill", operation, "--repository", str(source))
                        self.assertNotEqual(code, 0, output)
                        self.assertIn(error, output)
                        self.assertEqual(entry.read_bytes(), pointer)

    def test_noop_sync_detects_target_drift_during_history_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            release = Path(self.sync(source)["documentRoot"])
            target = release / "methods/example/details.md"
            scan = skill_bundle._check_retained_releases

            def drift_after_scan(*args, **kwargs):
                scan(*args, **kwargs)
                target.write_bytes(b"changed during scan")

            with mock.patch.object(skill_bundle, "_check_retained_releases", side_effect=drift_after_scan):
                code, output = invoke("skill", "sync", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertIn("document-release-drift", output)
            self.assertEqual(target.read_bytes(), b"changed during scan")

    def test_sync_refreshes_the_visible_version_in_both_skill_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            first = self.sync(source)
            entries = (source / "SKILL.md", source / "skills/selfworkflow/SKILL.md")
            for entry in entries:
                text = entry.read_text(encoding="utf-8")
                self.assertIn(f"规则版本：`{first['revision'][:12]}`", text)
                self.assertEqual(text.count("规则版本："), 1)
            (source / "skills/example/details.md").write_text("Updated rule\n", encoding="utf-8")
            second = self.sync(source)
            self.assertNotEqual(first["revision"], second["revision"])
            for entry in entries:
                text = entry.read_text(encoding="utf-8")
                self.assertIn(f"规则版本：`{second['revision'][:12]}`", text)
                self.assertNotIn(first["revision"][:12], text)
                self.assertEqual(text.count("规则版本："), 1)
            before = [entry.read_bytes() for entry in entries]
            self.sync(source)
            self.assertEqual([entry.read_bytes() for entry in entries], before)

    def test_check_rejects_a_stale_visible_version_even_when_both_copies_match(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            result = self.sync(source)
            for relative in ("SKILL.md", "skills/selfworkflow/SKILL.md"):
                entry = source / relative
                text = entry.read_text(encoding="utf-8")
                entry.write_text(text.replace(result["revision"][:12], "0" * 12), encoding="utf-8")
            code, output = invoke("skill", "check", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertIn("skill-version-stale", output)

    def test_check_rejects_stale_delivery_even_when_its_internal_hash_is_valid(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            self.sync(source)
            (source / "skills/example/details.md").write_text("New source rule\n", encoding="utf-8")
            self.assertTrue(document_binding(source / BUNDLE)["revision"])
            code, output = invoke("skill", "check", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertIn("skill-bundle-stale", output)
            self.sync(source)
            self.assertEqual(invoke("skill", "check", "--repository", str(source))[0], 0)

    def test_check_rejects_a_drifted_portable_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            self.sync(source)
            (source / "skills/selfworkflow/SKILL.md").write_text("stale entry\n", encoding="utf-8")
            code, output = invoke("skill", "check", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertIn("skill-entry-drift", output)

    def test_updates_preserve_versions_needed_by_in_flight_tasks(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            first = self.sync(source)
            old = Path(first["documentRoot"]) / "methods/example/details.md"
            before = old.read_bytes()
            (source / "skills/example/details.md").write_text("Next rule\n", encoding="utf-8")
            second = self.sync(source)
            self.assertNotEqual(first["revision"], second["revision"])
            self.assertEqual(old.read_bytes(), before)
            self.assertEqual(invoke("skill", "check", "--repository", str(source))[0], 0)

    def test_invalid_update_does_not_switch_either_delivered_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            self.sync(source)
            paths = [source / BUNDLE / "WORKFLOW.md", source / "public/WORKFLOW.md", source / "skills/selfworkflow/SKILL.md"]
            before = [path.read_bytes() for path in paths]
            (source / "skills/example/details.md").write_text("[missing](missing.md)\n", encoding="utf-8")
            code, output = invoke("skill", "sync", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertEqual([path.read_bytes() for path in paths], before)

    def test_retained_markdown_parsing_is_reused_only_within_a_scan(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            guide = b"[details](details.md)"
            for version in (b"first", b"second"):
                files = {"guide.md": guide, "details.md": version}
                documents._stage_release(root / documents._revision(files), files)
            with mock.patch.object(documents, "_prose", wraps=documents._prose) as parse:
                for count in (1, 2):
                    _check_retained_releases(root, "current")
                    self.assertEqual(parse.call_args_list.count(mock.call(guide.decode())), count)

    def test_reused_markdown_still_requires_target_in_each_directory_and_release(self):
        guide = b"[details](details.md)"
        valid = {"guide.md": guide, "details.md": b"ok"}
        for broken in ({"guide.md": guide}, {**valid, "nested/guide.md": guide}):
            with self.subTest(files=list(broken)), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                first = root / documents._revision(valid)
                documents._stage_release(first, valid)
                second = root / documents._revision(broken)
                for name, content in broken.items():
                    target = second / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                with mock.patch.object(Path, "iterdir", return_value=iter([first, second])):
                    with self.assertRaisesRegex(documents.DocumentError, "document-reference-missing"):
                        _check_retained_releases(root, "current")

    def test_retained_release_drift_leaves_all_active_entries_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            first = self.sync(source)
            details = source / "skills/example/details.md"
            details.write_text("Second version.\n", encoding="utf-8")
            second = self.sync(source)
            old = Path(first["documentRoot"]) / "methods/example/details.md"
            old.write_text("Damaged archived version.\n", encoding="utf-8")
            entries = [source / relative for relative in (
                "SKILL.md", "skills/selfworkflow/SKILL.md", "public/WORKFLOW.md", BUNDLE / "WORKFLOW.md",
            )]
            before = [path.read_bytes() for path in entries]
            details.write_text("Third version.\n", encoding="utf-8")

            code, output = invoke("skill", "sync", "--repository", str(source))

            self.assertNotEqual(code, 0, output)
            self.assertIn("skill-retained-release-drift", output)
            self.assertEqual([path.read_bytes() for path in entries], before)
            for public in (source / "public", source / BUNDLE):
                self.assertEqual(document_binding(public)["revision"], second["revision"])

            details.write_text("Second version.\n", encoding="utf-8")
            code, output = invoke("skill", "check", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertIn("skill-retained-release-drift", output)
            current = ("skill", "check", "--repository", str(source), "--current-only")
            code, output = invoke(*current)
            self.assertEqual(code, 0, output)
            public = Path(document_binding(source / "public")["documentRoot"])
            (public / "methods/example/details.md").write_text("Damaged active copy.\n", encoding="utf-8")
            code, output = invoke(*current)
            self.assertNotEqual(code, 0, output)
            self.assertIn("document-release-drift", output)

    def test_entry_write_failure_restores_the_previous_active_entries(self):
        from os import replace

        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            self.sync(source)
            target = source / "skills/selfworkflow/SKILL.md"
            entries = [source / relative for relative in ("SKILL.md", "public/WORKFLOW.md", BUNDLE / "WORKFLOW.md")] + [target]
            before = [path.read_bytes() for path in entries]
            (source / "skills/example/details.md").write_text("Next version.\n", encoding="utf-8")

            command = ("skill", "sync", "--repository", str(source))
            for replaced in (False, True):
                with self.subTest(replaced=replaced):
                    injected = False

                    def fail_last_entry(src, dst):
                        nonlocal injected
                        if Path(dst).resolve() != target.resolve() or injected:
                            return replace(src, dst)
                        injected = True
                        if replaced:
                            replace(src, dst)
                            raise KeyboardInterrupt
                        raise OSError("fixture entry write failed")

                    with mock.patch("selfworkflow.installer.os.replace", side_effect=fail_last_entry):
                        if replaced:
                            with self.assertRaises(KeyboardInterrupt):
                                invoke(*command)
                        else:
                            code, output = invoke(*command)
                            self.assertNotEqual(code, 0, output)
                    self.assertTrue(injected)
                    self.assertEqual([path.read_bytes() for path in entries], before)

    def test_clone_uses_only_committed_skill_content_at_a_different_path(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            # Content-addressed releases must preserve even mixed source line endings.
            (source / "skills/example/diagram.svg").write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg">\r\n</svg>\r\n')
            (source / "skills/example/details.md").write_text("First version.\n[diagram](diagram.svg)\n", encoding="utf-8")
            self.sync(source)
            for arguments in (
                ["git", "init", "-q", str(source)],
                ["git", "-C", str(source), "add", ".gitattributes", "SKILL.md", "skills/selfworkflow"],
                ["git", "-C", str(source), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "core.hooksPath=", "commit", "-qm", "complete skill"],
            ):
                subprocess.run(arguments, check=True, capture_output=True)
            clone = Path(folder) / "consumer with spaces"
            subprocess.run(["git", "-c", "core.autocrlf=true", "clone", "-q", "--no-local", str(source), str(clone)], check=True, capture_output=True)
            entry = (clone / "SKILL.md").read_text(encoding="utf-8")
            route = re.search(r"\]\(([^)]+WORKFLOW\.md)\)", entry)[1]
            binding = document_binding((clone / route).parent)
            self.assertIn("First version.", (Path(binding["documentRoot"]) / "methods/example/details.md").read_text(encoding="utf-8"))
            for unwanted in (".venv", "dependencies", "src", "WORKFLOW.md"):
                self.assertFalse((clone / unwanted).exists())

    def test_full_source_clone_can_verify_the_delivered_skill(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            (source / "skills/example/diagram.svg").write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg">\r\n</svg>\r\n')
            (source / "skills/example/details.md").write_text("First version.\n[diagram](diagram.svg)\n", encoding="utf-8")
            self.sync(source)
            for arguments in (
                ["git", "init", "-q", str(source)],
                ["git", "-C", str(source), "add", "."],
                ["git", "-C", str(source), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "core.hooksPath=", "commit", "-qm", "source and delivered skill"],
            ):
                subprocess.run(arguments, check=True, capture_output=True)
            clone = Path(folder) / "full source clone"
            subprocess.run(["git", "-c", "core.autocrlf=true", "clone", "-q", "--no-local", str(source), str(clone)], check=True, capture_output=True)
            code, output = invoke("skill", "check", "--repository", str(clone))
            self.assertEqual(code, 0, output)

    def test_busy_compatibility_output_does_not_switch_the_skill_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            source = repository(folder)
            self.sync(source)
            entry = source / BUNDLE / "WORKFLOW.md"
            before = entry.read_bytes()
            (source / "skills/example/details.md").write_text("Next rule\n", encoding="utf-8")
            with _publication_lock(source / "public"):
                code, output = invoke("skill", "sync", "--repository", str(source))
            self.assertNotEqual(code, 0, output)
            self.assertIn("document-publisher-locked", output)
            self.assertEqual(entry.read_bytes(), before)

    def test_repository_delivery_is_current(self):
        code, output = invoke("skill", "check", "--repository", str(ROOT), "--current-only")
        self.assertEqual(code, 0, output)

    def test_scene_export_review_is_reachable_without_preloading_foliage(self):
        public = ROOT / BUNDLE
        release = documents._bound_release_path(public, (public / "WORKFLOW.md").read_bytes())
        modules = release / "workflow/modules"
        scene = modules / "scene-export.md"
        foliage = modules / "scene-export-grass.md"

        def links(page):
            return {(page.parent / path).resolve()
                    for path in documents._markdown_targets(page.read_text(encoding="utf-8"))}

        self.assertTrue(foliage.is_file())
        self.assertIn(foliage, links(scene))
        for page in (modules / "review.md", release / "methods/cpp-core/METHOD.md"):
            with self.subTest(page=page):
                targets = links(page)
                self.assertIn(scene, targets)
                self.assertNotIn(foliage, targets)
        for page in (ROOT / "SKILL.md", ROOT / "skills/selfworkflow/SKILL.md",
                     release / "WORKFLOW.md", modules / "build.md", modules / "build-unreal.md"):
            with self.subTest(page=page):
                text = page.read_text(encoding="utf-8")
                self.assertNotIn(scene.name, text)
                self.assertNotIn(foliage.name, text)

    def test_ui_search_executes_from_the_bundled_resources_without_the_source_tree(self):
        with tempfile.TemporaryDirectory() as folder:
            published = publish_documents(ROOT, Path(folder) / "public")
            release = Path(published["documentRoot"])
            resources = release / "references/community-skills/ui-ux-pro-max/src/ui-ux-pro-max"
            script = resources / "scripts/search.py"
            self.assertTrue(script.is_file(), "UI instructions require an executable search.py")
            self.assertNotIn(b"\r\n", script.read_bytes())
            self.assertTrue((resources / "data/styles.csv").is_file())
            result = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(script), "minimalism", "--domain", "style", "--max-results", "1"],
                cwd=folder, capture_output=True, text=True, encoding="utf-8", check=True,
            )
            self.assertIn("Found:", result.stdout)
            self.assertNotIn("Error:", result.stdout)
            self.assertNotIn("Found: 0", result.stdout)
            self.assertFalse(list(release.rglob("__pycache__")))


if __name__ == "__main__":
    unittest.main()
