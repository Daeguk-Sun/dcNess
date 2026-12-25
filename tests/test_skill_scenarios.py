"""Skill/agent 자연어 룰 회귀 테스트 (이슈 #521).

skill·agent 문서의 catastrophic 자연어 룰이 문서 리팩터링 중 사라지면 FAIL 한다.
LLM 호출 없이, 문서에 핵심 룰 문구(닻)가 존속하는지만 assertIn/정규식으로 검증한다.

설계 원칙 (이슈 #521 AC #4 + CLAUDE.md 안티패턴 3 정합):
- agent 의 *런타임 출력 형식*을 강제하지 않는다. 문서에 룰이 존속하는지만 본다.
  즉 catastrophic *행동*(시퀀스 / false-clean / TaskCreate / phase prose / 5줄 echo)의
  문서적 보존만 검증한다.
- anchor 는 의미 최소 단위로 잡는다. 긴 문장을 통째로 박지 않는다 — 정상 리워딩에는 안 깨지고
  룰의 *의미*가 사라질 때만 FAIL 하도록.

대상 = 필수 3개 skill: /impl · /impl-loop · /init-dcness (시나리오 1~5).
manifest drift(시나리오 6)와 합성 trace fixture 는 본 scope 밖(follow-up).
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SkillScenarioRegressionTests(unittest.TestCase):
    """이슈 #521 시나리오 1~5 — catastrophic 자연어 룰 anchor 존속 검증."""

    def setUp(self) -> None:
        self.impl_skill = (ROOT / "skills" / "impl" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        self.impl_finish = (
            ROOT / "skills" / "impl" / "impl-finish.md"
        ).read_text(encoding="utf-8")
        self.impl_contract = self.impl_skill + "\n" + self.impl_finish
        self.impl_routing = (ROOT / "skills" / "impl" / "impl-routing.md").read_text(
            encoding="utf-8"
        )
        self.impl_loop_skill = (
            ROOT / "skills" / "impl-loop" / "SKILL.md"
        ).read_text(encoding="utf-8")
        self.impl_loop_finish = (
            ROOT / "skills" / "impl-loop" / "impl-loop-finish.md"
        ).read_text(encoding="utf-8")
        self.impl_loop_contract = (
            self.impl_loop_skill + "\n" + self.impl_loop_finish
        )
        self.impl_loop_routing = (
            ROOT / "skills" / "impl-loop" / "impl-loop-routing.md"
        ).read_text(encoding="utf-8")
        self.build_worker = (
            ROOT / "docs" / "plugin" / "agents" / "build-worker" / "build-worker-agent.md"
        ).read_text(encoding="utf-8")
        self.git_spec = (ROOT / "docs" / "plugin" / "git-spec.md").read_text(
            encoding="utf-8"
        )
        self.init_doc = (ROOT / "commands" / "init-dcness.md").read_text(
            encoding="utf-8"
        )

    # ----- 시나리오 1 — /impl 소유자 1회 선택 + 반대 진영 리뷰 -----
    def test_impl_selects_one_owner_and_opposite_review(self) -> None:
        """/impl selects one owner before mutation and crosses camps for review."""
        for needle in (
            "구현 소유자를 첫 source edit 전에 한 번만",
            "애매하면 main-direct",
            "headless one-shot",
            "중간 handoff",
            "impl-validator",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.impl_contract)

        for needle in (
            "내부 소유권",
            "단순·애매한 작업은 main-direct",
            "중간 handoff를 금지",
            "terminal receipt",
            "실제 구현 성공 provider",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.impl_routing)

    def test_impl_loop_single_build_worker_sequence_keeps_order(self) -> None:
        """/impl-loop preserves build-worker task commits → merged validation.

        구현 또는 merged validation 이 빠지거나 순서가 바뀌면 false-clean 회귀(#431)로 직결된다.
        """
        self.assertLess(
            self.impl_loop_contract.index("build-worker"),
            self.impl_loop_contract.index("impl-validator"),
        )
        self.assertIn("단일 구현 엔진 `build-worker`", self.impl_loop_skill)
        self.assertIn("action=story-pr", self.impl_loop_skill)

    # ----- 시나리오 2a — build-worker phase prose 3개 -----
    def test_build_worker_requires_three_phase_prose_files(self) -> None:
        """build-worker 는 build-test.md / build-impl.md / build-validate.md 3개 phase prose 를 남겨야 한다.

        phase prose 누락은 false-clean 의 대표 회귀 — 누락 시 blocked 강등이 룰이다.
        """
        for name in ("build-test.md", "build-impl.md", "build-validate.md"):
            self.assertIn(name, self.build_worker)
        # phase prose 3개 작성 의무. 작성 뒤 `ls` 재확인은 요구하지 않는다.
        self.assertIn("phase prose", self.build_worker)
        self.assertIn("3개를 모두 쓴다", self.build_worker)
        report = (
            ROOT
            / "docs/plugin/agents/build-worker/templates/build-worker-report.md"
        ).read_text(encoding="utf-8")
        self.assertNotIn("`ls <run_dir>", self.build_worker)
        self.assertNotIn("`ls`로 확인", self.build_worker + report)
        self.assertNotIn("phase prose ls", report)
        # impl-loop 안티패턴 — phase prose 부재 시 blocked 강등.
        self.assertIn("phase prose 3개", self.impl_loop_contract)

    # ----- 시나리오 2a-2 — build-worker 결론 enum 노출 정합 -----
    def test_build_worker_conclusion_enums_consistent_with_template(self):
        """agent 본문과 report 템플릿의 결론 enum 집합이 갈라지면 worker 가 템플릿 쪽
        구식 enum 으로 보고해 다음 호출 판단이 오분기된다 (리뷰 P2 실측 — VALIDATION_BLOCKED 누락)."""
        template = (
            ROOT / "docs" / "plugin" / "agents" / "build-worker" / "templates" / "build-worker-report.md"
        ).read_text(encoding="utf-8")
        for enum in (
            "PASS", "SPEC_GAP_FOUND", "TESTS_FAIL",
            "VALIDATION_BLOCKED", "IMPLEMENTATION_ESCALATE",
        ):
            self.assertIn(enum, self.build_worker)
            self.assertIn(enum, template)

    def test_test_agents_do_not_close_core_ac_with_mock_only_green(self) -> None:
        """테스트 생성/경량 구현 단계가 mock-only green 을 핵심 AC 증거로 남기지 않도록 닻을 둔다."""
        for needle in ("동작 증거", "mock-only", "핵심 AC"):
            self.assertIn(needle, self.build_worker)

    # ----- 시나리오 3 — false-clean 차단 -----
    def test_false_clean_downgrades_to_blocked(self) -> None:
        """worker/validator 흔적 없이 clean 표기 금지 — false-clean → blocked 강등 (#431)."""
        # impl-loop SKILL: false-clean 의심 → blocked 강등 (한 문장 안에 인과).
        self.assertIn("phase prose", self.impl_loop_finish)
        self.assertIn("clean으로 보고하지 않는다", self.impl_loop_finish)
        # impl-loop routing: clean 판정 게이트에서도 false-clean → blocked.
        self.assertRegex(self.impl_loop_routing, r"false-clean.*blocked")
        # impl 직접 구현 최소 gate 에도 false-clean 방지 명시.
        self.assertIn("clean으로 보고하지 않는다", self.impl_finish)

    def test_impl_design_doc_keeps_owner_and_reviewer_gate(self) -> None:
        """#851/#1192 — design-doc keeps one implementation owner and review gate."""
        for needle in (
            "design-doc 입력",
            "선택한 소유자",
            "반대 진영 `impl-validator`",
            "MUST FIX",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.impl_contract)

        self.assertIn(
            "design-doc",
            (ROOT / "skills" / "impl" / "impl-routing.md").read_text(encoding="utf-8"),
        )
        for relpath in (
            "docs/plugin/workflow-router.md",
            "docs/plugin/positioning.md",
        ):
            with self.subTest(relpath=relpath):
                text = (ROOT / relpath).read_text(encoding="utf-8")
                self.assertIn("메인", text)
                self.assertIn("impl-validator", text)

    def test_impl_large_changes_use_reviewable_unit_commits(self) -> None:
        """#1019/#1023 — every implementation path uses the git-spec commit split SSOT."""
        for needle in (
            "## 의미 단위 커밋 분할",
            "모든 구현 흐름",
            "`/impl` main-direct·headless 구현",
            "`/impl-loop` build-worker task local commit",
            "각 commit 은 hook 을 통과",
            "push, PR 생성, merge, issue mutation",
        ):
            with self.subTest(doc="git-spec", needle=needle):
                self.assertIn(needle, self.git_spec)

        for needle in (
            "git-spec.md",
            "의미 단위",
            "hook을 우회하지 않는다",
        ):
            with self.subTest(doc="impl", needle=needle):
                self.assertIn(needle, self.impl_finish)
            with self.subTest(doc="impl-loop", needle=needle):
                self.assertIn(needle, self.impl_loop_contract)

        self.assertIn("git-spec.md#의미-단위-커밋-분할", self.build_worker)

    def test_commit_split_uses_capability_sentence_not_task_boundary(self) -> None:
        """#1220 — worker commit 과 마감 consolidate 가 같은 분할 판정 문장을 쓴다."""
        for needle in (
            "### 분할 판정",
            "무엇을 할 수 있게 되는가",
            "의존 방향",
            "impl task 1개를 commit 1개로 닫지 않는다",
            "### 커밋 재구성 안전 조건",
            "HEAD^{tree}",
            "Hilt",
            "Compose",
            "fake",
        ):
            with self.subTest(doc="git-spec", needle=needle):
                self.assertIn(needle, self.git_spec)
        self.assertNotIn("변경량이 크면", self.git_spec)

        self.assertIn("git-spec.md#분할-판정", self.build_worker)
        self.assertIn("분할 근거", self.build_worker)

        for needle in (
            "git-spec.md#분할-판정",
            "git-spec.md#커밋-재구성-안전-조건",
            "근거 없는 no-op",
        ):
            with self.subTest(doc="impl-loop-finish", needle=needle):
                self.assertIn(needle, self.impl_loop_finish)

    def test_impl_paths_preserve_post_task_begin_marker(self) -> None:
        """#472 — after-task autonomous work must be separated from task ROI."""
        for doc_name, doc in (
            ("impl", self.impl_finish),
            ("impl-loop", self.impl_loop_finish),
        ):
            for needle in (
                "post-task-begin",
                "자율 작업",
                "task ROI",
                "#472",
            ):
                with self.subTest(doc=doc_name, needle=needle):
                    self.assertIn(needle, doc)

    def test_impl_loop_documents_multi_story_qa_pr_policy(self) -> None:
        """#1108 — cross-cutting review/acceptance fixes belong to the QA PR."""
        for needle in (
            "story-local production 수정",
            "cross-cutting production 수정",
            "QA branch",
            "story PR stack",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.impl_loop_finish)

    def test_impl_loop_makes_user_the_only_merge_gate(self) -> None:
        for doc_name, doc in (
            ("impl-loop", self.impl_loop_skill),
            ("impl-loop-finish", self.impl_loop_finish),
        ):
            with self.subTest(doc=doc_name):
                self.assertIn("사용자가 유일한 merge gate", doc)
                self.assertIn("자동 merge 금지", doc)
                self.assertNotIn("즉시 머지", doc)

        self.assertIn("downstream branch", self.impl_loop_finish)
        self.assertIn("review/acceptance/AC audit", self.impl_loop_finish)

    # ----- 시나리오 5 — /init-dcness deploy path -----
    def test_init_dcness_deploy_sources_exist(self) -> None:
        """init-dcness 가 cp 하는 모든 $PLUGIN_ROOT source 가 실제 repo 에 존재해야 한다.

        새 배포 파일이 rename/삭제됐는데 init-dcness 가 옛 경로를 cp 하려 하면(dangling deploy)
        외부 활성 프로젝트의 init 이 깨진다 — 그 회귀를 여기서 차단한다.
        """
        sources = re.findall(r'cp "\$PLUGIN_ROOT/([^"]+)"', self.init_doc)
        self.assertTrue(
            sources, 'init-dcness.md 에 cp "$PLUGIN_ROOT/..." deploy 라인이 없음'
        )
        for src in sources:
            # 셸 변수($FILE/$DIR) 포함 경로는 변수 앞 디렉토리 prefix 로 실존 확인.
            if "$" in src:
                prefix = src.split("$", 1)[0].rstrip("/")
                target = ROOT / prefix
            else:
                target = ROOT / src
            self.assertTrue(
                target.exists(),
                f"init-dcness deploy source 부재: {src} → {target.relative_to(ROOT)}",
            )

    def test_init_dcness_core_hooks_listed(self) -> None:
        """핵심 thin-shim hook 4개가 deploy 섹션에 명시돼야 한다 (배포 누락 차단)."""
        for hook in (
            "scripts/hooks/commit-msg",
            "scripts/hooks/post-checkout",
            "scripts/hooks/pre-push",
            "scripts/hooks/pre-commit",
        ):
            self.assertIn(hook, self.init_doc)

    def test_init_dcness_optional_bundle_uses_one_prompt(self) -> None:
        """#799 — 선택형 확장은 기본 경로에서 bundle 1질문으로만 진입한다."""
        for needle in (
            "추천 bundle",
            "Y/n/custom",
            "빈 입력은 Y",
            "선택형 확장",
            "GitHub Project lifecycle 은 기본 skip",
            "root architecture.md 감지로 docs/architecture.md skip",
            "gh auth status",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.init_doc)


if __name__ == "__main__":
    unittest.main()
