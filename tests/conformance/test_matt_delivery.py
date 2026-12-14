from pathlib import Path
import re
import tempfile
import unittest

import yaml

from selfworkflow.adapters import _copy_matt_skills
from selfworkflow.documents import _markdown_targets, publish_documents


ROOT = Path(__file__).resolve().parents[2]


class MattDeliveryTests(unittest.TestCase):
    """Exercise the importer and cloneable document consumer, not model routing."""

    def test_runtime_publishes_workflow_owned_pr_and_retro_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary)
            _copy_matt_skills(ROOT, destination, include_grill_me=False)
            for name in ("pr", "retro"):
                with self.subTest(name=name):
                    published = destination / "skills/matt-pocock" / name / "SKILL.md"
                    self.assertTrue(published.is_file(), name)
                    local = ROOT / "workflow/skills" / name / "SKILL.md"
                    self.assertEqual(published.read_text("utf-8"), local.read_text("utf-8"))
                    metadata = yaml.safe_load(published.read_text("utf-8").split("---", 2)[1])
                    self.assertEqual(metadata["name"], name)
                    self.assertEqual(metadata.get("disable-model-invocation", False), name == "retro")
            self.assertTrue((destination / "skills/matt-pocock/LICENSE").is_file())

    def test_cloneable_documents_include_delivery_routes_and_optional_methods(self):
        with tempfile.TemporaryDirectory() as temporary:
            release = Path(publish_documents(ROOT, Path(temporary) / "public")["documentRoot"])
            workflow = (release / "WORKFLOW.md").read_text("utf-8")
            self.assertIn("methods/INDEX.md", workflow)
            self.assertNotIn("workflow/modules/delivery.md", workflow)
            self.assertIn("methods/in-your-own-words/METHOD.md", _markdown_targets(workflow))
            self.assertRegex(workflow, r"仅在明确要求复述需求.*复述方法")
            methods = release / "methods"
            index = (methods / "INDEX.md").read_text("utf-8")
            for directory in (
                "in-your-own-words", "matt-pocock/grilling", "matt-pocock/retro",
                "implement-spec", "matt-pocock/pr",
            ):
                name = Path(directory).name
                with self.subTest(method=name):
                    links = re.findall(rf"\[{re.escape(name)}\]\(([^)]+)\)", index)
                    self.assertEqual(links, [f"{directory}/METHOD.md"])
                    method = (methods / links[0]).read_text("utf-8")
                    _, header, body = method.split("---", 2)
                    self.assertEqual(yaml.safe_load(header)["name"], name)
                    # Direct readers need these rules even if they never open delivery.md.
                    if name == "in-your-own-words":
                        self.assertRegex(body, r"Grilling.*共识")
                        self.assertIn("失效假设", body)
                        self.assertIn("确认共识前不实施", body)
                        self.assertIn("独立复核", body)
                    elif name == "retro":
                        self.assertIn("普通复盘只读", body)
                        self.assertRegex(body, r"明确要求修复.*原责任范围.*防复发.*验证")
                        self.assertIn("业务纠错不授权改写工作流", body)
                        self.assertIn("纠错不自动启动消融", body)

            modules = release / "workflow/modules"
            optional = (modules / "optional-integrations.md").read_text("utf-8")
            self.assertIn("delivery.md", _markdown_targets(optional))
            delivery = (modules / "delivery.md").read_text("utf-8")
            for directory in ("implement-spec", "matt-pocock/pr", "matt-pocock/retro", "in-your-own-words"):
                with self.subTest(delivery=directory):
                    self.assertIn(f"../../methods/{directory}/METHOD.md", _markdown_targets(delivery))
            spec = (release / "methods/implement-spec/METHOD.md").read_text("utf-8")
            metadata = yaml.safe_load(spec.split("---", 2)[1])
            self.assertEqual(metadata["metadata"]["activation"], "task-conditional")
            # Agent-policy selection may be implicit; the Host contract stays explicit.
            contract = yaml.safe_load(spec.split("```yaml\n", 1)[1].split("\n```", 1)[0])
            self.assertEqual(contract["activation"], "explicit")
            self.assertEqual(contract["minimumTickets"], 2)
