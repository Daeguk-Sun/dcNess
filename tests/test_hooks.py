"""Contract-focused tests for the public Claude hook adapters.

The exhaustive policy input matrix lives in ``evals/guard_efficacy.py``.  This
module keeps only adapter, lifecycle, persistence, and failure-mode contracts.
"""

from __future__ import annotations

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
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


class RunCompletionTests(unittest.TestCase):
    sid = "sid-merge-test"
    rid = "run-15110001"
    head = "e" * 40

    def test_turn_end_has_no_authority_to_close_a_run(self) -> None:
        manifest = Path(__file__).resolve().parents[1] / "hooks/hooks.json"
        hooks = json.loads(manifest.read_text())["hooks"]
        self.assertNotIn("Stop", hooks)
        self.assertIn("SubagentStop", hooks)

    def test_only_a_confirmed_merge_of_the_reviewed_head_finishes_the_run(self) -> None:
        from argparse import Namespace
        from harness import session_state_cli as cli

        with TemporaryDirectory() as td, patch.dict(
            os.environ, DCNESS_SESSION_ID=self.sid, DCNESS_RUN_ID=self.rid
        ), chdir(td), redirect_stderr(StringIO()), patch(
            "harness.session_state_cli.get_cc_pid_via_ppid_chain", return_value=None
        ), redirect_stdout(StringIO()):
            transition(self.sid, "run_started", run_id=self.rid, entry_point="impl", lane="lite")

            def review(agent: str, verdict: str, head: str) -> None:
                transition(self.sid, "step_started", run_id=self.rid,
                           agent=agent, mode=None, candidate_head=head)
                path = run_dir(self.sid, self.rid) / f"{agent}-{head}.md"
                prose = f"결론: {verdict}\nMUST FIX: 0\n"
                path.write_text(prose)
                transition(self.sid, "step_completed", run_id=self.rid, agent=agent,
                           mode=None, prose=prose, prose_path=path)

            def merge(head: str) -> None:
                args = Namespace(event_type="pr_merged", pr_number=31, head_sha=head)
                self.assertEqual(cli._cli_ledger_event(args), 0)

            def finished() -> int:
                return sum(e["event"] == "run_finished" for e in ledger.read_events(self.sid, self.rid))

            review("build-worker", "TESTS_FAIL", self.head)
            merge(self.head)
            self.assertEqual(finished(), 0)
            review("impl-validator", "PASS", self.head)
            self.assertEqual(finished(), 0)
            review("impl-validator", "FAIL", "b" * 40)
            merge("b" * 40)
            self.assertEqual(finished(), 0)
            review("impl-validator", "PASS", "c" * 40)
            merge(self.head)
            self.assertEqual(finished(), 0)
            merge("c" * 40)
            self.assertEqual(finished(), 1)
            self.assertEqual(len(ledger.read_step_completed(self.sid, self.rid)), 4)
            from harness.run_review import list_runs
            completed = run_dir(self.sid, self.rid)
            self.assertFalse((completed / "review.md").exists())
            self.assertIn(completed, list_runs(completed.parents[2]))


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

    def test_chain_step_does_not_log_foreground_review_in_previous_main_run(self) -> None:
        from harness import session_state_cli as cli

        other = "run-cccccccc"
        with TemporaryDirectory() as td, patch.dict(
            os.environ, DCNESS_SESSION_ID=self.sid, DCNESS_RUN_ID=other
        ), patch("harness.session_state._default_base", return_value=Path(td)), patch(
            "harness.session_state_cli.get_cc_pid_via_ppid_chain", return_value=self.cc_pid
        ), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            base = Path(td)
            self._base(base)
            transition(self.sid, "run_started", run_id=other, entry_point="impl", lane="lite")
            self.assertEqual(cli._main(["begin-step", "impl-validator"]), 0)
            payload = self._pretool(base)
            handle_subagent_start(
                {"session_id": self.sid, "agent_id": "agent-1", "agent_type": "impl-validator"},
                cc_pid=self.cc_pid, base_dir=base,
            )
            text = "결론: PASS\nMUST FIX: 0\n"
            payload["tool_response"] = {"status": "completed", "content": [
                {"type": "text", "text": text}
            ]}
            handle_posttooluse_agent(payload, cc_pid=self.cc_pid, base_dir=base)
            report = base / "review.md"
            report.write_text(text)
            self.assertEqual(cli._main(["end-step", "impl-validator", "--prose-file", str(report)]), 0)
            self.assertEqual([e["event"] for e in ledger.read_events(self.sid, self.rid)], ["run_started"])
            self.assertEqual(len(ledger.read_step_completed(self.sid, other)), 1)

            # CI가 실패해 메인 작업을 다시 검토해도 원래 연결은 유지된다.
            self._pretool(base)
            handle_subagent_start(
                {"session_id": self.sid, "agent_id": "agent-2", "agent_type": "impl-validator"},
                cc_pid=self.cc_pid, base_dir=base,
            )
            handle_posttooluse_agent(payload, cc_pid=self.cc_pid, base_dir=base)
            self.assertEqual(len(ledger.read_step_completed(self.sid, self.rid)), 1)

    def test_chain_fallback_keeps_the_worker_out_of_the_main_run(self) -> None:
        with TemporaryDirectory() as td, redirect_stdout(StringIO()) as out:
            base = Path(td)
            self._base(base)
            other = "run-1111cccc"
            transition(self.sid, "run_started", run_id=other, entry_point="impl",
                       lane="lite", base_dir=base)
            transition(self.sid, "step_started", run_id=other, agent="build-worker",
                       mode=None, base_dir=base)
            payload = {"session_id": self.sid, "tool_name": "Agent", "tool_use_id": "tool-b",
                       "tool_input": {"subagent_type": "dcness:build-worker"}}
            handle_pretooluse_agent(payload, cc_pid=self.cc_pid, base_dir=base)
            handle_subagent_start(
                {"session_id": self.sid, "agent_id": "agent-b", "agent_type": "build-worker"},
                cc_pid=self.cc_pid, base_dir=base,
            )
            payload["tool_response"] = {"status": "completed", "content": [
                {"type": "text", "text": "결론: PASS\n"}
            ]}
            handle_posttooluse_agent(payload, cc_pid=self.cc_pid, base_dir=base)
            self.assertEqual(len(ledger.read_events(self.sid, self.rid, base_dir=base)), 1)
            self.assertNotIn("lifecycle 복구", out.getvalue())

    def test_new_run_takes_agent_ownership_while_previous_run_waits(self) -> None:
        from argparse import Namespace
        from harness import session_state_cli as cli

        with TemporaryDirectory() as td, patch.dict(
            os.environ, DCNESS_SESSION_ID=self.sid, DCNESS_RUN_ID=""
        ), patch("harness.session_state._default_base", return_value=Path(td)), patch(
            "harness.session_state_cli.get_cc_pid_via_ppid_chain", return_value=self.cc_pid
        ), redirect_stdout(StringIO()) as out:
            base = Path(td)
            self._base(base)
            self.assertEqual(cli._cli_begin_run(
                Namespace(entry_point="impl", issue_num=None, lane="lite")
            ), 0)
            new = out.getvalue().strip()
            payload = self._pretool(base)
            handle_subagent_start(
                {"session_id": self.sid, "agent_id": "agent-1", "agent_type": "impl-validator"},
                cc_pid=self.cc_pid, base_dir=base,
            )
            payload["tool_response"] = {"status": "completed", "content": [
                {"type": "text", "text": "결론: PASS\nMUST FIX: 0\n"}
            ]}
            handle_posttooluse_agent(payload, cc_pid=self.cc_pid, base_dir=base)
            self.assertFalse(ledger.read_step_completed(self.sid, self.rid, base_dir=base))
            self.assertEqual(len(ledger.read_step_completed(self.sid, new, base_dir=base)), 1)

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
