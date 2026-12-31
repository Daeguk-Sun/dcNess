"""재실행 범위와 반복 중단을 agent 판단으로 정한다는 지침 계약 테스트."""

from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SHARED = "docs/plugin/agents/_shared/rerun-judgment.md"
PRODUCT_ACCEPTANCE = "docs/plugin/agents/product-acceptance/product-acceptance-agent.md"
BUILD_WORKER = "docs/plugin/agents/build-worker/build-worker-agent.md"
BUILD_WORKER_JOURNEY = "docs/plugin/agents/build-worker/references/journey.md"
ARCH_VALIDATOR = "docs/plugin/agents/architecture-validator/architecture-validator-agent.md"
CODEX_ARCH_VALIDATOR = "codex/skills/dcness-architecture-validator/SKILL.md"
FINISH = "skills/impl-loop/impl-loop-finish.md"
DESIGN_ROUTING = "skills/design/design-routing.md"
TECH_REVIEW_ROUTING = "skills/tech-review/tech-review-routing.md"

# 지침이 다시 실행·재검증 범위를 고르는 구간의 문서. 고정 조건 문장이 돌아오면 안 된다.
GUIDES = (
    PRODUCT_ACCEPTANCE,
    BUILD_WORKER,
    BUILD_WORKER_JOURNEY,
    ARCH_VALIDATOR,
    CODEX_ARCH_VALIDATOR,
    FINISH,
    DESIGN_ROUTING,
    TECH_REVIEW_ROUTING,
    "docs/plugin/agents/module-architect/module-architect-agent.md",
    "docs/plugin/agents/module-architect/templates/impl-task.md",
    "docs/plugin/agents/architecture-validator/templates/review-report.md",
    "docs/plugin/agents/tech-reviewer/tech-reviewer-agent.md",
    "docs/plugin/product-journey.md",
    "docs/plugin/loop-procedure.md",
    "skills/design/SKILL.md",
    "skills/design-system/SKILL.md",
    "skills/design-ux/SKILL.md",
    "skills/impl/impl-finish.md",
    "skills/impl/impl-routing.md",
    "skills/impl-loop/impl-loop-routing.md",
    "skills/spec/SKILL.md",
    "skills/tech-review/SKILL.md",
)

FIXED_CONDITION_PHRASES = (
    "기존 receipt 유무와 무관하게",
    "기존 수렴 receipt와 무관하게",
    "항상 전체 시나리오",
    "`--scenario` 없이 전체 시나리오를 실행한다",
    "전체 시나리오를 한 번 실행해",
    "개정분만 보지 않고",
    "개정분만 보는 것이 아니라",
    "전수 실행에서 생략하지 않는다",
    "전수 검증에서 생략하지 않는다",
    "마지막 task 전수 검증",
    "무진행은 3회",
    "전체 iteration은 12회",
    "hotfix 등으로 stale이면",
    "hotfix로 stale이면",
    "최대 3회",
    "재리뷰 한도는 현행 3회",
    # 도구 출력이 생략을 기계적으로 막던 문장. 생략 여부는 agent 가 정한다.
    "근거가 없다고 출력하면",
    "직전 전체 통과 receipt이고",
    # 설계 문서가 실행 범위를 전체로 고정하던 문장.
    "전체 시나리오 실행 receipt",
)
NUMERIC_LIMIT = re.compile(r"(≤\s*\d|\d\s*cycle|cycle\s*≤)")


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class SharedCriteriaTests(unittest.TestCase):
    def test_shared_doc_states_the_four_scope_behaviours(self) -> None:
        text = read(SHARED)
        for needle in (
            "변경분을 읽고 고른다",
            "스스로 전체로 올린다",
            "다시 하지 않은 이유를 적는다",
            "기록이 없으면 전체로 한다",
            "호출자는 다시 할 범위를 지정할 수 있다",
            "호출자는 넓히는 것을 막지 않는다",
            "가장 최근 결과**일 때만 생략의 근거가 된다",
            "실패하거나 gap 으로 남은 대상은 변경분이 닿는지와 무관하게 생략 후보가 아니다",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_shared_doc_states_the_stop_judgment_without_a_numeric_limit(self) -> None:
        text = read(SHARED)
        for needle in (
            "다시 실행하기 전에 답한다",
            "같은 신호가 다시 나오면 신호를 먼저 의심한다",
            "검사 도구의 오판, 실행 환경, 제품 결함 순서",
            "더 싼 관찰을 먼저 쓴다",
            "관찰 수단부터 보강한다",
            "새 정보가 없으면 멈춘다",
            "서로 다른 실패의 순차 노출은 진전이다",
            "같은 영역이 두 번 연속 지적되면",
            "이 기준은 전체 검증 횟수를 제한하지 않는다",
            "한꺼번에 고친 뒤에도 같은 영역이 다시 지적되면 더 고치지 않고",
            "분류만 바꿔 계속 재시도하지 않는다",
            "숫자 한도를 중단 조건으로 쓰지 않는다",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertIsNone(NUMERIC_LIMIT.search(text))

    def test_shared_doc_lets_the_agent_choose_the_basis_items_and_test_scope(self) -> None:
        text = read(SHARED)
        for needle in (
            "결과가 FAIL 인 전체 실행 안에서 통과한 시나리오",
            "매니페스트가 바뀌었다는 사실만으로 근거가 사라지지 않는다",
            "도구는 근거를 고르거나 거부하지 않는다",
            "이 집계 규칙은 Story 검수 판정과 별개다",
            "### 다시 볼 판정 항목을 고른다",
            "### 수정 중간 단계의 테스트 범위",
            "이번 변경이 닿는 테스트를 먼저 골라 실행한다",
            "마감 직전 커밋에서는 프로젝트의 전체 test·lint·build 를 1회 실행",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_shared_doc_does_not_force_an_output_format(self) -> None:
        text = read(SHARED)
        self.assertIn("형식이 아니라 의미 요구", text)
        self.assertIn("문장 형식은 자유다", text)

    def test_shared_doc_keeps_the_hook_order_untouched(self) -> None:
        text = read(SHARED)
        self.assertIn("harness 가 강제하는 것은 순서", text)
        self.assertIn("검수 agent 는 새 커밋에서 계속 호출된다", text)


class GuideAdoptionTests(unittest.TestCase):
    def test_fixed_condition_sentences_are_gone(self) -> None:
        for path in GUIDES:
            text = read(path)
            for phrase in FIXED_CONDITION_PHRASES:
                with self.subTest(path=path, phrase=phrase):
                    self.assertNotIn(phrase, text)

    def test_no_numeric_retry_limit_remains_as_a_stop_condition(self) -> None:
        # loop-procedure.md 는 재시도와 무관한 수치(git 안전 가드 등)를 함께 담는다.
        for path in (path for path in GUIDES if path != "docs/plugin/loop-procedure.md"):
            with self.subTest(path=path):
                self.assertIsNone(NUMERIC_LIMIT.search(read(path)))

    def test_agents_that_rerun_or_recheck_read_the_shared_criteria(self) -> None:
        for path in (
            PRODUCT_ACCEPTANCE,
            BUILD_WORKER,
            BUILD_WORKER_JOURNEY,
            ARCH_VALIDATOR,
            "docs/plugin/agents/tech-reviewer/tech-reviewer-agent.md",
            FINISH,
            DESIGN_ROUTING,
            "skills/impl/impl-routing.md",
            "skills/impl-loop/impl-loop-routing.md",
            "skills/design-ux/SKILL.md",
            "skills/spec/SKILL.md",
            "skills/tech-review/SKILL.md",
        ):
            with self.subTest(path=path):
                self.assertIn("rerun-judgment.md", read(path))

    def test_product_acceptance_chooses_what_to_rerun_and_records_the_rest(self) -> None:
        text = read(PRODUCT_ACCEPTANCE)
        for needle in (
            "변경분을 읽고",
            "같은 커밋에서 실패한 대상을 변경이 없다는 이유로 건너뛰지 않는다",
            "`skip`이 출력하는 대상별 최근 결과와 근거 뒤 실패 기록은 판단 재료다",
            "--basis-run <근거 실행 id>",
            "근거 있는 승계 PASS로 덮이면 Story 판정은 PASS다",
            "Story 판정 기준이 아니다",
            "판정 항목(기능 assertion, 화면 증거, 가림 판정, 목업 대조)",
            "닿지 않는다는 근거를 댈 수 있으면 다시 실행하지 않고",
            "dcness-product-journey skip",
            "변경분을 계산할 수 없으면 전체를 실행한다",
            "스스로 넓힌다",
            "이유 없이 생략한 대상이 있으면 PASS 하지 않는다",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_convergence_worker_questions_a_repeated_signal_before_rerunning(self) -> None:
        text = read(BUILD_WORKER_JOURNEY)
        for needle in (
            "반복은 횟수로 멈추지 않는다",
            "답이 없으면 다시 실행하지 않는다",
            "신호 자체를 먼저 의심",
            "더 싼 관찰",
            "관찰 수단부터 보강",
            "누적 실행 횟수와 시간",
            "--basis-run <근거 실행 id>",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        worker = read(BUILD_WORKER)
        self.assertIn("이번 변경이 닿는 테스트를 먼저 골라 실행한다", worker)
        self.assertIn("전체 test·lint·build 를 1회 실행", worker)

    def test_evidence_invalidation_keeps_the_order_but_not_a_full_rerun(self) -> None:
        text = read(FINISH)
        self.assertIn("이 순서는 종료 게이트가 강제한다", text)
        self.assertIn("각 단계가 실제로 무엇을 다시 실행·검토할지는 변경분을 읽고 정한다", text)
        self.assertIn("문서만 바뀐 변경처럼 실행 경로에 닿지 않는 변경은 journey를 다시 실행할 이유가 아니다", text)


class ImplPathScopeTests(unittest.TestCase):
    """/impl 경로와 구현 검증 agent 도 실행 범위를 agent 판단으로 둔다."""

    def test_impl_finish_picks_journey_scenarios_and_runs_the_full_suite_once(self) -> None:
        text = read("skills/impl/impl-finish.md")
        for needle in (
            "REQ 에 적힌 매니페스트를 그대로 전부 실행하지 않는다",
            "rerun-judgment.md",
            "프로젝트 전체 test·lint·build 는 마감 candidate 에서 1회 실행한다",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_both_impl_validator_providers_leave_run_scope_to_judgment(self) -> None:
        for path in (
            "docs/plugin/agents/impl-validator/impl-validator-agent.md",
            "codex/skills/dcness-impl-validator/SKILL.md",
        ):
            with self.subTest(path=path):
                text = read(path)
                self.assertIn("전체 실행을 마감 조건으로 요구하지 않는다", text)
                self.assertIn("근거 없이 실행·승계 모두에서 빠졌을 때만 지적한다", text)

    def test_impl_task_template_does_not_fix_the_run_scope(self) -> None:
        text = read("docs/plugin/agents/module-architect/templates/impl-task.md")
        self.assertIn("실행 범위를 정하지 않는다", text)
        self.assertIn("rerun-judgment.md", text)

    def test_legacy_manifest_split_is_judged_not_converted_in_bulk(self) -> None:
        journey = read("docs/plugin/product-journey.md")
        self.assertIn("전체 실행 전에 시나리오로 나눌지 판단한다", read(SHARED))
        self.assertIn("그 매니페스트를 시나리오로 나눌지 판단한다", journey)
        self.assertIn("일괄 변환하는 도구는 두지 않는다", journey)

    def test_scenario_description_names_the_path_it_passes_through(self) -> None:
        for path in (
            "docs/plugin/product-journey.md",
            "docs/plugin/agents/module-architect/module-architect-agent.md",
            "docs/plugin/agents/module-architect/templates/impl-task.md",
            BUILD_WORKER_JOURNEY,
        ):
            with self.subTest(path=path):
                self.assertIn("지나는 화면·상태·데이터·외부 연동", read(path))
        self.assertIn("기계적으로 대조하는 데 쓰지 않는다", read("docs/plugin/product-journey.md"))

    def test_shared_doc_scopes_the_full_run_to_this_work(self) -> None:
        text = read(SHARED)
        self.assertIn("여기서 전체는 이번 작업이 확인해야 하는 대상 전체다", text)
        self.assertIn("메인 worktree 양쪽의 실행 기록을 읽는다", text)


class CommandExampleTests(unittest.TestCase):
    """지침의 명령 예시는 실행 도구의 필수 인자를 빠뜨리지 않는다."""

    def test_journey_command_examples_with_options_name_the_manifest(self) -> None:
        example = re.compile(r"`dcness-product-journey (?:run|skip) --[^`]*`")
        found = 0
        for path in (PRODUCT_ACCEPTANCE, BUILD_WORKER_JOURNEY, FINISH, "skills/acceptance/SKILL.md"):
            for match in example.finditer(read(path)):
                found += 1
                with self.subTest(path=path, example=match.group(0)):
                    self.assertIn("--config ", match.group(0))
        self.assertGreaterEqual(found, 5)

    def test_skip_examples_carry_a_reason(self) -> None:
        example = re.compile(r"`dcness-product-journey skip --[^`]*`")
        for path in (PRODUCT_ACCEPTANCE, BUILD_WORKER_JOURNEY):
            matches = example.findall(read(path))
            self.assertTrue(matches, path)
            for text in matches:
                with self.subTest(path=path, example=text):
                    self.assertIn("--reason ", text)


class ProviderParityTests(unittest.TestCase):
    """Claude 경로와 Codex 경로의 설계 검증 지침이 같은 내용을 담는다."""

    def _sentence(self, text: str, start: str) -> str:
        begin = text.index(start)
        return text[begin : text.index("만들지 않는다.", begin)]

    def test_revision_scope_sentence_is_identical_for_both_providers(self) -> None:
        start = "revision mode 와 FAIL 뒤 재검증에서는 직전 통과·검증 결과 이후의 변경분을 읽고"
        self.assertEqual(
            self._sentence(read(ARCH_VALIDATOR), start),
            self._sentence(read(CODEX_ARCH_VALIDATOR), start),
        )

    def test_last_task_and_retry_ownership_match_for_both_providers(self) -> None:
        for needle in (
            "Story 마지막 task 의 종합 검증이 Story AC 전항목을 덮는가",
            "어느 task 의 증거로 덮는지와 닿지 않는 이유",
            "재시도를 계속할지 정하지 않는다",
            "새 시도의 근거처럼 표현하지 않는다",
            "다시 검토하지 않은 산출물의 이유",
        ):
            for path in (ARCH_VALIDATOR, CODEX_ARCH_VALIDATOR):
                with self.subTest(path=path, needle=needle):
                    self.assertIn(needle, read(path))


class SingleRetrySourceTests(unittest.TestCase):
    def test_new_dependency_reentry_rule_lives_in_one_document(self) -> None:
        routing = read(DESIGN_ROUTING)
        tech_review = read(TECH_REVIEW_ROUTING)
        self.assertIn("이 경로의 재진입 기준은 본 문서 한 곳이 소유한다", routing)
        self.assertIn("design-routing.md#재시도-판단", tech_review)
        self.assertIn("본 문서는 별도 횟수를 두지 않는다", tech_review)



class TaskPassAndCloseCheckTests(unittest.TestCase):
    """작업별 PASS 는 관련 검사로 판정하고 프로젝트 전체 검사는 PR 마감에서 한 번 실행한다."""

    def test_shared_doc_separates_task_pass_from_the_close_check(self) -> None:
        text = read(SHARED)
        for needle in (
            "작업별 PASS 는 그 작업의 변경이 닿는 검사로 판정한다",
            "한 PR 에 작업이 여러 개여도 프로젝트 전체 검사는 마감에서 한 번 실행한다",
            "실패한 검사부터 다시 실행한다",
            "검사 명령, 대상, 종료 코드",
            "도구가 이전 결과를 재사용했는지 실제로 다시 실행했는지",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_design_keeps_close_checks_separate_from_task_requirements(self) -> None:
        for path in (
            "docs/plugin/agents/system-architect/templates/epic-architecture.md",
            "docs/plugin/agents/module-architect/templates/impl-task.md",
            "docs/plugin/agents/module-architect/module-architect-agent.md",
            "docs/plugin/agents/architecture-validator/architecture-validator-agent.md",
            "codex/skills/dcness-architecture-validator/SKILL.md",
        ):
            with self.subTest(path=path):
                self.assertRegex(read(path), r"마감[^\n]*(개별|작업)|작업별[^\n]*마감")
        self.assertIn("개별 작업에 명시된 필수 검사는 유지한다", read(SHARED))

    def test_build_worker_does_not_run_the_full_check_for_each_task_pass(self) -> None:
        text = read(BUILD_WORKER)
        self.assertIn("개별 task PASS 를 위해 프로젝트 전체 검사를 실행하지 않는다", text)
        self.assertNotIn("마감 절차에 따라 최종 커밋에서 전체 test·lint·build 를 1회 실행합니다", text)
        report = read("docs/plugin/agents/build-worker/templates/build-worker-report.md")
        self.assertIn("검사 명령·대상·종료 코드", report)
        self.assertIn("범위를 넓힌 이유", report)

    def test_dcness_self_keeps_local_runs_selective_and_preserves_exit_codes(self) -> None:
        text = read("CLAUDE.md")
        self.assertIn("하위 agent 에 구현을 맡길 때도 이 기준을 prompt 에 전달한다", text)
        self.assertIn("전체 suite 를 실행할 때는 처음부터 종료 코드와 출력을 보존한다", text)
        self.assertNotIn("; echo $?`", text)

    def test_review_fixes_stay_selective_and_the_final_candidate_gets_one_full_check(self) -> None:
        self.assertIn("재사용할 수 있는 전체 검사 성공 기록이 없으면 전체 검사를 1회 실행한다", read(SHARED))
        self.assertIn("커밋·작업 파일·설정·명령·실행 환경이 모두 같다고 확인될 때만", read(SHARED))
        for path in (FINISH, "skills/impl/impl-finish.md"):
            with self.subTest(path=path):
                text = read(path)
                self.assertIn("재사용할 수 있는 전체 검사 성공 기록이 없으면", text)
                self.assertIn("절차로 전체 검사를 1회 실행한다", text)
                self.assertIn("이전 candidate의 성공 기록은", text)
                close = text.split("## 마감 검사와 push", 1)[1].split("\n## ", 1)[0]
                self.assertIn("마감 검사에는 프로젝트 전체 test·lint·build 가 포함됩니다", close)
                self.assertNotIn("첫 리뷰 전이든 리뷰 수정 뒤든", close)
                self.assertIn("impl-validator가 PASS한 뒤", close)
                self.assertIn("전체 검사 결과가 필요하면 리뷰 전에", close)
        self.assertIn("해당 범위의 검사 결과를 리뷰 전에", read(FINISH))

    def test_review_and_closing_evidence_are_distinct_for_both_providers(self) -> None:
        for path in (FINISH, "skills/impl/impl-finish.md"):
            with self.subTest(path=path):
                header = "### 격리 review" if path == FINISH else "## 격리 holistic `impl-validator`"
                review = read(path).split(header, 1)[1].split("\n## ", 1)[0]
                self.assertIn("rerun-judgment.md#수정-중간-단계의-테스트-범위", review)
                self.assertIn("검사 범위와 근거", review)
        for path in (
            "docs/plugin/agents/impl-validator/impl-validator-agent.md",
            "codex/skills/dcness-impl-validator/SKILL.md",
        ):
            with self.subTest(path=path):
                guide = read(path)
                self.assertIn("전체 재독과 전체 검사 실행은 별개", guide)
                self.assertIn("필수 검사", guide)
                self.assertIn("마감 검사", guide)

    def test_main_direct_impl_reads_the_rerun_scope_when_a_check_fails(self) -> None:
        text = read("skills/impl/SKILL.md")
        self.assertIn("검사가 실패하면 [`rerun-judgment.md`의 테스트 범위]", text)
        self.assertIn("첫 실행부터 검사 명령·대상·종료 코드와 출력을 남겨", text)


if __name__ == "__main__":
    unittest.main()
