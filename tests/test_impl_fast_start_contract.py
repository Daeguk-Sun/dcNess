"""Fast-start and autonomous recovery contracts for /impl and /impl-loop."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import session_state

ROOT = Path(__file__).resolve().parents[1]


class ImplFastStartContractTests(unittest.TestCase):
    def read(self, relative_path: str) -> str:
        return (ROOT / relative_path).read_text(encoding="utf-8")

    def prose(self, relative_path: str) -> str:
        """문서 줄바꿈·들여쓰기에 기대지 않도록 공백을 한 칸으로 정규화한다."""
        return " ".join(self.read(relative_path).split())

    def test_impl_reaches_red_without_advisory_preflight_helpers(self) -> None:
        skill = self.prose("skills/impl/SKILL.md")

        self.assertIn("착수: <target>", skill)
        self.assertIn("RED", skill)
        self.assertIn("첫 source edit 전에", skill)
        self.assertIn("애매하면 main-direct", skill)
        self.assertIn("--direct-run", skill)
        # 탐색 순서는 에이전트가 정한다. 고정 호출 횟수·도구 조합은 두지 않는다.
        self.assertIn("호출 횟수나 도구 조합은 정해 두지 않는다", skill)
        self.assertIn("공통 함수를 바꾸면 호출부를 읽는다", skill)
        self.assertIn("바로 RED 또는 첫 edit로 간다", skill)
        self.assertNotIn("둘째 tool call 하나에서", skill)
        self.assertNotIn("blocking assistant turn 2회", skill)
        self.assertNotIn("impl-preview", skill)
        self.assertNotIn("boundary-suggestions", skill)
        self.assertNotIn("dcness-tdd-hooks\" status", skill)

    def test_impl_front_door_lazy_loads_finish_contract_after_green(self) -> None:
        skill = self.read("skills/impl/SKILL.md")
        finish = self.read("skills/impl/impl-finish.md")

        # 12_100: 작업 중 새 수정 지시 범위 규칙의 포인터 1줄(#1461). 규칙 본문은 impl-routing.md 에 둔다.
        self.assertLess(len(skill.encode("utf-8")), 12_100)
        self.assertIn("target 확인 → owner 1회 선택 → 격리 → RED/첫 edit", skill)
        self.assertIn("GREEN 뒤에만", skill)
        self.assertNotIn("## Review Provider", skill)
        self.assertNotIn("### Cartography freshness boundary", skill)
        self.assertNotIn("Sub-agent prompt 작성 checkpoint", skill)
        self.assertIn("Cartography freshness", finish)
        self.assertIn("impl-validator", finish)
        self.assertIn("target GitHub issue AC close audit", finish)
        self.assertIn("PR", finish)

    def test_impl_progress_tasks_do_not_delay_main_or_headless_start(self) -> None:
        skill = self.prose("skills/impl/SKILL.md")
        procedure = self.prose("docs/plugin/loop-procedure.md")

        self.assertIn("## 진행 뷰 (task 리스트)", skill)
        # 짧은 작업은 진행표 없이, 긴 작업은 고정 3개 task.
        self.assertIn("main-direct 작업은 Task 목록을 만들지 않는다", skill)
        self.assertIn("headless one-shot은 다음 고정 3개 task", skill)
        self.assertIn("구현 · <target> (headless)", skill)
        self.assertIn("검증 · impl-validator", skill)
        self.assertIn("마감 · PR/CI/AC audit", skill)
        self.assertIn("Cartography sync와 candidate commit까지 끝나면", skill)
        # 긴 작업은 구현 중에도 현재 단계가 보여야 한다.
        self.assertIn("구현 task를 `in_progress`로 바꾼다", skill)
        # 진행 표시가 착수를 늦추지 않는다.
        self.assertIn("이미 필요한 work action과 같은 assistant turn의 독립 tool batch", skill)
        self.assertIn("Task 호출만 하는 turn을 만들지 않고", skill)
        self.assertIn("Task 결과를 기다리지 않는다", skill)
        self.assertIn("추가 helper subprocess도 호출하지 않는다", skill)
        # 재개·도구 부재.
        self.assertIn("중복 생성하지 않는다", skill)
        self.assertIn("receipt와 run 기록으로 판단한다", skill)
        self.assertIn("Task tool이 없거나 호출이 실패하면", skill)
        self.assertIn("도구이지 gate가 아니다", skill)
        self.assertIn(
            "[`/impl` 진행 뷰](../../skills/impl/SKILL.md#진행-뷰-task-리스트)",
            procedure,
        )
        self.assertNotIn("TaskCreate 완료 후 EnterWorktree", skill)
        self.assertNotIn("TaskCreate 완료 후 implementation-chain", skill)
        self.assertNotIn("dcness-helper chain-view", skill)

    def test_impl_loop_launches_worker_in_background_without_repeat_preflight(self) -> None:
        skill = self.prose("skills/impl-loop/SKILL.md")

        self.assertIn("run_in_background", skill)
        self.assertIn("one-shot launch가 첫 tool-bearing turn", skill)
        # 진행 뷰는 launch 뒤에 그린다 — worker 착수를 기다리게 하지 않는다.
        self.assertIn("진행 뷰는 worker 착수를 늦추지 않는다", skill)
        self.assertIn("첫 launch와 같은 batch에서 읽지 않는다", skill)
        self.assertIn("worker는 이미 실행 중이다", skill)
        self.assertIn("`nohup`, `&`, `disown`", skill)
        self.assertIn("`.dcness-work`를 미리 만들지 않는다", skill)
        self.assertIn("same-workspace recovery", skill)
        self.assertIn("--init-path", skill)
        self.assertNotIn('routing resolve build-worker', skill)
        self.assertNotIn('prev-tasks-reset" 은', skill)
        self.assertNotIn("begin-step build-worker`로 열고", skill)
        self.assertNotIn("boundary-suggestions --impl-plan", skill)
        self.assertNotIn("generated TDD hook 상태를 확인", skill)

    def test_impl_loop_chain_view_is_rendered_at_each_lifecycle_boundary(self) -> None:
        skill = self.prose("skills/impl-loop/SKILL.md")
        procedure = self.prose("docs/plugin/loop-procedure.md")

        self.assertIn("## 진행 뷰 (task 리스트)", skill)
        self.assertIn("dcness-helper chain-view", skill)
        self.assertIn("chain 진입", skill)
        self.assertIn("task 완료마다", skill)
        self.assertIn("마감 시퀀스 진입", skill)
        # 진행 목록은 story runner state에서 읽는다 — 메인이 목록을 다시 만들지 않는다.
        self.assertIn("chain-view --state .dcness-work/story-run.json", skill)
        self.assertIn("task 목록 JSON을 따로 만들지 않고", skill)
        self.assertNotIn("--tasks-json", skill)
        self.assertIn("`operations`를 순서 그대로 Task 시스템에 적용", skill)
        self.assertIn("`view`를 사용자에게 진행 메시지로 표시한다", skill)
        # task 완료 경계는 기존 mark·next-action 호출에 묶고 실패는 흡수한다.
        self.assertIn("chain-view --state .dcness-work/story-run.json --compact || true", skill)
        self.assertIn("`action=done`이면 함께 나온 payload는 적용하지 않고", skill)
        # UI checkpoint task는 state 기반 목록에서도 canvas-design 단계를 보인다.
        self.assertIn("--ui-task <id>", skill)
        # 재개·도구 부재.
        self.assertIn("그 항목을 TaskUpdate로 삭제한 뒤 이 payload를 적용한다", skill)
        self.assertIn("`--initial`을 기존", skill)
        self.assertIn("중복 생성하지 않는다", skill)
        self.assertIn("state가 아직 없거나 blocked/error task가 있을 때 포함", skill)
        self.assertIn("journey_deferred", skill)
        self.assertIn("`/impl-loop`의", procedure)
        self.assertIn(
            "[`impl-loop` 진행 뷰](../../skills/impl-loop/SKILL.md#진행-뷰-task-리스트)",
            procedure,
        )
        self.assertIn("dcness-helper chain-view --state", procedure)
        self.assertNotIn(
            "worker 시작 전에 `TaskCreate`/`TaskUpdate`를 만들지 않는다",
            procedure,
        )

    def test_build_worker_order_gate_does_not_run_advisory_preflights(self) -> None:
        source = self.read("harness/session_state.py")

        gate = source[source.index("def evaluate_order_gate_for_step(") :]
        gate = gate[: gate.index("\ndef ", 1)]
        self.assertNotIn("_impl_plan_boundary_preflight_message", gate)
        self.assertNotIn("_generated_tdd_preflight_message", gate)

    def test_repeated_order_gate_reuses_plan_without_invoking_preflight_scans(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            plan = ROOT / "skills" / "impl-loop" / "SKILL.md"
            with patch(
                "harness.session_state._validate_design_doc",
                return_value=str(plan),
            ):
                session_state.transition(
                    "sid-fast-start",
                    "run_started",
                    run_id="run-11851181",
                    base_dir=base,
                    entry_point="impl",
                    design_doc=str(plan),
                )

            with (
                patch(
                    "harness.boundary_suggestions.collect_boundary_suggestions"
                ) as boundary_scan,
                patch("harness.tdd_hooks.inspect_installation") as tdd_scan,
            ):
                for _ in range(2):
                    self.assertIsNone(
                        session_state.evaluate_order_gate_for_step(
                            "sid-fast-start",
                            "run-11851181",
                            "build-worker",
                            base_dir=base,
                        )
                    )

            boundary_scan.assert_not_called()
            tdd_scan.assert_not_called()

    def test_task_scope_is_reused_as_mutation_time_authority(self) -> None:
        source = self.read("harness/agent_boundary.py")

        self.assertIn("task_scope_paths", source)
        self.assertIn("task-scope", source)

    def test_timeout_defaults_cover_long_headless_work(self) -> None:
        codex_worker = self.read("scripts/dcness-codex-worker")
        codex_validator = self.read("scripts/dcness-codex-validator")
        claude_worker = self.read("scripts/dcness-claude-worker")
        claude_validator = self.read("scripts/dcness-claude-validator")
        common = self.read("CLAUDE.md")

        for source in (codex_worker, codex_validator):
            self.assertIn('DCNESS_CODEX_TIMEOUT:-3000', source)
            self.assertIn('DCNESS_CODEX_IDLE_TIMEOUT:-900', source)
        for source in (claude_worker, claude_validator):
            self.assertIn('DCNESS_CLAUDE_TIMEOUT:-3000', source)
            self.assertIn('DCNESS_CLAUDE_IDLE_TIMEOUT:-900', source)
        self.assertNotIn("validator `600`, worker `3000`", common)
        self.assertGreaterEqual(common.count("| `3000` | X |"), 2)
        self.assertGreaterEqual(common.count("| `900` | X |"), 2)
        self.assertIn(
            "| `DCNESS_IMPLEMENTATION_RECOVERY_LIMIT` "
            "| `dcness-implementation-chain` 의 동일 provider·동일 workspace 자동 복구 "
            "추가 시도 한도 | `2` | X |",
            common,
        )

    def test_external_fast_start_evidence_meets_replay_and_ab_gates(self) -> None:
        evidence = json.loads(
            (ROOT / "evals" / "impl-fast-start-metadata.json").read_text(
                encoding="utf-8"
            )
        )

        main = evidence["impl_main_direct"]
        fresh = evidence["impl_fresh_executor"]["trials"]
        loops = evidence["impl_loop_real_forks"]
        self.assertEqual((len(main), len(fresh), len(loops)), (3, 3, 3))
        self.assertTrue(
            all(
                row["time_to_first_edit_seconds"] < 60
                and row["blocking_assistant_requests"] <= 2
                and row["product_ac_passed"]
                for row in main
            )
        )
        self.assertTrue(
            all(
                row["time_to_first_edit_seconds"] < 60
                and row["product_ac_passed"]
                for row in fresh
            )
        )
        self.assertTrue(all(row["seconds_to_fork"] < 60 for row in loops))
        self.assertEqual(
            evidence["ab_decision"]["default"],
            "main-direct",
        )
        self.assertFalse(
            evidence["ab_decision"]["conditional_fresh_executor"]
        )
        complex_analysis = evidence["complex_impl_owner_analysis"]
        self.assertEqual(complex_analysis["decision"], "shape-conditional")
        self.assertTrue(
            complex_analysis["owner_selection_before_first_source_edit"]
        )
        self.assertEqual(
            complex_analysis["ambiguous_default"],
            "main-direct",
        )
        self.assertFalse(complex_analysis["midstream_handoff"])
        self.assertGreater(
            complex_analysis["historical_complex_main_observation"][
                "decision_to_first_source_edit_seconds"
            ],
            60,
        )
        direct_replays = complex_analysis["direct_chain_integration_replays"]
        self.assertEqual(len(direct_replays), 3)
        self.assertTrue(
            all(
                row["under_60_seconds"]
                and row["provider_receipt"]
                and row["elapsed_seconds"] < 60
                for row in direct_replays
            )
        )

    def test_headless_workers_receive_canonical_phase_and_tdd_contracts(self) -> None:
        for wrapper in (
            self.read("scripts/dcness-codex-worker"),
            self.read("scripts/dcness-claude-worker"),
        ):
            with self.subTest(wrapper=wrapper[:40]):
                self.assertIn("CANONICAL_RUN_DIR", wrapper)
                self.assertIn("TDD_PROMPT_GUIDANCE", wrapper)
                self.assertIn("PROJECT TDD CONTRACT", wrapper)
                self.assertIn("dcness_print_build_phase_paths", wrapper)
                self.assertIn("phase_evidence", wrapper)

    def test_phase_check_notice_matches_runner_ownership(self) -> None:
        for required, mode, automatic in (("0", "", False), ("1", "polish", False), ("1", "", True)):
            with self.subTest(required=required, mode=mode):
                prompt = subprocess.check_output(
                    [
                        "bash", "-c",
                        'source scripts/lib/headless_context.sh; '
                        'CANONICAL_RUN_DIR=/run AGENT=build-worker '
                        'DCNESS_PHASE_EVIDENCE_REQUIRED="$1" MODE="$2" dcness_print_build_phase_paths',
                        "bash", required, mode,
                    ],
                    cwd=ROOT,
                    text=True,
                )
                self.assertIn("/run/build-test.md", prompt)
                self.assertEqual("The runner alone checks the files" in prompt, automatic)

    def test_phase_evidence_requires_nonempty_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "build-test.md").mkdir()
            (root / "build-impl.md").touch()
            (root / "build-validate.md").write_text("tested", encoding="utf-8")
            missing = subprocess.check_output(
                ["bash", "-c", 'source scripts/lib/headless_context.sh; '
                 'CANONICAL_RUN_DIR="$1" dcness_missing_build_phase_prose', "bash", directory],
                cwd=ROOT,
                text=True,
            )
            self.assertEqual(missing.splitlines(), [
                str(root / "build-test.md"), str(root / "build-impl.md"),
            ])


if __name__ == "__main__":
    unittest.main()
