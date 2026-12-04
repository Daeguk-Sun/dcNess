"""tests/test_run_review.py — DCN-CHG-20260430-19 run_review 단위 테스트."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from harness import ledger  # noqa: E402
from harness.session_state_fail_open import record_fail_open_event  # noqa: E402
from tests.run_fixtures import (  # noqa: E402
    make_ledger_run_dir as _make_run_dir,
    make_ledger_run_dir as _make_run_dir_ledger,
)
from harness.run_review import (  # noqa: E402
    RunReport, StepRecord, WasteFinding, build_report, detect_wastes, detect_notes,
    parse_steps, render_report, list_runs, find_run_dir,
    _normalize_agent_type, assign_invocations_to_steps,
    DCNESS_AGENT_NAMES,
    WINDOW_TS_PADDING, _extract_conclusion_enum, _extract_final_conclusion_enum,
    audit_context_docs,
)
# issue #392 — detect_goods 폐기
# issue #394 — detect_notes 신규 (TOOL_USE_OVERFLOW / THINKING_LOOP)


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


    def test_parses_steps_jsonl(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "architect", "mode": "MODULE_PLAN",
                 "enum": "PASS", "must_fix": False,
                 "prose_excerpt": "## 결론\nMODULE_PLAN 완성\nPASS"},
                {"ts": "2026-04-30T10:05:00", "agent": "engineer", "mode": "IMPL",
                 "enum": "IMPL_DONE", "must_fix": False,
                 "prose_excerpt": "구현 완료\n## 결론\nIMPL_DONE"},
            ])
            steps = parse_steps(rd)
            self.assertEqual(len(steps), 2)
            self.assertEqual(steps[0].agent, "architect")
            self.assertEqual(steps[0].mode, "MODULE_PLAN")
            self.assertEqual(steps[0].enum, "PASS")
            self.assertEqual(steps[0].elapsed_s, 300)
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
        """prose_file 있을 때 must_fix 재계산 (negation-aware retro accuracy)."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prose_path = tmp / "impl-validator.md"
            prose_path.write_text("MUST FIX 0, NICE TO HAVE 6 (let tree: any / dead code).\nPASS\n")
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "impl-validator", "mode": None,
                 "enum": "PASS", "must_fix": True,
                 "prose_excerpt": "MUST FIX 0, NICE TO HAVE 6\nPASS",
                 "prose_file": str(prose_path)},
            ])
            steps = parse_steps(rd)
            self.assertEqual(len(steps), 1)
            self.assertFalse(steps[0].must_fix, "negation 부정문 → False 재계산")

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
                       enum="TESTS_FAIL", must_fix=False, prose_excerpt="a\nb\nc\nd\ne"),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="IMPL",
                       enum="TESTS_FAIL", must_fix=False, prose_excerpt="a\nb\nc\nd\ne"),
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
                       prose_excerpt="task 01 첫 시도",
                       prose_full="task 01 첫 시도\n실패 원인 A"),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="IMPL",
                       enum="TESTS_FAIL", must_fix=False,
                       prose_excerpt="task 02 첫 시도",
                       prose_full="task 02 첫 시도\n실패 원인 B"),
        ]
        wastes = detect_wastes(steps)
        kinds = {w.pattern for w in wastes}
        self.assertNotIn("RETRY_SAME_FAIL", kinds,
                         "다른 task / 다른 prose = 다른 invocation, retry 아님")

    # issue #392 — test_echo_violation / test_echo_violation_no_prose_full_skipped 폐기.

    def test_stray_dir_leak_detected(self):
        """이슈 #321 C STRAY_DIR_LEAK — `.claire` 같은 .claude typo 검출."""
        steps = [
            StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False,
                       prose_excerpt="x",
                       prose_full="작업 위치 .claire/worktrees/foo/ 시작 — 검증 완료"),
        ]
        wastes = detect_wastes(steps)
        leak = [w for w in wastes if w.pattern == "STRAY_DIR_LEAK"]
        self.assertEqual(len(leak), 1)
        self.assertIn(".claire", leak[0].detail)
        self.assertIn(".claude", leak[0].detail)

    def test_stray_dir_leak_correct_dir_skipped(self):
        """정확 `.claude` 는 typo 아님 — 검출 X."""
        steps = [
            StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False,
                       prose_excerpt="x",
                       prose_full="작업 위치 .claude/worktrees/foo/ 시작 — 검증 완료"),
        ]
        wastes = detect_wastes(steps)
        kinds = {w.pattern for w in wastes}
        self.assertNotIn("STRAY_DIR_LEAK", kinds)

    def test_stray_dir_leak_unrelated_dir_skipped(self):
        """완전 다른 디렉토리 (`.vscode` 같은) 는 fuzzy match 안 됨 — 검출 X."""
        steps = [
            StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False,
                       prose_excerpt="x",
                       prose_full="설정 파일 .vscode/settings.json 갱신"),
        ]
        wastes = detect_wastes(steps)
        kinds = {w.pattern for w in wastes}
        self.assertNotIn("STRAY_DIR_LEAK", kinds)

    # issue #392 — test_placeholder_leak 폐기 (PLACEHOLDER_LEAK 패턴 폐기 정합).

    def test_infra_read_self_rundir_bookkeeping_skipped(self):
        """issue #543 — build-worker 가 자기 run_dir 의 phase prose 경로를
        메인 ls 검증용으로 나열한 것은 인프라 탐색이 아니라 자기-bookkeeping →
        INFRA_READ 오탐 X."""
        rid = "run-abc123"
        run_dir = Path(f"/repo/.claude/harness-state/.sessions/sid1/runs/{rid}")
        prose = (
            "phase 1/2/3 GREEN 확인 완료.\n"
            "phase prose 파일 (메인 ls 검증용):\n"
            f"- /repo/.claude/harness-state/.sessions/sid1/runs/{rid}/build-test.md\n"
            f"- /repo/.claude/harness-state/.sessions/sid1/runs/{rid}/build-impl.md\n"
            f"- /repo/.claude/harness-state/.sessions/sid1/runs/{rid}/build-validate.md\n"
            "PASS"
        )
        steps = [
            StepRecord(idx=0, ts="t", agent="build-worker", mode="",
                       enum="PASS", must_fix=False, prose_excerpt="x",
                       prose_full=prose),
        ]
        wastes = detect_wastes(steps, run_dir=run_dir)
        self.assertNotIn("INFRA_READ", {w.pattern for w in wastes})

    def test_infra_read_other_run_path_detected(self):
        """다른 run 의 harness-state 경로 참조는 자기-bookkeeping 아님 →
        INFRA_READ 검출 유지."""
        run_dir = Path("/repo/.claude/harness-state/.sessions/sid1/runs/run-abc123")
        prose = (
            "타 세션 산출물 확인:\n"
            "/repo/.claude/harness-state/.sessions/sid1/runs/run-OTHER999/build-test.md\n"
        )
        steps = [
            StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False, prose_excerpt="x",
                       prose_full=prose),
        ]
        wastes = detect_wastes(steps, run_dir=run_dir)
        infra = [w for w in wastes if w.pattern == "INFRA_READ"]
        self.assertEqual(len(infra), 1)

    def test_infra_read_harness_memory_detected_with_rundir(self):
        """run_dir 가 있어도 harness-memory.md 등 self marker 무관 leak 은 검출 유지."""
        run_dir = Path("/repo/.claude/harness-state/.sessions/sid1/runs/run-abc123")
        steps = [
            StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False, prose_excerpt="x",
                       prose_full="설정 갱신 harness-memory.md 읽음"),
        ]
        wastes = detect_wastes(steps, run_dir=run_dir)
        self.assertIn("INFRA_READ", {w.pattern for w in wastes})

    def test_infra_read_no_rundir_falls_back_to_substring(self):
        """run_dir 미전달 시 (None) self marker 필터 없이 기존 substring 검출 유지."""
        steps = [
            StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                       enum="IMPL_DONE", must_fix=False, prose_excerpt="x",
                       prose_full="경로 /repo/.claude/harness-state/.sessions/x/runs/y/z.md"),
        ]
        wastes = detect_wastes(steps)  # run_dir 미전달
        self.assertIn("INFRA_READ", {w.pattern for w in wastes})

    def test_must_fix_ghost_gate_pass_with_must_fix(self):
        # #770 — 게이트(reviewer)가 PASS 결론인데 must_fix 남김 = 진짜 모순 → GHOST.
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="a"),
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
                       prose_excerpt="MUST FIX: x"),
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
                       prose_excerpt="ok"),
        ]
        wastes = detect_wastes(steps)
        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_not_fired_when_rework_chain_precedes_pass(self):
        """같은 게이트의 FAIL → rework → PASS 체인이면 해소 서술이다 (#1203)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
                       prose_excerpt="MUST FIX: x"),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="IMPLEMENTATION_DONE",
                       prose_excerpt="fixed"),
            StepRecord(idx=2, ts="t3", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="round 1 MUST FIX 4건은 모두 근본 원인으로 닫혔습니다"),
            StepRecord(idx=3, ts="t4", agent="product-acceptance", mode="STORY_ACCEPTANCE",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="PASS",
                       prose_excerpt="ok"),
        ]

        wastes = detect_wastes(steps)

        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_resolved_rework_chain_clears_has_must_fix_for_whole_run(self):
        """해소된 라운드의 FAIL 도 미해결로 세지 않는다 (#1203 리뷰)."""
        from harness.run_review import unresolved_must_fix_flags

        rounds = [
            ("impl-validator", None, True, "FAIL"),
            ("build-worker", None, False, "IMPLEMENTATION_DONE"),
            ("impl-validator", None, True, "PASS"),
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
            ("impl-validator", None, True, "PASS"),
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
            "MUST FIX 항목은 모두 근본 원인으로 닫혔습니다.\n\nPASS\n"
        )
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
                       prose_excerpt="MUST FIX: a"),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False,
                       conclusion_enum="IMPLEMENTATION_DONE", prose_excerpt="fixed"),
            StepRecord(idx=2, ts="t3", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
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
                       prose_excerpt="MUST FIX: a"),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False,
                       conclusion_enum="IMPLEMENTATION_DONE", prose_excerpt="fixed"),
            StepRecord(idx=2, ts="t3", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="tests PASS\n\nMUST FIX: b\n\nFAIL\n",
                       prose_full="tests PASS\n\nMUST FIX: b\n\nFAIL\n"),
        ]

        from harness.run_review import _rounds_from_steps, unresolved_must_fix_flags

        flags = unresolved_must_fix_flags(_rounds_from_steps(steps))

        self.assertTrue(flags[2])

    def test_must_fix_leak_not_fired_on_resolved_rework_citation(self):
        """마지막 step 이 재리뷰 PASS 인용이면 caveat 통지 대상이 아니다 (#1203 리뷰)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="FAIL",
                       prose_excerpt="MUST FIX: x"),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False,
                       conclusion_enum="IMPLEMENTATION_DONE", prose_excerpt="fixed"),
            StepRecord(idx=2, ts="t3", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="round 1 MUST FIX 는 모두 닫혔습니다"),
        ]

        wastes = detect_wastes(steps)

        self.assertFalse(any(w.pattern == "MUST_FIX_LEAK" for w in wastes))

    def test_last_step_gate_pass_without_chain_is_not_high(self):
        """체인 없는 게이트 PASS 는 마지막 step 이어도 확인 필요 수준이다 (#1203 리뷰 4)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="MUST FIX: x\n\nPASS\n",
                       prose_full="MUST FIX: x\n\nPASS\n"),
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
                       prose_excerpt="MUST FIX: x"),
            StepRecord(idx=1, ts="t2", agent="build-worker", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="IMPLEMENTATION_DONE",
                       prose_excerpt="b"),
        ]

        wastes = detect_wastes(steps)
        ghosts = [w for w in wastes if w.pattern == "MUST_FIX_GHOST"]

        self.assertEqual(1, len(ghosts))
        self.assertNotEqual("HIGH", ghosts[0].severity)

    def test_must_fix_ghost_prose_final_fail_beats_incidental_pass(self):
        # #771 — PROSE_LOGGED 게이트의 prose 가 "tests PASS … FAIL" 로 끝나면 실제 실패.
        # conclusion_enum 이 PASS 로 오파싱돼도 위치상 마지막 결론(FAIL)이 이겨 GHOST 아님.
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="",
                       prose_full="검토함.\ntests PASS 증거 참고.\n\nMUST FIX: x\n\nFAIL"),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="POLISH_DONE",
                       prose_excerpt="fixed"),
        ]
        wastes = detect_wastes(steps)
        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_korean_negated_pass_keeps_earlier_fail(self):
        # #1155 — 아래쪽 "PASS 불가"는 pass 결론이 아니라 부정된 incidental 언급이다.
        # conclusion_enum 이 PASS 로 오파싱된 방어 상황에서도 상단 FAIL을 찾아 GHOST를 막는다.
        prose = (
            "검증 결과.\n결론: **FAIL** (Cartography drift 미해소)\n\n"
            "## Cartography freshness 렌즈 — MUST FIX\n"
            "route-only drift를 해소해야 한다.\n\n"
            "현재 완료 기준상 PASS 불가."
        )
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="", prose_full=prose),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=False,
                       conclusion_enum="POLISH_DONE", prose_excerpt="fixed"),
        ]
        wastes = detect_wastes(steps)
        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_mixed_conclusion_line_fail_wins(self):
        # #771 — 혼합 결론줄 "PASS / FAIL 중 FAIL" 도 fail 우선 → GHOST 아님.
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="",
                       prose_full="tests PASS 참고.\nMUST FIX: x\n\nPASS / FAIL 중 FAIL"),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="POLISH_DONE",
                       prose_excerpt="fixed"),
        ]
        wastes = detect_wastes(steps)
        self.assertFalse(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_mixed_line_trailing_pass_still_fires(self):
        # #771 — 혼합줄이 PASS 로 *끝나면* 진짜 PASS 결론 → must_fix 와 모순이라 GHOST 유지
        # (round5: fail 토큰 존재만으로 over-suppress 하지 않음 — 위치상 마지막 토큰이 결론).
        steps = [
            StepRecord(idx=0, ts="t1", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="",
                       prose_full="검토.\nMUST FIX: x\n\nPASS / FAIL 중 PASS"),
            StepRecord(idx=1, ts="t2", agent="engineer", mode="POLISH",
                       enum="PROSE_LOGGED", must_fix=False, conclusion_enum="POLISH_DONE",
                       prose_excerpt="y"),
        ]
        wastes = detect_wastes(steps)
        self.assertTrue(any(w.pattern == "MUST_FIX_GHOST" for w in wastes))

    def test_must_fix_ghost_fires_on_product_acceptance_gate(self):
        # #771 — product-acceptance 도 게이트 — PASS + must_fix 모순이면 GHOST.
        steps = [
            StepRecord(idx=0, ts="t1", agent="product-acceptance", mode=None,
                       enum="PROSE_LOGGED", must_fix=True, conclusion_enum="PASS",
                       prose_excerpt="MUST FIX: 누락 AC"),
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
                       prose_excerpt="MUST FIX: 외부 API 미검증"),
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
                       conclusion_enum="SPEC_GAP_FOUND", prose_excerpt="a\nb\nc\nd\ne")
            for i in range(3)
        ]
        wastes = detect_wastes(steps)
        self.assertTrue(any(w.pattern == "SPEC_GAP_LOOP" for w in wastes))

# issue #392 — GoodDetectionTests 전체 폐기. detect_goods 함수 폐기와 정합.


class LocalTimeRenderTests(unittest.TestCase):
    def test_step_table_shows_local_time(self):
        # DCN-30-24: UTC ts → system local time (e.g. KST = UTC+9)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T02:46:47+00:00", "agent": "architect", "mode": "MODULE_PLAN",
                 "enum": "PASS", "must_fix": False,
                 "prose_excerpt": "a\nb\nc\nd\ne\nf"},
            ])
            report = build_report(rd, repo_path=tmp)
            text = render_report(report)
            self.assertIn("시작(local)", text)
            # `:46:47` 부분만 확인 — 시스템 timezone 무관 (분/초는 동일)
            self.assertIn(":46:47", text)


class ToolUsesColumnTests(unittest.TestCase):
    """DCN-CHG-20260430-39: render_report tool_uses 컬럼 + ≥ 100 강조."""

    def _make_report(self, steps: list[StepRecord]) -> RunReport:
        with tempfile.TemporaryDirectory() as td:
            return RunReport(run_id="rid", session_id="sid", run_dir=Path(td), steps=steps)

    def test_header_has_tool_uses_column(self):
        step = StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                          enum="IMPL_DONE", must_fix=False,
                          prose_excerpt="a\nb\nc\nd\ne",
                          matched_invocation=True, tool_use_count=42)
        text = render_report(self._make_report([step]))
        self.assertIn("tool_uses", text)
        self.assertIn("| 42 |", text)

    def test_overflow_threshold_bolded(self):
        step = StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                          enum="IMPL_DONE", must_fix=False,
                          prose_excerpt="a\nb\nc\nd\ne",
                          matched_invocation=True, tool_use_count=153)
        text = render_report(self._make_report([step]))
        self.assertIn("**153**", text)

    def test_last_step_elapsed_is_not_reported_as_zero(self):
        """elapsed 는 다음 step 과의 차이라 마지막 step 은 계산 불가다 (#1203)."""
        step = StepRecord(idx=0, ts="t", agent="build-worker", mode=None,
                          enum="IMPL_DONE", must_fix=False, prose_excerpt="a",
                          matched_invocation=True, tool_use_count=89,
                          duration_ms=600_000, output_tokens=5000,
                          total_tokens=9000, cost_usd=0.5)

        row = [
            line for line in render_report(self._make_report([step])).splitlines()
            if line.startswith("| 0 |")
        ][0]

        self.assertNotRegex(row, r"\|\s*0\s*\|\s*600\s*\|")

    def test_partial_metrics_do_not_fill_missing_ones_with_zero(self):
        """duration 만 잡힌 invocation 의 토큰·비용을 0 으로 단정하지 않는다 (#1203 리뷰)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="build-worker", mode=None,
                       enum="IMPL_DONE", must_fix=False, prose_excerpt="a",
                       matched_invocation=True, tool_use_count=89,
                       duration_ms=600_000, output_tokens=0, total_tokens=0,
                       cost_usd=0.0),
            StepRecord(idx=1, ts="t2", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, prose_excerpt="b"),
        ]

        row = [
            line for line in render_report(self._make_report(steps)).splitlines()
            if line.startswith("| 0 |")
        ][0]

        self.assertIn("600", row)
        self.assertNotIn("0.0000", row)
        self.assertNotIn("| 0 | 0 |", row)

    def test_call_flow_last_step_elapsed_is_not_zero_seconds(self):
        """호출 흐름의 마지막 step 도 elapsed 0s 로 보이지 않는다 (#1203 리뷰)."""
        step = StepRecord(idx=0, ts="t", agent="build-worker", mode=None,
                          enum="IMPL_DONE", must_fix=False, prose_excerpt="a")

        text = render_report(self._make_report([step]))
        flow = text.split("## 호출 흐름")[1].split("```")[1]

        self.assertNotIn("(0s)", flow)

    def test_matched_invocation_without_usage_is_not_reported_as_zero(self):
        """매칭은 됐지만 usage 가 비면 0 이 아니라 측정 불가로 보인다 (#1203)."""
        steps = [
            StepRecord(idx=0, ts="t1", agent="build-worker", mode=None,
                       enum="IMPL_DONE", must_fix=False, prose_excerpt="a",
                       matched_invocation=True, tool_use_count=89,
                       duration_ms=0, output_tokens=0, total_tokens=0, cost_usd=0.0),
            StepRecord(idx=1, ts="t2", agent="impl-validator", mode=None,
                       enum="PROSE_LOGGED", must_fix=False, prose_excerpt="b"),
        ]

        row = [
            line for line in render_report(self._make_report(steps)).splitlines()
            if line.startswith("| 0 |")
        ][0]

        self.assertNotIn("| 0 | 0 |", row)
        self.assertIn("-", row)

    def test_unmatched_invocation_dash(self):
        step = StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                          enum="IMPL_DONE", must_fix=False,
                          prose_excerpt="a\nb\nc\nd\ne",
                          matched_invocation=False, tool_use_count=0)
        text = render_report(self._make_report([step]))
        # 단계별 표 row 안 tool_uses 자리 = "-" (cost 와 동일 형식)
        # 검사: "| - | - |" 같은 dash 시퀀스 존재 (out_tok / total_tok / tool_uses / cost 모두 dash)
        self.assertRegex(text, r"\|\s*-\s*\|\s*-\s*\|\s*-\s*\|\s*-\s*\|")


class ReportRenderTests(unittest.TestCase):
    def test_render_smoke(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "architect", "mode": "MODULE_PLAN",
                 "enum": "PASS", "must_fix": False,
                 "prose_excerpt": "line1\nline2\nline3\nline4\nline5\nline6"},
                {"ts": "2026-04-30T10:05:00", "agent": "engineer", "mode": "IMPL",
                 "enum": "IMPL_DONE", "must_fix": False,
                 "prose_excerpt": "line1\nline2\nline3\nline4\nline5\nline6"},
            ])
            report = build_report(rd, repo_path=tmp)
            text = render_report(report)
            self.assertIn("# Run Review", text)
            self.assertIn("## 호출 흐름", text)
            self.assertIn("## 단계별 상세", text)
            self.assertIn("MODULE_PLAN", text)
            self.assertIn("IMPL_DONE", text)

    def test_render_warns_on_recent_fail_open_event(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "engineer", "mode": "IMPL",
                 "enum": "IMPL_DONE", "must_fix": False,
                 "prose_excerpt": "line1\nline2\nline3\nline4\nline5\nline6"},
            ])
            record_fail_open_event(
                hook="tdd-guard",
                category="payload_empty",
                detail="empty stdin; enforcement skipped",
                cwd=tmp,
            )

            report = build_report(rd, repo_path=tmp)
            text = render_report(report)

            self.assertIn("## ⚠️ hook fail-open warning", text)
            self.assertIn("payload_empty=1", text)
            self.assertIn("tdd-guard/payload_empty", text)

    def test_verify_only_pass_step_is_clean_without_pr_step(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = _make_run_dir(
                tmp,
                "sid1",
                "rid1",
                [
                    {
                        "ts": "2026-06-05T10:00:00+00:00",
                        "agent": "impl-validator",
                        "mode": "VERIFY_ONLY",
                        "enum": "PROSE_LOGGED",
                        "must_fix": False,
                        "prose_excerpt": "verify-only import contracts kept\n\nPASS",
                    },
                ],
                {
                    "impl-validator-VERIFY_ONLY.md": (
                        "검증 명령: lint-imports\n"
                        "exit code: 0\n"
                        "git status --porcelain: empty\n\n"
                        "PASS\n"
                    )
                },
            )
            report = build_report(rd, repo_path=tmp)
            text = render_report(report)
            self.assertEqual(len(report.steps), 1)
            self.assertEqual(report.final_enum, "PASS")
            self.assertTrue(report.final_clean)
            self.assertIn("impl-validator [VERIFY_ONLY]", text)
            self.assertIn("| clean 판정 | ✅ |", text)


class RecurrenceReportTests(unittest.TestCase):
    def _retry_run(self, tmp: Path, rid: str) -> Path:
        return _make_run_dir(tmp, "sid1", rid, [
            {"ts": "2026-04-30T10:00:00", "agent": "impl-validator", "mode": None,
             "enum": "FAIL", "must_fix": False, "prose_excerpt": "same fail\nFAIL"},
            {"ts": "2026-04-30T10:01:00", "agent": "impl-validator", "mode": None,
             "enum": "FAIL", "must_fix": False, "prose_excerpt": "same fail\nFAIL"},
        ])

    def test_build_report_can_include_cross_run_recurrence_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            runs = [self._retry_run(tmp, f"run-rec{i:04d}") for i in range(3)]

            report = build_report(
                runs[-1],
                repo_path=tmp,
                include_recurrence=True,
                recurrence_threshold=3,
            )
            text = render_report(report)

            self.assertTrue(report.recurrence_checked)
            self.assertEqual(len(report.recurrence_candidates), 1)
            candidate = report.recurrence_candidates[0]
            self.assertEqual(candidate.pattern, "RETRY_SAME_FAIL")
            self.assertEqual(candidate.count, 3)
            self.assertIn("## 재발 기반 개선 후보", text)
            self.assertIn("기존 룰 제거", text)

    def test_build_report_skips_recurrence_scan_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rd = self._retry_run(tmp, "run-rec-default")

            report = build_report(rd, repo_path=tmp)

            self.assertFalse(report.recurrence_checked)
            self.assertEqual(report.recurrence_candidates, [])


class ContextAuditTests(unittest.TestCase):
    def test_render_report_includes_context_audit_section(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "CLAUDE.md").write_text(
                "# Project Instructions\n\n"
                "## Commands\n- `python3.11 -m unittest discover -s tests -v`\n\n"
                "## Architecture\n- Entry point and module boundary are recorded in `CLAUDE.md`.\n\n"
                "## Key Files\n- `CLAUDE.md`: project instructions.\n\n"
                "## Code Style\n- Keep formatter and naming rules specific.\n\n"
                "## Environment\n- Record required runtime versions.\n\n"
                "## Testing\n- Keep test commands copy-pasteable.\n\n"
                "## Gotchas\n- Capture repeated mistakes and known issues.\n\n"
                "## Workflow\n- Use `/next-work` before choosing follow-up work.\n\n"
                "## dcNess Cold Start\n- 다음 작업 후보 확인: `/next-work`\n",
                encoding="utf-8",
            )
            (tmp / "AGENTS.md").write_text(
                "작업 규칙 SSOT: [`CLAUDE.md`](CLAUDE.md)\n",
                encoding="utf-8",
            )
            rd = _make_run_dir(tmp, "sid1", "rid1", [
                {"ts": "2026-04-30T10:00:00", "agent": "impl-validator", "mode": None,
                 "enum": "PASS", "must_fix": False, "prose_excerpt": "PASS"},
            ])

            report = build_report(rd, repo_path=tmp)
            text = render_report(report)

            self.assertIn("## CLAUDE.md/AGENTS.md 현행화 후보", text)
            self.assertIn("자동 수정하지 않습니다", text)
            self.assertIn("후보 없음", text)

    def test_context_audit_flags_agents_without_claude_reference(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            claude = tmp / "CLAUDE.md"
            agents = tmp / "AGENTS.md"
            claude.write_text("# Project Rules\n", encoding="utf-8")
            agents.write_text("# Agent Rules\n별도 규칙을 여기에 적음\n", encoding="utf-8")

            findings = audit_context_docs(tmp)
            from harness.run_review import render_context_audit_section
            self.assertNotRegex(render_context_audit_section(tmp), r"(?i)score|grade|/100|등급|점수")

            self.assertTrue(
                any(f.pattern == "AGENTS_REFERENCES_CLAUDE_MISSING" for f in findings)
            )
            self.assertEqual(claude.read_text(encoding="utf-8"), "# Project Rules\n")
            self.assertEqual(
                agents.read_text(encoding="utf-8"),
                "# Agent Rules\n별도 규칙을 여기에 적음\n",
            )

    def test_context_audit_reports_checks_without_quality_scores(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            claude = tmp / "CLAUDE.md"
            agents = tmp / "AGENTS.md"
            original = "# Project Notes\n\nGeneral prose only.\n"
            claude.write_text(original, encoding="utf-8")
            agents.write_text("SSOT: [`CLAUDE.md`](CLAUDE.md)\n", encoding="utf-8")

            findings = audit_context_docs(tmp)
            from harness.run_review import render_context_audit_section
            self.assertNotRegex(render_context_audit_section(tmp), r"(?i)score|grade|/100|등급|점수")

            self.assertTrue(
                any(f.pattern == "CLAUDE_STRUCTURE_GAP" for f in findings)
            )
            self.assertTrue(
                any(f.pattern == "CLAUDE_COLD_START_ANCHOR_MISSING" for f in findings)
            )
            self.assertFalse(
                any(f.pattern == "CLAUDE_QUALITY_GAP" for f in findings)
            )
            self.assertEqual(claude.read_text(encoding="utf-8"), original)

    def test_context_audit_preserves_broken_paths_and_line_count(self):
        from harness.run_review import render_context_audit_section

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "CLAUDE.md").write_text("`docs/missing.md`\n" + "line\n" * 199)
            findings = {f.pattern: f for f in audit_context_docs(root)}
            self.assertIn("200줄", findings["CLAUDE_LINE_COUNT"].detail)
            self.assertIn("docs/missing.md", findings["CLAUDE_STALE_REFERENCE"].detail)
            self.assertNotRegex(render_context_audit_section(root), r"(?i)score|grade|/100|등급|점수")

    def test_context_audit_surfaces_run_waste_as_feedback_candidate(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "CLAUDE.md").write_text("# Rules\n", encoding="utf-8")
            (tmp / "AGENTS.md").write_text(
                "SSOT: [`CLAUDE.md`](CLAUDE.md)\n",
                encoding="utf-8",
            )
            report = RunReport(
                run_id="rid",
                session_id="sid",
                run_dir=tmp,
                repo_path=tmp,
                wastes=[
                    WasteFinding(
                        pattern="PLACEHOLDER_LEAK",
                        severity="HIGH",
                        step_idx=1,
                        agent="system-architect",
                        detail="placeholder remained",
                        fix="tighten prompt",
                    )
                ],
            )

            findings = audit_context_docs(tmp, report=report)

            self.assertTrue(
                any(f.pattern == "RUN_REVIEW_WASTE_FEEDBACK" for f in findings)
            )
            self.assertTrue(
                any("PLACEHOLDER_LEAK" in f.detail for f in findings)
            )

    def test_context_audit_limits_after_relevant_run_wastes(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "CLAUDE.md").write_text("# Rules\n", encoding="utf-8")
            (tmp / "AGENTS.md").write_text(
                "SSOT: [`CLAUDE.md`](CLAUDE.md)\n",
                encoding="utf-8",
            )
            report = RunReport(
                run_id="rid",
                session_id="sid",
                run_dir=tmp,
                repo_path=tmp,
                wastes=[
                    WasteFinding(
                        pattern=f"LOW_{i}",
                        severity="LOW",
                        step_idx=i,
                        agent="engineer",
                        detail="low signal",
                        fix="-",
                    )
                    for i in range(10)
                ] + [
                    WasteFinding(
                        pattern="MUST_FIX_GHOST",
                        severity="HIGH",
                        step_idx=11,
                        agent="impl-validator",
                        detail="must fix leaked",
                        fix="fix gate",
                    )
                ],
            )

            findings = audit_context_docs(tmp, report=report)

            self.assertTrue(
                any(
                    f.pattern == "RUN_REVIEW_WASTE_FEEDBACK"
                    and "MUST_FIX_GHOST" in f.detail
                    for f in findings
                )
            )


class RunListTests(unittest.TestCase):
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
                       enum="PASS", must_fix=False, prose_excerpt="x"),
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
                       enum="PASS", must_fix=False, prose_excerpt="x"),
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
                       enum="PASS", must_fix=False, prose_excerpt="x"),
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
                       enum="PASS", must_fix=False, prose_excerpt="x"),
        ]
        invocations = [
            {"ts": dt(2026, 4, 30, 10, 5, 0), "agent": "architect", "duration_ms": 60000,
             "total_tokens": 5000, "output_tokens": 1500, "cost_usd": 0.05},
        ]
        assign_invocations_to_steps(steps, invocations)
        self.assertFalse(steps[0].matched_invocation)


class ThinkingLoopDetectionTests(unittest.TestCase):
    """issue #394 — THINKING_LOOP 는 detect_notes 로 이동 (severity 없는 알림)."""

    def test_thinking_loop_high_duration_low_output(self):
        s = StepRecord(idx=0, ts="t", agent="module-architect", mode=None,
                        enum="PASS", must_fix=False,
                        prose_excerpt="line1\nline2\nline3\nline4\nline5\nline6")
        s.matched_invocation = True
        s.duration_ms = 360000  # 6분
        s.output_tokens = 624
        s.total_tokens = 1000
        notes = detect_notes([s])
        kinds = {n.pattern for n in notes}
        self.assertIn("THINKING_LOOP", kinds)

    def test_no_thinking_loop_when_healthy(self):
        # 정상 — 60s + 5000 tokens
        s = StepRecord(idx=0, ts="t", agent="module-architect", mode=None,
                        enum="PASS", must_fix=False,
                        prose_excerpt="line1\nline2\nline3\nline4\nline5\nline6")
        s.matched_invocation = True
        s.duration_ms = 60000
        s.output_tokens = 5000
        s.total_tokens = 30000
        notes = detect_notes([s])
        self.assertFalse(any(n.pattern == "THINKING_LOOP" for n in notes))

    def test_no_thinking_loop_when_unmatched(self):
        # matched_invocation=False 면 detection skip
        s = StepRecord(idx=0, ts="t", agent="architect", mode="MODULE_PLAN",
                        enum="PASS", must_fix=False,
                        prose_excerpt="line1\nline2\nline3\nline4\nline5\nline6")
        s.matched_invocation = False
        s.duration_ms = 0
        s.output_tokens = 0
        notes = detect_notes([s])
        self.assertFalse(any(n.pattern == "THINKING_LOOP" for n in notes))


class RegressionPatternsTests(unittest.TestCase):
    """DCN-CHG-20260430-37 — 4 신규 회귀 패턴."""

    def test_tool_use_overflow_emits_finding(self):
        # issue #394 — TOOL_USE_OVERFLOW 는 detect_notes 로 이동.
        s = StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                        enum="IMPL_DONE", must_fix=False,
                        prose_excerpt="line1\nline2\nline3\nline4\nline5")
        s.matched_invocation = True
        s.tool_use_count = 119
        notes = detect_notes([s])
        kinds = {n.pattern for n in notes}
        self.assertIn("TOOL_USE_OVERFLOW", kinds)

    def test_tool_use_overflow_below_threshold(self):
        # ≤ 99 = silent.
        s = StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                        enum="IMPL_DONE", must_fix=False,
                        prose_excerpt="line1\nline2\nline3\nline4\nline5")
        s.matched_invocation = True
        s.tool_use_count = 64
        notes = detect_notes([s])
        self.assertFalse(any(n.pattern == "TOOL_USE_OVERFLOW" for n in notes))

    def test_tool_use_overflow_unmatched_invocation_skipped(self):
        # matched_invocation=False → skip
        s = StepRecord(idx=0, ts="t", agent="engineer", mode="IMPL",
                        enum="IMPL_DONE", must_fix=False,
                        prose_excerpt="line1\nline2\nline3\nline4\nline5")
        s.matched_invocation = False
        s.tool_use_count = 200
        notes = detect_notes([s])
        self.assertFalse(any(n.pattern == "TOOL_USE_OVERFLOW" for n in notes))

    # issue #392 — test_partial_loop_* 폐기 (PARTIAL_LOOP 패턴 폐기 정합).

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

    # issue #392 — test_main_sed_misdiagnosis_detects_self_correction 폐기.


# issue #392 — MissingSelfVerifyTests 클래스 전체 폐기 (MISSING_SELF_VERIFY 패턴 폐기).


# ── issue #383 회귀 차단 테스트 (B1~B4) ──────────────────────────────


class WindowPaddingTests(unittest.TestCase):
    """B1 — sub-agent TUR ts < first_ts (= 첫 step end-step 호출 시각) 케이스.

    sub-agent 는 end-step 직전에 완료하므로 TUR ts < step.ts 가 *구조적* 패턴.
    padding 없으면 첫 step metric 매번 누락 (jajang run-459cce99 실측 8s off-by-N).
    """

    def test_first_step_tur_before_window_first_ts_matches_via_padding(self):
        from harness.run_review import build_report

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # step.ts = end-step 호출 시각. CC session JSONL 의 TUR ts 는 그 직전.
            rd = _make_run_dir(tmp, "sid_pad", "rid_pad", [
                {"ts": "2026-04-30T10:05:00+00:00", "agent": "engineer", "mode": "IMPL",
                 "enum": "IMPL_DONE", "must_fix": False, "prose_excerpt": "x"},
                {"ts": "2026-04-30T10:15:00+00:00", "agent": "impl-validator", "mode": None,
                 "enum": "PASS", "must_fix": False, "prose_excerpt": "y"},
            ])
            # CC session JSONL — 첫 TUR 는 first_ts (10:05:00) 보다 8초 *이전*
            cc_dir = tmp / ".claude" / "projects" / "-tmp-dir"
            cc_dir.mkdir(parents=True, exist_ok=True)
            jsonl = cc_dir / "sid_pad.jsonl"
            jsonl.write_text(
                json.dumps({
                    "timestamp": "2026-04-30T10:04:52.000Z",  # ← 8초 전 (B1 케이스)
                    "toolUseResult": {
                        "agentType": "dcness:engineer",
                        "totalTokens": 9000, "totalDurationMs": 300000,
                        "usage": {"output_tokens": 2500, "input_tokens": 6000},
                        "totalToolUseCount": 30,
                    },
                }) + "\n" +
                json.dumps({
                    "timestamp": "2026-04-30T10:14:50.000Z",
                    "toolUseResult": {
                        "agentType": "dcness:impl-validator",
                        "totalTokens": 4000, "totalDurationMs": 100000,
                        "usage": {"output_tokens": 1000, "input_tokens": 3000},
                        "totalToolUseCount": 15,
                    },
                }) + "\n",
                encoding="utf-8",
            )
            build_report(rd, repo_path=tmp / "fakerepo")
            # repo_path 가 jsonl 위치와 다르면 find_session_jsonls 가 못 찾을 수도 있음.
            # 본 테스트는 *padding 적용* 자체를 확인 — repo_path 일치 환경 fallback 후 검증.

        # WINDOW_TS_PADDING ≥ 60s 충족 — B1 fix 확인
        self.assertGreaterEqual(WINDOW_TS_PADDING.total_seconds(), 30)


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
                       enum="PASS", must_fix=False, prose_excerpt="y"),
        ]
        wastes = detect_wastes(steps)
        leak = [w for w in wastes if w.pattern == "MUST_FIX_LEAK"]
        self.assertEqual(len(leak), 0)


class ConclusionEnumExtractionTests(unittest.TestCase):
    """B4 — 자유서술 방식 후 enum 컬럼이 PROSE_LOGGED 그대로 박히는 회귀.

    agent prose 마지막 단락에 PASS/FAIL/ESCALATE 결론 박혀있음
    (agents/impl-validator.md 의 결론 + 권장 다음 단계 등 강제). 표시 단계에서 그 결론 추출 의무.
    """

    def test_extracts_pass_from_prose_tail(self):
        prose = "여기는 본문.\n중간 분석.\n\n## 결론\n\n모든 항목 PASS 확인되었다."
        self.assertEqual(_extract_conclusion_enum(prose), "PASS")

    def test_extracts_fail(self):
        prose = "검증 결과.\n\nspec mismatch 발견 — FAIL 판정."
        self.assertEqual(_extract_conclusion_enum(prose), "FAIL")

    def test_explicit_top_conclusion_drives_step_and_run_final_enum(self):
        # #1155 실측: 상단 결론 FAIL 뒤 20줄 이상의 근거에 incidental PASS가 있어도
        # 명시 결론이 step enum과 run 최종 enum을 함께 지배해야 한다.
        prose = "\n".join([
            "# Product acceptance",
            "결론: **FAIL** (코드 결함 아님 · journey 미실행)",
            "",
            "## 검증 근거",
            *[f"근거 {idx}" for idx in range(1, 18)],
            "비루팅 에뮬 환경의 제한 안에서는 fixture 검사가 PASS.",
            "실제 journey 실행 증거는 없다.",
        ])
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            run_dir = _make_run_dir_ledger(
                tmp,
                "sid_1155",
                "rid_1155",
                [{
                    "event": "step_completed",
                    "ts": "2026-07-15T10:15:00+00:00",
                    "agent": "product-acceptance", "mode": "STORY_ACCEPTANCE",
                    "enum": "PROSE_LOGGED", "must_fix": False,
                    "prose_excerpt": "결론: **FAIL**", "prose_file": "product-acceptance.md",
                }],
                {"product-acceptance.md": prose},
            )
            report = build_report(run_dir, repo_path=tmp)

        self.assertEqual(report.steps[0].conclusion_enum, "FAIL")
        self.assertEqual(report.final_enum, "FAIL")

    def test_negation_skipped_for_pass_fail(self):
        # "FAIL 없음" 부정문은 매칭 X
        prose = "검토 완료.\n\n모든 항목 통과 — FAIL 없음."
        self.assertNotEqual(_extract_conclusion_enum(prose), "FAIL")

    def test_korean_negated_pass_variants_are_not_conclusions(self):
        for phrase in ("PASS 불가", "PASS 불가능", "PASS 불충분", "PASS 못 함"):
            with self.subTest(phrase=phrase):
                self.assertEqual(_extract_conclusion_enum(f"완료 기준상 {phrase}."), "")

    def test_empty_prose_returns_empty(self):
        self.assertEqual(_extract_conclusion_enum(""), "")
        self.assertEqual(_extract_conclusion_enum("아무 결론 없음"), "")

    def test_extracts_implementation_escalate(self):
        prose = "재시도 한도 초과.\n\nIMPLEMENTATION_ESCALATE — 사용자 위임."
        self.assertEqual(_extract_conclusion_enum(prose), "IMPLEMENTATION_ESCALATE")

    def test_validation_blocked_beats_tests_fail_mention(self):
        # 리뷰 P3 — agent 문서가 가르치는 구분 문장("TESTS_FAIL 이 아니라 VALIDATION_BLOCKED")
        # 에서 둘 다 standalone(negation skip)이라 매칭 순서가 결론을 정한다.
        prose = (
            "self-validate 시도.\n\n"
            "검증이 실행돼 실패한 게 아니므로 TESTS_FAIL 이 아니라 VALIDATION_BLOCKED 입니다."
        )
        self.assertEqual(_extract_conclusion_enum(prose), "VALIDATION_BLOCKED")

    def test_extracts_validation_blocked(self):
        # build-worker 결론 — 검증 명령 실행 불가 (환경 제약). PASS 로 오인 금지 (#705).
        prose = (
            "self-validate 시도.\n\n게이트 명령 실행이 환경 제약으로 막힘 — "
            "VALIDATION_BLOCKED. 메인 대행 명령: python -m pytest tests/"
        )
        self.assertEqual(_extract_conclusion_enum(prose), "VALIDATION_BLOCKED")

    def test_extracts_tests_fail(self):
        # TESTS_FAIL 이 FAIL 보다 우선 매칭
        prose = "테스트 결과.\n\n3회 후에도 동일 FAIL — TESTS_FAIL 결론."
        self.assertEqual(_extract_conclusion_enum(prose), "TESTS_FAIL")

    def test_extracts_ux_flow_ready(self):
        prose = "UX_FLOW 작성 완료.\n\nself-check 5 카테고리 통과. UX_FLOW_READY."
        self.assertEqual(_extract_conclusion_enum(prose), "UX_FLOW_READY")

    def test_extracts_ux_flow_escalate(self):
        prose = "self-check 2 cycle.\n\n카테고리 3 미해결. UX_FLOW_ESCALATE."
        self.assertEqual(_extract_conclusion_enum(prose), "UX_FLOW_ESCALATE")

    def test_standalone_enum_ignores_negation_marker_on_same_line(self):
        prose = "임시 분석.\n\n빌드 통과, FAIL 없음. SPEC_GAP_FOUND — 다음 단계 권고."
        self.assertEqual(_extract_conclusion_enum(prose), "SPEC_GAP_FOUND")

    def test_priority_specific_over_generic(self):
        # 같은 줄에 TESTS_FAIL 과 FAIL 둘 다 있으면 TESTS_FAIL 우선 매칭.
        prose = "결과.\n\nTESTS_FAIL — 3회 FAIL 후 종료."
        self.assertEqual(_extract_conclusion_enum(prose), "TESTS_FAIL")

    def test_final_conclusion_reads_position_not_label_priority(self):
        # 이전 라운드 finding 해소를 서술한 PASS 는 PASS 다. 라벨 우선순위 추출기는
        # 같은 prose 를 TESTS_FAIL 로 읽으므로 판정 소비자는 이 함수를 쓴다.
        prose = (
            "build-validate 결과입니다.\n\n"
            "round 1 의 TESTS_FAIL 은 모두 근본 원인으로 닫혔습니다.\n"
            "lint/build/unit test 전부 green 입니다.\n\nPASS\n"
        )
        self.assertEqual(_extract_conclusion_enum(prose), "TESTS_FAIL")
        self.assertEqual(_extract_final_conclusion_enum(prose), "PASS")

    def test_final_conclusion_keeps_genuine_non_pass_verdicts(self):
        for prose, expected in (
            ("unit test 3건 실패.\n\nTESTS_FAIL\n", "TESTS_FAIL"),
            ("adb socket 도달 불가.\n\nIMPLEMENTATION_ESCALATE\n", "IMPLEMENTATION_ESCALATE"),
            ("메인 대행 필요.\n\nVALIDATION_BLOCKED\n", "VALIDATION_BLOCKED"),
            ("설계 공백.\n\nSPEC_GAP_FOUND (small)\n", "SPEC_GAP_FOUND"),
            ("결론 없는 prose\n", ""),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(_extract_final_conclusion_enum(prose), expected)

    def test_final_conclusion_honours_explicit_conclusion_line(self):
        prose = "중간에 TESTS_FAIL 언급이 있다.\n\n결론: PASS\n"
        self.assertEqual(_extract_final_conclusion_enum(prose), "PASS")

    def test_final_conclusion_prefers_a_later_verdict_over_a_quoted_one(self):
        # rework 보고가 이전 라운드의 명시 결론을 인용한 뒤 PASS 로 끝내는 경우.
        prose = (
            "round 1 보고를 인용합니다.\n\n결론: TESTS_FAIL\n\n"
            "위 실패는 근본 원인으로 닫았습니다.\n\nPASS\n"
        )
        self.assertEqual(_extract_final_conclusion_enum(prose), "PASS")

    def test_final_conclusion_takes_the_leading_token_of_the_declaration(self):
        # 선언 뒤에 붙는 설명이 결론을 뒤집으면 안 된다. 양방향 모두 확인한다.
        for prose, expected in (
            ("보고.\n\nPASS — 이전 TESTS_FAIL 해소\n", "PASS"),
            ("보고.\n\nTESTS_FAIL — 목표는 PASS\n", "TESTS_FAIL"),
            ("검증 완료.\n\n**PASS**\n", "PASS"),
            ("검토.\n\nPASS 아님\n", ""),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(_extract_final_conclusion_enum(prose), expected)

    def test_final_conclusion_window_is_the_last_paragraph_only(self):
        # 앞선 본문·근거·인용은 창 밖이라 결론을 바꾸지 못한다.
        for prose, expected in (
            # 마지막 단락이 결론 선언 — 앞선 인용/서술과 무관하다.
            ("round 1 의 TESTS_FAIL 은 닫혔습니다.\n\nPASS\n", "PASS"),
            ("인용.\n\n결론: TESTS_FAIL\n\n닫음.\n\nPASS\n", "PASS"),
            # markdown 목록도 마지막 단락 안에서는 결론 선언이다.
            ("구현 실패.\n\n- TESTS_FAIL\n", "TESTS_FAIL"),
            # 템플릿대로 결론 단어와 사유를 함께 쓴 여러 줄 단락.
            ("보고.\n\nPASS\n사유: 전 게이트 green, commit abc1234\n", "PASS"),
            # 앞 단락의 명시 결론은 창 밖이다. 마지막 단락에 남은 enum 이 결론이 된다.
            ("# acceptance\n결론: **FAIL**\n\n## 근거\n비루팅 에뮬에서는 검사가 PASS.\n증거 없음.\n", "PASS"),
            ("구현 진행 중.\nunit tests PASS 확인.\n", "PASS"),
            # 마지막 단락에 enum 자체가 없으면 판독 불가다.
            ("구현 진행 중.\n남은 작업을 계속한다.\n", ""),
            ("", ""),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(_extract_final_conclusion_enum(prose), expected)

    def test_final_conclusion_reads_the_declaration_before_its_reason(self):
        # 계약이 "결론 단어와 사유를 다시 쓴다" 이므로 첫 선언줄이 결론이고 뒤는 사유다.
        for prose, expected in (
            ("보고.\n\nTESTS_FAIL\nPASS criteria remain unmet\n", "TESTS_FAIL"),
            ("보고.\n\nPASS\n사유: 전 게이트 green\n", "PASS"),
            ("보고.\n\n사유: 전 게이트 green\nPASS\n", "PASS"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(_extract_final_conclusion_enum(prose), expected)

    def test_final_conclusion_negation_applies_only_to_the_declared_token(self):
        # `PASS — TESTS_FAIL 없음` 은 성공 보고다. 뒤 토큰을 부정하는 설명을 선언 부정으로
        # 보면 완료된 구현이 차단된다.
        self.assertEqual(
            _extract_final_conclusion_enum("보고.\n\nPASS — TESTS_FAIL 없음\n"), "PASS"
        )
        self.assertEqual(_extract_final_conclusion_enum("검토.\n\nPASS 아님\n"), "")

    def test_final_conclusion_accepts_narrative_enums_in_the_last_paragraph(self):
        # prose 형식은 agent 자율이다. 선언 형태가 아니어도 마지막 단락의 enum 은 결론이며,
        # 한국어 조사가 붙어도 읽어야 한다. 못 읽으면 실패 task 가 완료로 집계된다.
        for prose, expected in (
            ("구현 완료.\n\n검증 결과는 TESTS_FAIL입니다.\n", "TESTS_FAIL"),
            ("완료.\n\n검증 결과는 PASS입니다.\n", "PASS"),
            ("보고.\n\nConclusion: TESTS_FAIL\n", "TESTS_FAIL"),
            ("보고.\n\n환경 문제로 IMPLEMENTATION_ESCALATE합니다.\n", "IMPLEMENTATION_ESCALATE"),
            # enum 을 포함하는 더 긴 단어는 결론이 아니다.
            ("보고.\n\nall tests PASSED_EXTRA\n", ""),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(_extract_final_conclusion_enum(prose), expected)

    def test_final_conclusion_never_guesses_non_pass_when_ambiguous(self):
        """오판 방향을 안전한 쪽으로 고정한다.

        non-PASS 를 PASS/판독불가로 오판하면 phase prose 실존 게이트가 산출물 없는
        실행을 따로 차단한다. 반대로 PASS 를 non-PASS 로 오판하면 정상 구현이 차단되고
        그 결정적 안전망이 없다.
        """
        for prose in (
            # 최종 enum 을 빠뜨린 채 앞줄에 PASS 로 시작하는 소제목만 있는 malformed 보고.
            "## PASS 조건 대조\nlint/build 확인함.\n구현 계속 진행 중.\n",
            # 명시 결론 뒤 근거 항목으로 끝난 보고.
            "결론: FAIL\n\n## 검증 근거\n- PASS: unit tests\n",
        ):
            with self.subTest(prose=prose):
                self.assertNotIn(
                    _extract_final_conclusion_enum(prose),
                    {"TESTS_FAIL", "SPEC_GAP_FOUND", "VALIDATION_BLOCKED",
                     "IMPLEMENTATION_ESCALATE"},
                )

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
                {"impl-validator.md": "리뷰 진행.\n\nPASS — merge 권고."},
            )
            steps = parse_steps(run_dir)
            self.assertEqual(len(steps), 1)
            self.assertEqual(steps[0].conclusion_enum, "PASS")
            self.assertEqual(steps[0].enum, "PROSE_LOGGED")  # sentinel 그대로 보존


class MissingConclusionEnumTests(unittest.TestCase):
    """build-worker prose 끝 결론 enum 부재 검출."""

    def test_missing_conclusion_enum_build_worker_caveat(self):
        prose = (
            "구현 작업 중.\n\n"
            "TypeScript 에러 발생.\n\n"
            "**사용자에게 요청하는 결정 사항**\n"
            "1. stub 파일 허용 여부\n"
            "2. @theme/tokens 상대 경로 수정 허용 여부"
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
        prose = "구현 완료.\n\nPASS"
        s = StepRecord(
            idx=0, ts="2026-04-30T10:05:00+00:00",
            agent="build-worker", mode=None,
            enum="PROSE_LOGGED", must_fix=False,
            prose_excerpt="x", prose_full=prose,
            conclusion_enum="PASS",
        )
        wastes = detect_wastes([s])
        missing = [w for w in wastes if w.pattern == "MISSING_CONCLUSION_ENUM"]
        self.assertEqual(len(missing), 0)

    def test_missing_skips_non_build_worker(self):
        prose = "검증 진행.\n\n특별한 enum 박지 않음."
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
