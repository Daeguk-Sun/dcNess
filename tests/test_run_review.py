"""tests/test_run_review.py — DCN-CHG-20260430-19 run_review 단위 테스트."""

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from harness import ledger  # noqa: E402
from harness.benchmark_aggregate import detect_wastes  # noqa: E402
from tests.run_fixtures import (  # noqa: E402
    make_ledger_run_dir as _make_run_dir,
    make_ledger_run_dir as _make_run_dir_ledger,
)
from harness.run_review import (  # noqa: E402
    StepRecord,
    parse_steps, list_runs, find_run_dir,
    _normalize_agent_type, assign_invocations_to_steps,
    DCNESS_AGENT_NAMES,
    audit_context_docs,
)
# issue #392 — detect_goods 폐기
# issue #394 — detect_notes 신규 (TOOL_USE_OVERFLOW)


class ParseStepsTests(unittest.TestCase):
    def test_parses_ledger_jsonl_step_completed_only(self):
        """이슈 #587 — ledger.jsonl 의 step_completed event 만 StepRecord 로 (run_started/step_started/run_finished 제외)."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = _make_run_dir_ledger(tmp, "sidL", "ridL", [
                {"event": "run_started", "ts": "2026-04-30T10:00:00", "entry_point": "impl"},
                {"event": "step_started", "ts": "2026-04-30T10:00:01",
                 "agent": "engineer", "mode": "IMPL"},
                {"event": "step_completed", "ts": "2026-04-30T10:00:05",
                 "agent": "engineer", "mode": "IMPL", "enum": "PROSE_LOGGED",
                 "must_fix": False, "prose_excerpt": "## 결론\nIMPL_DONE",
                 "prose_file": "engineer-IMPL.md", "evidence_paths": [],
                 "next_action": ""},
                {"event": "run_finished", "ts": "2026-04-30T10:01:00"},
            ], prose_files={"engineer-IMPL.md": "## 결론\nIMPL_DONE"})
            steps = parse_steps(rd)
            self.assertEqual(len(steps), 1)
            self.assertEqual(steps[0].agent, "engineer")
            self.assertEqual(steps[0].mode, "IMPL")
            from harness.run_review import source_index
            index = source_index(rd)
            self.assertEqual(index["elapsed_s"], 60)
            self.assertEqual(index["steps"][0]["elapsed_s"], 4)
            self.assertEqual(index["steps"][0]["prose_file"], str(rd / "engineer-IMPL.md"))

    def test_aborted_or_mismatched_attempts_have_no_invented_duration(self):
        from harness.run_review import timings
        def entry(kind, sec, mode=None):
            return dict(event=kind, ts=f"2026-04-30T10:00:{sec:02d}Z", agent="a", mode=mode)
        events = [entry("step_started", 1), entry("step_aborted", 2),
                  entry("step_completed", 4), entry("step_started", 5, "A"),
                  entry("step_completed", 7), entry("step_started", 9),
                  entry("step_completed", 11)]
        result = timings(events)
        self.assertIsNone(result["elapsed_s"])
        self.assertEqual([s["elapsed_s"] for s in result["steps"]], [None, None, 2])


    def test_parses_steps_jsonl(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "architect", "mode": "MODULE_PLAN",
                 "enum": "PASS", "must_fix": False,
                 "prose_excerpt": '## 결론\nMODULE_PLAN 완성\n결론: PASS\nMUST FIX: 0\n'},
                {"ts": "2026-04-30T10:05:00", "agent": "engineer", "mode": "IMPL",
                 "enum": "IMPL_DONE", "must_fix": False,
                 "prose_excerpt": "구현 완료\n## 결론\nIMPL_DONE"},
            ])
            steps = parse_steps(rd)
            self.assertEqual(len(steps), 2)
            self.assertEqual(steps[0].agent, "architect")
            self.assertEqual(steps[0].mode, "MODULE_PLAN")
            self.assertEqual(steps[0].enum, "PASS")
            self.assertEqual(steps[1].agent, "engineer")

    def test_returns_empty_when_no_jsonl(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = tmp / "empty"
            rd.mkdir()
            self.assertEqual(parse_steps(rd), [])

    def test_loads_full_prose(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prose_path = tmp / "architect-SYSTEM_DESIGN.md"
            prose_path.write_text("## Domain Model\nEntity X\n")
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "architect", "mode": "SYSTEM_DESIGN",
                 "enum": "SYSTEM_DESIGN_READY", "must_fix": False, "prose_excerpt": "x",
                 "prose_file": str(prose_path)},
            ])
            steps = parse_steps(rd)
            self.assertIn("Domain Model", steps[0].prose_full)


class ProseFileTests(unittest.TestCase):
    """prose_file 필드 기반 prose 로딩 테스트."""

    def test_parse_steps_recomputes_must_fix_from_prose(self):
        """보고의 MUST FIX 줄이 저장된 step 플래그보다 우선한다."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prose_path = tmp / "impl-validator.md"
            prose_path.write_text('수정 사항 검토 완료.\n결론: PASS\nMUST FIX: 0\n')
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "impl-validator", "mode": None,
                 "enum": "PASS", "must_fix": True,
                 "prose_excerpt": '결론: FAIL\nMUST FIX: 1\n',
                 "prose_file": str(prose_path)},
            ])
            steps = parse_steps(rd)
            self.assertEqual(len(steps), 1)
            self.assertFalse(steps[0].must_fix)

    def test_parse_steps_resolves_per_occurrence_via_prose_file(self):
        """같은 (agent, mode) 반복 시 prose_file 로 각 step 독립 파일 읽기."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            p1 = tmp / "engineer-IMPL.md"
            p2 = tmp / "engineer-IMPL-1.md"
            p1.write_text("first batch\n## 자가 검증\n- jest PASS")
            p2.write_text("second batch\nno anchor")
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "engineer", "mode": "IMPL",
                 "enum": "IMPL_DONE", "must_fix": False, "prose_excerpt": "x",
                 "prose_file": str(p1)},
                {"ts": "2026-04-30T10:05:00", "agent": "engineer", "mode": "IMPL",
                 "enum": "IMPL_DONE", "must_fix": False, "prose_excerpt": "x",
                 "prose_file": str(p2)},
            ])
            steps = parse_steps(rd)
            self.assertEqual(len(steps), 2)
            self.assertIn("first batch", steps[0].prose_full)
            self.assertIn("second batch", steps[1].prose_full)
            self.assertNotEqual(steps[0].prose_full, steps[1].prose_full)

class WasteDetectionTests(unittest.TestCase):
    def test_retry_same_fail(self):
        steps = [
            StepRecord(idx=0, ts="t1", agent="engineer", mode="IMPL",
                       enum="TESTS_FAIL", must_fix=False, prose_excerpt='a\nb\nc\nd\ne\n결론: TESTS_FAIL\nMUST FIX: 0\n'),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="IMPL",
                       enum="TESTS_FAIL", must_fix=False, prose_excerpt='a\nb\nc\nd\ne\n결론: TESTS_FAIL\nMUST FIX: 0\n'),
        ]
        wastes = detect_wastes(steps)
        kinds = {w.pattern for w in wastes}
        self.assertIn("RETRY_SAME_FAIL", kinds)

    def test_retry_same_fail_prose_logged_skip(self):
        """이슈 #302 #1 — PROSE_LOGGED 는 자유서술 방식 정상 sentinel.
        연속 발생해도 RETRY_SAME_FAIL false positive 안 됨."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="architect", mode="MODULE_PLAN",
                       enum="PROSE_LOGGED", must_fix=False, prose_excerpt="task 01"),
            StepRecord(idx=1, ts="t2", agent="architect", mode="MODULE_PLAN",
                       enum="PROSE_LOGGED", must_fix=False, prose_excerpt="task 02"),
            StepRecord(idx=2, ts="t3", agent="architect", mode="MODULE_PLAN",
                       enum="PROSE_LOGGED", must_fix=False, prose_excerpt="task 03"),
        ]
        wastes = detect_wastes(steps)
        kinds = {w.pattern for w in wastes}
        self.assertNotIn("RETRY_SAME_FAIL", kinds,
                         "PROSE_LOGGED 는 advance sentinel — 연속 발생해도 retry 아님")

    def test_retry_same_fail_different_prose_skip(self):
        """이슈 #302 #1 — 같은 enum 이라도 prose 내용이 다르면 다른 invocation (N task 순회 등).
        retry 아님."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="engineer", mode="IMPL",
                       enum="TESTS_FAIL", must_fix=False,
                       prose_excerpt='task 01 첫 시도\n결론: TESTS_FAIL\nMUST FIX: 0\n',
                       prose_full='task 01 첫 시도\n실패 원인 A\n결론: TESTS_FAIL\nMUST FIX: 0\n'),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="IMPL",
                       enum="TESTS_FAIL", must_fix=False,
                       prose_excerpt='task 02 첫 시도\n결론: TESTS_FAIL\nMUST FIX: 0\n',
                       prose_full='task 02 첫 시도\n실패 원인 B\n결론: TESTS_FAIL\nMUST FIX: 0\n'),
        ]
        wastes = detect_wastes(steps)
        kinds = {w.pattern for w in wastes}
        self.assertNotIn("RETRY_SAME_FAIL", kinds,
                         "다른 task / 다른 prose = 다른 invocation, retry 아님")

    def test_prose_wording_alone_produces_no_waste(self):
        """issue #1430 — 결과 글에 인프라 경로·bash·디렉터리 비슷한 이름이 나와도
        글만 보고 위반을 추측하지 않는다. 판단은 복기를 읽는 LLM 이 한다."""
        prose = (
            "검증 명령은 `bash` 로 실행했다. Bash tool 사용.\n"
            "```bash\npython3 -m unittest\n```\n"
            "참고 경로 /repo/.claude/harness-state/.sessions/x/runs/y/z.md\n"
            "harness-memory.md, harness.config.json 언급.\n"
            "작업 위치 .claire/worktrees/foo/\n"
            "결론: PASS\nMUST FIX: 0\n"
        )
        steps = [
            StepRecord(idx=0, ts="t", agent=agent, mode=None,
                       enum="PASS", must_fix=False, prose_excerpt=prose,
                       prose_full=prose)
            for agent in ("impl-validator", "architecture-validator")
        ]
        self.assertEqual(detect_wastes(steps), [])

    # issue #392 — test_placeholder_leak 폐기 (PLACEHOLDER_LEAK 패턴 폐기 정합).

    def test_must_fix_ghost_gate_pass_with_must_fix(self):
        # #770 — 게이트(reviewer)가 PASS 결론인데 must_fix 남김 = 진짜 모순 → GHOST.
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt='a\n결론: PASS\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="POLISH_DONE",
                       prose_excerpt="b"),
        ]
        wastes = detect_wastes(steps)
        self.assertTrue(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_not_fired_on_normal_fix_loop(self):
        # #770 — reviewer FAIL + must_fix → 다음 step(fix)은 정상 conveyor, GHOST 아님.
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
                       prose_excerpt='MUST FIX: x\n결론: FAIL\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="POLISH_DONE",
                       prose_excerpt="fixed"),
        ]
        wastes = detect_wastes(steps)
        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_not_fired_on_producer_restatement(self):
        # #770 — engineer POLISH_DONE 가 고친 MUST FIX 항목 재진술 = producer, GHOST 아님.
        steps = [
            StepRecord(idx=0, ts="t1", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="POLISH_DONE",
                       prose_excerpt="## MUST FIX 1 (전면 예외 래핑)"),
            StepRecord(idx=1, ts="t2", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="PASS",
                       prose_excerpt='ok\n결론: PASS\nMUST FIX: 0\n'),
        ]
        wastes = detect_wastes(steps)
        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_not_fired_when_rework_chain_precedes_pass(self):
        """같은 게이트의 FAIL → rework → PASS 체인이면 해소 서술이다 (#1203)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
                       prose_excerpt='MUST FIX: x\n결론: FAIL\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="IMPLEMENTATION_DONE",
                       prose_excerpt="fixed"),
            StepRecord(idx=2, ts="t3", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="PASS",
                       prose_excerpt='round 1 MUST FIX 4건은 모두 근본 원인으로 닫혔습니다\n결론: PASS\nMUST FIX: 0\n'),
            StepRecord(idx=3, ts="t4", agent="product-acceptance", mode="STORY_ACCEPTANCE",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="PASS",
                       prose_excerpt='ok\n결론: PASS\nMUST FIX: 0\n'),
        ]

        wastes = detect_wastes(steps)

        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_resolved_rework_chain_clears_has_must_fix_for_whole_run(self):
        """해소된 라운드의 FAIL 도 미해결로 세지 않는다 (#1203 리뷰)."""
        from harness.run_review import unresolved_must_fix_flags

        rounds = [
            ("impl-validator", None, True, "FAIL"),
            ("build-worker", None, False, "IMPLEMENTATION_DONE"),
            ("impl-validator", None, False, "PASS"),
            ("product-acceptance", "STORY_ACCEPTANCE", False, "PASS"),
        ]

        self.assertEqual([False, False, False, False], unresolved_must_fix_flags(rounds))

    def test_multi_round_rework_closes_every_earlier_fail(self):
        """재리뷰가 두 번이어도 첫 실패까지 닫힌다 (#1203 리뷰 2)."""
        from harness.run_review import unresolved_must_fix_flags

        rounds = [
            ("impl-validator", None, True, "FAIL"),
            ("build-worker", None, False, "IMPLEMENTATION_DONE"),
            ("impl-validator", None, True, "FAIL"),
            ("build-worker", None, False, "IMPLEMENTATION_DONE"),
            ("impl-validator", None, False, "PASS"),
        ]

        self.assertEqual([False] * 5, unresolved_must_fix_flags(rounds))

    def test_other_mode_pass_does_not_close_a_different_scope(self):
        """같은 agent 라도 mode 가 다르면 검증 범위가 다르다 (#1203 리뷰 2)."""
        from harness.run_review import unresolved_must_fix_flags

        rounds = [
            ("product-acceptance", "STORY_ACCEPTANCE", True, "FAIL"),
            ("build-worker", None, False, "IMPLEMENTATION_DONE"),
            ("product-acceptance", "EPIC_ACCEPTANCE", False, "PASS"),
        ]

        self.assertEqual([True, False, False], unresolved_must_fix_flags(rounds))

    def test_unclosed_gate_fail_is_still_unresolved(self):
        """rework 후 PASS 가 없으면 그대로 미해결이다 (#1203 리뷰)."""
        from harness.run_review import unresolved_must_fix_flags

        rounds = [
            ("impl-validator", None, True, "FAIL"),
            ("build-worker", None, False, "IMPLEMENTATION_DONE"),
        ]

        self.assertEqual([True, False], unresolved_must_fix_flags(rounds))

    def test_quoted_past_failure_does_not_block_a_resolved_chain(self):
        """직전 라운드 결론을 인용한 재리뷰 PASS 는 해소다 (#1203 리뷰 3)."""
        prose = (
            "직전 보고를 인용합니다.\n\n결론: FAIL\n\n"
            'MUST FIX 항목은 모두 근본 원인으로 닫혔습니다.\n\n결론: PASS\nMUST FIX: 0\n'
        )
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
                       prose_excerpt='MUST FIX: a\n결론: FAIL\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False,
                       conclusion_enum="IMPLEMENTATION_DONE", prose_excerpt="fixed"),
            StepRecord(idx=2, ts="t3", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="PASS",
                       prose_excerpt=prose, prose_full=prose),
        ]

        from harness.run_review import _rounds_from_steps, unresolved_must_fix_flags

        self.assertEqual(
            [False, False, False],
            unresolved_must_fix_flags(_rounds_from_steps(steps)),
        )

    def test_mid_prose_pass_does_not_clear_an_actual_failure(self):
        """본문 중간 PASS 오인식이 실제 실패를 해소로 바꾸지 않는다 (#1203 리뷰 2)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
                       prose_excerpt='MUST FIX: a\n결론: FAIL\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False,
                       conclusion_enum="IMPLEMENTATION_DONE", prose_excerpt="fixed"),
            StepRecord(idx=2, ts="t3", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt='tests PASS\n\nMUST FIX: b\n\n결론: FAIL\nMUST FIX: 1\n',
                       prose_full='tests PASS\n\nMUST FIX: b\n\n결론: FAIL\nMUST FIX: 1\n'),
        ]

        from harness.run_review import _rounds_from_steps, unresolved_must_fix_flags

        flags = unresolved_must_fix_flags(_rounds_from_steps(steps))

        self.assertTrue(flags[2])

    def test_must_fix_leak_not_fired_on_resolved_rework_citation(self):
        """마지막 step 이 재리뷰 PASS 인용이면 caveat 통지 대상이 아니다 (#1203 리뷰)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
                       prose_excerpt='MUST FIX: x\n결론: FAIL\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False,
                       conclusion_enum="IMPLEMENTATION_DONE", prose_excerpt="fixed"),
            StepRecord(idx=2, ts="t3", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="PASS",
                       prose_excerpt='round 1 MUST FIX 는 모두 닫혔습니다\n결론: PASS\nMUST FIX: 0\n'),
        ]

        wastes = detect_wastes(steps)

        self.assertFalse(any(w.pattern == "MUST_FIX_LEAK" for w in wastes))

    def test_last_step_gate_pass_without_chain_is_not_high(self):
        """체인 없는 게이트 PASS 는 마지막 step 이어도 확인 필요 수준이다 (#1203 리뷰 4)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt='MUST FIX: x\n\n결론: PASS\nMUST FIX: 1\n',
                       prose_full='MUST FIX: x\n\n결론: PASS\nMUST FIX: 1\n'),
        ]

        wastes = detect_wastes(steps)
        leaks = [w for w in wastes if w.pattern == "MUST_FIX_LEAK"]

        self.assertEqual(1, len(leaks))
        self.assertNotEqual("HIGH", leaks[0].severity)

    def test_last_step_non_gate_must_fix_stays_high(self):
        """producer 의 미해결 caveat 는 종전대로 HIGH 통지 의무다."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=True,
                       conclusion_enum="IMPLEMENTATION_DONE",
                       prose_excerpt="MUST FIX: 남은 위험"),
        ]

        leaks = [w for w in detect_wastes(steps) if w.pattern == "MUST_FIX_LEAK"]

        self.assertEqual(1, len(leaks))
        self.assertEqual("HIGH", leaks[0].severity)

    def test_must_fix_ghost_without_rework_chain_is_not_high(self):
        """체인이 없는 PASS 는 후보로만 남기고 HIGH 로 단정하지 않는다 (#1203)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt='MUST FIX: x\n결론: PASS\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="IMPLEMENTATION_DONE",
                       prose_excerpt="b"),
        ]

        wastes = detect_wastes(steps)
        ghosts = [w for w in wastes if w.pattern == "MUST_FIX_GHOST"]

        self.assertEqual(1, len(ghosts))
        self.assertNotEqual("HIGH", ghosts[0].severity)

    def test_must_fix_ghost_uses_declared_fail_over_stale_pass(self):
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="",
                       prose_full='검토함.\ntests PASS 증거 참고.\n\nMUST FIX: x\n\n결론: FAIL\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="POLISH_DONE",
                       prose_excerpt="fixed"),
        ]
        wastes = detect_wastes(steps)
        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_fires_on_product_acceptance_gate(self):
        # #771 — product-acceptance 도 게이트 — PASS + must_fix 모순이면 GHOST.
        steps = [
            StepRecord(idx=0, ts="t1", agent="product-acceptance", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt='MUST FIX: 누락 AC\n결론: PASS\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="POLISH_DONE",
                       prose_excerpt="x"),
        ]
        wastes = detect_wastes(steps)
        self.assertTrue(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_fires_on_tech_reviewer_gate(self):
        # #771 — tech-reviewer 도 PASS/FAIL 게이트 (agents/tech-reviewer 결론 규약).
        steps = [
            StepRecord(idx=0, ts="t1", agent="tech-reviewer", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt='MUST FIX: 외부 API 미검증\n결론: PASS\nMUST FIX: 1\n'),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="IMPL",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="IMPL_DONE",
                       prose_excerpt="x"),
        ]
        wastes = detect_wastes(steps)
        self.assertTrue(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_ghost_gate_set_derived_from_allow_matrix(self):
        # #771 — 게이트셋은 ALLOW_MATRIX 빈 허용(read-only)에서 파생 — hardcode 누락
        # whack-a-mole 차단. read-only 게이트 전부 + tech-reviewer 포함.
        from harness.run_review import MUST_FIX_GATE_AGENTS
        from harness.agent_boundary import ALLOW_MATRIX
        from harness import ledger
        read_only = {a for a, paths in ALLOW_MATRIX.items() if not paths}
        self.assertTrue(read_only <= MUST_FIX_GATE_AGENTS,
                        "ALLOW_MATRIX 의 모든 read-only 게이트 포함 필수")
        self.assertTrue(ledger._VALIDATOR_AGENTS <= MUST_FIX_GATE_AGENTS)
        self.assertIn("tech-reviewer", MUST_FIX_GATE_AGENTS)

    def test_spec_gap_loop(self):
        steps = [
            StepRecord(idx=i, ts=f"t{i}", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False,
                       conclusion_enum="SPEC_GAP_FOUND", prose_excerpt='a\nb\nc\nd\ne\n결론: SPEC_GAP_FOUND\nMUST FIX: 0\n')
            for i in range(3)
        ]
        wastes = detect_wastes(steps)
        self.assertTrue(any(w.pattern == "SPEC_GAP_LOOP" for w in wastes))

# issue #392 — GoodDetectionTests 전체 폐기. detect_goods 함수 폐기와 정합.


class ContextAuditTests(unittest.TestCase):
    def test_context_audit_flags_agents_without_claude_reference(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            claude = tmp / "CLAUDE.md"
            agents = tmp / "AGENTS.md"
            claude.write_text("# Project Rules\n", encoding="utf-8")
            agents.write_text("# Agent Rules\n별도 규칙을 여기에 적음\n", encoding="utf-8")

            findings = audit_context_docs(tmp)

            self.assertTrue(
                any(f.pattern == "AGENTS_REFERENCES_CLAUDE_MISSING" for f in findings)
            )
            self.assertEqual(claude.read_text(encoding="utf-8"), "# Project Rules\n")
            self.assertEqual(
                agents.read_text(encoding="utf-8"),
                "# Agent Rules\n별도 규칙을 여기에 적음\n",
            )

    def test_context_audit_reports_anchor_without_heading_or_keyword_judgment(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            claude = tmp / "CLAUDE.md"
            agents = tmp / "AGENTS.md"
            original = "# Project Notes\n\nGeneral prose only.\n- TODO 예시\n[TBD]\n"
            claude.write_text(original, encoding="utf-8")
            agents.write_text("SSOT: [`CLAUDE.md`](CLAUDE.md)\n", encoding="utf-8")

            findings = audit_context_docs(tmp)
            patterns = {f.pattern for f in findings}

            self.assertNotIn("CLAUDE_STRUCTURE_GAP", patterns)
            self.assertNotIn("CLAUDE_PLACEHOLDER_PRESENT", patterns)
            self.assertTrue(
                any(f.pattern == "CLAUDE_COLD_START_ANCHOR_MISSING" for f in findings)
            )
            self.assertEqual(claude.read_text(encoding="utf-8"), original)

    def test_context_audit_preserves_broken_paths_and_line_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "CLAUDE.md").write_text("`docs/missing.md`\n" + "line\n" * 199)
            findings = {f.pattern: f for f in audit_context_docs(root)}
            self.assertIn("200줄", findings["CLAUDE_LINE_COUNT"].detail)
            self.assertIn("docs/missing.md", findings["CLAUDE_STALE_REFERENCE"].detail)

    def test_context_audit_stale_reference_shows_omitted_count_after_five(self):
        for count, expected_suffix in ((0, None), (1, ""), (5, ""), (6, " 외 1개"), (8, " 외 3개")):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                refs = [f"docs/missing{i}.md" for i in range(count)]
                (root / "CLAUDE.md").write_text("".join(f"`{ref}`\n" for ref in refs))
                findings = {f.pattern: f for f in audit_context_docs(root)}
                if expected_suffix is None:
                    self.assertNotIn("CLAUDE_STALE_REFERENCE", findings)
                    continue
                self.assertEqual(
                    findings["CLAUDE_STALE_REFERENCE"].detail,
                    "존재하지 않는 path 참조: " + ", ".join(refs[:5]) + expected_suffix,
                )

class RunListTests(unittest.TestCase):
    def test_explicit_run_id_never_selects_an_unrelated_session_on_collision(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            rid = "run-a1234567"
            one, two = [
                _make_run_dir(tmp, sid, rid, [
                    {"ts": "2026-04-30T10:00:00", "agent": "engineer", "enum": "PASS",
                     "must_fix": False, "prose_excerpt": "x"}
                ]) for sid in ("sid-1", "sid-2")
            ]
            with patch("harness.session_state.auto_detect_session_id") as detect:
                for owner in (one, two):
                    detect.return_value = owner.parent.parent.name
                    self.assertEqual(find_run_dir(one.parents[2], rid, False), owner)
                detect.return_value = ""
                self.assertIsNone(find_run_dir(one.parents[2], rid, False))

    def test_list_and_find(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            sessions_root = tmp / ".claude" / "harness-state" / ".sessions"
            _make_run_dir(tmp, "sid1", "rid_a", [
                {"ts": "2026-04-30T10:00:00", "agent": "architect", "mode": None,
                 "enum": "PASS", "must_fix": False, "prose_excerpt": "x"}])
            _make_run_dir(tmp, "sid1", "rid_b", [
                {"ts": "2026-04-30T11:00:00", "agent": "engineer", "mode": "IMPL",
                 "enum": "IMPL_DONE", "must_fix": False, "prose_excerpt": "x"}])
            runs = list_runs(sessions_root)
            self.assertEqual(len(runs), 2)
            self.assertEqual(find_run_dir(sessions_root, "rid_a", False).name, "rid_a")
            self.assertEqual(find_run_dir(sessions_root, None, True).name, runs[0].name)


class NormalizeAgentTypeTests(unittest.TestCase):
    def test_dcness_namespaced_strips_prefix(self):
        self.assertEqual(_normalize_agent_type("dcness:architect"), "architect")
        self.assertEqual(_normalize_agent_type("dcness:architect:system-design"), "architect")
        self.assertEqual(_normalize_agent_type("dcness:engineer"), "engineer")

    def test_non_namespaced_returns_as_is(self):
        self.assertEqual(_normalize_agent_type("architect"), "architect")
        self.assertEqual(_normalize_agent_type("Explore"), "Explore")

    def test_none_or_empty(self):
        self.assertIsNone(_normalize_agent_type(None))
        self.assertIsNone(_normalize_agent_type(""))


class AssignInvocationsTests(unittest.TestCase):
    def test_assigns_by_timestamp_proximity(self):
        # DCN-30-21: timestamp-proximity matching.
        from datetime import datetime as dt
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:05:00+00:00", agent="architect", mode="MODULE_PLAN",
                       enum="PASS", must_fix=False, prose_excerpt='x\n결론: PASS\nMUST FIX: 0\n'),
            StepRecord(idx=1, ts="2026-04-30T10:15:00+00:00", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False, prose_excerpt="x"),
        ]
        invocations = [
            {"ts": dt(2026, 4, 30, 10, 4, 30), "agent": "architect", "duration_ms": 60000,
             "total_tokens": 5000, "output_tokens": 1500, "cost_usd": 0.05},
            {"ts": dt(2026, 4, 30, 10, 14, 30), "agent": "engineer", "duration_ms": 120000,
             "total_tokens": 8000, "output_tokens": 2500, "cost_usd": 0.10},
        ]
        assign_invocations_to_steps(steps, invocations)
        self.assertTrue(steps[0].matched_invocation)
        self.assertEqual(steps[0].duration_ms, 60000)
        self.assertEqual(steps[0].output_tokens, 1500)
        self.assertTrue(steps[1].matched_invocation)
        self.assertEqual(steps[1].cost_usd, 0.10)

    def test_skips_unmatched_agents(self):
        from datetime import datetime as dt
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:05:00+00:00", agent="architect", mode=None,
                       enum="PASS", must_fix=False, prose_excerpt='x\n결론: PASS\nMUST FIX: 0\n'),
        ]
        invocations = [
            {"ts": dt(2026, 4, 30, 10, 4, 30), "agent": "engineer", "duration_ms": 60000,
             "total_tokens": 5000, "output_tokens": 1500, "cost_usd": 0.05},
        ]
        assign_invocations_to_steps(steps, invocations)
        self.assertFalse(steps[0].matched_invocation)

    def test_handles_missing_first_invocation(self):
        # DCN-30-21 regression — jajang 사례. step 0 invocation 부재 시 후속 step
        # 매칭 cascade 어긋남 X.
        from datetime import datetime as dt
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:00:00+00:00", agent="product-planner", mode=None,
                       enum="PRODUCT_PLAN_UPDATED", must_fix=False, prose_excerpt="x"),
            StepRecord(idx=1, ts="2026-04-30T10:10:00+00:00", agent="plan-reviewer", mode=None,
                       enum="PASS", must_fix=False, prose_excerpt='x\n결론: PASS\nMUST FIX: 0\n'),
            StepRecord(idx=2, ts="2026-04-30T10:20:00+00:00", agent="product-planner", mode=None,
                       enum="PRODUCT_PLAN_UPDATED", must_fix=False, prose_excerpt="x"),
        ]
        invocations = [
            {"ts": dt(2026, 4, 30, 10, 9, 30), "agent": "plan-reviewer", "duration_ms": 60000,
             "total_tokens": 5000, "output_tokens": 1500, "cost_usd": 0.05},
            {"ts": dt(2026, 4, 30, 10, 19, 30), "agent": "product-planner", "duration_ms": 120000,
             "total_tokens": 8000, "output_tokens": 2500, "cost_usd": 0.10},
        ]
        assign_invocations_to_steps(steps, invocations)
        self.assertFalse(steps[0].matched_invocation, "step 0 invocation 없으니 미매칭")
        self.assertTrue(steps[1].matched_invocation, "step 1 plan-reviewer 정확 매칭")
        self.assertEqual(steps[1].output_tokens, 1500)
        self.assertTrue(steps[2].matched_invocation, "step 2 product-planner 정확 매칭")
        self.assertEqual(steps[2].output_tokens, 2500)

    def test_excludes_invocation_after_step_ts(self):
        # invocation ts > step ts → 매칭 X (sub-agent 는 end-step 전에 끝남).
        from datetime import datetime as dt
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:00:00+00:00", agent="architect", mode=None,
                       enum="PASS", must_fix=False, prose_excerpt='x\n결론: PASS\nMUST FIX: 0\n'),
        ]
        invocations = [
            {"ts": dt(2026, 4, 30, 10, 5, 0), "agent": "architect", "duration_ms": 60000,
             "total_tokens": 5000, "output_tokens": 1500, "cost_usd": 0.05},
        ]
        assign_invocations_to_steps(steps, invocations)
        self.assertFalse(steps[0].matched_invocation)


class BenchmarkInvocationTests(unittest.TestCase):
    def test_end_step_skip_when_invocations_exceed_steps(self):
        # invocations 3 vs steps 1 (engineer) — 2 누락 의심
        from datetime import datetime
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:00:00", agent="engineer", mode="IMPL",
                        enum="IMPL_DONE", must_fix=False,
                        prose_excerpt="line1\nline2\nline3\nline4\nline5"),
        ]
        invocations = [
            {"agent": "engineer", "ts": datetime(2026, 4, 30, 10, 0, 0),
             "duration_ms": 1000, "output_tokens": 100, "total_tokens": 100,
             "input_tokens": 100, "cache_read": 0, "cost_usd": 0.0,
             "tool_use_count": 50, "agent_type_raw": "dcness:engineer"},
            {"agent": "engineer", "ts": datetime(2026, 4, 30, 10, 5, 0),
             "duration_ms": 1000, "output_tokens": 100, "total_tokens": 100,
             "input_tokens": 100, "cache_read": 0, "cost_usd": 0.0,
             "tool_use_count": 60, "agent_type_raw": "dcness:engineer"},
            {"agent": "engineer", "ts": datetime(2026, 4, 30, 10, 10, 0),
             "duration_ms": 1000, "output_tokens": 100, "total_tokens": 100,
             "input_tokens": 100, "cache_read": 0, "cost_usd": 0.0,
             "tool_use_count": 40, "agent_type_raw": "dcness:engineer"},
        ]
        wastes = detect_wastes(steps, invocations=invocations)
        kinds = {w.pattern for w in wastes}
        self.assertIn("END_STEP_SKIP", kinds)

    def test_end_step_skip_silent_within_margin(self):
        # invocations 2 vs steps 1 = diff 1, margin 1 안 → silent
        from datetime import datetime
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:00:00", agent="engineer", mode="IMPL",
                        enum="IMPL_DONE", must_fix=False,
                        prose_excerpt="line1\nline2\nline3\nline4\nline5"),
        ]
        invocations = [
            {"agent": "engineer", "ts": datetime(2026, 4, 30, 10, 0, 0),
             "duration_ms": 0, "output_tokens": 0, "total_tokens": 0,
             "input_tokens": 0, "cache_read": 0, "cost_usd": 0.0,
             "tool_use_count": 0, "agent_type_raw": "dcness:engineer"},
            {"agent": "engineer", "ts": datetime(2026, 4, 30, 10, 5, 0),
             "duration_ms": 0, "output_tokens": 0, "total_tokens": 0,
             "input_tokens": 0, "cache_read": 0, "cost_usd": 0.0,
             "tool_use_count": 0, "agent_type_raw": "dcness:engineer"},
        ]
        wastes = detect_wastes(steps, invocations=invocations)
        self.assertFalse(any(w.pattern == "END_STEP_SKIP" for w in wastes))

# ── issue #383 회귀 차단 테스트 (B1~B4) ──────────────────────────────


class DcnessAgentNamesCompletenessTests(unittest.TestCase):
    """B2 — agents/ 디렉토리와 DCNESS_AGENT_NAMES 정합 검증."""

    def test_matches_current_agent_entrypoints(self):
        expected = {path.stem for path in (REPO_ROOT / "agents").glob("*.md")}
        self.assertEqual(expected, DCNESS_AGENT_NAMES)

class MustFixLeakTests(unittest.TestCase):
    """B3 — 마지막 step must_fix=True 면 wastes 1+ 박혀야 함 (caveat 통지 회귀 차단).

    MUST_FIX_GHOST 는 *다음 step 진행* 케이스만 검사. 마지막 step 은 다음 없음으로
    skip → wastes 비어있는 회귀 (jajang run-459cce99 impl-validator 케이스).
    """

    def test_must_fix_true_on_last_step_emits_waste(self):
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:05:00+00:00", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False, prose_excerpt="x"),
            StepRecord(idx=1, ts="2026-04-30T10:15:00+00:00", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, prose_excerpt="y"),
        ]
        wastes = detect_wastes(steps)
        leak = [w for w in wastes if w.pattern == "MUST_FIX_LEAK"]
        self.assertEqual(len(leak), 1, "마지막 step must_fix=True 면 MUST_FIX_LEAK 1+ 필수")
        self.assertEqual(leak[0].severity, "HIGH")
        self.assertEqual(leak[0].agent, "impl-validator")

    def test_no_leak_when_last_step_clean(self):
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:05:00+00:00", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False, prose_excerpt="x"),
            StepRecord(idx=1, ts="2026-04-30T10:15:00+00:00", agent="impl-validator", mode=None,
                       enum="PASS", must_fix=False, prose_excerpt='y\n결론: PASS\nMUST FIX: 0\n'),
        ]
        wastes = detect_wastes(steps)
        leak = [w for w in wastes if w.pattern == "MUST_FIX_LEAK"]
        self.assertEqual(len(leak), 0)


class ConclusionEnumExtractionTests(unittest.TestCase):
    def test_parse_steps_populates_conclusion_enum(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            run_dir = _make_run_dir_ledger(
                tmp,
                "sid_b4",
                "rid_b4",
                [{
                    "event": "step_completed",
                    "ts": "2026-04-30T10:15:00+00:00",
                    "agent": "impl-validator", "mode": None,
                    "enum": "PROSE_LOGGED", "must_fix": False,
                    "prose_excerpt": "리뷰 진행", "prose_file": "impl-validator.md",
                }],
                {"impl-validator.md": "리뷰 진행.\n\n결론: PASS\nMUST FIX: 0"},
            )
            steps = parse_steps(run_dir)
            self.assertEqual(len(steps), 1)
            self.assertEqual(steps[0].conclusion_enum, "PASS")
            self.assertEqual(steps[0].enum, "PROSE_LOGGED")  # sentinel 그대로 보존


class MissingConclusionEnumTests(unittest.TestCase):
    """build-worker prose 끝 결론 enum 부재 검출."""

    def test_missing_conclusion_enum_build_worker_caveat(self):
        prose = (
            '구현 작업 중.\n\nTypeScript 에러 발생.\n\n**사용자에게 요청하는 결정 사항**\n1. stub 파일 허용 여부\n2. @theme/tokens 상대 경로 수정 허용 여부\n결론: PASS\nMUST FIX: 0\n'
        )
        s = StepRecord(
            idx=0, ts="2026-04-30T10:05:00+00:00",
            agent="build-worker", mode=None,
            enum="PROSE_LOGGED", must_fix=False,
            prose_excerpt="x", prose_full=prose,
            conclusion_enum="",  # 추출 실패
        )
        wastes = detect_wastes([s])
        missing = [w for w in wastes if w.pattern == "MISSING_CONCLUSION_ENUM"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0].severity, "MEDIUM")
        self.assertEqual(missing[0].agent, "build-worker")

    def test_no_missing_when_enum_present(self):
        prose = '구현 완료.\n\n결론: PASS\nMUST FIX: 0\n'
        s = StepRecord(
            idx=0, ts="2026-04-30T10:05:00+00:00",
            agent="build-worker", mode=None,
            enum="PROSE_LOGGED", must_fix=False,
            prose_excerpt='x\n결론: PASS\nMUST FIX: 0\n', prose_full=prose,
            conclusion_enum="PASS",
        )
        wastes = detect_wastes([s])
        missing = [w for w in wastes if w.pattern == "MISSING_CONCLUSION_ENUM"]
        self.assertEqual(len(missing), 0)

    def test_missing_skips_non_build_worker(self):
        prose = '검증 진행.\n\n특별한 enum 박지 않음.\n결론: PASS\nMUST FIX: 0\n'
        steps = [
            StepRecord(idx=0, ts="2026-04-30T10:05:00+00:00",
                       agent="impl-validator", mode="CODE_VALIDATION",
                       enum="PROSE_LOGGED", must_fix=False,
                       prose_excerpt="x", prose_full=prose, conclusion_enum=""),
            StepRecord(idx=1, ts="2026-04-30T10:15:00+00:00",
                       agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=False,
                       prose_excerpt="y", prose_full=prose, conclusion_enum=""),
        ]
        wastes = detect_wastes(steps)
        missing = [w for w in wastes if w.pattern == "MISSING_CONCLUSION_ENUM"]
        self.assertEqual(len(missing), 0)

    def test_missing_skips_no_prose_full(self):
        # prose_full 부재 시 검사 불가 — skip
        s = StepRecord(
            idx=0, ts="2026-04-30T10:05:00+00:00",
            agent="build-worker", mode=None,
            enum="PROSE_LOGGED", must_fix=False,
            prose_excerpt="x", prose_full="",
            conclusion_enum="",
        )
        wastes = detect_wastes([s])
        missing = [w for w in wastes if w.pattern == "MISSING_CONCLUSION_ENUM"]
        self.assertEqual(len(missing), 0)


class ListRunsLedgerTests(unittest.TestCase):
    """이슈 #587 (codex review) — list_runs 가 빈 active run 을 latest 후보에서 제외."""

    def test_latest_requires_run_finished_for_ledger(self) -> None:
        """ledger run 은 run_finished 있어야 implicit latest 후보 — partial/empty 제외 (codex review)."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # finished run — step_completed + run_finished
            _make_run_dir_ledger(tmp, "sidD", "ridDone", [
                {"event": "step_completed", "ts": "2026-05-01T09:00:00", "agent": "engineer",
                 "mode": None, "enum": "PROSE_LOGGED", "must_fix": False,
                 "prose_excerpt": "x", "prose_file": "done.md"},
                {"event": "run_finished", "ts": "2026-05-01T09:05:00"},
            ], prose_files={"done.md": "done"})
            # partial run — step 있지만 run_finished 없음 (active, end-run 전)
            _make_run_dir_ledger(tmp, "sidP", "ridPartial", [
                {"event": "step_completed", "ts": "2026-05-01T10:00:00", "agent": "engineer",
                 "mode": None, "enum": "PROSE_LOGGED", "must_fix": False,
                 "prose_excerpt": "y", "prose_file": "partial.md"},
            ], prose_files={"partial.md": "partial"})
            # empty active run — run_started 만
            _make_run_dir_ledger(tmp, "sidE", "ridEmpty", [
                {"event": "run_started", "ts": "2026-05-01T11:00:00", "entry_point": "impl"},
            ])
            # finished but step 0 — run-review latest 후보 제외
            _make_run_dir_ledger(tmp, "sidF", "ridFinishedEmpty", [
                {"event": "run_started", "ts": "2026-05-01T11:30:00", "entry_point": "impl"},
                {"event": "run_finished", "ts": "2026-05-01T11:35:00"},
            ])
            # finished but invalid receipt — strict reader 가 step drop → 후보 제외
            _make_run_dir_ledger(tmp, "sidI", "ridInvalidReceipt", [
                {"event": "step_completed", "ts": "2026-05-01T12:00:00", "agent": "engineer",
                 "mode": None, "enum": "PROSE_LOGGED", "must_fix": False,
                 "prose_excerpt": "z", "prose_file": str(tmp / "missing-dcness-prose.md"),
                 "sha256": ledger.sha256_text("z")},
                {"event": "run_finished", "ts": "2026-05-01T12:05:00"},
            ])
            sessions_root = tmp / ".claude" / "harness-state" / ".sessions"
            names = [r.name for r in list_runs(sessions_root)]
            self.assertIn("ridDone", names)
            self.assertNotIn("ridPartial", names)
            self.assertNotIn("ridEmpty", names)
            self.assertNotIn("ridFinishedEmpty", names)
            self.assertNotIn("ridInvalidReceipt", names)

if __name__ == "__main__":
    unittest.main()
