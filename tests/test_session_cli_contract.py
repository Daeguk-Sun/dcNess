"""Compact contracts for active session-state CLI and activation surfaces."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sys

from harness import ledger, session_state
from harness import session_state_activation as activation
from harness import session_state_cli as cli
from harness import session_state_cli_finalize as finalize


REPO_ROOT = Path(__file__).resolve().parents[1]


class SessionCliLifecycleContractTests(unittest.TestCase):
    sid = "sid-cli-contract"
    rid = "run-a1b2c3d4"
    cc_pid = 45678

    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.previous_cwd = Path.cwd()
        os.chdir(self.base)
        session_state._clear_default_base_cache()
        session_state.transition(
            self.sid,
            "run_started",
            run_id=self.rid,
            entry_point="impl",
            lane="lite",
        )
        session_state.write_pid_session(self.cc_pid, self.sid)
        session_state.write_pid_current_run(self.cc_pid, self.rid)
        self.pid_patch = patch(
            "harness.session_state.get_cc_pid_via_ppid_chain",
            return_value=self.cc_pid,
        )
        self.pid_patch.start()

    def tearDown(self) -> None:
        self.pid_patch.stop()
        os.chdir(self.previous_cwd)
        session_state._clear_default_base_cache()
        self.tmp.cleanup()

    def _complete(self, agent: str, prose: str) -> Path:
        session_state.transition(
            self.sid,
            "step_started",
            run_id=self.rid,
            agent=agent,
            mode=None,
        )
        source = self.base / f"{agent}-source.md"
        source.write_text(prose, encoding="utf-8")
        return source

    def _block_worker_boundary(self) -> None:
        session_state.transition(
            self.sid,
            "run_blocked",
            run_id=self.rid,
            category="worker_boundary",
            agent="build-worker",
            mode="JOURNEY_CONVERGENCE",
            provider="codex-headless",
            reason="mutation-time boundary recovery exhausted",
            raw_log="/tmp/worker.log",
        )

    def _begin_validator(self) -> tuple[int, str]:
        err = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(err):
            rc = cli._cli_begin_step(SimpleNamespace(agent="impl-validator", mode=""))
        return rc, err.getvalue()

    def _accept(self, reason: str) -> tuple[int, str]:
        err = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(err):
            rc = cli._cli_accept_boundary_block(SimpleNamespace(reason=reason))
        return rc, err.getvalue()

    def test_accept_boundary_block_reopens_next_step_in_same_run(self) -> None:
        """#1314 — 사용자가 BLOCK 결과를 수용하면 같은 run 에서 다음 step 을 연다."""
        self._block_worker_boundary()

        rc, err = self._begin_validator()
        self.assertEqual(rc, 1)
        self.assertIn("headless boundary BLOCK", err)
        self.assertIn("dcness-helper accept-boundary-block --reason", err)

        rc, err = self._accept("  ")
        self.assertEqual(rc, 1)
        self.assertIn("--reason", err)

        rc, err = self._accept("사용자가 수렴 결과를 확인하고 받아들임")
        self.assertEqual(rc, 0, err)
        accepted = [
            event
            for event in ledger.read_events(self.sid, self.rid)
            if event.get("event") == "boundary_block_accepted"
        ]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0]["decided_by"], "user")
        self.assertEqual(accepted[0]["reason"], "사용자가 수렴 결과를 확인하고 받아들임")
        self.assertEqual(accepted[0]["blocked_mode"], "JOURNEY_CONVERGENCE")
        self.assertEqual(accepted[0]["blocked_raw_log"], "/tmp/worker.log")

        rc, err = self._begin_validator()
        self.assertEqual(rc, 0, err)

    def test_accept_boundary_block_requires_existing_block(self) -> None:
        rc, err = self._accept("받아들임")

        self.assertEqual(rc, 1)
        self.assertIn("boundary BLOCK", err)

    def test_new_boundary_block_after_acceptance_blocks_again(self) -> None:
        self._block_worker_boundary()
        self.assertEqual(self._accept("받아들임")[0], 0)
        self._block_worker_boundary()

        rc, err = self._begin_validator()

        self.assertEqual(rc, 1)
        self.assertIn("headless boundary BLOCK", err)

    def test_pr_merged_event_records_merged_head(self) -> None:
        with redirect_stdout(StringIO()):
            rc = cli._main(["ledger-event", "pr_merged", "--pr", "7", "--head", "a" * 40])
        self.assertEqual(rc, 0)
        merged = ledger.read_events(self.sid, self.rid)[-1]
        self.assertEqual(merged["event"], "pr_merged")
        self.assertEqual(merged["head_sha"], "a" * 40)

    def test_manual_ledger_event_cannot_forge_block_acceptance(self) -> None:
        self.assertIn("boundary_block_accepted", ledger.LIFECYCLE_EVENT_TYPES)
        self.assertNotIn("boundary_block_accepted", ledger.MANUAL_EVENT_TYPES)

    def test_acceptance_required_marked_is_idempotent_and_impl_only(self) -> None:
        """#1240 — chain 이 재사용한 run 에 검수 표시를 한 번만 올린다."""
        self.assertIs(
            session_state.transition(self.sid, "acceptance_required_marked", run_id=self.rid),
            True,
        )
        self.assertIs(
            session_state.transition(self.sid, "acceptance_required_marked", run_id=self.rid),
            False,
        )
        slot = session_state.read_live(self.sid)["active_runs"][self.rid]
        self.assertIs(slot["acceptance_required"], True)
        marked = [
            event
            for event in ledger.read_events(self.sid, self.rid)
            if event["event"] == "acceptance_required_marked"
        ]
        self.assertEqual(len(marked), 1)
        self.assertNotIn("acceptance_required_marked", ledger.MANUAL_EVENT_TYPES)

        design_rid = "run-d1d2d3d4"
        session_state.transition(
            self.sid, "run_started", run_id=design_rid, entry_point="design", stage="design-ux"
        )
        with self.assertRaises(ValueError):
            session_state.transition(self.sid, "acceptance_required_marked", run_id=design_rid)

    def test_end_step_rejects_invalid_contract_without_completing_step(self) -> None:
        for prose, message in (
            ("PASS", "결론 줄 없음"),
            ("결론: PASS 설명", "결론 줄 형식 오류"),
            ("결론: PASS", "MUST FIX 줄 없음"),
        ):
            with self.subTest(prose=prose):
                source = self._complete("impl-validator", prose)
                stderr = StringIO()
                with redirect_stdout(StringIO()), redirect_stderr(stderr):
                    rc = finalize._cli_end_step(SimpleNamespace(
                        agent="impl-validator", mode=None, prose_file=str(source), provider=None,
                    ))
                self.assertEqual(rc, 1)
                self.assertIn(message, stderr.getvalue())
                self.assertEqual(ledger.read_step_completed(self.sid, self.rid), [])

    def test_end_step_logs_prose_receipt_and_rejects_missing_input(self) -> None:
        source = self._complete("impl-validator", '검증 완료\n\n결론: PASS\nMUST FIX: 0\n')
        stdout = StringIO()
        stderr = StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            rc = finalize._cli_end_step(
                SimpleNamespace(
                    agent="dcness:impl-validator",
                    mode=None,
                    prose_file=str(source),
                    provider="claude",
                )
            )

        self.assertEqual(rc, 0)
        self.assertEqual(stdout.getvalue().strip(), "PROSE_LOGGED")
        self.assertIn("[impl-validator = PROSE_LOGGED]", stderr.getvalue())
        steps = ledger.read_step_completed(self.sid, self.rid)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["agent"], "impl-validator")
        self.assertEqual(steps[0]["provider"], "claude")
        self.assertTrue(Path(steps[0]["prose_file"]).is_file())

        missing = StringIO()
        with redirect_stderr(missing):
            rc = finalize._cli_end_step(
                SimpleNamespace(
                    agent="build-worker",
                    mode=None,
                    prose_file=None,
                    provider=None,
                )
            )
        self.assertEqual(rc, 1)
        self.assertIn("hook staging 없음", missing.getvalue())

    def test_end_step_keeps_conclusion_count_and_prose_path_after_long_summary(self) -> None:
        findings = "\n".join(f"{i}. 지적 {i}: " + "상세 " * 40 for i in range(1, 16))
        source = self._complete("impl-validator", f"## 요약\n{findings}\n\n결론: FAIL\nMUST FIX: 15\n")
        stderr = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(stderr):
            rc = finalize._cli_end_step(SimpleNamespace(
                agent="impl-validator", mode=None, prose_file=str(source), provider=None,
            ))
        self.assertEqual(rc, 0)
        tail = stderr.getvalue().splitlines()[-3:]
        self.assertEqual(tail[:2], ["결론: FAIL", "MUST FIX: 15"])
        prose_path = Path(tail[2].removeprefix("prose: "))
        self.assertIn("15. 지적 15", prose_path.read_text(encoding="utf-8"))

    def test_headless_review_delivers_all_findings_even_after_a_summary_heading(self) -> None:
        for agent, provider in (("impl-validator", "codex-headless"), ("architecture-validator", "claude-headless")):
            with self.subTest(provider=provider):
                prose = (
                    "## 요약\n수정이 필요합니다.\n## 상세\n첫째, 취소 직후 중복 전송됩니다.\n"
                    + "처리 순서와 재현 근거입니다.\n" * 15
                    + "둘째, 새 예약을 삭제합니다.\n결론: FAIL\nMUST FIX: 2\n"
                )
                source = self._complete(agent, prose)
                stdout, stderr = StringIO(), StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    rc = finalize._cli_end_step(SimpleNamespace(
                        agent=agent, mode=None, prose_file=str(source), provider=provider,
                    ))
                self.assertEqual(rc, 0)
                self.assertEqual(stdout.getvalue(), "PROSE_LOGGED\n")
                self.assertIn(prose, stderr.getvalue())
                self.assertEqual(stderr.getvalue().count("MUST FIX: 2"), 1)
                tail = stderr.getvalue().splitlines()[-3:]
                self.assertEqual(tail[:2], ["결론: FAIL", "MUST FIX: 2"])
                self.assertEqual(Path(tail[-1].removeprefix("prose: ")).read_text(), prose)

    def test_headless_pass_and_foreground_review_keep_short_output(self) -> None:
        for provider, conclusion, count in (("codex-headless", "PASS", 0), (None, "FAIL", 1)):
            with self.subTest(provider=provider):
                source = self._complete(
                    "impl-validator", f"## 요약\n검토 완료\n## 상세\n추가 근거\n결론: {conclusion}\nMUST FIX: {count}\n",
                )
                stderr = StringIO()
                with redirect_stdout(StringIO()), redirect_stderr(stderr):
                    rc = finalize._cli_end_step(SimpleNamespace(
                        agent="impl-validator", mode=None, prose_file=str(source), provider=provider,
                    ))
                self.assertEqual(rc, 0)
                self.assertIn("검토 완료", stderr.getvalue())
                self.assertNotIn("추가 근거", stderr.getvalue())

    def test_close_begin_step_freezes_absolute_worktree_root(self) -> None:
        close_rid = "run-c1d2e3f4"
        session_state.transition(
            self.sid,
            "run_started",
            run_id=close_rid,
            entry_point="impl",
            lane="lite",
            acceptance_required=True,
        )
        session_state.write_pid_current_run(self.cc_pid, close_rid)
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
        subprocess.run(
            ["git", "config", "user.email", "test@example.com"],
            check=True,
        )
        subprocess.run(["git", "config", "user.name", "Test"], check=True)
        (self.base / "tracked.txt").write_text("candidate\n", encoding="utf-8")
        subprocess.run(["git", "add", "tracked.txt"], check=True)
        subprocess.run(["git", "commit", "-q", "-m", "candidate"], check=True)

        stdout = StringIO()
        stderr = StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            rc = cli._cli_begin_step(
                SimpleNamespace(agent="impl-validator", mode=None)
            )

        self.assertEqual(rc, 0, stderr.getvalue())
        current = session_state.read_live(self.sid)["active_runs"][close_rid][
            "current_step"
        ]
        self.assertEqual(current["candidate_root"], str(self.base.resolve()))
        self.assertEqual(
            current["candidate_head"],
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                text=True,
            ).strip(),
        )

    def _read_journey_deferred_in_new_process(self, rid: str) -> str:
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                "import json, sys;"
                "from harness import session_state;"
                "value = session_state.journey_deferred(sys.argv[1], sys.argv[2]);"
                "print(json.dumps(value))",
                self.sid,
                rid,
            ],
            cwd=self.base,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
            timeout=30,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        return completed.stdout.strip()

    def test_journey_deferred_record_survives_process_boundary(self) -> None:
        """검수 분리 결정이 대화 맥락이 아니라 run 상태에 남는다 (#1224)."""
        stdout = StringIO()
        with redirect_stdout(stdout), redirect_stderr(StringIO()):
            rc = cli._cli_journey_deferred(
                SimpleNamespace(
                    journey_action="record",
                    journey_id=["journey-sms-send", "journey-notify"],
                )
            )

        self.assertEqual(0, rc)
        self.assertEqual(
            ["journey-sms-send", "journey-notify"],
            json.loads(self._read_journey_deferred_in_new_process(self.rid)),
        )

    def test_journey_deferred_record_is_idempotent_and_ordered(self) -> None:
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            cli._cli_journey_deferred(
                SimpleNamespace(journey_action="record", journey_id=["journey-a"])
            )
            cli._cli_journey_deferred(
                SimpleNamespace(
                    journey_action="record", journey_id=["journey-a", "journey-b"]
                )
            )

        self.assertEqual(
            ["journey-a", "journey-b"],
            session_state.journey_deferred(self.sid, self.rid),
        )

    def test_journey_deferred_list_is_empty_without_record(self) -> None:
        """기록이 없는 run 의 조회는 빈 목록이고 실패가 아니다 (#1224)."""
        stdout = StringIO()
        with redirect_stdout(stdout), redirect_stderr(StringIO()):
            rc = cli._cli_journey_deferred(
                SimpleNamespace(journey_action="list", journey_id=None)
            )

        self.assertEqual(0, rc)
        self.assertEqual([], json.loads(stdout.getvalue().strip()))
        self.assertEqual([], session_state.journey_deferred(self.sid, self.rid))

    def test_journey_deferred_unknown_run_is_distinguished_from_empty(self) -> None:
        """기록 없음과 읽을 수 없음을 같게 취급하지 않는다 (#1224)."""
        self.assertIsNone(session_state.journey_deferred(self.sid, "run-deadbeef"))

    def test_journey_deferred_corrupt_value_is_not_reported_as_empty(self) -> None:
        """손상된 값을 빈 목록으로 흘리면 분리 결정 유실과 구분되지 않는다 (#1224 리뷰)."""
        for corrupt in ("journey-a", {"journey": "a"}, ["journey-a", 7], [""], None):
            with self.subTest(corrupt=corrupt):
                live = session_state.read_live(self.sid)
                live["active_runs"][self.rid]["journey_deferred"] = corrupt
                session_state._write_live(self.sid, live)

                self.assertIsNone(
                    session_state.journey_deferred(self.sid, self.rid),
                    f"corrupt value {corrupt!r} was reported as a readable list",
                )
                stderr = StringIO()
                with redirect_stdout(StringIO()), redirect_stderr(stderr):
                    rc = cli._cli_journey_deferred(
                        SimpleNamespace(journey_action="list", journey_id=None)
                    )
                self.assertEqual(1, rc)
                self.assertIn("읽을 수 없습니다", stderr.getvalue())

    def test_journey_deferred_for_design_doc_collects_across_sessions(self) -> None:
        """#1320 — 세션이 바뀐 뒤 새 run 이 같은 task 의 이전 분리 결정을 찾는다."""
        doc = self.base / "docs" / "epics" / "epic-01" / "impl" / "02-last.md"
        doc.parent.mkdir(parents=True)
        doc.write_text("---\nstory: 1\n---\n", encoding="utf-8")
        other_sid, other_rid = "sid-earlier-session", "run-e1e2e3e4"
        session_state.transition(
            other_sid, "run_started", run_id=other_rid, entry_point="impl",
            design_doc=str(doc),
        )
        session_state.transition(
            other_sid, "journey_deferred_recorded", run_id=other_rid,
            journey_ids=["checkout"],
        )

        self.assertEqual(
            session_state.journey_deferred_for_design_doc(doc),
            (["checkout"], [f"{other_sid}/{other_rid}"]),
        )
        self.assertEqual(
            session_state.journey_deferred_for_design_doc(
                doc, exclude=(other_sid, other_rid)
            ),
            ([], []),
        )
        self.assertEqual(
            session_state.journey_deferred_for_design_doc(self.base / "other.md"),
            ([], []),
        )

        live = session_state.read_live(other_sid)
        live["active_runs"][other_rid]["journey_deferred"] = "checkout"
        session_state._write_live(other_sid, live)
        with self.assertRaises(ValueError):
            session_state.journey_deferred_for_design_doc(doc)

        # 읽지 못한 세션·run 상태도 "기록 없음" 으로 넘기지 않는다.
        live["active_runs"][other_rid] = "corrupt"
        session_state._write_live(other_sid, live)
        with self.assertRaises(ValueError):
            session_state.journey_deferred_for_design_doc(doc)
        live_path = self.base / ".claude" / "harness-state" / ".sessions" / other_sid / "live.json"
        self.assertTrue(live_path.is_file(), live_path)
        live["active_runs"][other_rid] = {}
        session_state._write_live(other_sid, live)
        live_path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            session_state.journey_deferred_for_design_doc(doc)

    def test_journey_deferred_record_refuses_to_overwrite_corrupt_value(self) -> None:
        """손상된 값 위에 덧쓰면 유실이 정상 목록으로 위장된다 (#1224 리뷰)."""
        live = session_state.read_live(self.sid)
        live["active_runs"][self.rid]["journey_deferred"] = "journey-a"
        session_state._write_live(self.sid, live)

        stderr = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(stderr):
            rc = cli._cli_journey_deferred(
                SimpleNamespace(journey_action="record", journey_id=["journey-b"])
            )

        self.assertEqual(1, rc)
        self.assertIn("corrupt", stderr.getvalue())
        self.assertIsNone(session_state.journey_deferred(self.sid, self.rid))
        self.assertEqual(
            "journey-a",
            session_state.read_live(self.sid)["active_runs"][self.rid][
                "journey_deferred"
            ],
        )

    def test_begin_step_warns_when_close_run_marker_is_missing(self) -> None:
        """마감 역할 step 을 표시 없는 run 에서 열면 그 자리에서 알린다 (#1225)."""
        open_rid = "run-a9b8c7d6"
        session_state.transition(
            self.sid,
            "run_started",
            run_id=open_rid,
            entry_point="impl",
            lane="lite",
        )
        session_state.write_pid_current_run(self.cc_pid, open_rid)

        stderr = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(stderr):
            rc = cli._cli_begin_step(
                SimpleNamespace(agent="impl-validator", mode=None)
            )

        self.assertEqual(rc, 0, stderr.getvalue())
        warning = stderr.getvalue()
        self.assertIn("--acceptance-required", warning)
        current = session_state.read_live(self.sid)["active_runs"][open_rid][
            "current_step"
        ]
        self.assertIsNone(current.get("candidate_head"))

    def test_begin_step_does_not_warn_for_non_close_agents(self) -> None:
        """마감 역할이 아닌 step 에는 같은 경고를 내지 않는다."""
        open_rid = "run-b1c2d3e4"
        session_state.transition(
            self.sid,
            "run_started",
            run_id=open_rid,
            entry_point="impl",
            lane="lite",
        )
        session_state.write_pid_current_run(self.cc_pid, open_rid)

        stderr = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(stderr):
            rc = cli._cli_begin_step(
                SimpleNamespace(agent="build-worker", mode=None)
            )

        self.assertEqual(rc, 0, stderr.getvalue())
        self.assertNotIn("--acceptance-required", stderr.getvalue())

    def test_finalize_run_emits_status_persists_snapshot_and_chains_review(self) -> None:
        source = self._complete("impl-validator", 'MUST FIX 없음\n\n결론: PASS\nMUST FIX: 0\n')
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(
                finalize._cli_end_step(
                    SimpleNamespace(
                        agent="impl-validator",
                        mode=None,
                        prose_file=str(source),
                        provider=None,
                    )
                ),
                0,
            )

        def fake_review(argv: list[str]) -> int:
            self.assertEqual(argv[:2], ["--run-id", self.rid])
            print('review complete\n\n결론: PASS\nMUST FIX: 0\n')
            return 0

        stdout = StringIO()
        stderr = StringIO()
        with patch("harness.run_review.main", side_effect=fake_review), redirect_stdout(
            stdout
        ), redirect_stderr(stderr):
            rc = finalize._cli_finalize_run(
                SimpleNamespace(expected_steps=2, auto_review=True)
            )

        self.assertEqual(rc, 0)
        status_text = stdout.getvalue().split("\n\n--- /run-review", 1)[0]
        status = json.loads(status_text)
        self.assertEqual(status["step_count"], 1)
        self.assertFalse(status["has_must_fix"])
        self.assertIn("STEP COUNT WARN", stderr.getvalue())
        self.assertIn("[REVIEW_READY]", stderr.getvalue())
        slot = session_state.read_live(self.sid)["active_runs"][self.rid]
        self.assertIsNotNone(slot["finalized_at"])
        review = session_state.run_dir(self.sid, self.rid) / "review.md"
        self.assertIn("review complete", review.read_text(encoding="utf-8"))

    @patch.dict(
        os.environ,
        {"DCNESS_SESSION_ID": "", "DCNESS_RUN_ID": "", "CLAUDE_CODE_SESSION_ID": ""},
    )
    def test_end_run_closes_only_current_session_run(self) -> None:
        # 같은 작업 디렉토리에서 끊긴 이전 세션의 열린 run 이 남아 있는 상태.
        previous_sid = "sid-previous-session"
        previous_rid = "run-0ff1ce00"
        session_state.transition(
            previous_sid,
            "run_started",
            run_id=previous_rid,
            entry_point="impl",
        )
        # PID 매핑이 끊기면 열린 run 을 추측해 닫지 않는다. 현재 세션의 열린 run 을
        # 후보 사실로 보여 주고 실패한다 (#1397).
        session_state.clear_pid_current_run(self.cc_pid)
        self.assertEqual(session_state.auto_detect_run_id(), "")
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertNotEqual(cli._cli_end_run(SimpleNamespace()), 0)
        self.assertIn(f"run_id={self.rid}", err.getvalue())
        self.assertNotIn(previous_rid, out.getvalue() + err.getvalue())
        live = session_state.read_live(self.sid)
        self.assertIsNone(live["active_runs"][self.rid].get("completed_at"))

        # 메인이 후보 중 대상 run 을 명시하면 그 run 만 닫는다.
        with patch.dict(os.environ, {"DCNESS_RUN_ID": self.rid}), redirect_stdout(
            StringIO()
        ), redirect_stderr(StringIO()):
            self.assertEqual(cli._cli_end_run(SimpleNamespace()), 0)
        live = session_state.read_live(self.sid)
        self.assertTrue(live["active_runs"][self.rid]["completed_at"])

        # 현재 세션 run 이 닫힌 뒤 end-run 을 다시 불러도 이전 세션 run 을 고르지 않는다.
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertNotEqual(cli._cli_end_run(SimpleNamespace()), 0)
        self.assertNotIn(previous_rid, out.getvalue() + err.getvalue())
        previous_slot = session_state.read_live(previous_sid)["active_runs"][previous_rid]
        self.assertIsNone(previous_slot.get("completed_at"))
        self.assertIsNone(previous_slot.get("finalized_at"))
        self.assertFalse(
            (session_state.run_dir(previous_sid, previous_rid) / "review.md").exists()
        )

    def test_end_run_of_explicit_other_run_keeps_caller_run_mapping(self) -> None:
        """DCNESS_RUN_ID 로 다른 run 을 닫아도 호출자의 현재 run 매핑은 남는다 (#1397)."""
        other_rid = "run-0be1c7ed"
        session_state.transition(
            self.sid, "run_started", run_id=other_rid, entry_point="impl"
        )
        env = {"DCNESS_SESSION_ID": self.sid, "DCNESS_RUN_ID": other_rid}
        cli_pid = patch(
            "harness.session_state_cli.get_cc_pid_via_ppid_chain",
            return_value=self.cc_pid,
        )
        cli_pid.start()
        self.addCleanup(cli_pid.stop)
        with patch.dict(os.environ, env), redirect_stdout(StringIO()), redirect_stderr(
            StringIO()
        ):
            self.assertEqual(cli._cli_end_run(SimpleNamespace()), 0)
        live = session_state.read_live(self.sid)
        self.assertTrue(live["active_runs"][other_rid]["completed_at"])
        self.assertEqual(session_state.read_pid_current_run(self.cc_pid), self.rid)

        # 자기 run 을 닫으면 매핑도 지운다.
        with patch.dict(os.environ, {"DCNESS_RUN_ID": ""}), redirect_stdout(
            StringIO()
        ), redirect_stderr(StringIO()):
            self.assertEqual(cli._cli_end_run(SimpleNamespace()), 0)
        self.assertEqual(session_state.read_pid_current_run(self.cc_pid), "")

    def test_begin_run_reports_open_runs_of_same_session_without_closing(self) -> None:
        """새 run 을 열 때 같은 세션의 열린 run 과 닫는 명령을 stderr 로 보여 준다."""
        other_sid = "sid-other-session"
        other_rid = "run-0ddba11a"
        session_state.transition(
            other_sid, "run_started", run_id=other_rid, entry_point="impl"
        )
        out, err = StringIO(), StringIO()
        args = SimpleNamespace(entry_point="impl", issue_num=None)
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(cli._cli_begin_run(args), 0)
        new_rid = out.getvalue().strip()
        self.assertRegex(new_rid, r"^run-[0-9a-f]{8}$")
        self.assertNotEqual(new_rid, self.rid)
        self.assertIn(f"run_id={self.rid}", err.getvalue())
        self.assertIn("entry_point=impl", err.getvalue())
        self.assertIn(
            f"DCNESS_SESSION_ID={self.sid} DCNESS_RUN_ID=<rid>", err.getvalue()
        )
        self.assertIn("end-run", err.getvalue())
        # run 상태는 작업 디렉터리 기준이라 닫는 명령은 begin-run 시점 디렉터리로 이동한다.
        self.assertIn(f"cd {Path.cwd()} && ", err.getvalue())
        self.assertNotIn(new_rid, err.getvalue())
        self.assertNotIn(other_rid, err.getvalue())
        live = session_state.read_live(self.sid)
        self.assertIsNone(live["active_runs"][self.rid].get("completed_at"))

        # 열린 run 이 없으면 아무것도 출력하지 않는다.
        for rid in (self.rid, new_rid):
            session_state.transition(self.sid, "run_completed", run_id=rid)
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(cli._cli_begin_run(args), 0)
        self.assertEqual(err.getvalue(), "")

    def test_auto_resolve_matrix_preserves_actions_and_exit_codes(self) -> None:
        cases = (
            ("ux-architect:UX_FLOW_ESCALATE", 0, "re-invoke"),
            ("architecture-validator:FAIL", 0, "route-by-classification"),
            ("future-agent:AMBIGUOUS", 0, "user-delegate"),
            ("future-agent:MYSTERY", 1, "unmapped"),
        )
        for key, expected_rc, expected_action in cases:
            with self.subTest(key=key):
                output = StringIO()
                with redirect_stdout(output):
                    rc = finalize._cli_auto_resolve(SimpleNamespace(agent_mode=key))
                self.assertEqual(rc, expected_rc)
                self.assertEqual(json.loads(output.getvalue())["action"], expected_action)


class AutoDetectionContractTests(unittest.TestCase):
    def test_open_runs_are_listed_as_candidates_not_auto_selected(self) -> None:
        """PID 매핑·명시값이 없으면 열린 run 을 고르지 않고 후보 사실만 보여 준다 (#1397)."""
        sid = "sid-auto-detect"
        rid = "run-bbbbbbbb"
        with TemporaryDirectory() as td:
            base = Path(td)
            session_state.transition(
                sid,
                "run_started",
                run_id=rid,
                entry_point="impl",
                lane="lite",
                base_dir=base,
            )
            empty_env = {
                "DCNESS_SESSION_ID": "",
                "DCNESS_RUN_ID": "",
                "CLAUDE_CODE_SESSION_ID": "",
            }
            with patch.dict(os.environ, empty_env, clear=False), patch(
                "harness.session_state.get_cc_pid_via_ppid_chain", return_value=None
            ):
                # 다른 세션의 열린 run 으로 세션·run 을 추측하지 않는다.
                self.assertEqual(session_state.auto_detect_session_id(base_dir=base), "")
                self.assertEqual(session_state.auto_detect_run_id(base_dir=base), "")
                diagnosis = session_state.diagnose_sid_rid_resolution(base_dir=base)
                self.assertIn(f"run_id={rid}", diagnosis)
                self.assertIn(f"session_id={sid}", diagnosis)
                self.assertIn("DCNESS_RUN_ID=<rid>", diagnosis)

                # Claude Code 가 넣어 주는 세션 id 는 사실값이므로 쓴다. run 은 여전히 고르지 않는다.
                with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": sid}):
                    self.assertEqual(
                        session_state.auto_detect_session_id(base_dir=base), sid
                    )
                    self.assertEqual(session_state.auto_detect_run_id(base_dir=base), "")

                session_state.transition(sid, "run_completed", run_id=rid, base_dir=base)
                self.assertNotIn(
                    rid, session_state.diagnose_sid_rid_resolution(base_dir=base)
                )

            explicit = {
                "DCNESS_SESSION_ID": "sid-explicit",
                "DCNESS_RUN_ID": "run-explicit",
            }
            with patch.dict(os.environ, explicit, clear=False):
                self.assertEqual(
                    session_state.auto_detect_session_id(base_dir=base), "sid-explicit"
                )
                self.assertEqual(
                    session_state.auto_detect_run_id(base_dir=base), "run-explicit"
                )


class ProjectActivationContractTests(unittest.TestCase):
    def test_enable_gate_disable_and_force_override_share_one_whitelist(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            project = base / "project"
            project.mkdir()
            whitelist = base / "projects.json"
            env = {"DCNESS_WHITELIST_PATH": str(whitelist)}
            with patch.dict(os.environ, env, clear=False), patch.object(
                activation, "_resolve_project_root", return_value=project
            ):
                self.assertEqual(cli._cli_is_active(SimpleNamespace()), 1)
                with redirect_stdout(StringIO()):
                    self.assertEqual(cli._cli_enable(SimpleNamespace()), 0)
                self.assertEqual(cli._cli_is_active(SimpleNamespace()), 0)
                self.assertEqual(
                    activation.list_active_projects(), [str(project.resolve())]
                )
                with redirect_stdout(StringIO()):
                    self.assertEqual(cli._cli_disable(SimpleNamespace()), 0)
                self.assertEqual(cli._cli_is_active(SimpleNamespace()), 1)

                with patch.dict(os.environ, {"DCNESS_FORCE_ENABLE": "1"}, clear=False):
                    self.assertEqual(cli._cli_is_active(SimpleNamespace()), 0)


if __name__ == "__main__":
    unittest.main()
