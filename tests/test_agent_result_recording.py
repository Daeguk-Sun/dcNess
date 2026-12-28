"""하위 에이전트 결과를 훅이 원문·시각·대상 커밋 그대로 기록하는지 검증한다.

이어서 부른(SendMessage) 에이전트는 Agent 도구 호출 없이 같은 agent_id 로
SubagentStart/SubagentStop 만 다시 발화한다. implementation chain 이 연 run 은 메인
매핑이 없어 begin-step 으로 연 step 에 결과를 연결해야 한다.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path

from harness.hooks import (
    _close_validation_sequence_status,
    handle_posttooluse_agent,
    handle_pretooluse_agent,
    handle_subagent_start,
    handle_subagent_stop,
)
from harness.ledger import candidate_identity, read_events, read_step_completed
from harness.run_review import timings
from harness.session_state import evaluate_order_gate_for_step, live_path, read_live, transition, write_pid_current_run

SID, RID, OTHER = "sid-agent-result", "run-aaaaaaaa", "run-bbbbbbbb"
PID = 54321
FAIL = "| 조건 | 판정 |\n|---|---|\n| 1 | 불충족 |\n\nMUST FIX: 1\n결론: FAIL"
PASS = "직전 지적 1건을 확인했습니다.\n\n남은 경고: 없음\n\nMUST FIX: 0\n결론: PASS"


class AgentResultRecordingTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self._git("init", "-q")
        self._commit("one")
        self.base = self.project / ".claude" / "harness-state"
        transition(SID, "session_initialized", base_dir=self.base)
        self._open(RID)

    def _git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       cwd=self.project, check=True, capture_output=True)

    def _commit(self, text: str) -> None:
        (self.project / "a.txt").write_text(text, encoding="utf-8")
        self._git("add", "a.txt")
        self._git("commit", "-qm", text)

    def _open(self, rid: str) -> None:
        transition(SID, "run_started", run_id=rid, entry_point="impl", lane="lite", base_dir=self.base)

    def _map(self, rid: str) -> None:
        write_pid_current_run(PID, rid, base_dir=self.base)

    def _begin(self, agent: str, mode: str | None = None, rid: str = RID) -> None:
        transition(SID, "step_started", run_id=rid, agent=agent, mode=mode, base_dir=self.base,
                   **candidate_identity(self.project))

    def _start(self, agent: str, agent_id: str) -> None:
        with redirect_stdout(StringIO()):
            handle_subagent_start({"session_id": SID, "agent_id": agent_id, "agent_type": f"dcness:{agent}",
                                   "cwd": str(self.project)}, cc_pid=PID, base_dir=self.base)

    def _stop(self, agent: str, agent_id: str, text: str | None) -> None:
        with redirect_stderr(StringIO()):
            handle_subagent_stop({"session_id": SID, "agent_id": agent_id, "agent_type": f"dcness:{agent}",
                                  "last_assistant_message": text}, cc_pid=PID, base_dir=self.base)

    def _spawned(self, agent: str, agent_id: str, text: str | None) -> None:
        """매핑된 run 의 첫 Agent 호출."""
        tool = {"session_id": SID, "tool_use_id": f"tool-{agent_id}", "tool_name": "Agent",
                "tool_input": {"subagent_type": f"dcness:{agent}"}}
        self.assertEqual(handle_pretooluse_agent(tool, cc_pid=PID, base_dir=self.base), 0)
        self._start(agent, agent_id)
        self._stop(agent, agent_id, text)

    def _done(self, rid: str = RID) -> list[dict]:
        return read_step_completed(SID, rid, base_dir=self.base)

    def _proses(self, rid: str = RID) -> list[str]:
        return [Path(s["prose_file"]).read_text(encoding="utf-8").strip() for s in self._done(rid)]

    def _slot(self, rid: str = RID) -> dict:
        return read_live(SID, base_dir=self.base)["active_runs"][rid]

    # ── 이어서 부른 에이전트 ─────────────────────────────

    def test_resumed_agent_is_recorded_as_a_new_step(self) -> None:
        self._map(RID)
        self._spawned("impl-validator", "a1", FAIL)
        first = candidate_identity(self.project)
        self._commit("two")
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._proses(), [FAIL, PASS])
        heads = [s["candidate_head"] for s in self._done()]
        self.assertEqual(heads, [first["candidate_head"], candidate_identity(self.project)["candidate_head"]])

    def test_resume_after_explicit_begin_step_closes_that_step(self) -> None:
        self._map(RID)
        self._spawned("impl-validator", "a1", FAIL)
        self._begin("impl-validator", "CODEBASE_SANITY")
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual([s["mode"] for s in self._done()], [None, "CODEBASE_SANITY"])
        self.assertIsNone(self._slot()["current_step"])

    def test_repeated_stop_event_is_recorded_once(self) -> None:
        self._map(RID)
        self._spawned("impl-validator", "a1", FAIL)
        self._start("impl-validator", "a1")
        self._start("impl-validator", "a1")
        for _ in range(2):
            self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._proses(), [FAIL, PASS])
        started = [e for e in read_events(SID, RID, base_dir=self.base) if e["event"] == "step_started"]
        self.assertEqual(len(started), 2)

    def test_resume_does_not_touch_a_finished_run_or_another_open_step(self) -> None:
        self._map(RID)
        self._spawned("impl-validator", "a1", FAIL)
        self._begin("product-acceptance", "STORY_ACCEPTANCE")
        step = self._slot()["current_step"]
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._slot()["current_step"], step)
        self.assertEqual(self._proses(), [FAIL])

        transition(SID, "step_aborted", run_id=RID, agent="product-acceptance", mode="STORY_ACCEPTANCE",
                   category="test", base_dir=self.base)
        transition(SID, "run_completed", run_id=RID, base_dir=self.base)
        before = read_events(SID, RID, base_dir=self.base)
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(read_events(SID, RID, base_dir=self.base), before)

        # 닫힌 run 의 에이전트를 이어서 불러도 다른 run 의 step 을 대신 완료하지 않는다.
        self._open(OTHER)
        self._begin("impl-validator", rid=OTHER)
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._done(OTHER), [])
        self.assertNotIn("agent_id", self._slot(OTHER)["current_step"])

    def test_agent_of_a_cleaned_up_run_is_not_attached_to_another_run(self) -> None:
        self._map(RID)
        self._spawned("impl-validator", "a1", FAIL)
        live = live_path(SID, base_dir=self.base)
        state = json.loads(live.read_text(encoding="utf-8"))
        del state["active_runs"][RID]
        live.write_text(json.dumps(state), encoding="utf-8")
        self._open(OTHER)
        self._begin("impl-validator", rid=OTHER)
        step = self._slot(OTHER)["current_step"]
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._slot(OTHER)["current_step"], step)
        self.assertEqual((self._done(OTHER), self._proses()), ([], [FAIL]))

    def test_agent_recovered_by_end_step_still_belongs_to_its_run(self) -> None:
        self._begin("impl-validator")
        self._start("impl-validator", "a1")
        prose = self.base / "manual.md"
        prose.write_text(FAIL, encoding="utf-8")
        transition(SID, "step_completed", run_id=RID, agent="impl-validator", mode=None,
                   prose=FAIL, prose_path=prose, base_dir=self.base)
        prose.unlink()  # 원문이 없어져도 소속은 바뀌지 않는다.
        self._open(OTHER)
        self._begin("impl-validator", rid=OTHER)
        step = self._slot(OTHER)["current_step"]
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._slot(OTHER)["current_step"], step)
        self.assertEqual(self._done(OTHER), [])

    def test_result_goes_to_the_begun_step_not_to_a_headless_one(self) -> None:
        self._map(RID)
        self._begin("impl-validator")
        transition(SID, "step_identity_bound", run_id=RID, agent="impl-validator", mode=None,
                   lifecycle_owner="headless:1", base_dir=self.base)
        headless = self._slot()["current_step"]
        self._open(OTHER)
        self._begin("impl-validator", rid=OTHER)
        self._start("impl-validator", "g1")
        self._stop("impl-validator", "g1", PASS)
        self.assertEqual(self._proses(OTHER), [PASS])
        self.assertEqual((self._done(), self._slot()["current_step"]), ([], headless))

    def test_step_reopened_by_another_wrapper_is_not_aborted(self) -> None:
        def owned(owner: str) -> None:
            self._begin("impl-validator")
            transition(SID, "step_identity_bound", run_id=RID, agent="impl-validator", mode=None,
                       lifecycle_owner=owner, base_dir=self.base)

        def interrupt() -> None:
            transition(SID, "step_aborted", run_id=RID, agent="impl-validator", mode=None,
                       category="interrupted", expected_owner="headless:1", base_dir=self.base)

        owned("headless:1")
        interrupt()
        self.assertIsNone(self._slot()["current_step"])
        owned("headless:2")
        interrupt()  # 앞 step 을 보고 판단한 두 번째 wrapper
        self.assertEqual(self._slot()["current_step"]["lifecycle_owner"], "headless:2")

    def test_agent_of_a_run_closed_midway_still_belongs_to_it(self) -> None:
        self._begin("impl-validator")
        self._start("impl-validator", "a1")
        transition(SID, "run_completed", run_id=RID, base_dir=self.base)
        self._open(OTHER)
        self._begin("impl-validator", rid=OTHER)
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._done(OTHER), [])
        self.assertNotIn("agent_id", self._slot(OTHER)["current_step"])

    def test_resume_after_manual_recovery_is_recorded(self) -> None:
        self._map(RID)
        self._spawned("impl-validator", "a1", None)  # 최종 메시지 없이 끝난 비동기 Agent
        prose = self.base / "manual.md"
        prose.write_text(FAIL, encoding="utf-8")
        transition(SID, "step_completed", run_id=RID, agent="impl-validator", mode=None,
                   prose=FAIL, prose_path=prose, base_dir=self.base)
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._proses(), [FAIL, PASS])

    def test_headless_wrapper_does_not_take_over_an_agent_step(self) -> None:
        self._begin("impl-validator")
        self._start("impl-validator", "a1")
        with self.assertRaises(ValueError):
            transition(SID, "step_identity_bound", run_id=RID, agent="impl-validator", mode=None,
                       lifecycle_owner="headless:1", base_dir=self.base)
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._proses(), [PASS])

    def test_late_wrapper_result_does_not_close_the_next_step(self) -> None:
        self._begin("impl-validator")
        self._start("impl-validator", "a1")
        prose = self.base / "late.md"
        prose.write_text(FAIL, encoding="utf-8")
        transition(SID, "step_completed", run_id=RID, agent="impl-validator", mode=None, prose=FAIL,
                   prose_path=prose, owner="headless:1", base_dir=self.base)
        self.assertNotIn("candidate_head", self._done()[0])
        self.assertIn("not_close_evidence", self._done()[0])
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._proses(), [FAIL, PASS])
        self.assertNotIn("not_close_evidence", self._done()[1])

    def test_resumed_result_is_not_close_evidence_without_begin_step(self) -> None:
        self._open(OTHER)
        self._map(OTHER)
        live = live_path(SID, base_dir=self.base)
        state = json.loads(live.read_text(encoding="utf-8"))
        state["active_runs"][OTHER]["acceptance_required"] = True
        live.write_text(json.dumps(state), encoding="utf-8")
        self._begin("impl-validator", rid=OTHER)
        self._spawned("impl-validator", "a1", FAIL)

        def blocked() -> tuple[str, str]:
            now = candidate_identity(self.project)
            return (
                evaluate_order_gate_for_step(SID, OTHER, "product-acceptance", "STORY_ACCEPTANCE",
                                             base_dir=self.base, **now) or "",
                (_close_validation_sequence_status(SID, OTHER, base_dir=self.base) or ("",))[0],
            )

        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertIn("마감 근거로 쓸 수 없습니다", blocked()[0])
        self.assertEqual(blocked()[1], "receipt_not_close_evidence")
        self._begin("impl-validator", rid=OTHER)
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(blocked(), ("", "acceptance_missing"))

    def test_resume_stays_in_its_own_run(self) -> None:
        self._map(RID)
        self._spawned("impl-validator", "a1", FAIL)
        self._open(OTHER)
        self._begin("impl-validator", rid=OTHER)
        other_step = self._slot(OTHER)["current_step"]
        self._commit("two")
        self._start("impl-validator", "a1")
        self._stop("impl-validator", "a1", PASS)
        self.assertEqual(self._proses(), [FAIL, PASS])
        self.assertEqual(self._slot(OTHER)["current_step"], other_step)
        self.assertEqual(self._done()[1]["candidate_head"], candidate_identity(self.project)["candidate_head"])

    def test_resumed_answer_without_a_conclusion_does_not_block_the_next_agent(self) -> None:
        self._map(RID)
        self._spawned("impl-validator", "a1", FAIL)
        for answer in ("그 지적의 근거는 a.txt 1행입니다.", "", None):
            with self.subTest(answer=answer):
                self._start("impl-validator", "a1")
                self._stop("impl-validator", "a1", answer)
                self.assertIsNone(self._slot()["current_step"])
        self.assertEqual(self._proses(), [FAIL])
        self._spawned("impl-validator", "a2", PASS)
        self.assertEqual(self._proses(), [FAIL, PASS])

    # ── 메인 매핑이 없는 run ─────────────────────────────

    def test_unmapped_run_records_original_text_of_begun_step(self) -> None:
        for mapped_elsewhere in (False, True):
            with self.subTest(mapped_elsewhere=mapped_elsewhere):
                if mapped_elsewhere:
                    self._open(OTHER)
                    self._map(OTHER)
                agent_id = f"b{int(mapped_elsewhere)}"
                self._begin("impl-validator")
                tool = {"session_id": SID, "tool_use_id": f"tool-{agent_id}", "tool_name": "Agent",
                        "tool_input": {"subagent_type": "dcness:impl-validator"}}
                handle_pretooluse_agent(tool, cc_pid=PID, base_dir=self.base)
                self._start("impl-validator", agent_id)
                self._stop("impl-validator", agent_id, FAIL)
                out = StringIO()
                with redirect_stdout(out):
                    handle_posttooluse_agent(
                        {**tool, "tool_response": {"status": "completed", "agentId": agent_id, "content": FAIL}},
                        cc_pid=PID, base_dir=self.base)
                self.assertEqual(out.getvalue(), "")
                self.assertEqual(self._proses()[-1], FAIL)
                self.assertIsNone(self._slot()["current_step"])
        self.assertEqual(len(self._done()), 2)
        self.assertEqual(self._done(OTHER), [])

    def test_receipt_keeps_the_commit_the_review_started_on(self) -> None:
        self._begin("impl-validator")
        reviewed = candidate_identity(self.project)
        self._start("impl-validator", "c1")
        self._commit("merged during review")
        self._stop("impl-validator", "c1", PASS)
        self.assertEqual(self._done()[0]["candidate_head"], reviewed["candidate_head"])

    def test_elapsed_time_spans_the_real_review(self) -> None:
        self._begin("impl-validator")
        self._start("impl-validator", "d1")
        ledger_file = next(live_path(SID, base_dir=self.base).parent.glob(f"runs/{RID}/ledger.jsonl"))
        rows = [json.loads(line) for line in ledger_file.read_text(encoding="utf-8").splitlines()]
        rows[-1]["ts"] = (datetime.fromisoformat(rows[-1]["ts"]) - timedelta(seconds=90)).isoformat()
        ledger_file.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self._stop("impl-validator", "d1", PASS)
        self.assertAlmostEqual(
            timings(read_events(SID, RID, base_dir=self.base))["steps"][0]["elapsed_s"], 90, delta=2)

    def test_step_run_by_a_headless_wrapper_is_not_taken_over(self) -> None:
        self._begin("impl-validator")
        transition(SID, "step_identity_bound", run_id=RID, agent="impl-validator", mode=None,
                   lifecycle_owner="headless:1", base_dir=self.base)
        transition(SID, "step_identity_bound", run_id=RID, agent="impl-validator", mode=None,
                   lifecycle_owner="headless:2", base_dir=self.base)
        self.assertEqual(self._slot()["current_step"]["lifecycle_owner"], "headless:1,2")
        self._start("impl-validator", "f1")
        self._stop("impl-validator", "f1", PASS)
        self.assertEqual(self._done(), [])
        self.assertNotIn("agent_id", self._slot()["current_step"])

    def test_background_worker_step_is_left_to_its_wrapper(self) -> None:
        self._begin("build-worker")
        self._start("build-worker", "e1")
        self._stop("build-worker", "e1", "결론: PASS")
        self.assertEqual(self._done(), [])
        self.assertNotIn("agent_id", self._slot()["current_step"])


if __name__ == "__main__":
    unittest.main()
