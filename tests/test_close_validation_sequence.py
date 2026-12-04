"""Close-path fail-fast validation contracts for issue #1194."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import statistics
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness import ledger, session_state
from harness.chain_view import ChainTask, substeps_for
from harness.hooks import (
    _close_validation_sequence_status,
    _holds_auto_end_run,
    _strict_conveyor_gate_message,
)


ROOT = Path(__file__).resolve().parents[1]
SID = "sid-close-sequence"
RID = "run-1194abcd"
HEAD = "a" * 40
TREE = "b" * 40


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class CloseValidationSequenceStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.candidate_root = str((self.base / "candidate").resolve())
        Path(self.candidate_root).mkdir()
        session_state.transition(
            SID,
            "run_started",
            run_id=RID,
            base_dir=self.base,
            entry_point="impl",
            lane="lite",
            acceptance_required=True,
        )

    def _start(self, agent: str, mode: str | None) -> None:
        session_state.transition(
            SID,
            "step_started",
            run_id=RID,
            base_dir=self.base,
            agent=agent,
            mode=mode,
            candidate_head=HEAD,
            candidate_tree=TREE,
            candidate_root=self.candidate_root,
        )

    def _complete(
        self,
        agent: str,
        mode: str | None,
        conclusion: str = "PASS",
    ) -> None:
        prose = f"{agent} complete\n\n결론: {conclusion}\nMUST FIX: 0\n"
        path = (
            session_state.run_dir(SID, RID, base_dir=self.base)
            / f"{agent}-{mode or 'default'}.md"
        )
        path.write_text(prose, encoding="utf-8")
        session_state.transition(
            SID,
            "step_completed",
            run_id=RID,
            base_dir=self.base,
            agent=agent,
            mode=mode,
            prose=prose,
            prose_path=path,
            strict_identity=True,
        )

    def _acceptance_gate(
        self,
        *,
        head: str = HEAD,
        tree: str = TREE,
        root: str | None = None,
    ) -> str | None:
        return session_state.evaluate_order_gate_for_step(
            SID,
            RID,
            "product-acceptance",
            "EPIC_ACCEPTANCE",
            base_dir=self.base,
            candidate_head=head,
            candidate_tree=tree,
            candidate_root=root or self.candidate_root,
        )

    def test_acceptance_is_blocked_until_validator_passes(self) -> None:
        self.assertIn("impl-validator 완료 뒤", self._acceptance_gate() or "")

        self._start("impl-validator", None)
        self._complete("impl-validator", None, "FAIL")

        message = self._acceptance_gate()
        self.assertIsNotNone(message)
        self.assertIn("terminal PASS가 아닙니다", message)

    def test_stop_after_validator_fail_does_not_request_acceptance(self) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None, "FAIL")

        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
        stdout = StringIO()
        with redirect_stdout(stdout):
            blocked = _holds_auto_end_run(
                sid=SID,
                rid=RID,
                slot=slot,
                active={RID: slot},
                last_agent="impl-validator",
                last_mode=None,
                base_dir=self.base,
            )

        self.assertTrue(blocked)
        reason = json.loads(stdout.getvalue())["reason"]
        self.assertIn("impl-validator is not terminal PASS", reason)
        # 다음 행동은 메인이 판정 prose 를 읽고 정한다 — 훅은 사실과 prose 위치만 알린다.
        self.assertIn("impl-validator-default.md", reason)
        # 막힌 run 을 사용자가 바로 찾도록 판정 대상 session/run id 를 표시한다.
        self.assertIn(SID, reason)
        self.assertIn(RID, reason)

    def test_stop_reports_running_acceptance_as_fact_without_prescription(self) -> None:
        """#1376 — 검수가 진행 중(시작만 기록)이면 실패 처방 없이 빠진 사실만 알린다.

        결론 줄 없는 대기 응답은 receipt 로 기록되지 않으므로, 백그라운드 실행을 기다리는
        검수는 시작 기록만 있고 완료 기록이 없는 상태로 남는다.
        """
        self._start("impl-validator", None)
        self._complete("impl-validator", None, "PASS")
        self._start("product-acceptance", "STORY_ACCEPTANCE")

        reasons = []
        for _ in range(4):
            slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
            stdout = StringIO()
            with redirect_stdout(stdout):
                held = _holds_auto_end_run(
                    sid=SID,
                    rid=RID,
                    slot=slot,
                    active={RID: slot},
                    last_agent="impl-validator",
                    last_mode=None,
                    base_dir=self.base,
                )
            self.assertTrue(held)
            reasons.append(json.loads(stdout.getvalue())["reason"])
        for reason in reasons:
            self.assertIn("product-acceptance", reason)
            self.assertNotIn("재실행", reason)
            self.assertNotIn("한도 소진", reason)

    def test_acceptance_fail_preserves_validator_for_unchanged_tree_transient(
        self,
    ) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)
        self._start("product-acceptance", "EPIC_ACCEPTANCE")
        self._complete("product-acceptance", "EPIC_ACCEPTANCE", "FAIL")

        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
        stdout = StringIO()
        with patch(
            "harness.hooks._current_tracked_candidate",
            return_value=(HEAD, TREE, True),
        ), redirect_stdout(stdout):
            blocked = _holds_auto_end_run(
                sid=SID,
                rid=RID,
                slot=slot,
                active={RID: slot},
                last_agent="product-acceptance",
                last_mode="EPIC_ACCEPTANCE",
                base_dir=self.base,
            )

        self.assertTrue(blocked)
        reason = json.loads(stdout.getvalue())["reason"]
        self.assertIn("product-acceptance is not terminal PASS", reason)
        self.assertIn("product-acceptance-EPIC_ACCEPTANCE.md", reason)

    def test_candidate_probe_unknown_warns_bounded_then_allows_stop_only(
        self,
    ) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)
        self._start("product-acceptance", "EPIC_ACCEPTANCE")
        self._complete("product-acceptance", "EPIC_ACCEPTANCE")

        outputs = []
        for _ in range(3):
            slot = session_state.read_live(SID, base_dir=self.base)[
                "active_runs"
            ][RID]
            stdout = StringIO()
            with patch(
                "harness.hooks._current_tracked_candidate",
                return_value=None,
            ), redirect_stdout(stdout):
                blocked = _holds_auto_end_run(
                    sid=SID,
                    rid=RID,
                    slot=slot,
                    active={RID: slot},
                    last_agent="product-acceptance",
                    last_mode="EPIC_ACCEPTANCE",
                    base_dir=self.base,
                )
            self.assertTrue(blocked)
            outputs.append(stdout.getvalue())

        self.assertEqual(
            [json.loads(value)["decision"] for value in outputs[:2]],
            ["block", "block"],
        )
        self.assertEqual(outputs[2], "")
        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
        self.assertEqual(
            slot["stop_block_count"],
            {"close-validation-sequence:workspace_unverified": 2},
        )
        diagnostics = [
            json.loads(line)
            for line in (self.base / "fail-open-events.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        self.assertEqual(
            diagnostics[-1]["category"],
            "close_candidate_probe_unavailable",
        )

    def _record_merge(self, head: str = HEAD) -> None:
        session_state.transition(
            SID,
            "ledger_checkpoint",
            run_id=RID,
            base_dir=self.base,
            event="pr_merged",
            pr_number=1,
            head_sha=head,
        )

    def _pass_both_then_merge(self, head: str = HEAD) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)
        self._start("product-acceptance", "EPIC_ACCEPTANCE")
        self._complete("product-acceptance", "EPIC_ACCEPTANCE")
        self._record_merge(head)

    def _stop_once(self) -> tuple[bool, str]:
        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
        stdout = StringIO()
        with redirect_stdout(stdout):
            blocked = _holds_auto_end_run(
                sid=SID,
                rid=RID,
                slot=slot,
                active={RID: slot},
                last_agent="product-acceptance",
                last_mode="EPIC_ACCEPTANCE",
                base_dir=self.base,
            )
        return blocked, stdout.getvalue()

    def test_stop_closes_run_after_pr_finalize_removed_merged_worktree(self) -> None:
        self._pass_both_then_merge()
        Path(self.candidate_root).rmdir()

        self.assertEqual(
            _close_validation_sequence_status(SID, RID, base_dir=self.base),
            ("pass", "frozen candidate merged; workspace removed after merge"),
        )
        blocked, output = self._stop_once()
        self.assertFalse(blocked)
        self.assertEqual(output, "")

    def test_merge_of_other_head_does_not_excuse_missing_worktree(self) -> None:
        self._pass_both_then_merge(head="c" * 40)
        Path(self.candidate_root).rmdir()

        status = _close_validation_sequence_status(SID, RID, base_dir=self.base)
        self.assertEqual(status[0] if status else None, "workspace_unverified")

    def test_merge_record_without_head_does_not_excuse_missing_worktree(
        self,
    ) -> None:
        self._pass_both_then_merge(head="")
        Path(self.candidate_root).rmdir()

        status = _close_validation_sequence_status(SID, RID, base_dir=self.base)
        self.assertEqual(status[0] if status else None, "workspace_unverified")

    def test_merge_before_close_receipts_does_not_excuse_missing_worktree(
        self,
    ) -> None:
        self._record_merge()
        self._start("impl-validator", None)
        self._complete("impl-validator", None)
        self._start("product-acceptance", "EPIC_ACCEPTANCE")
        self._complete("product-acceptance", "EPIC_ACCEPTANCE")
        Path(self.candidate_root).rmdir()

        status = _close_validation_sequence_status(SID, RID, base_dir=self.base)
        self.assertEqual(status[0] if status else None, "workspace_unverified")

    def test_merge_record_does_not_excuse_existing_unreadable_worktree(
        self,
    ) -> None:
        self._pass_both_then_merge()

        with patch("harness.hooks._current_tracked_candidate", return_value=None):
            status = _close_validation_sequence_status(
                SID, RID, base_dir=self.base
            )
        self.assertEqual(status[0] if status else None, "workspace_unverified")

    def test_exhausted_close_signal_budget_never_silently_allows_stop(self) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)

        outputs = []
        for _ in range(3):
            slot = session_state.read_live(SID, base_dir=self.base)[
                "active_runs"
            ][RID]
            stdout = StringIO()
            with redirect_stdout(stdout):
                blocked = _holds_auto_end_run(
                    sid=SID,
                    rid=RID,
                    slot=slot,
                    active={RID: slot},
                    last_agent="impl-validator",
                    last_mode=None,
                    base_dir=self.base,
                )
            self.assertTrue(blocked)
            outputs.append(json.loads(stdout.getvalue())["reason"])

        # 상한 뒤에도 같은 사실로 계속 막는다 (조용히 통과시키지 않는다).
        self.assertEqual(outputs[0], outputs[2])
        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
        counts = slot["stop_block_count"]
        self.assertEqual(len(counts), 1)
        self.assertEqual(next(iter(counts.values())), 2)

    def test_acceptance_starts_after_validator_pass_on_same_candidate(self) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)

        self.assertIsNone(self._acceptance_gate())
        self._start("product-acceptance", "EPIC_ACCEPTANCE")
        current = session_state.read_live(SID, base_dir=self.base)["active_runs"][
            RID
        ]["current_step"]
        self.assertEqual(
            (
                current["candidate_head"],
                current["candidate_tree"],
                current["candidate_root"],
            ),
            (HEAD, TREE, self.candidate_root),
        )

        completed = ledger.read_step_completed(SID, RID, base_dir=self.base)
        self.assertEqual(
            (
                completed[-1]["candidate_head"],
                completed[-1]["candidate_tree"],
                completed[-1]["candidate_root"],
            ),
            (HEAD, TREE, self.candidate_root),
        )

    def test_acceptance_rejects_validator_candidate_drift(self) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)

        message = self._acceptance_gate(head="c" * 40)
        self.assertIsNotNone(message)
        self.assertIn("HEAD/tree가 다릅니다", message)

    def test_acceptance_rejects_validator_workspace_drift(self) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)

        message = self._acceptance_gate(root=str(self.base / "other-worktree"))
        self.assertIsNotNone(message)
        self.assertIn("workspace root가 다릅니다", message)

    def test_acceptance_rejects_validator_receipt_without_workspace(self) -> None:
        session_state.transition(
            SID,
            "step_started",
            run_id=RID,
            base_dir=self.base,
            agent="impl-validator",
            mode=None,
            candidate_head=HEAD,
            candidate_tree=TREE,
        )
        self._complete("impl-validator", None)

        message = self._acceptance_gate()
        self.assertIsNotNone(message)
        self.assertIn("workspace root가 없습니다", message)

    def test_stop_after_validator_pass_requests_acceptance(self) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)

        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
        stdout = StringIO()
        with redirect_stdout(stdout):
            blocked = _holds_auto_end_run(
                sid=SID,
                rid=RID,
                slot=slot,
                active={RID: slot},
                last_agent="impl-validator",
                last_mode=None,
                base_dir=self.base,
            )

        self.assertTrue(blocked)
        reason = json.loads(stdout.getvalue())["reason"]
        self.assertIn("product-acceptance", reason)
        self.assertIn("required next receipt missing", reason)

    def test_stop_join_allows_close_after_sequential_passes(self) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)
        self.assertIsNone(self._acceptance_gate())
        self._start("product-acceptance", "STORY_ACCEPTANCE")
        self._complete("product-acceptance", "STORY_ACCEPTANCE")

        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
        with patch(
            "harness.hooks._current_tracked_candidate",
            return_value=(HEAD, TREE, True),
        ):
            self.assertFalse(
                _holds_auto_end_run(
                    sid=SID,
                    rid=RID,
                    slot=slot,
                    active={RID: slot},
                    last_agent="product-acceptance",
                    last_mode="STORY_ACCEPTANCE",
                    base_dir=self.base,
                )
            )

    def test_stop_join_reads_frozen_worktree_not_hook_cwd(self) -> None:
        repo = self.base / "repo"
        worktree = self.base / "worktree"
        subprocess.run(
            ["git", "init", "-q", "-b", "main", str(repo)],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "config", "user.email", "test@example.com"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "config", "user.name", "Test"],
            check=True,
        )
        (repo / "tracked.txt").write_text("main\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-q", "-m", "main"],
            check=True,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "worktree",
                "add",
                "-q",
                "-b",
                "feature",
                str(worktree),
            ],
            check=True,
        )
        (worktree / "tracked.txt").write_text("feature\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(worktree), "commit", "-qam", "feature"],
            check=True,
        )
        head = subprocess.check_output(
            ["git", "-C", str(worktree), "rev-parse", "HEAD"],
            text=True,
        ).strip()
        tree = subprocess.check_output(
            ["git", "-C", str(worktree), "rev-parse", "HEAD^{tree}"],
            text=True,
        ).strip()
        workspace = str(worktree.resolve())

        for agent, mode in (
            ("impl-validator", None),
            ("product-acceptance", "STORY_ACCEPTANCE"),
        ):
            session_state.transition(
                SID,
                "step_started",
                run_id=RID,
                base_dir=self.base,
                agent=agent,
                mode=mode,
                candidate_head=head,
                candidate_tree=tree,
                candidate_root=workspace,
            )
            self._complete(agent, mode)

        previous = Path.cwd()
        try:
            os.chdir(repo)
            status = _close_validation_sequence_status(
                SID,
                RID,
                base_dir=self.base,
            )
        finally:
            os.chdir(previous)

        self.assertEqual(status, ("pass", "same frozen candidate; both terminal PASS"))

    def test_stop_join_rejects_tree_change_after_both_receipts(self) -> None:
        self._start("impl-validator", None)
        self._complete("impl-validator", None)
        self._start("product-acceptance", "STORY_ACCEPTANCE")
        self._complete("product-acceptance", "STORY_ACCEPTANCE")

        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]
        stdout = StringIO()
        with patch(
            "harness.hooks._current_tracked_candidate",
            return_value=("c" * 40, "d" * 40, True),
        ), redirect_stdout(stdout):
            blocked = _holds_auto_end_run(
                sid=SID,
                rid=RID,
                slot=slot,
                active={RID: slot},
                last_agent="product-acceptance",
                last_mode="STORY_ACCEPTANCE",
                base_dir=self.base,
            )

        self.assertTrue(blocked)
        self.assertIn("changed after", json.loads(stdout.getvalue())["reason"])

    def test_close_sequence_requires_explicit_frozen_begin_step(self) -> None:
        slot = session_state.read_live(SID, base_dir=self.base)["active_runs"][RID]

        message = _strict_conveyor_gate_message(
            sid=SID,
            rid=RID,
            base_dir=self.base,
            slot=slot,
            subagent="impl-validator",
            mode=None,
            allow_implicit_start=False,
        )

        self.assertIsNotNone(message)
        self.assertIn("begin-step 누락", message)

    def _start_without_identity(self, agent: str, mode: str | None) -> None:
        """마감 run 표시 없이 begin-step 한 경우처럼 식별자 없이 시작한다 (#1225)."""
        session_state.transition(
            SID,
            "step_started",
            run_id=RID,
            base_dir=self.base,
            agent=agent,
            mode=mode,
        )

    def _complete_orphan(self, agent: str, mode: str | None) -> None:
        """시작 기록 없이 완료 기록만 남긴다 — 다른 run 에서 시작한 경우 (#1225)."""
        prose = f"{agent} complete\n\n결론: PASS\nMUST FIX: 0\n"
        path = (
            session_state.run_dir(SID, RID, base_dir=self.base)
            / f"{agent}-{mode or 'default'}.md"
        )
        path.write_text(prose, encoding="utf-8")
        session_state.transition(
            SID,
            "step_completed",
            run_id=RID,
            base_dir=self.base,
            agent=agent,
            mode=mode,
            prose=prose,
            prose_path=path,
        )

    def test_close_gate_reports_unrecorded_identity_distinctly(self) -> None:
        """식별자가 없는 것과 서로 다른 것을 구분해 보고한다 (#1225)."""
        self._start_without_identity("impl-validator", None)
        self._complete("impl-validator", None)
        self._start_without_identity("product-acceptance", "STORY_ACCEPTANCE")
        self._complete("product-acceptance", "STORY_ACCEPTANCE")

        status = _close_validation_sequence_status(SID, RID, base_dir=self.base)

        self.assertIsNotNone(status, "마감 run 의 식별자 누락이 조용히 통과했다")
        reason, message = status
        self.assertNotEqual("receipt_mismatch", reason)
        self.assertNotIn("do not match", message)

    def test_close_gate_reports_one_sided_identity_as_unrecorded(self) -> None:
        """한쪽만 식별자가 있으면 불일치가 아니라 미기록이다 (#1225 리뷰)."""
        self._start_without_identity("impl-validator", None)
        self._complete("impl-validator", None)
        self._start("product-acceptance", "STORY_ACCEPTANCE")
        self._complete("product-acceptance", "STORY_ACCEPTANCE")

        status = _close_validation_sequence_status(SID, RID, base_dir=self.base)

        self.assertIsNotNone(status)
        reason, message = status
        self.assertEqual("receipt_identity_unrecorded", reason)
        self.assertIn("impl-validator", message)
        self.assertNotIn("do not match", message)

    def test_close_gate_reports_partial_identity_as_unrecorded(self) -> None:
        """일부 필드만 기록된 경우도 불일치가 아니라 미기록이다 (#1225 리뷰)."""
        session_state.transition(
            SID,
            "step_started",
            run_id=RID,
            base_dir=self.base,
            agent="impl-validator",
            mode=None,
            candidate_head=HEAD,
            candidate_tree=TREE,
        )
        self._complete("impl-validator", None)
        self._start("product-acceptance", "STORY_ACCEPTANCE")
        self._complete("product-acceptance", "STORY_ACCEPTANCE")

        status = _close_validation_sequence_status(SID, RID, base_dir=self.base)

        self.assertIsNotNone(status)
        reason, message = status
        self.assertEqual("receipt_identity_unrecorded", reason)
        self.assertNotIn("do not match", message)

    def test_close_gate_stays_silent_for_runs_without_close_marker(self) -> None:
        """마감 표시가 없는 run 은 이 게이트의 진단 대상이 아니다 (#1225 리뷰).

        표시 없는 run 의 유일한 신호는 begin-step 경고다. 마감 문서가
        종료 게이트 차단을 약속하지 않도록 이 동작을 고정한다.
        """
        open_rid = "run-1225open"
        session_state.transition(
            SID,
            "run_started",
            run_id=open_rid,
            base_dir=self.base,
            entry_point="impl",
            lane="lite",
        )
        for agent, mode in (
            ("impl-validator", None),
            ("product-acceptance", "STORY_ACCEPTANCE"),
        ):
            session_state.transition(
                SID,
                "step_started",
                run_id=open_rid,
                base_dir=self.base,
                agent=agent,
                mode=mode,
            )
            prose = f"{agent} complete\n\n결론: PASS\nMUST FIX: 0\n"
            path = (
                session_state.run_dir(SID, open_rid, base_dir=self.base)
                / f"{agent}-{mode or 'default'}.md"
            )
            path.write_text(prose, encoding="utf-8")
            session_state.transition(
                SID,
                "step_completed",
                run_id=open_rid,
                base_dir=self.base,
                agent=agent,
                mode=mode,
                prose=prose,
                prose_path=path,
                strict_identity=True,
            )

        self.assertIsNone(
            _close_validation_sequence_status(SID, open_rid, base_dir=self.base)
        )

    def test_close_gate_message_for_mismatch_differs_from_unrecorded(self) -> None:
        """실제 불일치 문구는 미기록 문구와 달라야 한다 (#1225)."""
        self._start("impl-validator", None)
        self._complete("impl-validator", None)
        session_state.transition(
            SID,
            "step_started",
            run_id=RID,
            base_dir=self.base,
            agent="product-acceptance",
            mode="STORY_ACCEPTANCE",
            candidate_head="c" * 40,
            candidate_tree="d" * 40,
            candidate_root=self.candidate_root,
        )
        self._complete("product-acceptance", "STORY_ACCEPTANCE")

        status = _close_validation_sequence_status(SID, RID, base_dir=self.base)

        self.assertIsNotNone(status)
        reason, message = status
        self.assertEqual("receipt_mismatch", reason)
        self.assertIn("do not match", message)

    def test_close_gate_ignores_completion_without_start_record(self) -> None:
        """시작 기록 없는 완료 기록은 마감 증거로 쓰지 않는다 (#1225)."""
        self._start("impl-validator", None)
        self._complete("impl-validator", None)
        self._complete_orphan("product-acceptance", "STORY_ACCEPTANCE")

        status = _close_validation_sequence_status(SID, RID, base_dir=self.base)

        self.assertIsNotNone(status, "시작 기록 없는 완료가 마감 증거로 쓰였다")
        reason, message = status
        self.assertNotEqual("pass", reason)
        self.assertNotIn("do not match", message)

    def test_legacy_cartography_refresh_pass_is_not_design_evidence(self) -> None:
        run_dir = self.base / "legacy-run"
        run_dir.mkdir()
        (run_dir / "module-architect-CARTOGRAPHY_REFRESH.md").write_text(
            'legacy close mode\n\n결론: PASS\nMUST FIX: 0\n',
            encoding="utf-8",
        )

        self.assertFalse(session_state._run_has_module_architect_pass(run_dir))
        (run_dir / "module-architect.md").write_text(
            'actual design\n\n결론: PASS\nMUST FIX: 0\n',
            encoding="utf-8",
        )
        self.assertTrue(session_state._run_has_module_architect_pass(run_dir))


class CloseValidationSequenceDocumentationTests(unittest.TestCase):
    def test_close_procedure_states_how_to_mark_the_close_run(self) -> None:
        """마감 진본이 리뷰·검수 step 을 여는 run 표시 방법을 말한다 (#1225)."""
        finish = read("skills/impl-loop/impl-loop-finish.md")

        self.assertIn("--acceptance-required", finish)
        self.assertIn("candidate", finish)

    def test_close_procedure_does_not_promise_a_gate_that_never_fires(self) -> None:
        """표시 없는 run 에 없는 차단을 약속하지 않는다 (#1225 리뷰).

        동작 정합은 test_close_gate_stays_silent_for_runs_without_close_marker
        가 고정한다. 여기서는 그 동작을 문서가 정직하게 서술하는지만 본다.
        """
        for path in (
            "skills/impl-loop/impl-loop-finish.md",
            "docs/plugin/loop-procedure.md",
        ):
            with self.subTest(path=path):
                text = read(path)
                self.assertIn("유일한 신호", text)

    def test_close_progress_exposes_one_fail_fast_sequence(self) -> None:
        story = ChainTask(name="final", engine="build-worker", closes="story")
        epic = ChainTask(name="final", engine="build-worker", closes="epic")

        self.assertEqual(
            substeps_for(story),
            ["build-worker", "validation-sequence:STORY"],
        )
        self.assertEqual(
            substeps_for(epic),
            ["build-worker", "validation-sequence:EPIC"],
        )

    def test_impl_loop_freezes_before_sequential_fail_fast_validation(self) -> None:
        finish = read("skills/impl-loop/impl-loop-finish.md")
        finish = finish[finish.index("마감 순서는 다음과 같다.") :]

        sequence = (
            "JOURNEY_CONVERGENCE",
            "final mutation owner",
            "candidate freeze",
            "holistic `impl-validator`",
            "validator가 terminal `PASS`일 때만",
            "target GitHub issue AC close audit",
        )
        positions = [finish.index(item) for item in sequence]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("두 Agent는 한 세션에서 동시에 호출하지 않는다", finish)
        self.assertNotIn(
            "module-architect",
            finish[finish.index("## Cartography freshness") :],
        )

    def test_route_only_refresh_is_owned_without_agent_regression(self) -> None:
        for path in (
            "skills/impl/impl-finish.md",
            "skills/impl/impl-routing.md",
            "skills/impl-loop/impl-loop-finish.md",
        ):
            with self.subTest(path=path):
                text = read(path)
                self.assertIn("final mutation owner", text)
                self.assertIn("route/state/as-built", text)
                self.assertNotIn("begin-step module-architect", text)
                self.assertNotIn("end-step module-architect", text)

    def test_review_is_holistic_and_acceptance_reuses_same_tree_gates(self) -> None:
        validators = (
            read("docs/plugin/agents/impl-validator/impl-validator-agent.md"),
            read("codex/skills/dcness-impl-validator/SKILL.md"),
        )
        for validator in validators:
            self.assertIn("holistic", validator)
            self.assertIn("fixed task/commit fan-out", validator)
            self.assertIn("실제 unresolved high-risk", validator)

        acceptance = read(
            "docs/plugin/agents/product-acceptance/product-acceptance-agent.md"
        )
        self.assertIn("same-tree terminal evidence", acceptance)
        self.assertIn("full unit suite를 다시 실행하지 않는다", acceptance)
        self.assertIn("sealed", acceptance)

    def test_recovery_invalidates_only_evidence_affected_by_tree_change(self) -> None:
        finish = read("skills/impl-loop/impl-loop-finish.md")

        self.assertIn("code/harness", finish)
        self.assertIn("same implementation owner", finish)
        self.assertIn("device/external transient", finish)
        self.assertIn("validator PASS를 유지", finish)
        self.assertIn("acceptance만 재실행", finish)

    def test_close_steps_document_explicit_candidate_freeze_lifecycle(self) -> None:
        procedure = read("docs/plugin/loop-procedure.md")

        self.assertIn("acceptance_required=true", procedure)
        self.assertIn("명시적 `begin-step`", procedure)
        self.assertIn("candidate HEAD/tree/workspace root", procedure)

    def test_three_close_replays_reduce_median_time_without_quality_loss(self) -> None:
        metadata = json.loads(read("evals/impl-fast-start-metadata.json"))
        analysis = metadata["close_path_convergence_analysis"]
        trials = analysis["paired_replays"]

        self.assertGreaterEqual(len(trials), 3)
        self.assertGreaterEqual(
            statistics.median(
                trial["wall_clock_reduction_percent"] for trial in trials
            ),
            30,
        )
        for trial in trials:
            with self.subTest(trial=trial["trial"]):
                self.assertTrue(trial["quality_contract_preserved"])
                self.assertLess(
                    trial["optimized_main_blocking_requests"],
                    trial["baseline_main_blocking_requests"],
                )
                self.assertLess(
                    trial["optimized_projected_total_input_tokens"],
                    trial["baseline_all_total_input_tokens"],
                )


if __name__ == "__main__":
    unittest.main()
