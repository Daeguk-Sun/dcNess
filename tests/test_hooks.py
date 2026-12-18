"""Contract-focused tests for the public Claude hook adapters.

The exhaustive policy input matrix lives in ``evals/guard_efficacy.py``.  This
module keeps only adapter, lifecycle, persistence, and failure-mode contracts.
"""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional
import unittest
from unittest.mock import patch

from harness import hooks
from harness.hooks import (
    _extract_prose_text,
    handle_posttooluse_failure_agent,
    handle_posttooluse_agent,
    handle_pretooluse_agent,
    handle_session_start,
    handle_session_end,
    handle_stop,
    handle_subagent_start,
    handle_subagent_stop,
)
from harness import ledger
from harness.prev_tasks import append as append_previous_task
from harness.session_state import (
    live_path,
    read_live,
    read_pid_session,
    run_dir,
    transition,
    write_pid_current_run,
)

# Stop 훅에 전달되는 메인 Claude Code 프로세스 pid (테스트용).
STOP_PID = 43210


class SessionStartContractTests(unittest.TestCase):
    def test_session_start_payload_matrix(self) -> None:
        # SessionStart 청소는 프로세스가 죽은 pid 매핑을 지우므로 살아 있는 pid 를 쓴다.
        live_pid = os.getpid()
        cases = (
            ("session_id", "sid-a", live_pid, True),
            ("sessionId", "sid-b", live_pid, True),
            ("sessionid", "sid-c", live_pid, True),
            ("sessionId", "../bad", 44444, False),
            ("sessionId", "sid-d", 0, False),
        )
        with TemporaryDirectory() as td:
            base = Path(td)
            for key, sid, pid, expected in cases:
                with self.subTest(key=key, sid=sid, pid=pid):
                    self.assertEqual(
                        handle_session_start(
                            stdin_data={key: sid}, cc_pid=pid, base_dir=base
                        ),
                        0,
                    )
                    self.assertEqual(bool(read_pid_session(pid, base_dir=base)), expected)
                    if expected:
                        self.assertEqual(read_live(sid, base_dir=base)["active_runs"], {})

    def test_session_start_is_idempotent(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            payload = {"session_id": "sid-idempotent"}
            handle_session_start(payload, 12345, base_dir=base)
            transition(
                "sid-idempotent",
                "run_started",
                run_id="run-aaaaaaaa",
                entry_point="impl",
                base_dir=base,
            )
            handle_session_start(payload, 12345, base_dir=base)

            self.assertIn(
                "run-aaaaaaaa",
                read_live("sid-idempotent", base_dir=base)["active_runs"],
            )


class EnforcementAdapterContractTests(unittest.TestCase):
    def test_agent_outside_active_run_is_allowed(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            handle_session_start({"session_id": "sid-agent"}, 12345, base_dir=base)

            rc = handle_pretooluse_agent(
                {
                    "session_id": "sid-agent",
                    "tool_name": "Agent",
                    "tool_input": {"subagent_type": "dcness:build-worker"},
                },
                12345,
                base_dir=base,
            )

            self.assertEqual(rc, 0)

    def _open_background_build_worker_run(self, base: Path, sid: str, rid: str) -> None:
        transition(sid, "session_initialized", base_dir=base)
        transition(
            sid, "run_started", run_id=rid, entry_point="impl", base_dir=base,
        )
        transition(
            sid, "step_started", run_id=rid, agent="build-worker", base_dir=base,
        )

    def test_unmapped_background_run_does_not_gate_other_agent(self) -> None:
        """메인 매핑이 없는 백그라운드 run 은 다른 작업의 Agent 호출을 막지 않는다."""
        sid, rid = "sid-bg-run", "run-dddddddd"
        with TemporaryDirectory() as td:
            base = Path(td)
            self._open_background_build_worker_run(base, sid, rid)

            rc = handle_pretooluse_agent(
                {
                    "session_id": sid,
                    "tool_use_id": "tool-designer",
                    "tool_name": "Agent",
                    "tool_input": {"subagent_type": "dcness:designer"},
                },
                12345,
                base_dir=base,
            )

            self.assertEqual(rc, 0)
            slot = read_live(sid, base_dir=base)["active_runs"][rid]
            self.assertEqual(slot["current_step"]["agent"], "build-worker")
            self.assertFalse(slot.get("pending_agents"))

    def test_mapped_run_still_blocks_out_of_order_agent(self) -> None:
        """메인이 begin-run 으로 연 run 안의 순서 위반 Agent 호출은 차단한다."""
        sid, rid = "sid-mapped-run", "run-eeeeeeee"
        with TemporaryDirectory() as td:
            base = Path(td)
            self._open_background_build_worker_run(base, sid, rid)
            write_pid_current_run(12345, rid, base_dir=base)

            with redirect_stdout(StringIO()):
                rc = handle_pretooluse_agent(
                    {
                        "session_id": sid,
                        "tool_use_id": "tool-designer",
                        "tool_name": "Agent",
                        "tool_input": {"subagent_type": "dcness:designer"},
                    },
                    12345,
                    base_dir=base,
                )

            self.assertEqual(rc, 1)

    def test_main_maps_only_policy_blocks_to_exit_two(self) -> None:
        cases = (
            ("pretooluse-agent", "handle_pretooluse_agent", 1, 2),
            ("pretooluse-file-op", "handle_pretooluse_file_op", 1, 2),
            ("pretooluse-agent", "handle_pretooluse_agent", 0, 0),
            ("session-start", "handle_session_start", 1, 0),
        )
        for command, handler, result, expected in cases:
            with self.subTest(command=command, result=result):
                with patch.object(hooks, handler, return_value=result):
                    self.assertEqual(hooks._main([command, "--cc-pid", "1"]), expected)

        with patch.object(
            hooks,
            "handle_pretooluse_agent",
            side_effect=RuntimeError("hook bug"),
        ):
            self.assertEqual(hooks._main(["pretooluse-agent", "--cc-pid", "1"]), 0)


class StrictConveyorContractTests(unittest.TestCase):
    sid = "sid-strict-contract"
    rid = "run-cccccccc"

    def test_all_block_reasons_are_preserved_as_a_table(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            transition(
                self.sid,
                "run_started",
                run_id=self.rid,
                entry_point="impl",
                lane="lite",
                base_dir=base,
            )
            prose_path = run_dir(self.sid, self.rid, base_dir=base) / "module-architect.md"
            prose_path.write_text('PASS\n결론: PASS\nMUST FIX: 0\n', encoding="utf-8")
            transition(
                self.sid,
                "step_completed",
                run_id=self.rid,
                agent="module-architect",
                mode=None,
                enum="PROSE_LOGGED",
                prose='PASS\n결론: PASS\nMUST FIX: 0\n',
                prose_path=prose_path,
                base_dir=base,
            )
            base_slot = {"entry_point": "impl"}
            cases = (
                (base_slot, "module-architect", "begin-step 누락"),
                (
                    {**base_slot, "current_step": {"agent": ""}},
                    "module-architect",
                    "current_step.agent 공백",
                ),
                (
                    {**base_slot, "current_step": {"agent": "system-architect"}},
                    "module-architect",
                    "begin-step/Agent 불일치",
                ),
                (
                    {
                        **base_slot,
                        "current_step": {
                            "agent": "module-architect",
                            "prose_file": str(prose_path),
                        },
                    },
                    "module-architect",
                    "이미 staged",
                ),
                (
                    {**base_slot, "current_step": {"agent": "module-architect"}},
                    "module-architect",
                    "steps_count_at_begin 부재",
                ),
                (
                    {
                        **base_slot,
                        "current_step": {
                            "agent": "module-architect",
                            "steps_count_at_begin": 0,
                        },
                    },
                    "module-architect",
                    "이미 ledger.jsonl 에 기록",
                ),
            )
            for slot, requested, fragment in cases:
                with self.subTest(fragment=fragment):
                    message = hooks._strict_conveyor_gate_message(
                        sid=self.sid,
                        rid=self.rid,
                        base_dir=base,
                        slot=slot,
                        subagent=requested,
                        mode=None,
                    )
                    self.assertIsNotNone(message)
                    self.assertIn(fragment, message)

    def test_matching_design_step_and_completed_run_are_not_overblocked(self) -> None:
        cases = (
            (
                {
                    "entry_point": "design",
                    "current_step": {
                        "agent": "module-architect",
                        "mode": "epic-batch",
                        "steps_count_at_begin": 0,
                    },
                },
                "module-architect",
                None,
            ),
            ({"entry_point": "impl", "completed_at": "done"}, "build-worker", None),
        )
        with TemporaryDirectory() as td:
            base = Path(td)
            for slot, requested, mode in cases:
                with self.subTest(slot=slot):
                    self.assertIsNone(
                        hooks._strict_conveyor_gate_message(
                            sid=self.sid,
                            rid=self.rid,
                            base_dir=base,
                            slot=slot,
                            subagent=requested,
                            mode=mode,
                        )
                    )


class StopHookContractTests(unittest.TestCase):
    sid = "sid-stop-contract"

    def _complete_step(
        self,
        base: Path,
        rid: str,
        agent: str,
        prose: str = '작업 완료\n\n결론: PASS\nMUST FIX: 0\n',
    ) -> None:
        transition(
            self.sid,
            "run_started",
            run_id=rid,
            entry_point="impl",
            lane="lite",
            base_dir=base,
        )
        prose_path = run_dir(self.sid, rid, base_dir=base) / f"{agent}.md"
        prose_path.write_text(prose, encoding="utf-8")
        transition(
            self.sid,
            "step_completed",
            run_id=rid,
            agent=agent,
            mode=None,
            enum="PROSE_LOGGED",
            prose=prose,
            prose_path=prose_path,
            base_dir=base,
        )

    def test_stop_never_ends_the_run_and_only_reminds_when_it_could_close(self) -> None:
        """Stop 훅은 run 을 닫지 않는다. PR 마감 전에 닫히면 뒤의 검증·커밋이 run 밖에 남는다."""
        cases = ("completed-step", "finalize-only", "already-finished", "next-step-active")
        expected_notice = (True, True, False, False)
        for index, (case, expected) in enumerate(zip(cases, expected_notice), start=1):
            with self.subTest(case=case), TemporaryDirectory() as td:
                base = Path(td)
                rid = f"run-0000000{index}"
                self._complete_step(base, rid, "impl-validator")
                if case in {"finalize-only", "already-finished"}:
                    transition(
                        self.sid,
                        "run_finalized",
                        run_id=rid,
                        base_dir=base,
                    )
                if case == "already-finished":
                    transition(
                        self.sid,
                        "run_completed",
                        run_id=rid,
                        base_dir=base,
                    )
                if case == "next-step-active":
                    transition(
                        self.sid,
                        "step_started",
                        run_id=rid,
                        agent="impl-validator",
                        mode=None,
                        base_dir=base,
                    )
                write_pid_current_run(STOP_PID, rid, base_dir=base)
                err = io.StringIO()
                with patch(
                    "harness.session_state_cli._cli_end_run", return_value=0
                ) as end_run, redirect_stderr(err):
                    self.assertEqual(
                        handle_stop(
                            {"session_id": self.sid}, cc_pid=STOP_PID, base_dir=base
                        ),
                        0,
                    )
                end_run.assert_not_called()
                self.assertEqual("end-run 을 아직 호출하지 않았습니다" in err.getvalue(), expected)
                if expected:
                    self.assertIn(rid, err.getvalue())

        with patch("sys.stdin.read", return_value="{broken"):
            self.assertEqual(handle_stop(None), 0)
        self.assertEqual(handle_stop("invalid"), 0)  # type: ignore[arg-type]
        self.assertEqual(handle_stop({"stop_hook_active": True}), 0)

    def test_session_end_closes_only_a_run_that_could_close(self) -> None:
        """세션이 끝나면 그 세션 메인이 연 run 을 닫는다. 진행 중이거나 이미 닫힌 run 은 건드리지 않는다."""
        cases = ("completed-step", "finalize-only", "already-finished", "next-step-active")
        expected_calls = (1, 1, 0, 0)
        for index, (case, expected) in enumerate(zip(cases, expected_calls), start=1):
            with self.subTest(case=case), TemporaryDirectory() as td:
                base = Path(td)
                rid = f"run-1000000{index}"
                self._complete_step(base, rid, "impl-validator")
                if case in {"finalize-only", "already-finished"}:
                    transition(self.sid, "run_finalized", run_id=rid, base_dir=base)
                if case == "already-finished":
                    transition(self.sid, "run_completed", run_id=rid, base_dir=base)
                if case == "next-step-active":
                    transition(
                        self.sid, "step_started", run_id=rid,
                        agent="impl-validator", mode=None, base_dir=base,
                    )
                write_pid_current_run(STOP_PID, rid, base_dir=base)
                with patch(
                    "harness.session_state_cli._cli_end_run", return_value=0
                ) as end_run:
                    self.assertEqual(
                        handle_session_end(
                            {"session_id": self.sid}, cc_pid=STOP_PID, base_dir=base
                        ),
                        0,
                    )
                self.assertEqual(end_run.call_count, expected)

    def test_session_end_closes_every_closable_run_of_the_session(self) -> None:
        """같은 세션에서 run A 를 닫지 않고 run B 를 열어도 세션 종료 때 둘 다 닫는다."""
        with TemporaryDirectory() as td:
            base = Path(td)
            self._complete_step(base, "run-20000001", "impl-validator")
            self._complete_step(base, "run-20000002", "impl-validator")
            write_pid_current_run(STOP_PID, "run-20000002", base_dir=base)
            closed: list[str] = []

            def capture(_args: object) -> int:
                closed.append(os.environ.get("DCNESS_RUN_ID", ""))
                return 0

            with patch("harness.session_state_cli._cli_end_run", side_effect=capture):
                self.assertEqual(
                    handle_session_end({"session_id": self.sid}, cc_pid=STOP_PID, base_dir=base),
                    0,
                )
            self.assertEqual(sorted(closed), ["run-20000001", "run-20000002"])

    def test_session_end_hook_is_registered_and_reaches_the_handler(self) -> None:
        root = Path(__file__).resolve().parents[1]
        config = json.loads((root / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        command = config["hooks"]["SessionEnd"][0]["hooks"][0]["command"]
        self.assertIn("hooks/session-end-close-run.sh", command)
        script = (root / "hooks" / "session-end-close-run.sh").read_text(encoding="utf-8")
        self.assertIn("python3 -m harness.hooks session-end --cc-pid", script)
        with patch("harness.hooks.handle_session_end", return_value=0) as handler:
            self.assertEqual(hooks._main(["session-end", "--cc-pid", "4321"]), 0)
        handler.assert_called_once_with(cc_pid=4321)

    def test_run_without_explicit_value_or_own_mapping_is_not_auto_ended(self) -> None:
        """#1397 — 명시값·메인 프로세스 매핑이 없으면 열린 run 을 골라 닫지 않는다.

        chain 이 연 run 은 메인 프로세스 매핑이 없다. 메인이 결론을 처리하기 전에
        Stop 훅이 그 run 을 추측으로 닫지 않는다.
        """
        with TemporaryDirectory() as td:
            base = Path(td)
            rid = "run-13970001"
            self._complete_step(base, rid, "impl-validator")
            # 환경변수가 다른 세션 run 을 가리켜도 훅 입력 세션과 메인 매핑만 본다.
            env = {"DCNESS_SESSION_ID": "sid-other-session", "DCNESS_RUN_ID": rid}
            with patch.dict(os.environ, env, clear=False), patch(
                "harness.session_state_cli._cli_end_run", return_value=0
            ) as end_run:
                self.assertEqual(
                    handle_stop({"session_id": self.sid}, cc_pid=STOP_PID, base_dir=base),
                    0,
                )
                self.assertEqual(
                    handle_stop({}, cc_pid=STOP_PID, base_dir=base), 0
                )
            end_run.assert_not_called()

            # 메인 매핑이 있어도 닫지 않고, 확인한 세션의 run 만 안내한다.
            write_pid_current_run(STOP_PID, rid, base_dir=base)
            err = io.StringIO()
            with patch.dict(os.environ, env, clear=False), patch(
                "harness.session_state_cli._cli_end_run", return_value=0
            ) as end_run, redirect_stderr(err):
                self.assertEqual(
                    handle_stop({"session_id": self.sid}, cc_pid=STOP_PID, base_dir=base),
                    0,
                )
                self.assertEqual(os.environ["DCNESS_RUN_ID"], rid)
                self.assertEqual(os.environ["DCNESS_SESSION_ID"], "sid-other-session")
            end_run.assert_not_called()
            self.assertIn(rid, err.getvalue())

    def test_steps_recorded_after_run_finished_do_not_block_stop(self) -> None:
        """종료된 run 뒤에 쌓인 검증 기록이 이미 끝난 작업의 Stop 을 막지 않는다."""
        with TemporaryDirectory() as td:
            base = Path(td)
            rid = "run-13490001"
            transition(
                self.sid,
                "run_started",
                run_id=rid,
                entry_point="impl",
                lane="lite",
                acceptance_required=True,
                base_dir=base,
            )
            transition(self.sid, "run_completed", run_id=rid, base_dir=base)
            prose = '검증 완료\n\n결론: PASS\nMUST FIX: 0\n'
            prose_path = run_dir(self.sid, rid, base_dir=base) / "impl-validator.md"
            prose_path.write_text(prose, encoding="utf-8")
            transition(
                self.sid,
                "step_completed",
                run_id=rid,
                agent="impl-validator",
                mode=None,
                enum="PROSE_LOGGED",
                prose=prose,
                prose_path=prose_path,
                base_dir=base,
            )
            write_pid_current_run(STOP_PID, rid, base_dir=base)
            output = StringIO()
            with patch(
                "harness.session_state_cli._cli_end_run", return_value=0
            ) as end_run, redirect_stdout(output):
                self.assertEqual(
                    handle_stop({"session_id": self.sid}, cc_pid=STOP_PID, base_dir=base),
                    0,
                )
            self.assertEqual(output.getvalue(), "")
            end_run.assert_not_called()

    def test_middle_step_pass_keeps_run_open_without_block(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            rid = "run-11111111"
            self._complete_step(base, rid, "build-worker")
            write_pid_current_run(STOP_PID, rid, base_dir=base)

            for _ in range(3):
                output = StringIO()
                with patch(
                    "harness.session_state_cli._cli_end_run", return_value=0
                ) as end_run, redirect_stdout(output):
                    self.assertEqual(
                        handle_stop(
                            {"session_id": self.sid}, cc_pid=STOP_PID, base_dir=base
                        ),
                        0,
                    )
                self.assertEqual(output.getvalue(), "")
                end_run.assert_not_called()

            persisted = read_live(self.sid, base_dir=base)["active_runs"][rid]
            self.assertIsNone(persisted.get("completed_at"))

    def test_terminal_step_pass_does_not_hold_auto_end(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            terminal_rid = "run-22222222"
            self._complete_step(base, terminal_rid, "impl-validator")
            terminal = read_live(self.sid, base_dir=base)["active_runs"][terminal_rid]
            output = StringIO()
            with redirect_stdout(output):
                self.assertFalse(
                    hooks._holds_auto_end_run(
                        sid=self.sid,
                        rid=terminal_rid,
                        slot=terminal,
                        active={terminal_rid: terminal},
                        last_agent="impl-validator",
                        last_mode=None,
                        base_dir=base,
                    )
                )
            self.assertEqual(output.getvalue(), "")


    def test_terminal_step_fail_keeps_run_open_for_rework(self) -> None:
        # impl-validator FAIL 뒤 메인이 턴을 끝내도 run 을 닫지 않아야
        # 같은 run 에서 --rework 로 수정을 이어갈 수 있다.
        with TemporaryDirectory() as td:
            base = Path(td)
            rid = "run-33333333"
            self._complete_step(
                base, rid, "impl-validator",
                prose="결함 2건\n\n결론: FAIL\nMUST FIX: 2\n",
            )
            write_pid_current_run(STOP_PID, rid, base_dir=base)
            output = StringIO()
            with patch(
                "harness.session_state_cli._cli_end_run", return_value=0
            ) as end_run, redirect_stdout(output):
                self.assertEqual(
                    handle_stop({"session_id": self.sid}, cc_pid=STOP_PID, base_dir=base),
                    0,
                )
            self.assertEqual(output.getvalue(), "")
            end_run.assert_not_called()
            persisted = read_live(self.sid, base_dir=base)["active_runs"][rid]
            self.assertIsNone(persisted.get("completed_at"))

class PostAgentLifecycleContractTests(unittest.TestCase):
    sid = "sid-post-agent"
    rid = "run-bbbbbbbb"
    # 메인이 begin-run 으로 연 run — 훅은 이 프로세스의 run 매핑으로 run 을 정한다.
    cc_pid = 54321

    def _base(self, root: Path, *, begin_mode: str | None = None) -> None:
        transition(self.sid, "session_initialized", base_dir=root)
        transition(
            self.sid,
            "run_started",
            run_id=self.rid,
            entry_point="impl",
            lane="lite",
            base_dir=root,
        )
        write_pid_current_run(self.cc_pid, self.rid, base_dir=root)
        if begin_mode is not None:
            transition(
                self.sid,
                "step_started",
                run_id=self.rid,
                agent="impl-validator",
                mode=begin_mode,
                base_dir=root,
            )

    def _pretool(self, root: Path, *, background: bool = False) -> dict:
        payload = {
            "session_id": self.sid,
            "tool_use_id": "tool-1",
            "tool_name": "Agent",
            "tool_input": {
                "subagent_type": "impl-validator",
                "run_in_background": background,
            },
        }
        self.assertEqual(handle_pretooluse_agent(payload, cc_pid=self.cc_pid, base_dir=root), 0)
        return payload

    def test_foreground_lifecycle_records_once_and_is_idempotent(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            self._base(base)
            self._pretool(base)
            self.assertEqual(
                [event["event"] for event in ledger.read_events(self.sid, self.rid, base_dir=base)],
                ["run_started"],
                msg="PreToolUse must not confirm step_started before spawn",
            )
            self.assertEqual(
                handle_subagent_start(
                    {
                        "session_id": self.sid,
                        "agent_id": "agent-1",
                        "agent_type": "impl-validator",
                    },
                    cc_pid=self.cc_pid,
                    base_dir=base,
                ),
                0,
            )
            payload = {
                "session_id": self.sid,
                "tool_use_id": "tool-1",
                "tool_name": "Agent",
                "tool_input": {"subagent_type": "impl-validator"},
                "tool_response": {
                    "status": "completed",
                    "content": [{"type": "text", "text": '검증 완료\n\n결론: PASS\nMUST FIX: 0\n'}],
                },
            }

            with redirect_stdout(StringIO()):
                self.assertEqual(handle_posttooluse_agent(payload, cc_pid=self.cc_pid, base_dir=base), 0)
            self.assertEqual(handle_posttooluse_agent(payload, cc_pid=self.cc_pid, base_dir=base), 0)
            self.assertEqual(
                handle_subagent_start(
                    {
                        "session_id": self.sid,
                        "agent_id": "agent-1",
                        "agent_type": "impl-validator",
                    },
                    cc_pid=self.cc_pid,
                    base_dir=base,
                ),
                0,
            )

            live = read_live(self.sid, base_dir=base)
            slot = live["active_runs"][self.rid]
            self.assertNotIn("active_agent", live)
            self.assertNotIn("pending_agents", slot)
            self.assertIsNone(slot["current_step"])
            steps = ledger.read_step_completed(self.sid, self.rid, base_dir=base)
            self.assertEqual(len(steps), 1)
            self.assertEqual(steps[0]["tool_use_id"], "tool-1")
            self.assertEqual(steps[0]["agent_id"], "agent-1")
            prose_file = Path(steps[0]["prose_file"])
            self.assertEqual(prose_file.parent, run_dir(self.sid, self.rid, base_dir=base))
            self.assertIn("PASS", prose_file.read_text(encoding="utf-8"))
            self.assertFalse((prose_file.parent / "impl-validator-1.md").exists())

    def test_deny_async_failure_and_empty_prose_never_false_complete(self) -> None:
        cases = ("sibling-deny", "async", "failure", "empty")
        for index, case in enumerate(cases, start=1):
            with self.subTest(case=case), TemporaryDirectory() as td:
                base = Path(td)
                self.rid = f"run-bbbbbb{index:02d}"
                self._base(base)
                self._pretool(base, background=case == "async")

                if case != "sibling-deny":
                    self.assertEqual(
                        handle_subagent_start(
                            {
                                "session_id": self.sid,
                                "agent_id": f"agent-{index}",
                                "agent_type": "impl-validator",
                            },
                            cc_pid=self.cc_pid,
                            base_dir=base,
                        ),
                        0,
                    )

                output = StringIO()
                with redirect_stdout(output):
                    if case == "async":
                        rc = handle_posttooluse_agent(
                            {
                                "session_id": self.sid,
                                "tool_use_id": "tool-1",
                                "tool_input": {"subagent_type": "impl-validator"},
                                "tool_response": {"status": "async_launched"},
                            },
                            cc_pid=self.cc_pid,
                            base_dir=base,
                        )
                    elif case == "failure":
                        rc = handle_posttooluse_failure_agent(
                            {
                                "session_id": self.sid,
                                "tool_use_id": "tool-1",
                                "tool_input": {"subagent_type": "impl-validator"},
                                "error": "Agent crashed",
                                "is_interrupt": False,
                            },
                            cc_pid=self.cc_pid,
                            base_dir=base,
                        )
                    elif case == "empty":
                        rc = handle_posttooluse_agent(
                            {
                                "session_id": self.sid,
                                "tool_use_id": "tool-1",
                                "tool_input": {"subagent_type": "impl-validator"},
                                "tool_response": {"status": "completed", "text": "  "},
                            },
                            cc_pid=self.cc_pid,
                            base_dir=base,
                        )
                    else:
                        rc = 0

                self.assertEqual(rc, 0)
                events = ledger.read_events(self.sid, self.rid, base_dir=base)
                self.assertFalse(any(event["event"] == "step_completed" for event in events))
                if case in {"failure", "empty"}:
                    self.assertEqual(
                        [event["event"] for event in events[-2:]],
                        ["step_started", "step_aborted"],
                    )
                    self.assertIsNone(
                        read_live(self.sid, base_dir=base)["active_runs"][self.rid][
                            "current_step"
                        ]
                    )
                    self.assertIn("복구", output.getvalue())
                elif case == "async":
                    # #1227 — async launch keeps the started step open for SubagentStop.
                    self.assertEqual(events[-1]["event"], "step_started")
                    current = read_live(self.sid, base_dir=base)["active_runs"][self.rid][
                        "current_step"
                    ]
                    self.assertEqual(current["agent_id"], f"agent-{index}")
                else:
                    self.assertFalse(any(event["event"] == "step_started" for event in events))

    def _spawn(self, base: Path, agent_id: str = "agent-async") -> None:
        self.assertEqual(
            handle_subagent_start(
                {
                    "session_id": self.sid,
                    "agent_id": agent_id,
                    "agent_type": "dcness:impl-validator",
                },
                cc_pid=self.cc_pid,
                base_dir=base,
            ),
            0,
        )

    def _async_launched(self, base: Path) -> str:
        output = StringIO()
        with redirect_stdout(output):
            handle_posttooluse_agent(
                {
                    "session_id": self.sid,
                    "tool_use_id": "tool-1",
                    "tool_input": {"subagent_type": "dcness:impl-validator"},
                    "tool_response": {"status": "async_launched"},
                },
                cc_pid=self.cc_pid,
                base_dir=base,
            )
        return output.getvalue()

    def _subagent_stop(self, base: Path, payload_extra: dict, agent_id: str = "agent-async") -> None:
        payload = {
            "session_id": self.sid,
            "agent_id": agent_id,
            "agent_type": "dcness:impl-validator",
        }
        payload.update(payload_extra)
        self.assertEqual(handle_subagent_stop(payload, cc_pid=self.cc_pid, base_dir=base), 0)

    def test_async_launched_agent_is_recorded_at_subagent_stop(self) -> None:
        """#1227 / #1240 — CC 가 Agent 를 비동기로 띄워도 종료 시 receipt 가 남는다."""
        for background in (False, True):
            with self.subTest(background=background), TemporaryDirectory() as td:
                base = Path(td)
                self._base(base)
                self._pretool(base, background=background)
                self._spawn(base)
                self.assertIn("SubagentStop", self._async_launched(base))

                events = ledger.read_events(self.sid, self.rid, base_dir=base)
                self.assertFalse(any(e["event"] == "step_aborted" for e in events))
                self.assertEqual(ledger.read_step_completed(self.sid, self.rid, base_dir=base), [])

                self._subagent_stop(base, {"last_assistant_message": '검증 완료\n\n결론: PASS\nMUST FIX: 0\n'})

                steps = ledger.read_step_completed(self.sid, self.rid, base_dir=base)
                self.assertEqual(len(steps), 1)
                self.assertEqual(steps[0]["agent"], "impl-validator")
                self.assertEqual(steps[0]["tool_use_id"], "tool-1")
                self.assertEqual(steps[0]["agent_id"], "agent-async")
                self.assertIn("PASS", Path(steps[0]["prose_file"]).read_text(encoding="utf-8"))
                slot = read_live(self.sid, base_dir=base)["active_runs"][self.rid]
                self.assertIsNone(slot["current_step"])
                self.assertNotIn("pending_agents", slot)

    def test_async_close_sequence_step_keeps_explicit_begin_identity(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            transition(self.sid, "session_initialized", base_dir=base)
            transition(
                self.sid,
                "run_started",
                run_id=self.rid,
                entry_point="impl",
                lane="lite",
                acceptance_required=True,
                base_dir=base,
            )
            write_pid_current_run(self.cc_pid, self.rid, base_dir=base)
            # `dcness-helper begin-step impl-validator` on a close sequence run.
            transition(
                self.sid,
                "step_started",
                run_id=self.rid,
                agent="impl-validator",
                mode=None,
                candidate_head="a" * 40,
                candidate_tree="b" * 40,
                candidate_root=str(base),
                base_dir=base,
            )
            self._pretool(base)
            self._spawn(base)
            self._async_launched(base)
            self._subagent_stop(base, {"last_assistant_message": 'PASS\n결론: PASS\nMUST FIX: 0\n'})

            started = [
                e for e in ledger.read_events(self.sid, self.rid, base_dir=base)
                if e["event"] == "step_started"
            ]
            self.assertEqual(len(started), 1)
            steps = ledger.read_step_completed(self.sid, self.rid, base_dir=base)
            self.assertEqual([(s["agent"], s["agent_id"]) for s in steps], [("impl-validator", "agent-async")])

    def test_foreground_subagent_stop_then_posttooluse_records_once(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            self._base(base)
            self._pretool(base)
            self._spawn(base)
            self._subagent_stop(base, {"last_assistant_message": 'PASS\n결론: PASS\nMUST FIX: 0\n'})
            with redirect_stdout(StringIO()):
                handle_posttooluse_agent(
                    {
                        "session_id": self.sid,
                        "tool_use_id": "tool-1",
                        "tool_input": {"subagent_type": "dcness:impl-validator"},
                        "tool_response": {"status": "completed", "text": "결론: PASS\nMUST FIX: 0"},
                    },
                    cc_pid=self.cc_pid,
                    base_dir=base,
                )
            self.assertEqual(len(ledger.read_step_completed(self.sid, self.rid, base_dir=base)), 1)

    def test_subagent_stop_without_final_message_leaves_step_to_posttooluse(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            self._base(base)
            self._pretool(base)
            self._spawn(base)
            self._subagent_stop(base, {})

            events = ledger.read_events(self.sid, self.rid, base_dir=base)
            self.assertEqual(events[-1]["event"], "step_started")
            with redirect_stdout(StringIO()):
                handle_posttooluse_agent(
                    {
                        "session_id": self.sid,
                        "tool_use_id": "tool-1",
                        "tool_input": {"subagent_type": "dcness:impl-validator"},
                        "tool_response": {"status": "completed", "text": "결론: PASS\nMUST FIX: 0"},
                    },
                    cc_pid=self.cc_pid,
                    base_dir=base,
                )
            self.assertEqual(len(ledger.read_step_completed(self.sid, self.rid, base_dir=base)), 1)

    def test_subagent_stop_for_other_agent_does_not_close_step(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            self._base(base)
            self._pretool(base)
            self._spawn(base)
            self._async_launched(base)
            self._subagent_stop(base, {"last_assistant_message": 'PASS\n결론: PASS\nMUST FIX: 0\n'}, agent_id="agent-other")

            self.assertEqual(ledger.read_step_completed(self.sid, self.rid, base_dir=base), [])

    def test_modeful_step_keeps_explicit_start_and_rejects_identity_drift(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            self._base(base, begin_mode="VERIFY_ONLY")
            state_path = live_path(self.sid, base_dir=base)
            self._pretool(base)
            self.assertEqual(
                handle_subagent_start(
                    {
                        "session_id": self.sid,
                        "agent_id": "agent-mode",
                        "agent_type": "impl-validator",
                    },
                    cc_pid=self.cc_pid,
                    base_dir=base,
                ),
                0,
            )
            started = [
                event
                for event in ledger.read_events(self.sid, self.rid, base_dir=base)
                if event["event"] == "step_started"
            ]
            self.assertEqual(len(started), 1, "SubagentStart must not duplicate explicit begin-step")

            # A corrupted completion identity must be rejected before receipt append.
            slot = read_live(self.sid, base_dir=base)["active_runs"][self.rid]
            slot["pending_agents"]["tool-1"]["mode"] = "OTHER_MODE"
            live = read_live(self.sid, base_dir=base)
            live["active_runs"][self.rid] = slot
            state_path.write_text(json.dumps(live), encoding="utf-8")
            output = StringIO()
            with redirect_stdout(output):
                rc = handle_posttooluse_agent(
                    {
                        "session_id": self.sid,
                        "tool_use_id": "tool-1",
                        "tool_input": {"subagent_type": "impl-validator"},
                        "tool_response": {"status": "completed", "text": "결론: PASS\nMUST FIX: 0"},
                    },
                    cc_pid=self.cc_pid,
                    base_dir=base,
                )

            self.assertEqual(rc, 0)
            response = json.loads(output.getvalue())
            self.assertIn(
                "identity mismatch",
                response["hookSpecificOutput"]["additionalContext"],
            )
            self.assertEqual(
                ledger.read_step_completed(self.sid, self.rid, base_dir=base), []
            )

    def test_modeful_headless_fallback_preserves_mode_provider_and_occurrence(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            self._base(base, begin_mode="VERIFY_ONLY")
            first_prose = (
                run_dir(self.sid, self.rid, base_dir=base)
                / "impl-validator-VERIFY_ONLY.md"
            )
            first_prose.write_text('headless unavailable\n\n결론: ESCALATE\nMUST FIX: 0\n', encoding="utf-8")
            transition(
                self.sid,
                "step_completed",
                run_id=self.rid,
                agent="impl-validator",
                mode="VERIFY_ONLY",
                enum="ESCALATE",
                prose=first_prose.read_text(encoding="utf-8"),
                prose_path=first_prose,
                provider="codex-headless",
                base_dir=base,
            )
            transition(
                self.sid,
                "step_started",
                run_id=self.rid,
                agent="impl-validator",
                mode="VERIFY_ONLY",
                base_dir=base,
            )
            self._pretool(base)
            handle_subagent_start(
                {
                    "session_id": self.sid,
                    "agent_id": "agent-fallback",
                    "agent_type": "impl-validator",
                },
                cc_pid=self.cc_pid,
                base_dir=base,
            )
            with redirect_stdout(StringIO()):
                handle_posttooluse_agent(
                    {
                        "session_id": self.sid,
                        "tool_use_id": "tool-1",
                        "tool_input": {"subagent_type": "impl-validator"},
                        "tool_response": {
                            "status": "completed",
                            "text": 'Claude main retry completed\n\n결론: PASS\nMUST FIX: 0\n',
                        },
                    },
                    cc_pid=self.cc_pid,
                    base_dir=base,
                )

            completed = ledger.read_step_completed(
                self.sid, self.rid, base_dir=base
            )
            self.assertEqual(
                [(event["mode"], event["provider"]) for event in completed],
                [
                    ("VERIFY_ONLY", "codex-headless"),
                    ("VERIFY_ONLY", "claude-main"),
                ],
            )
            self.assertTrue(
                completed[1]["prose_file"].endswith(
                    "impl-validator-VERIFY_ONLY-1.md"
                )
            )
            self.assertEqual(completed[1]["tool_use_id"], "tool-1")
            self.assertEqual(completed[1]["agent_id"], "agent-fallback")

    def test_subagent_start_injects_worktree_and_previous_tasks_before_prompt(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            self._base(base)
            payload = self._pretool(base)
            payload["tool_input"]["subagent_type"] = "build-worker"
            # Re-register the correlation as build-worker for this fixture.
            transition(
                self.sid,
                "pending_agent_set",
                run_id=self.rid,
                tool_use_id="tool-1",
                sub_type="build-worker",
                mode=None,
                auto_start=True,
                base_dir=base,
            )
            worktree = base / "wt"
            worktree.mkdir()
            state = worktree / ".dcness-work" / "custom-run.json"
            state.parent.mkdir()
            state.write_text(json.dumps({"chain_id": "chain-own"}), encoding="utf-8")
            # 기본 위치에 남은 다른 chain state 는 읽지 않는다.
            (worktree / ".dcness-work" / "story-run.json").write_text(
                json.dumps({"chain_id": "chain-other"}), encoding="utf-8"
            )
            append_previous_task(
                "01-contract", "public API added", cwd=worktree, chain_id="chain-own"
            )
            append_previous_task(
                "01-contract", "other chain summary", cwd=worktree, chain_id="chain-other"
            )
            task = state

            def start(design_doc: Optional[str], env_chain: str = "") -> str:
                output = StringIO()
                with patch.dict(os.environ, {}, clear=False), patch(
                    "harness.hooks._active_worktree_root_for_prompt",
                    return_value="/tmp/frozen-worktree",
                ), patch(
                    "harness.hooks._current_step_chain_state", return_value=design_doc
                ), redirect_stdout(output):
                    os.environ.pop("DCNESS_CHAIN_ID", None)
                    if env_chain:
                        os.environ["DCNESS_CHAIN_ID"] = env_chain
                    self.assertEqual(
                        handle_subagent_start(
                            {
                                "session_id": self.sid,
                                "agent_id": f"agent-worker-{design_doc is None}-{env_chain}",
                                "agent_type": "build-worker",
                                "cwd": str(worktree),
                            },
                            cc_pid=self.cc_pid,
                            base_dir=base,
                        ),
                        0,
                    )
                return json.loads(output.getvalue())["hookSpecificOutput"][
                    "additionalContext"
                ]

            context = start(str(task))
            self.assertIn("/tmp/frozen-worktree", context)
            self.assertIn("[PREVIOUS_TASKS]", context)
            self.assertIn("01-contract: public API added", context)
            self.assertNotIn("other chain summary", context)

            # chain state 기록이 없는 run(독립 /impl 등)에는 어떤 chain 요약도 넘기지 않는다.
            unrelated = start(None)
            self.assertNotIn("[PREVIOUS_TASKS]", unrelated)

            # hook 이 상속한 env 는 현재 run 의 소속이 아니므로 쓰지 않는다.
            inherited = start(None, env_chain="chain-other")
            self.assertNotIn("[PREVIOUS_TASKS]", inherited)
            own_run = start(str(task), env_chain="chain-other")
            self.assertIn("01-contract: public API added", own_run)
            self.assertNotIn("other chain summary", own_run)

    def test_subagent_start_without_run_mapping_injects_worktree_only(self) -> None:
        """매핑 없는 run 의 foreground Agent 도 worktree 안내는 받고 run 상태는 바뀌지 않는다."""
        with TemporaryDirectory() as td:
            base = Path(td)
            transition(self.sid, "session_initialized", base_dir=base)
            transition(
                self.sid, "run_started", run_id=self.rid, entry_point="impl", base_dir=base,
            )
            before = read_live(self.sid, base_dir=base)["active_runs"][self.rid]
            output = StringIO()
            with patch(
                "harness.hooks._active_worktree_root_for_prompt",
                return_value="/tmp/frozen-worktree",
            ), redirect_stdout(output):
                self.assertEqual(
                    handle_subagent_start(
                        {
                            "session_id": self.sid,
                            "agent_id": "agent-validator",
                            "agent_type": "impl-validator",
                            "cwd": "/tmp/frozen-worktree",
                        },
                        cc_pid=self.cc_pid,
                        base_dir=base,
                    ),
                    0,
                )

            context = json.loads(output.getvalue())["hookSpecificOutput"][
                "additionalContext"
            ]
            self.assertIn("/tmp/frozen-worktree", context)
            self.assertEqual(
                read_live(self.sid, base_dir=base)["active_runs"][self.rid], before
            )

    def test_subagent_stop_clears_only_matching_agent(self) -> None:
        with TemporaryDirectory() as td:
            base = Path(td)
            transition(self.sid, "session_initialized", base_dir=base)
            transition(
                self.sid,
                "active_agent_set",
                agent="dcness:build-worker",
                base_dir=base,
            )

            self.assertEqual(
                handle_subagent_stop(
                    {"session_id": self.sid, "agent_type": "impl-validator"},
                    cc_pid=self.cc_pid,
                    base_dir=base,
                ),
                0,
            )
            self.assertIn("active_agent", read_live(self.sid, base_dir=base))
            self.assertEqual(
                handle_subagent_stop(
                    {"session_id": self.sid, "agent_type": "dcness:build-worker"},
                    cc_pid=self.cc_pid,
                    base_dir=base,
                ),
                0,
            )
            self.assertNotIn("active_agent", read_live(self.sid, base_dir=base))


class PayloadExtractionContractTests(unittest.TestCase):
    def test_prose_shapes_are_table_driven(self) -> None:
        cases = (
            ("plain", "plain"),
            ({"text": "direct"}, "direct"),
            ([{"type": "text", "text": "block"}], "block"),
            ({"content": [{"value": "nested"}]}, "nested"),
            ({"type": "tool_result"}, ""),
        )
        for payload, expected in cases:
            with self.subTest(payload=payload):
                self.assertEqual(_extract_prose_text(payload), expected)


if __name__ == "__main__":
    unittest.main()
