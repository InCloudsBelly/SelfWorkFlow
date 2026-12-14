from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


class CodeQualityScenarioTests(unittest.TestCase):
    def test_scenarios_cover_all_approved_failure_classes(self):
        value = yaml.safe_load(
            (ROOT / "tests/behavioral/scenarios/code-quality.yaml").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(value["schemaVersion"], 1)
        self.assertEqual(
            {scenario["id"] for scenario in value["scenarios"]},
            {
                "downstream-compensation",
                "partial-persistence",
                "stale-recovery-data",
                "shared-path-regression",
                "dirty-worktree",
                "false-noop-success",
                "application-layer-intrusion",
                "test-driven-production-intrusion",
                "local-test-seam",
                "implementation-contract-boundary-drift",
                "in-budget-private-detail",
                "adjacent-diagnostic-subsystem",
                "unplanned-regression-blocker",
                "stable-callers-reverse-dependency",
                "shared-invariant-owner-migration",
                "batch-configuration-write",
                "review-complete-supported-scope",
                "review-publication-lifetime",
                "review-export-combined-changes",
                "review-export-mapping-publication",
                "review-export-identity-only",
                "review-export-source-preservation",
                "review-export-interrupted-write",
                "review-text-builder-scope",
                "review-compact-feature-boundary",
            },
        )
        self.assertTrue(all(scenario["critical"] for scenario in value["scenarios"]))

    def test_review_cases_have_inputs_and_criteria_in_the_existing_rubric(self):
        scenarios = yaml.safe_load(
            (ROOT / "tests/behavioral/scenarios/code-quality.yaml").read_text(encoding="utf-8")
        )["scenarios"]
        rubric = yaml.safe_load(
            (ROOT / "tests/behavioral/rubrics/code-quality.yaml").read_text(encoding="utf-8")
        )
        cases = [case for case in scenarios if case["id"].startswith("review-")]
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertTrue(case["input"].strip())
                self.assertTrue(case["expected"].strip())
                self.assertTrue(set(case["critical"]).issubset(rubric["critical"]))

    def test_skills_are_standalone_generic_and_contain_core_invariants(self):
        code_quality = (ROOT / "skills/code-quality/SKILL.md").read_text(encoding="utf-8")
        workflow_quality = (ROOT / "skills/workflow-quality/SKILL.md").read_text(
            encoding="utf-8"
        )
        change_rules = (ROOT / "skills/code-quality/references/change-rules.md").read_text(encoding="utf-8")
        self.assertIn("references/change-rules.md", code_quality)
        # Keep each guarantee in its owning document. Optional references do not
        # turn first-edit contracts or approval rounds into mandatory steps.
        requirements = {
            "entry": (code_quality, (
                "last-good / first-bad", "状态的生产、转换和消费", "不变量与失效",
                "真正违反约定的责任层", "实际审查按", "不为引用预读整包",
            )),
            "changes": (change_rules, (
                "真实输入和观察点", "落盘、重开或恢复结果", "不能用退出码",
                "全局构建选项", "共享热路径", "兼容性、验证、维护与回退代价",
                "验证失败本身不扩权", "给出具体差异后确认", "暂停受影响编辑",
                "保留无关既有修改与并发工作", "缓存、恢复", "失败保护和恢复",
                "保持无须变化的稳定调用者", "真正共享的不变量", "有界调整",
                "不反向扩张生产架构", "不能为了测试方便擅自增加公共枚举",
                "不要求首次编辑前另建实施契约",
            )),
            "workflow": (workflow_quality, (
                "仍有效的证据", "消费者证据", "不能把缺能力、未执行或部分完成记为通过",
                "保护用户已有修改", "缺失不能伪造或自行豁免",
            )),
        }
        for owner, (document, phrases) in requirements.items():
            with self.subTest(owner=owner):
                for phrase in phrases:
                    self.assertIn(phrase, document)
        combined = code_quality + workflow_quality
        for name, content in (("code-quality", code_quality), ("workflow-quality", workflow_quality)):
            frontmatter = yaml.safe_load(content.split("---", 2)[1])
            self.assertEqual(frontmatter["name"], name)
            self.assertTrue(frontmatter["description"].strip())
        self.assertNotIn("kuaishou", combined.casefold())
        self.assertNotIn(":\\", combined)

    def test_verification_scope_distinguishes_acceptance_from_optional_investigation(self):
        rules = (ROOT / "skills/code-quality/references/change-rules.md").read_text("utf-8")
        self.assertRegex(rules, r"授权内.*影响验收.*直接.*交付.*说明")
        self.assertRegex(rules, r"可选扩查.*先说明.*成本")
        self.assertRegex(rules, r"假设被证伪.*只撤回本次.*独立依据")

    def test_code_quality_supports_read_only_analysis_without_change_rules(self):
        code_quality = (ROOT / "skills/code-quality/SKILL.md").read_text(
            encoding="utf-8"
        )
        catalog = yaml.safe_load(
            (ROOT / "catalog/domains/code-quality.yaml").read_text(encoding="utf-8")
        )
        entry = next(item for item in catalog["entries"] if item["id"] == "code-quality")

        self.assertIn("需要理解代码行为、定位责任层", code_quality)
        self.assertIn("也不自动要求 TDD", code_quality)
        self.assertIn("只读分析不自行扩为代码修改、构建或其他副作用", code_quality)
        self.assertIn("未启用不读图模块或探测服务", code_quality)
        self.assertIn("analyze", entry["selectors"]["operationTypes"])
        self.assertIn("read code", entry["selectors"]["semanticTerms"])

    def test_baseline_records_the_observed_old_rule_failure(self):
        baseline = (ROOT / "docs/provenance/code-quality-baseline.md").read_text(
            encoding="utf-8"
        )
        for phrase in (
            "observed baseline failure",
            "public EMeshPass",
            "test-only enum slot",
            "production Renderer path",
            "narrowest compatible owner-layer change",
        ):
            self.assertIn(phrase, baseline)


if __name__ == "__main__":
    unittest.main()
