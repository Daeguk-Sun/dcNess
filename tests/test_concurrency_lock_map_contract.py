"""설계 단계 실행 단위·잠금 지도 작성 규칙과 architecture-validator 검사 계약 회귀."""
from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

MODULE_ARCHITECT = "docs/plugin/agents/module-architect/module-architect-agent.md"
IMPL_TEMPLATE = "docs/plugin/agents/module-architect/templates/impl-task.md"
EPIC_TEMPLATE = "docs/plugin/agents/system-architect/templates/epic-architecture.md"
CLAUDE_VALIDATOR = "docs/plugin/agents/architecture-validator/architecture-validator-agent.md"
CODEX_VALIDATOR = "codex/skills/dcness-architecture-validator/SKILL.md"

MAP = "실행 단위·잠금 지도"


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


class ConcurrencyLockMapContractTests(unittest.TestCase):
    def test_epic_template_has_map_section_with_reasoned_not_applicable(self) -> None:
        text = read(EPIC_TEMPLATE)
        self.assertIn(f"## {MAP}", text)
        for needle in ("보호 대상", "묶인 작업", "사용자 체감 경로", "기다릴 수 있는 작업", "해당 없음", "사유"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_module_architect_writes_map_reference_comparison_and_contention_req(self) -> None:
        text = read(MODULE_ARCHITECT)
        for needle in (
            MAP,
            "기다릴 수 있는 작업",
            "참고 구현",
            "동작 신호",
            "동작 시점",
            "경합 상황",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_impl_template_requires_contention_scenario_for_time_based_req(self) -> None:
        text = read(IMPL_TEMPLATE)
        self.assertIn("시간 기준", text)
        self.assertIn("경합 상황", text)
        self.assertIn("공유하는 작업이 없으면 원래 시간 기준만 검증한다", text)
        self.assertIn("적용 조건을 스스로 한정했으면", text)

    def test_module_architect_respects_ac_scoped_timing_condition(self) -> None:
        text = " ".join(read(MODULE_ARCHITECT).split())
        self.assertIn("적용 조건을 스스로 한정했으면", text)

    def test_module_architect_accepts_equivalent_existing_description(self) -> None:
        text = " ".join(read(MODULE_ARCHITECT).split())
        self.assertIn("동등한 서술이 있으면 그것으로 충족한다", text)
        self.assertIn("신규·기존 문서 모두", text)

    def test_both_validators_check_four_principles_and_fail_on_missing_map(self) -> None:
        for relative in (CLAUDE_VALIDATOR, CODEX_VALIDATOR):
            text = read(relative)
            for needle in (
                MAP,
                "보호할 데이터 단위",
                "네트워크 호출",
                "관계없는 작업",
                "사용자 체감 경로",
                "지도 누락",
                "`TASK_LOCAL`",
            ):
                with self.subTest(file=relative, needle=needle):
                    self.assertIn(needle, text)
            axis = " ".join(text.split(f"\n- {MAP}:", 1)[1].split("\n- ", 1)[0].split())
            with self.subTest(file=relative, check="missing map fails in the same rule"):
                self.assertIn("지도 누락", axis)
                self.assertIn("FAIL", axis)
                self.assertIn("revision", axis)
            with self.subTest(file=relative, check="contention only when sharing"):
                self.assertIn("공유하는 작업이 없으면 경합 검증을 요구하지 않는다", axis)
            with self.subTest(file=relative, check="needed consistency wait is not a violation"):
                self.assertIn("공유 자체는 조사 신호로만 본다", axis)
            with self.subTest(file=relative, check="unfilled template counts as missing"):
                self.assertIn("양식의 칸만 있고", axis)
            with self.subTest(file=relative, check="AC-scoped timing condition respected"):
                self.assertIn("적용 조건을 스스로 한정했으면", axis)
                self.assertIn("그 조건 밖의 경합 검증은 요구하지 않는다", axis)


if __name__ == "__main__":
    unittest.main()
