"""Acceptance skill MVP contract tests."""
from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AcceptanceSkillContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.skill = ROOT / "skills" / "acceptance" / "SKILL.md"
        self.routing = ROOT / "skills" / "acceptance" / "acceptance-routing.md"
        self.impl_loop = ROOT / "skills" / "impl-loop" / "impl-loop-finish.md"

    def test_acceptance_skill_exists_as_story_epic_mvp(self) -> None:
        text = self.skill.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^name:\s*acceptance$")
        self.assertIn("story issue", text)
        self.assertIn("epic issue", text)
        self.assertIn("`docs/index.md`", text)
        self.assertIn("`docs/epics/<epic>/stories.md`", text)
        self.assertIn("`docs/decisions/`", text)
        self.assertIn("구현 PR 목록", text)
        self.assertIn("STORY_ACCEPTANCE", text)
        self.assertIn("EPIC_ACCEPTANCE", text)
        self.assertNotIn("SPEC_ACCEPTANCE", text)
        self.assertIn("full E2E", text)
        self.assertIn("MVP 범위", text)
        self.assertIn("mock-only green", text)

    def test_acceptance_routing_defines_pass_fail_without_auto_mutation(self) -> None:
        text = self.routing.read_text(encoding="utf-8")
        self.assertIn("product-acceptance:STORY_ACCEPTANCE", text)
        self.assertIn("product-acceptance:EPIC_ACCEPTANCE", text)
        self.assertIn("PASS", text)
        self.assertIn("FAIL", text)
        self.assertIn("ESCALATE", text)
        self.assertIn("자동 수정", text)
        self.assertIn("GitHub issue 를 만들지 않는다", text)
        self.assertIn("묻지 않고 `/to-issue`", text)

    def test_story_and_epic_depth_are_distinct(self) -> None:
        skill = self.skill.read_text(encoding="utf-8")
        routing = self.routing.read_text(encoding="utf-8")
        for text in (skill, routing):
            self.assertIn("AC / PR / test evidence", text)
            self.assertIn("동작 증거", text)
            self.assertIn("mock-only green", text)
            self.assertIn("Epic 완료 기준", text)
            self.assertIn("Story AC", text)
            self.assertIn("cross-story gap", text)
            self.assertIn("security/ops risk", text)

    def test_acceptance_recognizes_automated_behavior_evidence(self) -> None:
        skill = self.skill.read_text(encoding="utf-8")
        routing = self.routing.read_text(encoding="utf-8")

        for text in (skill, routing):
            self.assertIn("동작 증거", text)
            self.assertIn("정적 타입검사", text)
            self.assertIn("실데이터(non-mock) 통합 테스트", text)
            self.assertIn("UI 자동화", text)
            self.assertIn("API/CLI smoke", text)
            self.assertIn("사람 E2E", text)
            self.assertIn("mock-only green", text)

    def test_acceptance_accepts_ui_mock_and_screen_evidence_inputs(self) -> None:
        text = self.skill.read_text(encoding="utf-8")
        for needle in (
            "확정 목업 경로",
            "구현 화면 스크린샷",
            "화면 증거",
            "UI 목업 정합",
            "레이아웃 계층",
            "상태(default/empty/error",
            "토큰",
            "화면 증거 부재",
            "목업 불일치",
        ):
            self.assertIn(needle, text)

    def test_acceptance_requires_visual_attribute_list_states_and_seed_coverage(self) -> None:
        skill = self.skill.read_text(encoding="utf-8")
        routing = self.routing.read_text(encoding="utf-8")
        for text in (skill, routing):
            self.assertIn("텍스트 형식, 정렬·폭, 행 높이·간격", text)
            self.assertIn("시각 속성 일치/불일치 목록", text)
            self.assertIn("사용자 수용 근거가 없고 값으로 허용 오차 안임을 확인하지 않은 한 `목업 불일치` 또는 `디자인 기준 불일치` gap", text)
            self.assertIn("목업 프레임의 입력 형태", text)
            self.assertIn("`검수 증거 부족` gap", text)

    def test_acceptance_recognizes_user_flow_fit_as_separate_axis(self) -> None:
        skill = self.skill.read_text(encoding="utf-8")
        routing = self.routing.read_text(encoding="utf-8")

        for text in (skill, routing):
            self.assertIn("사용자 동선", text)
            self.assertIn("대상 사용자", text)
            self.assertIn("입력/진행 동선", text)
            self.assertIn("내부 schema", text)
            self.assertIn("체크리스트가 아니라", text)
            self.assertIn("개발자용 CLI/API", text)

    def test_inline_acceptance_owns_cross_pr_story_behavior(self) -> None:
        text = self.impl_loop.read_text(encoding="utf-8")
        self.assertIn("여러 PR이 합쳐진 story 동작", text)
        self.assertIn("여러 story가 합쳐진 epic 동작", text)
        self.assertIn("product-acceptance가 맡는다", text)
        self.assertIn("mock-only green/동작 증거 부족", text)
        self.assertIn("사용자 동선 부적합/내부 계약 노출", text)

    def test_inline_acceptance_injects_ui_mock_and_screen_evidence(self) -> None:
        text = (
            ROOT / "skills" / "impl-loop" / "impl-loop-finish.md"
        ).read_text(encoding="utf-8")
        for needle in (
            "확정 목업 경로",
            "구현 화면 스크린샷",
            "화면 증거",
            "화면 증거 부재",
            "목업 불일치",
        ):
            self.assertIn(needle, text)

    def test_lite_impl_is_not_forced_into_acceptance(self) -> None:
        text = self.skill.read_text(encoding="utf-8")
        self.assertIn("direct `/impl`", text)
        self.assertIn("강제하지 않는다", text)

    def test_acceptance_prefers_design_surface_and_valid_mermaid(self) -> None:
        skill = self.skill.read_text(encoding="utf-8")
        routing = self.routing.read_text(encoding="utf-8")

        self.assertIn("설계 산출물 작성/수정 → `/design`", skill)
        self.assertNotIn("`/architect-loop`", skill)

        self.assertIn('TAX --> NEXT1["/impl · /design · /spec · /ux', routing)
        self.assertNotIn("TAX --> NEXT1[/impl", routing)

        self.assertIn("성능 병목 / 리팩토링 필요 | `/to-issue` 후보 + `/impl` 또는 `/design`", routing)
        self.assertIn("보안 / 권한 / 데이터 리스크 | `/to-issue` 후보 + `/design` 또는 사용자 위임", routing)
        self.assertIn("사용자 동선 부적합 / 내부 계약 노출", routing)
        self.assertNotIn("performance improvement loop", routing)
        self.assertNotIn("security deep-dive", routing)

    def test_public_surface_tracks_acceptance_as_lifecycle_default(self) -> None:
        script = (ROOT / "scripts" / "check_public_surface.mjs").read_text(
            encoding="utf-8"
        )
        positioning = (ROOT / "docs" / "plugin" / "positioning.md").read_text(
            encoding="utf-8"
        )
        default_match = re.search(r"defaultSkills:\s*\[([^\]]+)\]", script)
        advanced_match = re.search(r"advancedSkills:\s*\[([^\]]+)\]", script)
        self.assertIsNotNone(default_match)
        self.assertIsNotNone(advanced_match)
        self.assertIn("'acceptance'", default_match.group(1))
        self.assertNotIn("'acceptance'", advanced_match.group(1))
        self.assertIn("`/acceptance`", positioning)
        self.assertIn("제품 검수", positioning)


class LastStoryEpicCloseContractTests(unittest.TestCase):
    """story 를 세션마다 하나씩 마감해도 마지막 story 에서 Epic 마감이 시작되는 계약."""

    def setUp(self) -> None:
        self.finish = (ROOT / "skills" / "impl-loop" / "impl-loop-finish.md").read_text(encoding="utf-8")
        self.acceptance = (ROOT / "skills" / "acceptance" / "SKILL.md").read_text(encoding="utf-8")

    def test_last_story_is_judged_by_stories_and_sub_issues_not_run_scope(self) -> None:
        section = self.finish.split("## Epic 마지막 Story 판정", 1)[1].split("\n## ", 1)[0]
        self.assertIn("sub_issues", section)
        self.assertIn("`stories.md`", section)
        self.assertIn("`scope`로 정하지 않는다", section)
        self.assertIn("빠진 issue 번호를 보고", section)
        self.assertIn("EPIC_ACCEPTANCE", section)

    def test_held_epic_close_keeps_story_pr_and_resumes_with_acceptance(self) -> None:
        section = self.finish.split("## Epic 마지막 Story 판정", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`Closes #story`만", section)
        self.assertIn("STORY_ACCEPTANCE", section)
        self.assertIn("Epic issue 본문은 체크하지 않고", section)
        self.assertIn("/acceptance epic", section)
        self.assertIn("story PR을 다시 만들지 않으며", section)
        self.assertIn("/next-work", section)

    def test_representative_flow_is_triggered_by_last_story_judgment(self) -> None:
        flow = self.finish.split("## 대표 사용자 흐름과 Epic 결과 요약", 1)[1]
        self.assertIn("(#epic-마지막-story-판정)", flow.split("###", 1)[0])

    def test_epic_issue_receives_result_and_single_close_trailer(self) -> None:
        audit = self.finish.split("## target GitHub issue AC close audit", 1)[1].split("\n## ", 1)[0]
        self.assertIn("Epic issue도 대상", audit)
        self.assertIn("QA PR에만, 없으면 마지막 story PR에만", audit)
        resume = self.acceptance.split("### story를 모두 머지한 뒤 Epic 마감 재개", 1)[1].split("\n### ", 1)[0]
        self.assertIn("story PR은 다시 만들지 않는다", resume)
        self.assertIn("남은 검수 항목", resume)
        self.assertIn("다시 해 통과했을 때만", resume)
        self.assertIn("--require-complete", resume)


if __name__ == "__main__":
    unittest.main()
