"""`docs/design.md` 를 디자인 값의 기준으로 쓰는 지침 계약 (#1547)."""
from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AGENTS = "docs/plugin/agents"


def read(rel_path: str) -> str:
    return (ROOT / rel_path).read_text(encoding="utf-8")


class DesignSourceOfTruthContractTests(unittest.TestCase):
    def test_design_spec_defines_priority_roles_and_theme_mapping(self) -> None:
        spec = read("docs/plugin/design.md")
        for heading in (
            "### design.md 와 목업이 다를 때",
            "### 역할별 규칙과 공통 컴포넌트",
            "### 앱 테마의 모든 색 연결",
            "### 공통 규칙을 바꿀 때",
        ):
            with self.subTest(heading=heading):
                self.assertIn(heading, spec)

    def test_minimal_example_does_not_seed_material_purple(self) -> None:
        spec = read("docs/plugin/design.md")
        self.assertNotIn("#6750A4", spec.upper())
        example = re.search(r"```markdown\n(.*?)```", spec, re.S)
        self.assertIsNotNone(example)
        self.assertNotIn("보라", example.group(1))

    def test_ux_architect_owns_components(self) -> None:
        ux = read(f"{AGENTS}/ux-architect/ux-architect-agent.md")
        designer = read(f"{AGENTS}/designer/designer-agent.md")
        self.assertNotIn("components token은 designer 권한", ux)
        self.assertIn("공통 컴포넌트를 포함한 `docs/design.md` 전체", ux)
        self.assertIn("`docs/design.md` 는 ux-architect 가", designer)

    def test_every_role_links_the_shared_priority(self) -> None:
        for rel_path in (
            f"{AGENTS}/ux-architect/ux-architect-agent.md",
            f"{AGENTS}/designer/designer-agent.md",
            f"{AGENTS}/build-worker/build-worker-agent.md",
            f"{AGENTS}/impl-validator/references/ui-review.md",
            f"{AGENTS}/product-acceptance/product-acceptance-agent.md",
            "skills/impl/impl-routing.md",
        ):
            with self.subTest(path=rel_path):
                self.assertIn("design.md#designmd-와-목업이-다를-때", read(rel_path))

    def test_claude_and_codex_reviews_share_design_checks(self) -> None:
        def section(rel_path: str) -> str:
            text = read(rel_path)
            match = re.search(r"^## design\.md 기준 대조 축\n(.*?)(?=^## |\Z)", text, re.S | re.M)
            self.assertIsNotNone(match, rel_path)
            return match.group(1).strip()

        self.assertEqual(
            section(f"{AGENTS}/impl-validator/references/ui-review.md"),
            section("codex/skills/dcness-impl-validator/references/ui-review.md"),
        )

    def test_impl_without_mockup_still_reads_design_guide(self) -> None:
        routing = read("skills/impl/impl-routing.md")
        skill = read("skills/impl/SKILL.md")
        self.assertIn("목업이 없어도 `docs/design.md`", routing)
        self.assertIn("`docs/design.md`", skill)

    def test_ui_epic_checks_existing_design_guide(self) -> None:
        for rel_path in ("skills/design/SKILL.md", "skills/design-ux/SKILL.md"):
            with self.subTest(path=rel_path):
                self.assertIn("기존 확정 목업, 앱 테마와 대조", read(rel_path))

    def test_completion_criteria_do_not_fall_back_to_mockup_values(self) -> None:
        """완료 조건이 목업 값만 목표로 삼으면 design.md 를 따른 구현을 되돌리거나 반려한다."""
        build_worker = read(f"{AGENTS}/build-worker/build-worker-agent.md")
        acceptance = read(f"{AGENTS}/product-acceptance/product-acceptance-agent.md")
        self.assertNotIn("목업 값 → 구현 값", build_worker)
        self.assertIn("`design.md` 를 따라 목업과 달라진 곳은 고치지 않고", build_worker)
        self.assertNotIn("목표값(목업)", acceptance)
        self.assertIn("목업 대조만 생략하고", acceptance)

    def test_system_stage_checks_design_guide_when_ux_stage_was_skipped(self) -> None:
        system = read("skills/design-system/SKILL.md")
        self.assertIn("대조한 기록이 없으면", system)
        # 바로잡은 목업이 stage 2 PR 범위에서 빠지면 수정이 남지 않는다.
        self.assertIn("3번의 디자인 대조에서 바로잡은 경우: `docs/design.md`", system)

    def test_missing_design_rule_is_not_an_implementation_error(self) -> None:
        for rel_path in (
            f"{AGENTS}/impl-validator/references/ui-review.md",
            "codex/skills/dcness-impl-validator/references/ui-review.md",
        ):
            with self.subTest(path=rel_path):
                self.assertIn("`design.md` 에 규칙이 없고 구현이 확정 목업과 같으면 구현 오류가 아니며", read(rel_path))


if __name__ == "__main__":
    unittest.main()
