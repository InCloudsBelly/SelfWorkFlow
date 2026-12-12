"""Verify the standalone writing method and its optional maintainer checkout."""

from pathlib import Path
import runpy
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "extensions/knowledge/selfopenwiki/scripts/bundle-humanizer.py"
LOCK = ROOT / "dependencies/locks/selfopenwiki.lock.yaml"


class WikiWritingTests(unittest.TestCase):
    def test_writing_lock_and_offline_method_match_the_pinned_skill(self):
        skill = yaml.safe_load(LOCK.read_text(encoding="utf-8"))["writingSkill"]
        tool = runpy.run_path(str(SCRIPT))
        self.assertEqual(skill["path"], tool["SOURCE"])
        self.assertEqual(skill["url"], tool["URL"])
        self.assertEqual(skill["revisionSource"], "parent-gitlink")
        bundle = ROOT / skill["bundle"]
        self.assertEqual(bundle, tool["TARGET"])
        text = bundle.read_text(encoding="utf-8")
        self.assertIn("name: humanizer-zh", text)
        self.assertIn("MIT License", text)
        if (ROOT / ".git").exists():
            pin = subprocess.check_output(
                ["git", "rev-parse", ":" + skill["path"]], cwd=ROOT, encoding="utf-8",
            ).strip()
            self.assertIn(f"/tree/{pin})", text)
        if (ROOT / skill["path"] / ".git").exists():
            self.assertEqual(text, tool["render"]())

    def test_packaged_method_matches_standalone_copy(self):
        source = ROOT / "skills/wiki-workflow/references"
        public = ROOT / "skills/selfworkflow/references/public"
        from selfworkflow.documents import document_binding

        release = Path(document_binding(public)["documentRoot"])
        packaged = release / "methods/wiki-workflow/references"
        for name in ("chinese-editing.md", "humanizer-zh.md"):
            with self.subTest(name=name):
                self.assertEqual(
                    (source / name).read_text(encoding="utf-8"),
                    (packaged / name).read_text(encoding="utf-8"),
                )
