"""One-shot /impl-loop launch ordering and lifecycle contracts."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import textwrap
import unittest

from harness import session_state
from tests.claude_stream_stub import write_claude_text_stub


ROOT = Path(__file__).resolve().parents[1]
CHAIN = ROOT / "scripts" / "dcness-implementation-chain"


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _announced_run_id(result: subprocess.CompletedProcess[str]) -> str:
    """chain 이 메인에게 출력한 run id (#1397)."""
    found = re.findall(r"\] run: DCNESS_SESSION_ID=\S+ DCNESS_RUN_ID=(run-[0-9a-f]+)", result.stderr)
    if not found:
        raise AssertionError(f"chain did not announce its run id:\n{result.stderr}")
    return found[-1]


def _write_executable(path: Path, body: str) -> None:
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class ImplLoopLaunchTests(unittest.TestCase):
    def _fixture(
        self,
        base: Path,
        *,
        task_count: int = 1,
        stories: tuple[str, ...] = (),
    ) -> tuple[Path, Path]:
        primary = base / "primary"
        worktree = base / "worktree"
        primary.mkdir()
        _run_git(primary, "init", "-q", "-b", "main")
        _run_git(primary, "config", "user.name", "dcNess Test")
        _run_git(primary, "config", "user.email", "dcness-test@example.invalid")
        impl_dir = primary / "docs" / "epics" / "epic-1" / "impl"
        impl_dir.mkdir(parents=True)
        for index in range(1, task_count + 1):
            task = impl_dir / f"{index:02d}-fast.md"
            task.write_text(
                "---\n"
                f"story: {stories[index - 1] if stories else 1}\n"
                f"task_index: {index}/{task_count}\n"
                f"title: Fast start {index}\n"
                "---\n\n"
                "## 수정 허용\n- src/**\n",
                encoding="utf-8",
            )
        tdd_config = primary / ".dcness" / "tdd-hooks.json"
        tdd_config.parent.mkdir(parents=True)
        tdd_config.write_text(
            json.dumps(
                {
                    "version": 1,
                    "platform": "android",
                    "impl_exts": [".kt", ".java"],
                    "source_roots": ["app/src/main"],
                    "test_candidate_templates": [
                        "app/src/test/java/{stem}Test{ext}",
                    ],
                    "test_file_globs": ["**/*Test.kt", "**/*Test.java"],
                }
            )
            + "\n",
            encoding="utf-8",
        )
        (primary / "README.md").write_text("fixture\n", encoding="utf-8")
        _run_git(primary, "add", ".")
        _run_git(primary, "commit", "-qm", "fixture")
        _run_git(
            primary,
            "worktree",
            "add",
            "-q",
            "-b",
            "fix/issue1190_fixture",
            str(worktree),
            "main",
        )
        return primary, worktree

    def _launch(
        self,
        *,
        primary: Path,
        project: Path,
        base: Path,
        omit_phase_first_attempt: bool = False,
        use_claude_session_env: bool = False,
        acceptance_required: bool = True,
        provider_conclusion: str = "PASS",
        mode: str = "",
        rework_provider: str = "",
        session_id: str = "sid-fast-launch",
        run_id: str = "",
        init_paths: tuple[str, ...] = (
            "docs/epics/epic-1/impl/01-fast.md",
        ),
        extra_env: dict[str, str] | None = None,
        direct_run: bool = False,
        provider: str = "claude-headless",
        chain_state: str = ".dcness-work/story-run.json",
    ) -> subprocess.CompletedProcess[str]:
        prompt = base / "prompt.md"
        prompt.write_text(
            "Read the task pointer, write RED first, implement, and validate.\n",
            encoding="utf-8",
        )
        provider_started = base / "provider-started.json"
        prompt_capture = base / "provider-prompt.md"
        bin_dir = base / "bin"
        bin_dir.mkdir(exist_ok=True)
        write_claude_text_stub(
            bin_dir / "claude",
            """\
            #!/bin/sh
            count="$(cat "$PROVIDER_COUNT" 2>/dev/null || printf 0)"
            count=$((count + 1))
            printf '%s' "$count" > "$PROVIDER_COUNT"
            python3 - "$PROVIDER_STARTED" <<'PY'
            import datetime
            import json
            import pathlib
            import sys
            pathlib.Path(sys.argv[1]).write_text(
                json.dumps({"at": datetime.datetime.now(datetime.timezone.utc).isoformat()}),
                encoding="utf-8",
            )
            PY
            cat > "$PROMPT_CAPTURE"
            if [ "$PROVIDER_CONCLUSION" != "PASS" ]; then
              :
            elif [ "$OMIT_PHASE_FIRST" = "1" ] && [ "$count" -eq 1 ]; then
              mkdir -p src
              printf 'partial work preserved for recovery\\n' > src/phase-recovery.txt
            else
              python3 - "$PROMPT_CAPTURE" <<'PY'
            import pathlib
            import re
            import sys

            prompt = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
            match = re.search(r"^canonical run directory: (.+)$", prompt, re.MULTILINE)
            if not match:
                raise SystemExit("canonical run directory missing")
            run_dir = pathlib.Path(match.group(1))
            for phase in ("build-test.md", "build-impl.md", "build-validate.md"):
                (run_dir / phase).write_text(f"{phase} fixture evidence\\n", encoding="utf-8")
            PY
            fi
            printf 'Worker completed without fixture mutation.\\n\\n결론: %s\\n' "$PROVIDER_CONCLUSION"
            """,
        )
        env = os.environ.copy()
        env.update(
            {
                "DCNESS_FORCE_ENABLE": "1",
                "OMIT_PHASE_FIRST": "1" if omit_phase_first_attempt else "0",
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                "PROVIDER_CONCLUSION": provider_conclusion,
                "PROMPT_CAPTURE": str(prompt_capture),
                "PROVIDER_COUNT": str(base / "provider-count.txt"),
                "PROVIDER_STARTED": str(provider_started),
            }
        )
        env.pop("DCNESS_CHAIN_ID", None)
        env.update(extra_env or {})
        if use_claude_session_env:
            env.pop("DCNESS_SESSION_ID", None)
            env["CLAUDE_CODE_SESSION_ID"] = "sid-fast-launch"
        else:
            env.pop("CLAUDE_CODE_SESSION_ID", None)
            env["DCNESS_SESSION_ID"] = session_id
        # 이어 쓸 run 은 메인이 chain 출력의 run id 로 명시한다 (#1397).
        env.pop("DCNESS_RUN_ID", None)
        if run_id:
            env["DCNESS_RUN_ID"] = run_id
        command = [
                str(CHAIN),
                "build-worker",
                "--provider",
                provider,
                "--provider-provenance",
                "explicit",
                "--chain-state",
                chain_state,
                "--prompt-file",
                str(prompt),
                "--project-root",
                str(project),
                "--helper",
                str(ROOT / "scripts" / "dcness-helper"),
            ]
        if direct_run:
            command[6:8] = ["--direct-run"]
        else:
            if acceptance_required:
                command.append("--acceptance-required")
            for init_path in init_paths:
                command[8:8] = ["--init-path", init_path]
        if rework_provider:
            command[2:6] = ["--rework", "--resume-provider", rework_provider]
        if mode:
            command.insert(2, mode)
        result = subprocess.run(
            command,
            cwd=project,
            capture_output=True,
            env=env,
            text=True,
            timeout=30,
        )
        self.provider_started = provider_started
        self.prompt_capture = prompt_capture
        self.provider_count = base / "provider-count.txt"
        return result

    def test_unreadable_scope_stops_before_worker_and_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            task = worktree / "docs/epics/epic-1/impl/01-fast.md"
            text = task.read_text().replace("## 수정 허용", "### 수정 허용")
            task.write_text(text + "- src/first.py src/second.py\n")
            result = self._launch(primary=primary, project=worktree, base=base)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"{task.name}:{len(text.splitlines()) + 1}", result.stderr)
            self.assertIn("수정 허용", result.stderr)
            self.assertFalse(self.provider_count.exists())
            self.assertFalse(self.provider_started.exists())

    def test_one_call_initializes_in_worktree_and_starts_step_before_provider(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            result = self._launch(primary=primary, project=worktree, base=base)

            self.assertEqual(result.returncode, 0, result.stderr)
            state_path = worktree / ".dcness-work" / "story-run.json"
            self.assertTrue(state_path.is_file())
            self.assertFalse((primary / ".dcness-work" / "story-run.json").exists())
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["project_root"], str(worktree.resolve()))

            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-fast-launch"
                / "runs"
            )
            run_dirs = list(run_root.glob("run-*"))
            self.assertEqual(len(run_dirs), 1)
            events = [
                json.loads(line)
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                [event["event"] for event in events],
                ["run_started", "step_started", "step_completed"],
            )
            self.assertEqual(events[1]["agent"], "build-worker")
            self.assertIs(events[0]["acceptance_required"], True)
            self.assertTrue(
                events[0]["design_doc"].startswith(str(worktree.resolve()))
            )
            provider_at = datetime.fromisoformat(
                json.loads(self.provider_started.read_text(encoding="utf-8"))["at"]
            )
            step_at = datetime.fromisoformat(events[1]["ts"])
            self.assertLessEqual(step_at, provider_at)
            prompt = self.prompt_capture.read_text(encoding="utf-8")
            self.assertNotIn("PROJECT TDD CONTRACT", prompt)
            self.assertIn(
                f"canonical run directory: {run_dirs[0].resolve()}",
                prompt,
            )
            for phase in ("build-test.md", "build-impl.md", "build-validate.md"):
                self.assertIn(str((run_dirs[0] / phase).resolve()), prompt)
                self.assertTrue((run_dirs[0] / phase).is_file())

    def test_parallel_worktree_chains_keep_own_previous_tasks_and_resume(self) -> None:
        """두 worktree 가 같은 이름의 task 를 번갈아 실행해도 각 chain 은 자기 요약만 받는다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree_a = self._fixture(base, task_count=2)
            worktree_b = base / "worktree-b"
            _run_git(
                primary, "worktree", "add", "-q", "-b", "fix/issue1191_other",
                str(worktree_b), "main",
            )
            init_paths = (
                "docs/epics/epic-1/impl/01-fast.md",
                "docs/epics/epic-1/impl/02-fast.md",
            )
            lanes = {
                "a": (worktree_a, base / "launch-a", "sid-chain-a"),
                "b": (worktree_b, base / "launch-b", "sid-chain-b"),
            }
            for _, launch_base, _ in lanes.values():
                launch_base.mkdir()

            def launch(lane: str, **kwargs: object) -> subprocess.CompletedProcess[str]:
                worktree, launch_base, sid = lanes[lane]
                result = self._launch(
                    primary=primary,
                    project=worktree,
                    base=launch_base,
                    session_id=sid,
                    **kwargs,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result

            def mark_first_done(lane: str) -> None:
                # 메인이 task 를 완료로 기록할 때 worker 보고의 한 줄 요약을 함께 남긴다.
                worktree = lanes[lane][0]
                marked = subprocess.run(
                    [
                        str(ROOT / "scripts" / "dcness-story-runner"), "mark",
                        "--state", str(worktree / ".dcness-work" / "story-run.json"),
                        "--task", "1", "--status", "completed",
                        "--commit", _run_git(worktree, "rev-parse", "HEAD").stdout.strip(),
                        "--summary", f"{lane} task1 done",
                    ],
                    cwd=worktree, capture_output=True, text=True,
                )
                self.assertEqual(marked.returncode, 0, marked.stderr)

            first_a = launch("a", init_paths=init_paths)
            prompt_first = (base / "launch-a" / "provider-prompt.md").read_text(encoding="utf-8")
            self.assertNotIn("[PREVIOUS_TASKS]", prompt_first)
            first_b = launch("b", init_paths=init_paths)

            mark_first_done("a")
            # B 의 첫 task 가 아직 진행 중일 때 A 가 다음 task 로 넘어간다.
            launch("a", init_paths=(), run_id=_announced_run_id(first_a))
            prompt_a = (base / "launch-a" / "provider-prompt.md").read_text(encoding="utf-8")
            self.assertIn("[PREVIOUS_TASKS]\n- docs/epics/epic-1/impl/01-fast: a task1 done", prompt_a)
            self.assertEqual(prompt_a.count("a task1 done"), 1)
            self.assertNotIn("b task1 done", prompt_a)

            mark_first_done("b")
            launch("b", init_paths=(), run_id=_announced_run_id(first_b))
            prompt_b = (base / "launch-b" / "provider-prompt.md").read_text(encoding="utf-8")
            self.assertIn("[PREVIOUS_TASKS]\n- docs/epics/epic-1/impl/01-fast: b task1 done", prompt_b)
            self.assertEqual(prompt_b.count("b task1 done"), 1)
            self.assertNotIn("a task1 done", prompt_b)

            chain_ids = {
                json.loads(
                    (lanes[lane][0] / ".dcness-work" / "story-run.json").read_text(encoding="utf-8")
                )["chain_id"]
                for lane in lanes
            }
            self.assertEqual(len(chain_ids), 2)

    def test_claude_main_fallback_hands_chain_previous_tasks_to_main(self) -> None:
        """claude-main 으로 넘어가도 메인이 같은 chain 의 요약과 chain id 를 Agent 에 넘길 수 있다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base, task_count=2)
            init_paths = (
                "docs/epics/epic-1/impl/01-fast.md",
                "docs/epics/epic-1/impl/02-fast.md",
            )
            first = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=init_paths,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            from harness.prev_tasks import append

            append("01-fast", "other chain summary", cwd=primary, chain_id="chain-other")
            state_path = worktree / ".dcness-work" / "story-run.json"
            marked = subprocess.run(
                [
                    str(ROOT / "scripts" / "dcness-story-runner"), "mark",
                    "--state", str(state_path), "--task", "1", "--status", "completed",
                    "--commit", _run_git(worktree, "rev-parse", "HEAD").stdout.strip(),
                    "--summary", "own task1 done",
                ],
                cwd=worktree, capture_output=True, text=True,
            )
            self.assertEqual(marked.returncode, 0, marked.stderr)

            fallback = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                run_id=_announced_run_id(first),
                provider="claude",
            )

            self.assertEqual(fallback.returncode, 75, fallback.stderr)
            self.assertIn("[PREVIOUS_TASKS]\n- docs/epics/epic-1/impl/01-fast: own task1 done", fallback.stderr)
            self.assertNotIn("other chain summary", fallback.stderr)
            # 요약 기록은 메인의 mark 가 맡는다. worker 에게 기록 명령을 넘기지 않는다.
            self.assertNotIn("prev-tasks-append", fallback.stderr)

    def test_open_step_refuses_other_chain_state_before_touching_summaries(self) -> None:
        """열린 build-worker step 에 다른 chain state 를 넘기면 시작 전에 멈추고, 같은 state 면 이어 쓴다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            from harness.prev_tasks import append, read

            first = self._launch(primary=primary, project=worktree, base=base, provider="claude")
            self.assertEqual(first.returncode, 75, first.stderr)
            rid = _announced_run_id(first)
            own_state = json.loads(
                (worktree / ".dcness-work" / "story-run.json").read_text(encoding="utf-8")
            )
            append("00-prev", "own summary", cwd=primary, chain_id=own_state["chain_id"])

            other_path = worktree / ".dcness-work" / "other-run.json"
            other_state = {**own_state, "chain_id": "chain-other"}
            other_path.write_text(json.dumps(other_state), encoding="utf-8")
            append("00-prev", "other summary", cwd=primary, chain_id="chain-other")

            refused = self._launch(
                primary=primary, project=worktree, base=base, provider="claude",
                run_id=rid, init_paths=(), chain_state=".dcness-work/other-run.json",
            )

            self.assertEqual(refused.returncode, 2, refused.stderr)
            self.assertIn("chain state", refused.stderr)
            self.assertNotIn("FALLBACK_TO_CLAUDE_MAIN", refused.stderr)
            self.assertEqual(read(cwd=primary, chain_id=own_state["chain_id"]), "- 00-prev: own summary")
            self.assertEqual(read(cwd=primary, chain_id="chain-other"), "- 00-prev: other summary")
            self.assertEqual(json.loads(other_path.read_text(encoding="utf-8")), other_state)

            resumed = self._launch(
                primary=primary, project=worktree, base=base, provider="claude",
                run_id=rid, init_paths=(),
            )
            self.assertEqual(resumed.returncode, 75, resumed.stderr)
            self.assertEqual(_announced_run_id(resumed), rid)
            run_dir = (
                primary / ".claude" / "harness-state" / ".sessions" / "sid-fast-launch" / "runs" / rid
            )
            events = [
                json.loads(line)
                for line in (run_dir / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual([e["event"] for e in events].count("step_started"), 1)

    def test_direct_impl_does_not_receive_loop_previous_tasks(self) -> None:
        """독립 /impl 은 같은 저장소의 /impl-loop 요약이나 호출자 env 의 chain 을 받지 않는다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            from harness.prev_tasks import append

            append("01-fast", "loop summary", cwd=primary, chain_id="chain-loop")
            legacy = primary / ".claude" / "loop-insights" / ".prev-tasks.md"
            legacy.write_text("- 00-legacy: unknown chain\n", encoding="utf-8")

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                direct_run=True,
                extra_env={"DCNESS_CHAIN_ID": "chain-loop"},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            prompt = self.prompt_capture.read_text(encoding="utf-8")
            self.assertNotIn("[PREVIOUS_TASKS]", prompt)
            self.assertNotIn("loop summary", prompt)

    def test_background_claude_session_id_bootstraps_first_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                use_claude_session_env=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-fast-launch"
                / "runs"
            )
            run_dirs = list(run_root.glob("run-*"))
            self.assertEqual(len(run_dirs), 1)
            events = [
                json.loads(line)["event"]
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                events,
                ["run_started", "step_started", "step_completed"],
            )

    def test_completed_current_run_is_idempotent_without_second_provider_fork(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            first = self._launch(primary=primary, project=worktree, base=base)
            self.assertEqual(first.returncode, 0, first.stderr)
            second = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                run_id=_announced_run_id(first),
            )

            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("ALREADY_COMPLETED", second.stderr)
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "1")
            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-fast-launch"
                / "runs"
            )
            run_dirs = list(run_root.glob("run-*"))
            self.assertEqual(len(run_dirs), 1)
            events = [
                json.loads(line)["event"]
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                events,
                ["run_started", "step_started", "step_completed"],
            )

    def test_main_branch_rejection_happens_before_run_or_story_state_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, _ = self._fixture(base)

            result = self._launch(primary=primary, project=primary, base=base)

            self.assertEqual(result.returncode, 2)
            self.assertIn("refusing default branch", result.stderr)
            self.assertFalse((primary / ".dcness-work" / "story-run.json").exists())
            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-fast-launch"
                / "runs"
            )
            self.assertFalse(run_root.exists())

    def test_second_task_reuses_state_but_gets_one_new_run_and_step(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base, task_count=2)
            init_paths = (
                "docs/epics/epic-1/impl/01-fast.md",
                "docs/epics/epic-1/impl/02-fast.md",
            )

            first = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=init_paths,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            state_path = worktree / ".dcness-work" / "story-run.json"
            head = _run_git(worktree, "rev-parse", "HEAD").stdout.strip()
            marked = subprocess.run(
                [
                    str(ROOT / "scripts" / "dcness-story-runner"),
                    "mark",
                    "--state",
                    str(state_path),
                    "--task",
                    "1",
                    "--status",
                    "completed",
                    "--commit",
                    head,
                ],
                cwd=worktree,
                capture_output=True,
                text=True,
            )
            self.assertEqual(marked.returncode, 0, marked.stderr)

            second = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                run_id=_announced_run_id(first),
            )
            self.assertEqual(second.returncode, 0, second.stderr)

            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-fast-launch"
                / "runs"
            )
            run_dirs = sorted(run_root.glob("run-*"))
            self.assertEqual(len(run_dirs), 2)
            event_sets = [
                [
                    json.loads(line)
                    for line in (run_dir / "ledger.jsonl")
                    .read_text(encoding="utf-8")
                    .splitlines()
                ]
                for run_dir in run_dirs
            ]
            ledgers = [
                [event["event"] for event in events]
                for events in event_sets
            ]
            self.assertCountEqual(
                ledgers,
                [
                    [
                        "run_started",
                        "step_started",
                        "step_completed",
                        "run_finished",
                    ],
                    ["run_started", "step_started", "step_completed"],
                ],
            )
            run_started = [
                events[0]
                for events in event_sets
                if events and events[0]["event"] == "run_started"
            ]
            self.assertCountEqual(
                [
                    event.get("acceptance_required", False)
                    for event in run_started
                ],
                [False, True],
            )

    def test_story_boundary_seal_and_final_convergence_use_chain_state(self) -> None:
        """#1315 — story 경계 봉인 뒤 다음 story 를, 전체 완료 뒤 수렴 step 을 chain 이 연다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base, task_count=2, stories=("1", "2"))
            state_path = worktree / ".dcness-work" / "story-run.json"
            runner = str(ROOT / "scripts" / "dcness-story-runner")

            def story_runner(*args: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [runner, *args, "--state", str(state_path)],
                    cwd=worktree,
                    capture_output=True,
                    text=True,
                )

            def mark_completed(task_id: str) -> None:
                head = _run_git(worktree, "rev-parse", "HEAD").stdout.strip()
                marked = story_runner(
                    "mark", "--task", task_id, "--status", "completed", "--commit", head
                )
                self.assertEqual(marked.returncode, 0, marked.stderr)

            first = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(
                    "docs/epics/epic-1/impl/01-fast.md",
                    "docs/epics/epic-1/impl/02-fast.md",
                ),
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            mark_completed("1")

            unsealed = self._launch(
                primary=primary, project=worktree, base=base, init_paths=()
            )
            self.assertNotEqual(unsealed.returncode, 0)
            self.assertIn("action=story-pr", unsealed.stderr)
            self.assertIn("seal-story", unsealed.stderr)

            sealed = story_runner("seal-story")
            self.assertEqual(sealed.returncode, 0, sealed.stderr)
            _run_git(worktree, "checkout", "-q", "-b", "fix/issue1190_story2")

            early = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                mode="JOURNEY_CONVERGENCE",
            )
            self.assertNotEqual(early.returncode, 0)
            self.assertIn("JOURNEY_CONVERGENCE requires every chain task completed", early.stderr)

            second = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                run_id=_announced_run_id(first),
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            last_rid = _announced_run_id(second)
            mark_completed("2")

            convergence = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                mode="JOURNEY_CONVERGENCE",
                provider_conclusion="IMPLEMENTATION_ESCALATE",
                run_id=last_rid,
            )
            self.assertEqual(convergence.returncode, 76, convergence.stderr)

            # 같은 run 의 수렴 재실행은 run 을 닫지 않고 --rework 로 새 step 을 연다.
            relaunch = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                mode="JOURNEY_CONVERGENCE",
                run_id=last_rid,
            )
            self.assertEqual(relaunch.returncode, 76, relaunch.stderr)
            self.assertIn("--rework --resume-provider", relaunch.stderr)
            self.assertNotIn("dcness-helper end-run", relaunch.stderr)

            # 기존 수렴 run 을 이어 쓸 수 없는 세션에서는 새 run 을 만들지 않고 멈춘다.
            other_session = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                mode="JOURNEY_CONVERGENCE",
                rework_provider="claude-headless",
                session_id="sid-other-session",
            )
            self.assertEqual(other_session.returncode, 2, other_session.stderr)
            self.assertIn("no new run was created", other_session.stderr)
            other_runs = (
                primary / ".claude" / "harness-state" / ".sessions"
                / "sid-other-session" / "runs"
            )
            self.assertEqual(list(other_runs.glob("run-*")), [])

            resumed = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                mode="JOURNEY_CONVERGENCE",
                rework_provider="claude-headless",
                run_id=last_rid,
            )
            self.assertEqual(resumed.returncode, 0, resumed.stderr)

            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-fast-launch"
                / "runs"
            )
            ledgers = {}
            for run_dir in run_root.glob("run-*"):
                events = [
                    json.loads(line)
                    for line in (run_dir / "ledger.jsonl")
                    .read_text(encoding="utf-8")
                    .splitlines()
                ]
                ledgers[Path(events[0]["design_doc"]).name] = events
            self.assertEqual(sorted(ledgers), ["01-fast.md", "02-fast.md"])
            final_steps = [
                (event["agent"], event.get("mode") or "")
                for event in ledgers["02-fast.md"]
                if event["event"] == "step_started"
            ]
            self.assertEqual(
                final_steps,
                [
                    ("build-worker", ""),
                    ("build-worker", "JOURNEY_CONVERGENCE"),
                    ("build-worker", "JOURNEY_CONVERGENCE"),
                ],
            )
            # 수렴 step 은 쓰기 범위 계산에 쓸 chain state 경로를 함께 기록한다.
            convergence_states = {
                event.get("chain_state")
                for event in ledgers["02-fast.md"]
                if event["event"] == "step_started"
                and event.get("mode") == "JOURNEY_CONVERGENCE"
            }
            self.assertEqual(convergence_states, {str(state_path.resolve())})

    def test_validator_fail_rework_reopens_build_worker_in_last_task_run(self) -> None:
        """#1319 — 모든 task 완료 뒤 validator FAIL 수정 build-worker 를 같은 run 에 연다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            state_path = worktree / ".dcness-work" / "story-run.json"
            helper = str(ROOT / "scripts" / "dcness-helper")

            first = self._launch(primary=primary, project=worktree, base=base)
            self.assertEqual(first.returncode, 0, first.stderr)

            # 아직 task 가 남은 chain 에서는 rework 가 task loop 를 대신하지 않는다.
            early = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                rework_provider="claude-headless",
            )
            self.assertNotEqual(early.returncode, 0, early.stderr)
            self.assertIn("--rework requires every chain task completed", early.stderr)

            head = _run_git(worktree, "rev-parse", "HEAD").stdout.strip()
            marked = subprocess.run(
                [
                    str(ROOT / "scripts" / "dcness-story-runner"),
                    "mark", "--task", "1", "--status", "completed",
                    "--commit", head, "--state", str(state_path),
                ],
                cwd=worktree,
                capture_output=True,
                text=True,
            )
            self.assertEqual(marked.returncode, 0, marked.stderr)

            run_root = (
                primary / ".claude" / "harness-state" / ".sessions"
                / "sid-fast-launch" / "runs"
            )
            (run_dir,) = list(run_root.glob("run-*"))
            env = {
                **os.environ,
                "DCNESS_FORCE_ENABLE": "1",
                "DCNESS_SESSION_ID": "sid-fast-launch",
                "DCNESS_RUN_ID": run_dir.name,
            }
            began = subprocess.run(
                [helper, "begin-step", "impl-validator"],
                cwd=worktree, capture_output=True, text=True, env=env,
            )
            self.assertEqual(began.returncode, 0, began.stderr)
            prose = base / "validator.md"
            prose.write_text('MUST FIX: src/a.kt\n\n결론: FAIL\nMUST FIX: 1\n', encoding="utf-8")
            ended = subprocess.run(
                [helper, "end-step", "impl-validator", "--prose-file", str(prose)],
                cwd=worktree, capture_output=True, text=True, env=env,
            )
            self.assertEqual(ended.returncode, 0, ended.stderr)

            # 이어 쓸 run 이 없는 세션에서는 새 run 을 만들지 않고 멈춘다.
            other_session = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                rework_provider="claude-headless",
                session_id="sid-other-session",
            )
            self.assertEqual(other_session.returncode, 2, other_session.stderr)
            self.assertIn("no new run was created", other_session.stderr)
            other_runs = run_root.parent.parent / "sid-other-session" / "runs"
            self.assertEqual(list(other_runs.glob("run-*")), [])

            # 명시값 없는 rework 는 run 을 추측하지 않고 후보 사실을 보여 주며 멈춘다.
            unnamed = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                rework_provider="claude-headless",
            )
            self.assertEqual(unnamed.returncode, 2, unnamed.stderr)
            self.assertIn("DCNESS_RUN_ID=<rid>", unnamed.stderr)
            self.assertIn(f"run_id={run_dir.name}", unnamed.stderr)

            # 세션도 정할 수 없으면 worker 를 띄우지 않고 후보 사실만 보여 준다.
            no_session = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                rework_provider="claude-headless",
                session_id="",
            )
            self.assertEqual(no_session.returncode, 2, no_session.stderr)
            self.assertIn("No worker was started", no_session.stderr)
            self.assertIn(f"run_id={run_dir.name}", no_session.stderr)
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "1")

            rework = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                rework_provider="claude-headless",
                run_id=_announced_run_id(first),
            )
            self.assertEqual(rework.returncode, 0, rework.stderr)
            self.assertEqual(list(run_root.glob("run-*")), [run_dir])
            events = [
                json.loads(line)
                for line in (run_dir / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(
                [
                    (event["agent"], event.get("mode") or "")
                    for event in events
                    if event["event"] == "step_started"
                ],
                [
                    ("build-worker", ""),
                    ("impl-validator", ""),
                    ("build-worker", ""),
                ],
            )

    def _first_convergence_in_new_session(
        self, *, deferred: tuple[str, ...]
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """세션 A 에서 task 완료(+ 검수 분리 기록) 뒤 세션 B 에서 첫 수렴을 시작한다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            state_path = worktree / ".dcness-work" / "story-run.json"
            helper = str(ROOT / "scripts" / "dcness-helper")
            sessions = primary / ".claude" / "harness-state" / ".sessions"

            first = self._launch(primary=primary, project=worktree, base=base)
            self.assertEqual(first.returncode, 0, first.stderr)
            head = _run_git(worktree, "rev-parse", "HEAD").stdout.strip()
            marked = subprocess.run(
                [
                    str(ROOT / "scripts" / "dcness-story-runner"),
                    "mark", "--task", "1", "--status", "completed",
                    "--commit", head, "--state", str(state_path),
                ],
                cwd=worktree, capture_output=True, text=True,
            )
            self.assertEqual(marked.returncode, 0, marked.stderr)

            def helper_env(sid: str, rid: str) -> dict[str, str]:
                return {
                    **os.environ,
                    "DCNESS_FORCE_ENABLE": "1",
                    "DCNESS_SESSION_ID": sid,
                    "DCNESS_RUN_ID": rid,
                }

            (run_a,) = list((sessions / "sid-fast-launch" / "runs").glob("run-*"))
            if deferred:
                recorded = subprocess.run(
                    [helper, "journey-deferred", "record",
                     *[arg for journey in deferred for arg in ("--journey-id", journey)]],
                    cwd=worktree, capture_output=True, text=True,
                    env=helper_env("sid-fast-launch", run_a.name),
                )
                self.assertEqual(recorded.returncode, 0, recorded.stderr)

            convergence = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                init_paths=(),
                mode="JOURNEY_CONVERGENCE",
                session_id="sid-next-session",
            )
            runs_b = list((sessions / "sid-next-session" / "runs").glob("run-*"))
            if convergence.returncode != 0 or len(runs_b) != 1:
                return convergence, []
            listed = subprocess.run(
                [helper, "journey-deferred", "list"],
                cwd=worktree, capture_output=True, text=True,
                env=helper_env("sid-next-session", runs_b[0].name),
            )
            self.assertEqual(listed.returncode, 0, listed.stderr)
            return convergence, json.loads(listed.stdout)

    def test_first_convergence_in_new_session_keeps_journey_deferred(self) -> None:
        """#1320 — 세션이 바뀐 뒤 첫 수렴의 새 run 이 이전 run 의 검수 분리를 이어받는다."""
        convergence, deferred = self._first_convergence_in_new_session(
            deferred=("checkout", "refund")
        )

        self.assertEqual(convergence.returncode, 0, convergence.stderr)
        self.assertEqual(deferred, ["checkout", "refund"])
        self.assertIn("journey_deferred carried over", convergence.stderr)

    def test_first_convergence_in_new_session_without_deferral_still_resumes(
        self,
    ) -> None:
        convergence, deferred = self._first_convergence_in_new_session(deferred=())

        self.assertEqual(convergence.returncode, 0, convergence.stderr)
        self.assertEqual(deferred, [])
        self.assertNotIn("journey_deferred carried over", convergence.stderr)

    def test_reused_direct_impl_run_gets_story_acceptance_requirement(self) -> None:
        """#1240 — /impl 로 먼저 연 같은 task 의 run 을 chain 이 이어 쓰면 검수 표시도 맞춘다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            env = os.environ.copy()
            env.update({"DCNESS_FORCE_ENABLE": "1", "DCNESS_SESSION_ID": "sid-fast-launch"})
            direct = subprocess.run(
                [
                    str(ROOT / "scripts" / "dcness-helper"),
                    "begin-run",
                    "impl",
                    "--design-doc",
                    "docs/epics/epic-1/impl/01-fast.md",
                ],
                cwd=worktree,
                capture_output=True,
                env=env,
                text=True,
            )
            self.assertEqual(direct.returncode, 0, direct.stderr)

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                run_id=direct.stdout.strip(),
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            session = primary / ".claude" / "harness-state" / ".sessions" / "sid-fast-launch"
            run_dirs = list((session / "runs").glob("run-*"))
            self.assertEqual(len(run_dirs), 1, "chain must reuse the direct run")
            events = [
                json.loads(line)
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertNotIn("acceptance_required", events[0])
            marked = [e for e in events if e["event"] == "acceptance_required_marked"]
            self.assertEqual(len(marked), 1, [e["event"] for e in events])
            self.assertLess(
                [e["event"] for e in events].index("acceptance_required_marked"),
                [e["event"] for e in events].index("step_started"),
            )
            from harness.session_state import read_live

            live = read_live("sid-fast-launch", base_dir=primary / ".claude" / "harness-state")
            slot = live["active_runs"][run_dirs[0].name]
            self.assertIs(slot["acceptance_required"], True)

    def test_missing_canonical_phase_prose_recovers_without_duplicate_step(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                omit_phase_first_attempt=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "2")
            self.assertIn("category=phase_evidence", result.stderr)
            self.assertTrue((worktree / "src" / "phase-recovery.txt").is_file())

            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-fast-launch"
                / "runs"
            )
            run_dirs = list(run_root.glob("run-*"))
            self.assertEqual(len(run_dirs), 1)
            events = [
                json.loads(line)["event"]
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                events,
                ["run_started", "step_started", "step_completed"],
            )
            for phase in ("build-test.md", "build-impl.md", "build-validate.md"):
                self.assertTrue((run_dirs[0] / phase).is_file())

    def test_spec_gap_rerun_guidance_reruns_task_without_touching_other_session(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            state_base = primary / ".claude" / "harness-state"
            previous_sid = "sid-previous-session"
            previous_rid = "run-0ff1ce00"

            gap = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                provider_conclusion="SPEC_GAP_FOUND",
            )
            self.assertEqual(gap.returncode, 76, gap.stderr)
            relaunch = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                provider_conclusion="SPEC_GAP_FOUND",
                run_id=_announced_run_id(gap),
            )
            self.assertEqual(relaunch.returncode, 76, relaunch.stderr)
            self.assertIn("dcness-helper end-run", relaunch.stderr)
            guidance = re.search(
                r"close this run with: (.+?) and call the chain again", relaunch.stderr
            )
            self.assertIsNotNone(guidance, relaunch.stderr)
            close_command = guidance.group(1)

            # 같은 작업 디렉토리에서 끊긴 이전 세션의 열린 run.
            session_state.transition(
                previous_sid,
                "run_started",
                run_id=previous_rid,
                entry_point="impl",
                base_dir=state_base,
            )
            run_root = state_base / ".sessions" / "sid-fast-launch" / "runs"
            first_runs = {path.name for path in run_root.glob("run-*")}
            self.assertEqual(len(first_runs), 1)
            first_rid = next(iter(first_runs))

            self.assertIn("DCNESS_SESSION_ID=sid-fast-launch", close_command)
            self.assertIn(f"DCNESS_RUN_ID={first_rid}", close_command)

            # 안내 문구의 명령을 그대로, 대상 프로젝트가 아닌 디렉토리에서 실행한다.
            env = os.environ.copy()
            env["DCNESS_FORCE_ENABLE"] = "1"
            for key in ("DCNESS_SESSION_ID", "DCNESS_RUN_ID"):
                env.pop(key, None)
            # chain 의 begin-run 과 같은 부모 프로세스에서 end-run 을 부른다. 실제 세션은
            # chain 호출마다 셸 프로세스가 새로 뜨므로 이전 호출의 현재 run 매핑을 읽지 않는다.
            end_run = subprocess.run(
                ["bash", "-c", close_command + '; status=$?; exit "$status"'],
                cwd=base,
                capture_output=True,
                env=env,
                text=True,
                timeout=30,
            )
            self.assertEqual(end_run.returncode, 0, end_run.stderr)
            self.assertNotIn(previous_rid, end_run.stdout + end_run.stderr)
            current = session_state.read_live("sid-fast-launch", base_dir=state_base)
            self.assertTrue(current["active_runs"][first_rid]["completed_at"])
            previous = session_state.read_live(previous_sid, base_dir=state_base)
            self.assertIsNone(previous["active_runs"][previous_rid].get("completed_at"))
            self.assertIsNone(previous["active_runs"][previous_rid].get("finalized_at"))

            # 닫힌 run 을 명시해도 이어 쓰지 않고 새 run 을 연다 (#1397).
            rerun = self._launch(
                primary=primary, project=worktree, base=base, run_id=first_rid
            )

            self.assertEqual(rerun.returncode, 0, rerun.stderr)
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "2")
            rerun_runs = {path.name for path in run_root.glob("run-*")} - first_runs
            self.assertEqual(len(rerun_runs), 1)
            events = [
                json.loads(line)["event"]
                for line in (run_root / next(iter(rerun_runs)) / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(events, ["run_started", "step_started", "step_completed"])

    def test_preflight_escalation_records_terminal_prose_without_phase_retry(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                provider_conclusion="IMPLEMENTATION_ESCALATE",
            )

            # The escalation is a terminal receipt, not a completed
            # implementation: the chain must not report it as one (issue #1217).
            self.assertEqual(result.returncode, 76, result.stderr)
            self.assertIn("IMPLEMENTATION_NOT_COMPLETED", result.stderr)
            self.assertIn("IMPLEMENTATION_ESCALATE", result.stderr)
            self.assertNotIn("IMPLEMENTATION_COMPLETED", result.stderr)
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "1")
            self.assertNotIn("category=phase_evidence", result.stderr)

            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-fast-launch"
                / "runs"
            )
            run_dirs = list(run_root.glob("run-*"))
            self.assertEqual(len(run_dirs), 1)
            events = [
                json.loads(line)
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                [event["event"] for event in events],
                ["run_started", "step_started", "step_completed"],
            )
            terminal_prose = Path(events[-1]["prose_file"]).read_text(
                encoding="utf-8"
            )
            self.assertIn("IMPLEMENTATION_ESCALATE", terminal_prose)
            for phase in ("build-test.md", "build-impl.md", "build-validate.md"):
                self.assertFalse((run_dirs[0] / phase).exists())

            # 같은 run 재실행은 provider 를 다시 fork 하지 않는 no-op 이지만, 이미 있는
            # receipt 가 non-PASS 이므로 성공 종료 코드로 뒤집히면 안 된다 (issue #1217).
            relaunch = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                provider_conclusion="IMPLEMENTATION_ESCALATE",
                run_id=_announced_run_id(result),
            )

            self.assertEqual(relaunch.returncode, 76, relaunch.stderr)
            self.assertIn("IMPLEMENTATION_NOT_COMPLETED", relaunch.stderr)
            self.assertIn("IMPLEMENTATION_ESCALATE", relaunch.stderr)
            self.assertNotIn("IMPLEMENTATION_COMPLETED", relaunch.stderr)
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "1")


if __name__ == "__main__":
    unittest.main()
