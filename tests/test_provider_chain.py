"""Tests for implementation provider chain and Claude headless wrappers."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from harness import ledger
from harness.prev_tasks import append as append_previous_task
from harness.ledger import candidate_identity
from harness.session_state import transition
from tests.claude_stream_stub import write_claude_text_stub


ROOT = Path(__file__).resolve().parents[1]
CLAUDE_VALIDATOR = ROOT / "scripts" / "dcness-claude-validator"
CODEX_VALIDATOR = ROOT / "scripts" / "dcness-codex-validator"
CLAUDE_WORKER = ROOT / "scripts" / "dcness-claude-worker"
CODEX_WORKER = ROOT / "scripts" / "dcness-codex-worker"
CHAIN = ROOT / "scripts" / "dcness-implementation-chain"


def _write_executable(path: Path, text: str) -> None:
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    path.chmod(0o755)


def _write_helper(path: Path, helper_args: Path, prose_capture: Path) -> None:
    _write_executable(
        path,
        """\
        #!/bin/sh
        [ "$1" = "begin-step" ] && exit 0
        printf '%s\\n' "$*" > "$HELPER_ARGS"
        while [ "$#" -gt 0 ]; do
          case "$1" in
            --prose-file)
              cp "$2" "$PROSE_CAPTURE"
              exit 0
              ;;
          esac
          shift
        done
        exit 1
        """,
    )
    os.environ["HELPER_ARGS"] = str(helper_args)
    os.environ["PROSE_CAPTURE"] = str(prose_capture)


def _write_failing_helper(path: Path) -> None:
    _write_executable(
        path,
        """\
        #!/bin/sh
        printf '%s\\n' "$*" > "$HELPER_ARGS"
        exit 1
        """,
    )


class ClaudeHeadlessWrapperTests(unittest.TestCase):
    def _degraded_base_env(self, bin_dir: Path, helper_args: Path) -> dict[str, str]:
        env = os.environ.copy()
        env.pop("DCNESS_RUN_ID", None)
        env.pop("DCNESS_SESSION_ID", None)
        env.update(
            {
                "HELPER_ARGS": str(helper_args),
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
            }
        )
        return env

    def test_worker_context_resolution_ignores_python_stderr_on_success(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement with noisy Python stderr.\n", encoding="utf-8")
            env_capture = tmp / "claude-env.txt"
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "python3",
                """\
                #!/bin/sh
                if [ "${1:-}" = "-c" ]; then
                  printf 'RuntimeWarning: noisy Python startup\\n' >&2
                fi
                exec "$REAL_PYTHON" "$@"
                """,
            )
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                cat >/dev/null
                {
                  printf 'DCNESS_SESSION_ID=%s\\n' "${DCNESS_SESSION_ID-}"
                  printf 'DCNESS_RUN_ID=%s\\n' "${DCNESS_RUN_ID-}"
                } > "$ENV_CAPTURE"
                printf 'Claude worker noisy Python prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )

            sid = "sid-python-warning"
            rid = "run-1a2b3c4d"
            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "ENV_CAPTURE": str(env_capture),
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                    "REAL_PYTHON": sys.executable,
                }
            )

            result = subprocess.run(
                [
                    str(CLAUDE_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RuntimeWarning: noisy Python startup", result.stderr)
            self.assertNotIn("sid/rid unresolved", result.stderr)
            captured = env_capture.read_text(encoding="utf-8")
            self.assertIn(f"DCNESS_SESSION_ID={sid}\n", captured)
            self.assertIn(f"DCNESS_RUN_ID={rid}\n", captured)
            logs = list(
                (
                    project
                    / ".claude"
                    / "harness-state"
                    / ".sessions"
                    / sid
                    / "runs"
                    / rid
                    / "headless-logs"
                ).glob("claude-headless-build-worker-*.log")
            )
            self.assertEqual(len(logs), 1)
            self.assertFalse(
                (project / ".dcness-work" / "headless-logs" / "unattributed").exists()
            )

    def test_claude_worker_degraded_context_runs_provider(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement without run context.\n", encoding="utf-8")
            provider_called = tmp / "claude-called.txt"
            env_capture = tmp / "claude-env.txt"
            helper_args = tmp / "helper-args.txt"
            helper = tmp / "dcness-helper"
            _write_failing_helper(helper)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                printf called > "$PROVIDER_CALLED"
                cat >/dev/null
                {
                  printf 'DCNESS_SESSION_ID=%s\\n' "${DCNESS_SESSION_ID-}"
                  printf 'DCNESS_RUN_ID=%s\\n' "${DCNESS_RUN_ID-}"
                } > "$ENV_CAPTURE"
                printf 'Claude worker degraded prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )

            env = self._degraded_base_env(bin_dir, helper_args)
            env.update(
                {
                    "ENV_CAPTURE": str(env_capture),
                    "PROVIDER_CALLED": str(provider_called),
                }
            )

            result = subprocess.run(
                [
                    str(CLAUDE_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(provider_called.exists())
            self.assertIn("sid/rid unresolved", result.stderr)
            self.assertIn("degraded", result.stderr)
            captured = env_capture.read_text(encoding="utf-8")
            self.assertIn("DCNESS_SESSION_ID=\n", captured)
            self.assertIn("DCNESS_RUN_ID=\n", captured)
            self.assertTrue(helper_args.exists())
            logs = list(
                (
                    project / ".dcness-work" / "headless-logs" / "unattributed"
                ).glob("claude-headless-build-worker-*.log")
            )
            self.assertEqual(len(logs), 1)
            raw_log = logs[0].read_text(encoding="utf-8")
            self.assertIn("UNATTRIBUTED", raw_log)
            self.assertRegex(
                raw_log,
                r"PROCESS_FORK: pid=[1-9][0-9]* started_at=.+\+00:00",
            )
            self.assertIn("Claude worker degraded prose", raw_log)

    def test_codex_worker_degraded_context_runs_provider(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement without run context.\n", encoding="utf-8")
            provider_called = tmp / "codex-called.txt"
            env_capture = tmp / "codex-env.txt"
            prompt_capture = tmp / "codex-prompt.md"
            helper_args = tmp / "helper-args.txt"
            helper = tmp / "dcness-helper"
            _write_failing_helper(helper)
            append_previous_task("01-foundation", "foundation ready", cwd=project, chain_id="chain-own")
            append_previous_task("01-foundation", "other worktree chain", cwd=project, chain_id="chain-other")
            legacy = project / ".claude" / "loop-insights" / ".prev-tasks.md"
            legacy.write_text("- 00-legacy: unknown chain\n", encoding="utf-8")
            subprocess.run(["git", "add", ".claude/loop-insights"], cwd=project, check=True)
            subprocess.run(
                [
                    "git", "-c", "user.name=dcNess Test", "-c",
                    "user.email=dcness-test@example.invalid", "commit", "-qm", "fixture",
                ],
                cwd=project,
                check=True,
            )

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                out=""
                while [ "$#" -gt 0 ]; do
                  if [ "$1" = "--output-last-message" ]; then
                    out="$2"
                    shift 2
                    continue
                  fi
                  shift
                done
                printf called > "$PROVIDER_CALLED"
                cat > "$PROMPT_CAPTURE"
                {
                  printf 'DCNESS_SESSION_ID=%s\\n' "${DCNESS_SESSION_ID-}"
                  printf 'DCNESS_RUN_ID=%s\\n' "${DCNESS_RUN_ID-}"
                } > "$ENV_CAPTURE"
                printf 'Codex worker degraded prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                """,
            )

            env = self._degraded_base_env(bin_dir, helper_args)
            env.update(
                {
                    "DCNESS_CHAIN_ID": "chain-own",
                    "ENV_CAPTURE": str(env_capture),
                    "PROMPT_CAPTURE": str(prompt_capture),
                    "PROVIDER_CALLED": str(provider_called),
                }
            )

            result = subprocess.run(
                [
                    str(CODEX_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(provider_called.exists())
            self.assertIn("sid/rid unresolved", result.stderr)
            self.assertIn("degraded", result.stderr)
            captured = env_capture.read_text(encoding="utf-8")
            self.assertIn("DCNESS_SESSION_ID=\n", captured)
            self.assertIn("DCNESS_RUN_ID=\n", captured)
            prompt = prompt_capture.read_text(encoding="utf-8")
            self.assertIn(f"project/worktree root: {project}", prompt)
            self.assertIn("[PREVIOUS_TASKS]\n- 01-foundation: foundation ready", prompt)
            self.assertNotIn("other worktree chain", prompt)
            self.assertNotIn("00-legacy", prompt)
            self.assertTrue(helper_args.exists())
            logs = list(
                (
                    project / ".dcness-work" / "headless-logs" / "unattributed"
                ).glob("codex-headless-build-worker-*.log")
            )
            self.assertEqual(len(logs), 1)
            raw_log = logs[0].read_text(encoding="utf-8")
            self.assertIn("UNATTRIBUTED", raw_log)
            self.assertRegex(
                raw_log,
                r"PROCESS_FORK: pid=[1-9][0-9]* started_at=.+\+00:00",
            )
            self.assertIn("Codex worker degraded prose", raw_log)

    def test_claude_validator_degraded_context_runs_provider(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Validate without run context.\n", encoding="utf-8")
            provider_called = tmp / "claude-validator-called.txt"
            helper_args = tmp / "helper-args.txt"
            helper = tmp / "dcness-helper"
            _write_failing_helper(helper)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                printf called > "$PROVIDER_CALLED"
                cat >/dev/null
                printf 'Claude validator degraded prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )

            env = self._degraded_base_env(bin_dir, helper_args)
            env["PROVIDER_CALLED"] = str(provider_called)
            env["CLAUDE_CODE_SESSION_ID"] = "sid-degraded-main"

            result = subprocess.run(
                [
                    str(CLAUDE_VALIDATOR),
                    "impl-validator",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(provider_called.exists())
            self.assertIn("sid/rid unresolved", result.stderr)
            self.assertTrue(helper_args.exists())
            logs = list(
                (
                    project / ".dcness-work" / "headless-logs" / "unattributed"
                ).glob("claude-headless-impl-validator-*.log")
            )
            self.assertEqual(len(logs), 1)
            raw_log = logs[0].read_text(encoding="utf-8")
            self.assertIn("UNATTRIBUTED", raw_log)
            self.assertIn("Claude validator degraded prose", raw_log)
            self.assertNotIn("Claude validator degraded prose", result.stderr)
            # 미기록 사실과 재실행 명령이 출력 마지막 부분에 보여야 메인이 알아챈다.
            tail = "\n".join(result.stderr.strip().splitlines()[-3:])
            self.assertIn("NOT RECORDED", tail)
            self.assertIn("not close evidence", tail)
            # 세션 id 와 run id 는 같은 출력 줄에서 한 쌍으로 고르게 한다.
            self.assertIn("DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid>", tail)
            self.assertNotIn("sid-degraded-main", tail)

    def test_codex_validator_degraded_context_runs_provider(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Validate without run context.\n", encoding="utf-8")
            provider_called = tmp / "codex-validator-called.txt"
            helper_args = tmp / "helper-args.txt"
            helper = tmp / "dcness-helper"
            _write_failing_helper(helper)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                out=""
                while [ "$#" -gt 0 ]; do
                  if [ "$1" = "--output-last-message" ]; then
                    out="$2"
                    shift 2
                    continue
                  fi
                  shift
                done
                printf called > "$PROVIDER_CALLED"
                cat >/dev/null
                printf 'Codex validator degraded prose\\n\\n결론: FAIL\\nMUST FIX: 1\\n' > "$out"
                """,
            )

            env = self._degraded_base_env(bin_dir, helper_args)
            env["PROVIDER_CALLED"] = str(provider_called)
            env["CLAUDE_CODE_SESSION_ID"] = "sid-degraded-main"

            result = subprocess.run(
                [
                    str(CODEX_VALIDATOR),
                    "impl-validator",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(provider_called.exists())
            self.assertIn("sid/rid unresolved", result.stderr)
            self.assertTrue(helper_args.exists())
            logs = list(
                (
                    project / ".dcness-work" / "headless-logs" / "unattributed"
                ).glob("codex-headless-impl-validator-*.log")
            )
            self.assertEqual(len(logs), 1)
            raw_log = logs[0].read_text(encoding="utf-8")
            self.assertIn("UNATTRIBUTED", raw_log)
            self.assertIn("Codex validator degraded prose", raw_log)
            self.assertIn("Codex validator degraded prose", result.stderr)
            # 미기록 사실과 재실행 명령이 출력 마지막 부분에 보여야 메인이 알아챈다.
            tail = "\n".join(result.stderr.strip().splitlines()[-3:])
            self.assertIn("NOT RECORDED", tail)
            self.assertIn("not close evidence", tail)
            # 세션 id 와 run id 는 같은 출력 줄에서 한 쌍으로 고르게 한다.
            self.assertIn("DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid>", tail)
            self.assertNotIn("sid-degraded-main", tail)

    def _assert_worker_records_boundary_block(
        self,
        *,
        wrapper: Path,
        provider: str,
        binary_name: str,
        binary_script: str,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            sid = "sid-boundary-block"
            rid = "run-0badc0de"
            state_base = project / ".claude" / "harness-state"
            transition(sid, "run_started", run_id=rid, base_dir=state_base, entry_point="impl", lane="lite")
            transition(sid, "step_started", run_id=rid, base_dir=state_base, agent="build-worker", mode=None)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement this task.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_stub = write_claude_text_stub if binary_name == "claude" else _write_executable
            write_stub(bin_dir / binary_name, binary_script)

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(wrapper),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn("changed files outside build-worker boundary", result.stderr)
            self.assertFalse(helper_args.exists())

            events = ledger.read_events(sid, rid, base_dir=state_base)
            blocked_events = [
                event for event in events
                if event.get("event") == "blocked"
                and event.get("category") == "worker_boundary"
            ]
            self.assertEqual(len(blocked_events), 1)
            self.assertEqual(blocked_events[0].get("agent"), "build-worker")
            self.assertIsNone(blocked_events[0].get("mode"))
            self.assertEqual(blocked_events[0].get("provider"), provider)
            self.assertIn("hooks/catastrophic-gate.sh", blocked_events[0].get("reason", ""))
            self.assertTrue(blocked_events[0].get("raw_log", "").endswith(".log"))

            from harness.session_state import read_live

            live = read_live(sid, base_dir=state_base)
            marker = live["active_runs"][rid].get("blocked")
            self.assertIsInstance(marker, dict)
            self.assertEqual(marker.get("category"), "worker_boundary")
            self.assertEqual(marker.get("provider"), provider)

    def test_worker_uses_hook_loading_claude_print_mode_and_records_provider(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement this task.\n", encoding="utf-8")
            args_capture = tmp / "claude-args.txt"
            prompt_capture = tmp / "prompt-capture.md"
            prose_capture = tmp / "prose.md"
            helper_args = tmp / "helper-args.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                printf '%s\\n' "$@" > "$ARGS_CAPTURE"
                cat > "$PROMPT_CAPTURE"
                mkdir -p src
                printf 'print("ok")\\n' > src/generated.py
                printf 'Claude worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)
            append_previous_task("01-foundation", "foundation ready", cwd=project, chain_id="chain-own")
            append_previous_task("01-foundation", "other worktree chain", cwd=project, chain_id="chain-other")
            legacy = project / ".claude" / "loop-insights" / ".prev-tasks.md"
            legacy.write_text("- 00-legacy: unknown chain\n", encoding="utf-8")
            subprocess.run(["git", "add", ".claude/loop-insights"], cwd=project, check=True)
            subprocess.run(
                [
                    "git", "-c", "user.name=dcNess Test", "-c",
                    "user.email=dcness-test@example.invalid", "commit", "-qm", "fixture",
                ],
                cwd=project,
                check=True,
            )

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_CHAIN_ID": "chain-own",
                    "ARGS_CAPTURE": str(args_capture),
                    "DCNESS_RUN_ID": "run-facefeed",
                    "DCNESS_SESSION_ID": "sid-claude-worker",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROMPT_CAPTURE": str(prompt_capture),
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CLAUDE_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            args = args_capture.read_text(encoding="utf-8")
            self.assertIn("-p", args)
            self.assertIn("acceptEdits", args)
            self.assertNotIn("--bare", args)
            self.assertNotIn("--safe-mode", args)
            prompt = prompt_capture.read_text(encoding="utf-8")
            self.assertIn("Claude headless", prompt)
            self.assertIn("hooks and plugins enabled", prompt)
            self.assertIn(f"project/worktree root: {project}", prompt)
            self.assertIn("[PREVIOUS_TASKS]\n- 01-foundation: foundation ready", prompt)
            self.assertNotIn("other worktree chain", prompt)
            self.assertNotIn("00-legacy", prompt)
            self.assertTrue((project / "src" / "generated.py").exists())
            self.assertTrue(
                helper_args.read_text(encoding="utf-8")
                .strip()
                .startswith("end-step build-worker --provider claude-headless "),
            )
            self.assertEqual(
                prose_capture.read_text(encoding="utf-8"),
                'Claude worker prose\n\n결론: PASS\nMUST FIX: 0\n',
            )
            logs = list(
                (
                    project
                    / ".claude"
                    / "harness-state"
                    / ".sessions"
                    / "sid-claude-worker"
                    / "runs"
                    / "run-facefeed"
                    / "headless-logs"
                ).glob("claude-headless-build-worker-*.log")
            )
            self.assertEqual(len(logs), 1)
            self.assertIn("Claude worker prose", logs[0].read_text(encoding="utf-8"))

    def test_active_worker_rechecks_edited_scope_before_provider_start(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            project = Path(td).resolve()
            subprocess.run(["git", "init", "-q", "-b", "feature/demo"], cwd=project, check=True)
            task = project / "docs/epics/demo/impl/task.md"
            task.parent.mkdir(parents=True)
            task.write_text("### 수정 허용\n- src/ok.py\n")
            sid, rid = "sid-resume", "run-c0ffee00"
            state_base = project / ".claude" / "harness-state"
            from unittest.mock import patch
            with patch.object(Path, "cwd", return_value=project):
                transition(sid, "run_started", run_id=rid, base_dir=state_base,
                           entry_point="impl", design_doc=str(task))
            transition(sid, "step_started", run_id=rid, base_dir=state_base,
                       agent="build-worker", mode=None)
            task.write_text("### 수정 허용\n- src/a.py src/b.py\n")
            env = dict(os.environ, DCNESS_RUN_ID=rid, DCNESS_SESSION_ID=sid,
                       PATH=f"{project}:/usr/bin:/bin:/usr/sbin:/sbin")
            chain = ["--provider", "claude-headless"]
            for worker, name, options in (
                (CHAIN, "claude", chain),
                (CHAIN, "claude", [*chain, "--direct-run", "--design-doc", str(task)]),
                (CODEX_WORKER, "codex", []),
                (CLAUDE_WORKER, "claude", []),
            ):
                with self.subTest(worker=worker.name, options=options):
                    stub = project / name
                    stub.write_text("#!/bin/sh\ntouch invoked\nexit 1\n")
                    stub.chmod(0o755)
                    result = subprocess.run(
                        [str(worker), "build-worker", *options, "--prompt-file", str(task),
                         "--project-root", str(project)], env=env,
                        capture_output=True, text=True, timeout=20,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("task.md:2", result.stderr)
                    self.assertFalse((project / "invoked").exists())

    def test_worker_boundary_checks_committed_diff(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=project, check=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=project, check=True)
            (project / "src").mkdir()
            (project / "src" / "base.py").write_text("print('base')\n", encoding="utf-8")
            subprocess.run(["git", "add", "src/base.py"], cwd=project, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=project, check=True)

            sid = "sid-committed-boundary"
            rid = "run-c0ffee00"
            state_base = project / ".claude" / "harness-state"
            transition(sid, "run_started", run_id=rid, base_dir=state_base, entry_point="impl", lane="lite")
            transition(sid, "step_started", run_id=rid, base_dir=state_base, agent="build-worker", mode=None)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement and commit this task.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                cat >/dev/null
                mkdir -p hooks
                printf 'outside boundary\\n' > hooks/catastrophic-gate.sh
                git add hooks/catastrophic-gate.sh
                git commit -q -m "[feature] committed boundary escape"
                printf 'Committed worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CLAUDE_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn("hooks/catastrophic-gate.sh", result.stderr)
            self.assertFalse(helper_args.exists())

    def test_worker_cleans_nested_claude_session_env_but_keeps_dcness_context(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement this task.\n", encoding="utf-8")
            env_capture = tmp / "claude-env.txt"
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                cat >/dev/null
                {
                  printf 'CLAUDE_CODE_SESSION_ID=%s\\n' "${CLAUDE_CODE_SESSION_ID-}"
                  printf 'CLAUDE_CODE_ENTRYPOINT=%s\\n' "${CLAUDE_CODE_ENTRYPOINT-}"
                  printf 'CLAUDECODE=%s\\n' "${CLAUDECODE-}"
                  printf 'CLAUDE_PLUGIN_ROOT=%s\\n' "${CLAUDE_PLUGIN_ROOT-}"
                  printf 'DCNESS_SESSION_ID=%s\\n' "${DCNESS_SESSION_ID-}"
                  printf 'DCNESS_RUN_ID=%s\\n' "${DCNESS_RUN_ID-}"
                } > "$ENV_CAPTURE"
                printf 'Claude worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = os.environ.copy()
            env.update(
                {
                    "CLAUDE_CODE_ENTRYPOINT": "parent-cli",
                    "CLAUDE_CODE_SESSION_ID": "parent-session",
                    "CLAUDE_PLUGIN_ROOT": "/tmp/plugin-root",
                    "CLAUDECODE": "1",
                    "DCNESS_RUN_ID": "run-0badcafe",
                    "DCNESS_SESSION_ID": "sid-claude-worker",
                    "ENV_CAPTURE": str(env_capture),
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CLAUDE_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            captured = env_capture.read_text(encoding="utf-8")
            self.assertIn("CLAUDE_CODE_SESSION_ID=\n", captured)
            self.assertIn("CLAUDE_CODE_ENTRYPOINT=\n", captured)
            self.assertIn("CLAUDECODE=\n", captured)
            self.assertIn("CLAUDE_PLUGIN_ROOT=/tmp/plugin-root\n", captured)
            self.assertIn("DCNESS_SESSION_ID=sid-claude-worker\n", captured)
            self.assertIn("DCNESS_RUN_ID=run-0badcafe\n", captured)

    def test_validator_cleans_nested_claude_session_env_but_keeps_dcness_context(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this task.\n", encoding="utf-8")
            env_capture = tmp / "claude-env.txt"
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                cat >/dev/null
                {
                  printf 'CLAUDE_CODE_SESSION_ID=%s\\n' "${CLAUDE_CODE_SESSION_ID-}"
                  printf 'CLAUDE_CODE_ENTRYPOINT=%s\\n' "${CLAUDE_CODE_ENTRYPOINT-}"
                  printf 'CLAUDECODE=%s\\n' "${CLAUDECODE-}"
                  printf 'DCNESS_SESSION_ID=%s\\n' "${DCNESS_SESSION_ID-}"
                  printf 'DCNESS_RUN_ID=%s\\n' "${DCNESS_RUN_ID-}"
                } > "$ENV_CAPTURE"
                printf 'Claude validator prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = os.environ.copy()
            env.update(
                {
                    "CLAUDE_CODE_ENTRYPOINT": "parent-cli",
                    "CLAUDE_CODE_SESSION_ID": "parent-session",
                    "CLAUDECODE": "1",
                    "DCNESS_RUN_ID": "run-f00dcafe",
                    "DCNESS_SESSION_ID": "sid-claude-validator",
                    "ENV_CAPTURE": str(env_capture),
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CLAUDE_VALIDATOR),
                    "impl-validator",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            captured = env_capture.read_text(encoding="utf-8")
            self.assertIn("CLAUDE_CODE_SESSION_ID=\n", captured)
            self.assertIn("CLAUDE_CODE_ENTRYPOINT=\n", captured)
            self.assertIn("CLAUDECODE=\n", captured)
            self.assertIn("DCNESS_SESSION_ID=sid-claude-validator\n", captured)
            self.assertIn("DCNESS_RUN_ID=run-f00dcafe\n", captured)

    def test_worker_records_headless_validation_blocked_in_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            sid = "sid-validation-blocked"
            rid = "run-00c0ffee"
            state_base = project / ".claude" / "harness-state"
            transition(sid, "run_started", run_id=rid, base_dir=state_base, entry_point="impl", lane="lite")
            transition(sid, "step_started", run_id=rid, base_dir=state_base, agent="build-worker", mode=None)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement and validate this task.\n", encoding="utf-8")

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                cat >/dev/null
                printf '검증 명령을 권한 때문에 실행하지 못했습니다.\\n\\n결론: VALIDATION_BLOCKED\\nMUST FIX: 0\\n'
                """,
            )

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                }
            )

            result = subprocess.run(
                [
                    str(CLAUDE_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(ROOT / "scripts" / "dcness-helper"),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            events = ledger.read_events(sid, rid, base_dir=state_base)
            blocked_events = [
                event for event in events
                if event.get("event") == "blocked"
                and event.get("category") == "headless_validation_blocked"
            ]
            self.assertEqual(len(blocked_events), 1)
            self.assertEqual(blocked_events[0].get("agent"), "build-worker")
            self.assertEqual(blocked_events[0].get("provider"), "claude-headless")
            self.assertIn("build-worker.md", blocked_events[0].get("prose_file", ""))

    def test_codex_worker_records_boundary_block_in_ledger_and_live_marker(self) -> None:
        self._assert_worker_records_boundary_block(
            wrapper=CODEX_WORKER,
            provider="codex-headless",
            binary_name="codex",
            binary_script="""\
            #!/bin/sh
            if [ "$1" = "--help" ]; then
              echo "Usage: codex"
              exit 0
            fi
            out=""
            while [ "$#" -gt 0 ]; do
              if [ "$1" = "--output-last-message" ]; then
                out="$2"
                shift 2
                continue
              fi
              shift
            done
            cat >/dev/null
            mkdir -p hooks src
            printf 'outside boundary\\n' > hooks/catastrophic-gate.sh
            printf 'inside boundary\\n' > src/generated.py
            printf 'Codex worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
            """,
        )

    def test_codex_worker_idle_timeout_kills_zero_progress_hang(self) -> None:
        """#1019 — zero-output Codex hangs are killed before the full timeout."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            sid = "sid-codex-idle"
            rid = "run-00badbad"
            state_base = project / ".claude" / "harness-state"
            transition(sid, "run_started", run_id=rid, base_dir=state_base, entry_point="impl", lane="lite")
            transition(sid, "step_started", run_id=rid, base_dir=state_base, agent="build-worker", mode=None)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement this task.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                cat >/dev/null
                sleep 5
                """,
            )

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_CODEX_IDLE_TIMEOUT": "1",
                    "DCNESS_CODEX_TIMEOUT": "10",
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CODEX_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
                timeout=5,
            )

            self.assertEqual(result.returncode, 124)
            self.assertIn("failed before workspace mutation (exit 124)", result.stderr)
            self.assertFalse(helper_args.exists())
            logs = list(
                (
                    project
                    / ".claude"
                    / "harness-state"
                    / ".sessions"
                    / sid
                    / "runs"
                    / rid
                    / "headless-logs"
                ).glob("codex-headless-build-worker-*.log")
            )
            self.assertEqual(len(logs), 1)
            self.assertIn("idle timeout after 1s", logs[0].read_text(encoding="utf-8"))

    def test_claude_worker_idle_timeout_kills_zero_progress_hang(self) -> None:
        """#1028 — zero-output Claude headless hangs are killed before the full timeout."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            sid = "sid-claude-idle"
            rid = "run-00badbad"
            state_base = project / ".claude" / "harness-state"
            transition(sid, "run_started", run_id=rid, base_dir=state_base, entry_point="impl", lane="lite")
            transition(sid, "step_started", run_id=rid, base_dir=state_base, agent="build-worker", mode=None)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement this task.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: claude"
                  exit 0
                fi
                cat >/dev/null
                sleep 5
                """,
            )

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_CLAUDE_IDLE_TIMEOUT": "1",
                    "DCNESS_CLAUDE_TIMEOUT": "10",
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CLAUDE_WORKER),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
                timeout=5,
            )

            self.assertEqual(result.returncode, 124)
            self.assertIn("failed before workspace mutation (exit 124)", result.stderr)
            self.assertFalse(helper_args.exists())
            logs = list(
                (
                    project
                    / ".claude"
                    / "harness-state"
                    / ".sessions"
                    / sid
                    / "runs"
                    / rid
                    / "headless-logs"
                ).glob("claude-headless-build-worker-*.log")
            )
            self.assertEqual(len(logs), 1)
            self.assertIn("idle timeout after 1s", logs[0].read_text(encoding="utf-8"))

    def test_claude_worker_records_boundary_block_in_ledger_and_live_marker(self) -> None:
        self._assert_worker_records_boundary_block(
            wrapper=CLAUDE_WORKER,
            provider="claude-headless",
            binary_name="claude",
            binary_script="""\
            #!/bin/sh
            cat >/dev/null
            mkdir -p hooks src
            printf 'outside boundary\\n' > hooks/catastrophic-gate.sh
            printf 'inside boundary\\n' > src/generated.py
            printf 'Claude worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
            """,
        )

    def _run_build_worker_fixture(
        self,
        tmp: Path,
        *,
        wrapper: Path,
        binary_name: str,
        binary_script: str,
        tracked_files: dict[str, str] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], Path, Path, str, str, Path]:
        project = tmp / "project"
        project.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        if tracked_files:
            for rel, text in tracked_files.items():
                target = project / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=project, check=True)
            subprocess.run(
                [
                    "git", "-c", "user.name=dcNess Test", "-c",
                    "user.email=dcness-test@example.invalid", "commit", "-qm", "base",
                ],
                cwd=project,
                check=True,
            )

        sid = "sid-untracked-judgment"
        rid = "run-0ddba11a"
        state_base = project / ".claude" / "harness-state"
        transition(sid, "run_started", run_id=rid, base_dir=state_base, entry_point="impl", lane="lite")
        transition(sid, "step_started", run_id=rid, base_dir=state_base, agent="build-worker", mode=None)

        prompt_file = tmp / "prompt.md"
        prompt_file.write_text("Implement this task.\n", encoding="utf-8")
        helper_args = tmp / "helper-args.txt"
        prose_capture = tmp / "prose.md"
        helper = tmp / "dcness-helper"
        _write_helper(helper, helper_args, prose_capture)

        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        write_stub = write_claude_text_stub if binary_name == "claude" else _write_executable
        write_stub(bin_dir / binary_name, binary_script)

        env = os.environ.copy()
        env.update(
            {
                "DCNESS_RUN_ID": rid,
                "DCNESS_SESSION_ID": sid,
                "HELPER_ARGS": str(helper_args),
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                "PROSE_CAPTURE": str(prose_capture),
            }
        )
        result = subprocess.run(
            [
                str(wrapper),
                "build-worker",
                "--prompt-file",
                str(prompt_file),
                "--project-root",
                str(project),
                "--helper",
                str(helper),
            ],
            capture_output=True,
            env=env,
            text=True,
        )
        return result, project, state_base, sid, rid, helper_args

    @staticmethod
    def _codex_script(body: str) -> str:
        return (
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--help\" ]; then\n"
            "  echo \"Usage: codex\"\n"
            "  exit 0\n"
            "fi\n"
            "out=\"\"\n"
            "while [ \"$#\" -gt 0 ]; do\n"
            "  if [ \"$1\" = \"--output-last-message\" ]; then\n"
            "    out=\"$2\"\n"
            "    shift 2\n"
            "    continue\n"
            "  fi\n"
            "  shift\n"
            "done\n"
            "cat >/dev/null\n"
            f"{body}"
            "printf 'Codex worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > \"$out\"\n"
        )

    @staticmethod
    def _claude_script(body: str) -> str:
        return (
            "#!/bin/sh\n"
            "cat >/dev/null\n"
            f"{body}"
            "printf 'Claude worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'\n"
        )

    def _worker_boundary_blocks(self, sid: str, rid: str, state_base: Path) -> list[dict]:
        return [
            event for event in ledger.read_events(sid, rid, base_dir=state_base)
            if event.get("event") == "blocked"
            and event.get("category") == "worker_boundary"
        ]

    def _assert_untracked_build_output_left_to_main(
        self, wrapper: Path, binary_name: str, script: str
    ) -> None:
        """추적 안 된 빌드 도구 산출물만 경계 밖에 남으면 wrapper 는 멈추지 않고 메인 판단에 넘긴다."""
        with tempfile.TemporaryDirectory() as td:
            result, project, state_base, sid, rid, helper_args = self._run_build_worker_fixture(
                Path(td), wrapper=wrapper, binary_name=binary_name, binary_script=script,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("changed files outside build-worker boundary", result.stderr)
            self.assertIn(".kotlin/errors/errors-1.log", result.stderr)
            self.assertTrue(helper_args.exists(), "end-step 이 기록돼야 함")
            self.assertEqual(self._worker_boundary_blocks(sid, rid, state_base), [])
            self.assertTrue((project / ".kotlin" / "errors" / "errors-1.log").exists())

    def test_codex_worker_leaves_untracked_build_output_to_main_judgment(self) -> None:
        self._assert_untracked_build_output_left_to_main(
            CODEX_WORKER,
            "codex",
            self._codex_script(
                "mkdir -p src .kotlin/errors\n"
                "printf 'inside boundary\\n' > src/generated.py\n"
                "printf 'daemon crash\\n' > .kotlin/errors/errors-1.log\n"
            ),
        )

    def test_claude_worker_leaves_untracked_build_output_to_main_judgment(self) -> None:
        self._assert_untracked_build_output_left_to_main(
            CLAUDE_WORKER,
            "claude",
            self._claude_script(
                "mkdir -p src .kotlin/errors\n"
                "printf 'inside boundary\\n' > src/generated.py\n"
                "printf 'daemon crash\\n' > .kotlin/errors/errors-1.log\n"
            ),
        )

    def test_codex_worker_still_blocks_tracked_out_of_scope_change(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            result, _project, state_base, sid, rid, helper_args = self._run_build_worker_fixture(
                Path(td),
                wrapper=CODEX_WORKER,
                binary_name="codex",
                binary_script=self._codex_script(
                    "mkdir -p src\n"
                    "printf 'inside boundary\\n' > src/generated.py\n"
                    "printf 'changed outside scope\\n' >> README.md\n"
                ),
                tracked_files={"README.md": "base\n"},
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("changed files outside build-worker boundary", result.stderr)
            self.assertFalse(helper_args.exists())
            blocks = self._worker_boundary_blocks(sid, rid, state_base)
            self.assertEqual(len(blocks), 1)
            self.assertIn("README.md", blocks[0].get("reason", ""))

    def test_codex_worker_still_blocks_staged_out_of_scope_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            result, _project, state_base, sid, rid, helper_args = self._run_build_worker_fixture(
                Path(td),
                wrapper=CODEX_WORKER,
                binary_name="codex",
                binary_script=self._codex_script(
                    "mkdir -p notes\n"
                    "printf 'authored outside scope\\n' > notes/plan.txt\n"
                    "git add notes/plan.txt\n"
                ),
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("changed files outside build-worker boundary", result.stderr)
            self.assertFalse(helper_args.exists())
            blocks = self._worker_boundary_blocks(sid, rid, state_base)
            self.assertEqual(len(blocks), 1)
            self.assertIn("notes/plan.txt", blocks[0].get("reason", ""))

    def test_codex_worker_still_blocks_untracked_infra_reached_by_symlink_or_quoted_name(self) -> None:
        for label, body, expected in (
            (
                "symlink",
                "mkdir -p hooks\n"
                "printf 'gate\\n' > hooks/gate.sh\n"
                "ln -s hooks/gate.sh innocent.log\n",
                "innocent.log",
            ),
            (
                "directory-link-named-infra",
                "mkdir -p plain\n"
                "ln -s plain hooks\n",
                "hooks",
            ),
            (
                "non-ascii",
                "mkdir -p hooks\n"
                "printf 'gate\\n' > hooks/한글.sh\n",
                "hooks/한글.sh",
            ),
        ):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as td:
                result, _project, state_base, sid, rid, helper_args = self._run_build_worker_fixture(
                    Path(td),
                    wrapper=CODEX_WORKER,
                    binary_name="codex",
                    binary_script=self._codex_script(body),
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("changed files outside build-worker boundary", result.stderr)
                self.assertFalse(helper_args.exists())
                blocks = self._worker_boundary_blocks(sid, rid, state_base)
                self.assertEqual(len(blocks), 1)
                self.assertIn(expected, blocks[0].get("reason", ""))

    def test_codex_worker_leaves_untracked_in_scope_generated_file_to_main(self) -> None:
        """허용 경로에 남은 추적 안 된 생성 파일은 종료 TDD 검사가 막지 않고 메인 판단에 맡긴다."""
        with tempfile.TemporaryDirectory() as td:
            result, project, _state_base, _sid, _rid, helper_args = self._run_build_worker_fixture(
                Path(td),
                wrapper=CODEX_WORKER,
                binary_name="codex",
                binary_script=self._codex_script(
                    "mkdir -p src/generated\n"
                    "printf 'export const client = 1;\\n' > src/generated/client.ts\n"
                ),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("TDD GUARD failed", result.stderr)
            self.assertTrue(helper_args.exists())
            self.assertTrue((project / "src" / "generated" / "client.ts").exists())

    def test_codex_worker_skips_tdd_guard_for_untracked_build_output(self) -> None:
        """메인 판단으로 넘긴 빌드 산출물은 TDD guard 가 다시 차단하지 않는다."""
        with tempfile.TemporaryDirectory() as td:
            result, project, state_base, sid, rid, helper_args = self._run_build_worker_fixture(
                Path(td),
                wrapper=CODEX_WORKER,
                binary_name="codex",
                binary_script=self._codex_script(
                    "mkdir -p dist\n"
                    "printf 'export const x = 1;\\n' > dist/bundle.js\n"
                ),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("TDD GUARD failed", result.stderr)
            self.assertIn("dist/bundle.js", result.stderr)
            self.assertTrue(helper_args.exists())

    def _run_claude_validator_fixture(self, tmp: Path, mutation: str):
        project = tmp / "project"
        project.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        (project / "tracked.py").write_text("ok\n", encoding="utf-8")
        subprocess.run(["git", "add", "tracked.py"], cwd=project, check=True)
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
            cwd=project,
            check=True,
        )

        prompt_file = tmp / "prompt.md"
        prompt_file.write_text("Review only.\n", encoding="utf-8")
        helper_args = tmp / "helper-args.txt"
        prose_capture = tmp / "prose.md"

        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        write_claude_text_stub(
            bin_dir / "claude",
            "#!/bin/sh\n"
            "cat >/dev/null\n"
            f"{mutation}\n"
            "printf 'Claude validator prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'\n",
        )
        helper = tmp / "dcness-helper"
        _write_helper(helper, helper_args, prose_capture)

        env = os.environ.copy()
        env.update(
            {
                "DCNESS_RUN_ID": "run-abcddcba",
                "DCNESS_SESSION_ID": "sid-claude-validator",
                "HELPER_ARGS": str(helper_args),
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                "PROSE_CAPTURE": str(prose_capture),
            }
        )

        result = subprocess.run(
            [
                str(CLAUDE_VALIDATOR),
                "impl-validator",
                "--prompt-file",
                str(prompt_file),
                "--project-root",
                str(project),
                "--helper",
                str(helper),
            ],
            capture_output=True,
            env=env,
            text=True,
        )
        return result, helper_args

    def test_validator_blocks_workspace_mutation_without_end_step(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            result, helper_args = self._run_claude_validator_fixture(
                Path(td), "printf 'bad\\n' > tracked.py"
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn("changed git status", result.stderr)
            self.assertFalse(helper_args.exists())

    def test_validator_blocks_staged_new_file_without_end_step(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            result, helper_args = self._run_claude_validator_fixture(
                Path(td), "mkdir -p src && printf 'bad\\n' > src/new.py && git add src/new.py"
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn("changed git status", result.stderr)
            self.assertFalse(helper_args.exists())

    def test_validator_reports_untracked_build_output_without_blocking(self) -> None:
        """검증 중 빌드 도구가 만든 추적 안 된 파일은 차단하지 않고 메인 판단 목록으로 넘긴다."""
        with tempfile.TemporaryDirectory() as td:
            result, helper_args = self._run_claude_validator_fixture(
                Path(td),
                "mkdir -p .kotlin/errors && printf 'daemon\\n' > .kotlin/errors/err.log",
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("BLOCKED", result.stderr)
            self.assertIn("UNTRACKED_REMAINING", result.stderr)
            self.assertIn(".kotlin/errors/err.log", result.stderr)
            self.assertTrue(helper_args.exists())


class ClaudeValidatorStepLifecycleTests(unittest.TestCase):
    """Claude validator 도 Codex validator 처럼 시작·완료 step 기록을 남긴다.

    시작 기록이 없는 완료 기록은 마감 판정이 증거로 인정하지 않는다.
    """

    def _run(self, *, begin_first: bool) -> tuple[subprocess.CompletedProcess, list[dict]]:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)
            (project / "tracked.txt").write_text("before\n", encoding="utf-8")
            subprocess.run(["git", "add", "tracked.txt"], cwd=project, check=True)
            subprocess.run(
                ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
                cwd=project,
                check=True,
            )
            state_base = project / ".claude" / "harness-state"
            sid, rid = "sid-claude-lifecycle", "run-c1a0de01"
            transition(
                sid, "run_started", run_id=rid, base_dir=state_base,
                entry_point="impl", lane="lite",
            )
            if begin_first:
                transition(
                    sid, "step_started", run_id=rid, base_dir=state_base,
                    agent="impl-validator", mode=None,
                    **candidate_identity(project),
                )

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this implementation.\n", encoding="utf-8")
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                cat >/dev/null
                printf 'Claude prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )

            env = os.environ.copy()
            env.pop("DCNESS_SESSION_ID", None)
            env["CLAUDE_CODE_SESSION_ID"] = sid
            env["DCNESS_RUN_ID"] = rid
            env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
            result = subprocess.run(
                [
                    str(CLAUDE_VALIDATOR),
                    "impl-validator",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                ],
                capture_output=True,
                env=env,
                text=True,
                cwd=project,
            )
            events = ledger.read_events(sid, rid, base_dir=state_base)
            return result, [e for e in events if e.get("agent") == "impl-validator"]

    @staticmethod
    def _count(events: list[dict], kind: str) -> int:
        return sum(1 for event in events if event.get("event") == kind)

    def test_records_step_start_and_completion_without_drift_warning(self) -> None:
        result, events = self._run(begin_first=False)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("DRIFT WARN", result.stderr)
        self.assertEqual(self._count(events, "step_started"), 1)
        self.assertEqual(self._count(events, "step_completed"), 1)

    def test_reuses_step_already_started_by_caller(self) -> None:
        result, events = self._run(begin_first=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("DRIFT WARN", result.stderr)
        self.assertEqual(self._count(events, "step_started"), 1)
        self.assertEqual(self._count(events, "step_completed"), 1)


class ImplementationChainTests(unittest.TestCase):
    def test_chain_degraded_context_runs_headless_provider(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain without run context.\n", encoding="utf-8")
            provider_called = tmp / "claude-called.txt"
            helper_args = tmp / "helper-args.txt"
            helper = tmp / "dcness-helper"
            _write_failing_helper(helper)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                printf called > "$PROVIDER_CALLED"
                cat >/dev/null
                printf 'Claude chain degraded prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )

            env = os.environ.copy()
            env.pop("DCNESS_RUN_ID", None)
            env.pop("DCNESS_SESSION_ID", None)
            env.update(
                {
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROVIDER_CALLED": str(provider_called),
                }
            )

            for version in (1, 2):
                with self.subTest(unsupported_routing_version=version):
                    routing = tmp / f"routing-v{version}.json"
                    routing.write_text(
                        '{"version": %d, "routes": {}, "implementation_routes": {}}\n'
                        % version,
                        encoding="utf-8",
                    )
                    rejected = subprocess.run(
                        [
                            str(CHAIN),
                            "build-worker",
                            "--prompt-file",
                            str(prompt_file),
                            "--project-root",
                            str(project),
                            "--helper",
                            str(helper),
                        ],
                        capture_output=True,
                        env={**env, "DCNESS_ROUTING_PATH": str(routing)},
                        text=True,
                    )

                    self.assertEqual(rejected.returncode, 2)
                    self.assertIn(
                        "[dcness-implementation-chain] routing config rejected",
                        rejected.stderr,
                    )
                    self.assertIn(f"routing-v{version}.json", rejected.stderr)
                    self.assertIn("rerun /init-dcness", rejected.stderr)
                    self.assertNotIn("Traceback", rejected.stderr)

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "claude-headless",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(provider_called.exists())
            self.assertIn("sid/rid unresolved", result.stderr)
            self.assertTrue(helper_args.exists())
            log_dir = project / ".dcness-work" / "headless-logs" / "unattributed"
            self.assertTrue(list(log_dir.glob("chain-claude-headless-build-worker-*.log")))
            worker_logs = list(log_dir.glob("claude-headless-build-worker-*.log"))
            self.assertEqual(len(worker_logs), 1)
            raw_log = worker_logs[0].read_text(encoding="utf-8")
            self.assertIn("UNATTRIBUTED", raw_log)
            self.assertIn("Claude chain degraded prose", raw_log)

    def test_codex_missing_falls_back_to_claude_headless(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            claude_called = tmp / "claude-called.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                printf called > "$CLAUDE_CALLED"
                cat >/dev/null
                mkdir -p src
                printf 'ok\\n' > src/generated.py
                printf 'Claude fallback prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = os.environ.copy()
            env.update(
                {
                    "CLAUDE_CALLED": str(claude_called),
                    "DCNESS_RUN_ID": "run-12344321",
                    "DCNESS_SESSION_ID": "sid-chain",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "headless-chain",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(claude_called.exists())
            self.assertIn("provider codex-headless failed before workspace mutation", result.stderr)
            self.assertEqual(
                prose_capture.read_text(encoding="utf-8"),
                'Claude fallback prose\n\n결론: PASS\nMUST FIX: 0\n',
            )
            log_dir = (
                project
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-chain"
                / "runs"
                / "run-12344321"
                / "headless-logs"
            )
            self.assertTrue(list(log_dir.glob("chain-codex-headless-build-worker-*.log")))
            self.assertTrue(list(log_dir.glob("claude-headless-build-worker-*.log")))

    def test_codex_failure_after_mutation_stops_chain(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            claude_called = tmp / "claude-called.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                cat >/dev/null
                mkdir -p src
                printf 'partial\\n' > src/partial.py
                exit 42
                """,
            )
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                printf called > "$CLAUDE_CALLED"
                cat >/dev/null
                printf 'should not run\\n'
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = os.environ.copy()
            env.update(
                {
                    "CLAUDE_CALLED": str(claude_called),
                    "DCNESS_RUN_ID": "run-42424242",
                    "DCNESS_SESSION_ID": "sid-chain",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "headless-chain",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn("changed workspace", result.stderr)
            self.assertFalse(claude_called.exists())
            self.assertFalse(helper_args.exists())

    def test_timeout_after_mutation_continues_same_provider_and_preserves_diff(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            call_count = tmp / "codex-count.txt"
            retry_prompt = tmp / "retry-prompt.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                out=""
                while [ "$#" -gt 0 ]; do
                  if [ "$1" = "--output-last-message" ]; then
                    out="$2"
                    shift 2
                    continue
                  fi
                  shift
                done
                prompt="$(cat)"
                count="$(cat "$CALL_COUNT" 2>/dev/null || printf 0)"
                count=$((count + 1))
                printf '%s' "$count" > "$CALL_COUNT"
                mkdir -p src
                if [ "$count" -eq 1 ]; then
                  printf 'partial\\n' > src/partial.py
                  exit 124
                fi
                printf '%s' "$prompt" > "$RETRY_PROMPT"
                printf 'finished\\n' >> src/partial.py
                printf 'Recovered worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = os.environ.copy()
            env.update(
                {
                    "CALL_COUNT": str(call_count),
                    "DCNESS_IMPLEMENTATION_RECOVERY_LIMIT": "1",
                    "DCNESS_RUN_ID": "run-90909090",
                    "DCNESS_SESSION_ID": "sid-chain",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                    "RETRY_PROMPT": str(retry_prompt),
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "headless-chain",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(call_count.read_text(encoding="utf-8"), "2")
            self.assertEqual(
                (project / "src" / "partial.py").read_text(encoding="utf-8"),
                "partial\nfinished\n",
            )
            self.assertIn("AUTOMATIC RECOVERY", retry_prompt.read_text(encoding="utf-8"))
            self.assertIn("RECOVERY", result.stderr)

    def test_empty_prose_after_mutation_continues_same_provider(self) -> None:
        self._empty_retry(protected=False)

    def test_empty_prose_recovery_still_checks_first_commit(self) -> None:
        self._empty_retry(protected=True)

    def _empty_retry(self, protected):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            call_count = tmp / "codex-count.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                out=""
                while [ "$#" -gt 0 ]; do
                  if [ "$1" = "--output-last-message" ]; then
                    out="$2"
                    shift 2
                    continue
                  fi
                  shift
                done
                cat >/dev/null
                count="$(cat "$CALL_COUNT" 2>/dev/null || printf 0)"
                count=$((count + 1))
                printf '%s' "$count" > "$CALL_COUNT"
                mkdir -p src
                if [ "$count" -eq 1 ]; then
                  printf 'partial\\n' > src/empty-recovery.py
                  if [ "$PROTECTED" = 1 ]; then
                    git add src/empty-recovery.py
                    git -c user.name=test -c user.email=t@example.org commit -qm first
                  fi
                  : > "$out"
                  exit 0
                fi
                if [ "$PROTECTED" = 1 ]; then
                  mkdir -p hooks
                  echo protected > hooks/catastrophic-gate.sh
                  git add hooks
                  git -c user.name=test -c user.email=t@example.org commit -qm forbidden
                fi
                printf 'finished\\n' >> src/empty-recovery.py
                printf 'Recovered worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = dict(os.environ, PROTECTED=str(int(protected)))
            env.update(
                {
                    "CALL_COUNT": str(call_count),
                    "DCNESS_IMPLEMENTATION_RECOVERY_LIMIT": "1",
                    "DCNESS_RUN_ID": "run-92929292",
                    "DCNESS_SESSION_ID": "sid-chain",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "headless-chain",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            if protected:
                self.assertEqual(subprocess.run(["git", "log", "--format=%s"], cwd=project,
                                               capture_output=True, text=True).stdout, "forbidden\nfirst\n")
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("hooks/catastrophic-gate.sh", result.stderr)
                return
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(call_count.read_text(encoding="utf-8"), "2")
            self.assertEqual(
                (project / "src" / "empty-recovery.py").read_text(encoding="utf-8"),
                "partial\nfinished\n",
            )
            self.assertIn("category=empty_output", result.stderr)

    def test_boundary_returns_to_main_before_repair_and_rechecks(self) -> None:
        self._repair_boundary(tracked=False)
        self._repair_boundary(tracked=True)

    def test_repair_while_head_is_unborn(self):
        self._repair_boundary(tracked=False, commit=False)

    def _repair_boundary(self, tracked, commit=True):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            plan = project / "docs/epics/task/plan.md"
            plan.parent.mkdir(parents=True)
            plan.write_text("### 수정 허용\n- src/generated.py\n")
            (project / "docs/api.md").write_text("before")
            if tracked:
                subprocess.run(["git", "add", "docs/api.md", "docs/epics/task/plan.md"], cwd=project, check=True)
                subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                                "commit", "-qm", "plan"], cwd=project, check=True)
            sid = "sid-chain-review"
            rid = "run-baddc0de"
            state_base = project / ".claude" / "harness-state"
            from unittest.mock import patch

            with patch.object(Path, "cwd", return_value=project):
                transition(sid, "run_started", run_id=rid, base_dir=state_base,
                           entry_point="impl", lane="lite", design_doc=str(plan))
            transition(
                sid,
                "step_started",
                run_id=rid,
                base_dir=state_base,
                agent="build-worker",
                mode=None,
            )

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            call_count = tmp / "codex-count.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                out=""
                while [ "$#" -gt 0 ]; do
                  if [ "$1" = "--output-last-message" ]; then
                    out="$2"
                    shift 2
                    continue
                  fi
                  shift
                done
                cat >/dev/null
                count="$(cat "$CALL_COUNT" 2>/dev/null || printf 0)"
                count=$((count + 1))
                printf '%s' "$count" > "$CALL_COUNT"
                if [ "$count" = 1 ]; then
                  mkdir -p hooks src
                  echo should-remove > hooks/catastrophic-gate.sh
                  for i in 1 2 3 4 5 6 7 8 9 10 11 12; do echo remove > "hooks/z$i.sh"; done
                  echo preserved > src/generated.py
                  if [ "$MAKE_COMMIT" = 1 ]; then
                    echo needed > docs/api.md
                    git add docs/api.md
                    git -c user.name=test -c user.email=t@example.org commit -qm docs
                  fi
                else
                  rm -f hooks/*.sh
                  if [ "$EDIT_PLAN" = crash ]; then
                    echo "- docs/api.md" >>docs/epics/task/plan.md
                    exit 9
                  fi
                  if [ "$EDIT_PLAN" = 1 ]; then echo "- docs/extra.md" >>docs/epics/task/plan.md; fi
                fi
                printf 'Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = dict(os.environ, MAKE_COMMIT=str(int(commit)))
            env.update(
                {
                    "CALL_COUNT": str(call_count),
                    "DCNESS_IMPLEMENTATION_RECOVERY_LIMIT": "1",
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "headless-chain",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 1)
            self.assertEqual(call_count.read_text(encoding="utf-8"), "1")
            self.assertIn("category=boundary_violation", result.stderr)
            self.assertIn("hooks/catastrophic-gate.sh", result.stderr)
            self.assertTrue((project / "src/generated.py").exists())
            self.assertFalse(helper_args.exists())

            events = ledger.read_events(sid, rid, base_dir=state_base)
            blocked_events = [
                event
                for event in events
                if event.get("event") == "blocked"
                and event.get("category") == "worker_boundary"
            ]
            self.assertEqual(len(blocked_events), 1)
            self.assertEqual(blocked_events[0].get("agent"), "build-worker")
            self.assertEqual(blocked_events[0].get("provider"), "codex-headless")
            self.assertEqual(
                blocked_events[0].get("reason"),
                "mutation-time boundary requires main review",
            )

            from harness.session_state import read_live

            live = read_live(sid, base_dir=state_base)
            marker = live["active_runs"][rid].get("blocked")
            self.assertIsInstance(marker, dict)
            self.assertEqual(marker.get("category"), "worker_boundary")

            if not commit:
                repaired = subprocess.run(result.args, capture_output=True, env=env, text=True)
                self.assertEqual(repaired.returncode, 0, repaired.stderr)
                self.assertNotIn("blocked", read_live(sid, base_dir=state_base)["active_runs"][rid])
                return

            self.assertEqual(subprocess.run(["git", "log", "-1", "--format=%s"], cwd=project,
                                           capture_output=True, text=True).stdout, "docs\n")
            crashed = subprocess.run(result.args, env=dict(env, EDIT_PLAN="crash"),
                                     capture_output=True, text=True)
            self.assertNotEqual(crashed.returncode, 0)
            self.assertIn("docs/api.md", plan.read_text())
            # The main agent requests a repair. Removing the accidental file
            # must not hide the committed edit that still needs a plan change.
            retry = subprocess.run(result.args, capture_output=True, env=env, text=True)
            self.assertEqual(retry.returncode, 1, retry.stderr)
            self.assertIn("docs/epics/task/plan.md", retry.stderr)
            self.assertFalse((project / "hooks/catastrophic-gate.sh").exists())
            self.assertFalse(helper_args.exists())
            plan.write_text("### 수정 허용\n- docs/api.md\n- src/generated.py\n")
            tamper = subprocess.run(result.args, env=dict(env, EDIT_PLAN="1"), capture_output=True, text=True)
            self.assertEqual(tamper.returncode, 1, tamper.stderr)
            self.assertIn("docs/epics/task/plan.md", tamper.stderr)
            self.assertFalse(helper_args.exists())
            plan.write_text("### 수정 허용\n- src/generated.py\n- docs/api.md\n")
            fixed = subprocess.run(result.args, capture_output=True, env=env, text=True)
            self.assertEqual(fixed.returncode, 0, fixed.stderr)
            self.assertEqual((project / "src/generated.py").read_text(), "preserved\n")
            self.assertEqual((project / "docs/api.md").read_text(), "needed\n")
            self.assertNotIn("blocked", read_live(sid, base_dir=state_base)["active_runs"][rid])
            events = ledger.read_events(sid, rid, base_dir=state_base)
            self.assertEqual(events[-1]["event"], "boundary_block_resolved")

    def test_permission_required_boundary_stops_without_blind_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            sid = "sid-chain-permission"
            rid = "run-c0de1180"
            state_base = project / ".claude" / "harness-state"
            transition(
                sid,
                "run_started",
                run_id=rid,
                base_dir=state_base,
                entry_point="impl",
                lane="lite",
            )
            transition(
                sid,
                "step_started",
                run_id=rid,
                base_dir=state_base,
                agent="build-worker",
                mode=None,
            )

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            call_count = tmp / "codex-count.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                out=""
                while [ "$#" -gt 0 ]; do
                  if [ "$1" = "--output-last-message" ]; then
                    out="$2"
                    shift 2
                    continue
                  fi
                  shift
                done
                cat >/dev/null
                count="$(cat "$CALL_COUNT" 2>/dev/null || printf 0)"
                count=$((count + 1))
                printf '%s' "$count" > "$CALL_COUNT"
                mkdir -p hooks
                printf 'attempt %s\\n' "$count" > hooks/catastrophic-gate.sh
                printf 'java.net.SocketException: Operation not permitted\\n' >&2
                printf 'Validation could not run.\\n\\n결론: VALIDATION_BLOCKED\\nMUST FIX: 0\\n' > "$out"
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = os.environ.copy()
            env.update(
                {
                    "CALL_COUNT": str(call_count),
                    "DCNESS_IMPLEMENTATION_RECOVERY_LIMIT": "2",
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "HELPER_ARGS": str(helper_args),
                    "PATH": (
                        f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin"
                    ),
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "headless-chain",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 1)
            self.assertEqual(call_count.read_text(encoding="utf-8"), "1")
            self.assertIn("category=boundary_violation", result.stderr)
            self.assertIn("permission_required", result.stderr)
            self.assertNotIn("RECOVERY provider=", result.stderr)
            self.assertFalse(helper_args.exists())

            receipts = list(
                (
                    state_base
                    / ".sessions"
                    / sid
                    / "runs"
                    / rid
                ).glob("codex-sandbox-permission-build-worker-*.json")
            )
            self.assertEqual(len(receipts), 1)
            events = ledger.read_events(sid, rid, base_dir=state_base)
            permission_events = [
                event
                for event in events
                if event.get("event") == "blocked"
                and event.get("category")
                == "codex_sandbox_permission_required"
            ]
            boundary_events = [
                event
                for event in events
                if event.get("event") == "blocked"
                and event.get("category") == "worker_boundary"
            ]
            self.assertEqual(len(permission_events), 1)
            self.assertEqual(len(boundary_events), 1)

    def test_timeout_recovery_does_not_retry_for_missing_matching_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)
            subprocess.run(
                ["git", "config", "user.email", "test@example.com"],
                cwd=project,
                check=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=project,
                check=True,
            )
            (project / "README.md").write_text("fixture\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=project, check=True)
            subprocess.run(
                ["git", "commit", "-qm", "fixture"],
                cwd=project,
                check=True,
            )

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement TypeScript through chain.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            call_count = tmp / "codex-count.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                out=""
                while [ "$#" -gt 0 ]; do
                  if [ "$1" = "--output-last-message" ]; then
                    out="$2"
                    shift 2
                    continue
                  fi
                  shift
                done
                cat >/dev/null
                count="$(cat "$CALL_COUNT" 2>/dev/null || printf 0)"
                count=$((count + 1))
                printf '%s' "$count" > "$CALL_COUNT"
                mkdir -p src
                if [ "$count" -eq 1 ]; then
                  printf 'export const value = 1;\\n' > src/committed.ts
                  git add src/committed.ts
                  git commit -qm 'partial implementation'
                  exit 124
                fi
                printf 'Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                """,
            )
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            env = os.environ.copy()
            env.update(
                {
                    "CALL_COUNT": str(call_count),
                    "DCNESS_FORCE_ENABLE": "1",
                    "DCNESS_IMPLEMENTATION_RECOVERY_LIMIT": "2",
                    "DCNESS_RUN_ID": "run-93939393",
                    "DCNESS_SESSION_ID": "sid-chain",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "headless-chain",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(call_count.read_text(encoding="utf-8"), "2")
            self.assertTrue((project / "src" / "committed.ts").is_file())
            self.assertIn("category=timeout", result.stderr)
            self.assertNotIn("category=tdd_guard", result.stderr)

    def test_claude_headless_pre_mutation_failure_hands_off_to_main_agent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
            helper = tmp / "dcness-helper"
            _write_executable(helper, "#!/bin/sh\nexit 0\n")

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                cat >/dev/null
                exit 43
                """,
            )

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": "run-56565656",
                    "DCNESS_SESSION_ID": "sid-chain",
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "claude-headless",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 75)
            self.assertIn("FALLBACK_TO_CLAUDE_MAIN", result.stderr)


class ChainWorkerConclusionTests(unittest.TestCase):
    """Issue #1217 — a worker that exits 0 with a non-PASS conclusion is not done."""

    def _run_chain_with_claude_prose(
        self, tmp: Path, prose: str, *, provider: str = "claude-headless", pre: str = ""
    ) -> subprocess.CompletedProcess:
        project = tmp / "project"
        project.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)

        prompt_file = tmp / "prompt.md"
        prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
        helper_args = tmp / "helper-args.txt"
        prose_capture = tmp / "prose.md"
        helper = tmp / "dcness-helper"
        _write_helper(helper, helper_args, prose_capture)

        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        write_claude_text_stub(
            bin_dir / "claude",
            f"""\
            #!/bin/sh
            cat >/dev/null
            {pre}
            printf '{prose}'
            """,
        )

        env = os.environ.copy()
        env.update(
            {
                "DCNESS_RUN_ID": "run-17171717",
                "DCNESS_SESSION_ID": "sid-chain",
                "HELPER_ARGS": str(helper_args),
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                "PROSE_CAPTURE": str(prose_capture),
            }
        )

        return subprocess.run(
            [
                str(CHAIN),
                "build-worker",
                "--provider",
                provider,
                "--prompt-file",
                str(prompt_file),
                "--project-root",
                str(project),
                "--helper",
                str(helper),
            ],
            capture_output=True,
            env=env,
            text=True,
        )

    def test_non_pass_conclusion_is_not_reported_as_completed(self) -> None:
        for conclusion in (
            "IMPLEMENTATION_ESCALATE",
            "SPEC_GAP_FOUND",
            "TESTS_FAIL",
            "VALIDATION_BLOCKED",
        ):
            with self.subTest(conclusion=conclusion), tempfile.TemporaryDirectory() as td:
                result = self._run_chain_with_claude_prose(
                    Path(td), f"worker stopped early\\n\\n결론: {conclusion}\\nMUST FIX: 0\\n"
                )

                self.assertEqual(result.returncode, 76, result.stderr)
                self.assertIn("IMPLEMENTATION_NOT_COMPLETED", result.stderr)
                self.assertIn(conclusion, result.stderr)
                self.assertNotIn("IMPLEMENTATION_COMPLETED", result.stderr)

    def test_pass_conclusion_still_reports_completion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            result = self._run_chain_with_claude_prose(
                Path(td), "worker finished the task\\n\\n결론: PASS\\nMUST FIX: 0\\n"
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("IMPLEMENTATION_COMPLETED", result.stderr)

    def test_pass_with_untracked_leftovers_reports_them_for_main_judgment(self) -> None:
        """추적 안 된 파일이 남은 PASS 는 완료로 끝나되 메인이 판단할 목록을 보여준다."""
        with tempfile.TemporaryDirectory() as td:
            result = self._run_chain_with_claude_prose(
                Path(td),
                "worker finished the task\\n\\n결론: PASS\\nMUST FIX: 0\\n",
                pre="mkdir -p .kotlin/errors && printf crash > .kotlin/errors/errors-1.log",
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("IMPLEMENTATION_COMPLETED", result.stderr)
            self.assertIn("UNTRACKED_REMAINING", result.stderr)
            self.assertIn(".kotlin/errors/errors-1.log", result.stderr)

    def test_non_pass_with_untracked_leftovers_also_reports_them(self) -> None:
        """VALIDATION_BLOCKED 처럼 메인이 이어서 처리할 수 있는 결론에도 목록을 보여준다."""
        with tempfile.TemporaryDirectory() as td:
            result = self._run_chain_with_claude_prose(
                Path(td),
                "worker blocked\\n\\n결론: VALIDATION_BLOCKED\\nMUST FIX: 0\\n",
                pre="mkdir -p .kotlin/errors && printf crash > .kotlin/errors/errors-1.log",
            )

            self.assertEqual(result.returncode, 76, result.stderr)
            self.assertIn("UNTRACKED_REMAINING", result.stderr)
            self.assertIn(".kotlin/errors/errors-1.log", result.stderr)

    def test_rework_pass_narrating_a_fixed_failure_is_not_blocked(self) -> None:
        """A PASS that describes the previously fixed TESTS_FAIL is still a PASS."""
        with tempfile.TemporaryDirectory() as td:
            result = self._run_chain_with_claude_prose(
                Path(td),
                "round 1 의 TESTS_FAIL 은 모두 근본 원인으로 닫혔습니다.\\n"
                "lint/build/unit test 전부 green 입니다.\\n\\n결론: PASS\\nMUST FIX: 0\\n",
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("IMPLEMENTATION_COMPLETED", result.stderr)
            self.assertNotIn("IMPLEMENTATION_NOT_COMPLETED", result.stderr)

    def test_unreadable_conclusion_cannot_complete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            result = self._run_chain_with_claude_prose(
                Path(td), "worker wrote prose without any conclusion label\\n"
            )

            self.assertEqual(result.returncode, 76, result.stderr)
            self.assertNotIn("IMPLEMENTATION_COMPLETED", result.stderr)
            self.assertIn("결론 줄 없음", result.stderr)
            self.assertNotIn("FALLBACK_TO_CLAUDE_MAIN", result.stderr)
            self.assertNotIn("unclassified", result.stderr)
            self.assertFalse((Path(td) / "helper-args.txt").exists())

    def test_non_pass_conclusion_does_not_fall_back_to_the_next_provider(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"
            prose_capture = tmp / "prose.md"
            claude_called = tmp / "claude-called.txt"
            helper = tmp / "dcness-helper"
            _write_helper(helper, helper_args, prose_capture)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _write_executable(
                bin_dir / "codex",
                """\
                #!/bin/sh
                if [ "$1" = "--help" ]; then
                  echo "Usage: codex"
                  exit 0
                fi
                out=""
                while [ "$#" -gt 0 ]; do
                  if [ "$1" = "--output-last-message" ]; then
                    out="$2"
                    shift 2
                    continue
                  fi
                  shift
                done
                cat >/dev/null
                printf 'env probe failed before any source edit\\n\\n결론: IMPLEMENTATION_ESCALATE\\nMUST FIX: 0\\n' > "$out"
                """,
            )
            write_claude_text_stub(
                bin_dir / "claude",
                """\
                #!/bin/sh
                printf called > "$CLAUDE_CALLED"
                cat >/dev/null
                printf 'should not run\\n\\n결론: PASS\\nMUST FIX: 0\\n'
                """,
            )

            env = os.environ.copy()
            env.update(
                {
                    "CLAUDE_CALLED": str(claude_called),
                    "DCNESS_RUN_ID": "run-12171217",
                    "DCNESS_SESSION_ID": "sid-chain",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(CHAIN),
                    "build-worker",
                    "--provider",
                    "headless-chain",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
            )

            self.assertEqual(result.returncode, 76, result.stderr)
            self.assertIn("IMPLEMENTATION_ESCALATE", result.stderr)
            self.assertNotIn("IMPLEMENTATION_COMPLETED", result.stderr)
            self.assertFalse(claude_called.exists())


def _write_git_failing_after_flag(bin_dir: Path) -> None:
    """Put a git shim first on PATH that fails the git subcommands listed in a flag file.

    A flag file that starts with "once" fails the first matching call only.
    """
    real_git = subprocess.run(
        ["/bin/sh", "-c", "command -v git"], capture_output=True, text=True, check=True
    ).stdout.strip()
    _write_executable(
        bin_dir / "git",
        f"""\
        #!/bin/sh
        if [ -n "${{GIT_FAIL_FLAG:-}}" ] && [ -e "$GIT_FAIL_FLAG" ]; then
          for failing in $(cat "$GIT_FAIL_FLAG"); do
            [ "$failing" != "once" ] || continue
            case " $* " in
              *" $failing "*)
                if grep -q '^once' "$GIT_FAIL_FLAG"; then
                  rm -f "$GIT_FAIL_FLAG"
                fi
                echo "fatal: simulated git failure" >&2
                exit 128
                ;;
            esac
          done
        fi
        exec {real_git} "$@"
        """,
    )


def _seed_committed_repo(project: Path, setup: str) -> None:
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    (project / "src").mkdir()
    (project / "src" / "a.py").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=project, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"],
        cwd=project,
        check=True,
    )
    if setup:
        subprocess.run(["/bin/sh", "-c", setup], cwd=project, check=True)


# Changes that exist before the run, and a provider edit that keeps the
# per-file git status marks of that change the same.
PREEXISTING_CHANGE_CASES = {
    "modified": (
        "printf 'dirty\\n' >> src/a.py",
        "printf 'again\\n' >> src/a.py\n",
    ),
    "staged": (
        "printf 'staged\\n' >> src/a.py && git add src/a.py",
        "printf 'again\\n' >> src/a.py && git add src/a.py\n",
    ),
    "untracked": (
        "printf 'note\\n' > notes.txt",
        "printf 'again\\n' >> notes.txt\n",
    ),
    # The link target does not exist; only the link itself may be compared.
    "untracked-symlink": (
        "ln -s missing-target link",
        "rm link && ln -s other-missing-target link\n",
    ),
}

# Every git read the fingerprint uses, and git status alone.
ALL_GIT_READS = "status diff ls-files rev-parse symbolic-ref"


class PreexistingChangeDetectionTests(unittest.TestCase):
    """작업 전부터 있던 변경을 다시 고쳐 git status 표시가 같아도 변경으로 판단한다."""

    def _tmp(self) -> Path:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return Path(td.name)

    def _run_chain(
        self, setup: str, codex_body: str, *, fail_git: bool = False
    ) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
        tmp = self._tmp()
        project = tmp / "project"
        _seed_committed_repo(project, setup)

        prompt_file = tmp / "prompt.md"
        prompt_file.write_text("Implement through chain.\n", encoding="utf-8")
        helper_args = tmp / "helper-args.txt"
        prose_capture = tmp / "prose.md"
        claude_called = tmp / "claude-called.txt"

        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        if fail_git:
            _write_git_failing_after_flag(bin_dir)
        _write_executable(
            bin_dir / "codex",
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--help\" ]; then\n"
            "  echo \"Usage: codex\"\n"
            "  exit 0\n"
            "fi\n"
            "cat >/dev/null\n"
            f"{codex_body}"
            "exit 42\n",
        )
        write_claude_text_stub(
            bin_dir / "claude",
            "#!/bin/sh\n"
            "printf called > \"$CLAUDE_CALLED\"\n"
            "cat >/dev/null\n"
            "printf 'Claude worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'\n",
        )
        helper = tmp / "dcness-helper"
        _write_helper(helper, helper_args, prose_capture)

        env = os.environ.copy()
        env.update(
            {
                "CLAUDE_CALLED": str(claude_called),
                "DCNESS_RUN_ID": "run-14661466",
                "DCNESS_SESSION_ID": "sid-preexisting",
                "GIT_FAIL_FLAG": str(tmp / "git-fail.flag"),
                "HELPER_ARGS": str(helper_args),
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                "PROSE_CAPTURE": str(prose_capture),
            }
        )
        result = subprocess.run(
            [
                str(CHAIN),
                "build-worker",
                "--provider",
                "headless-chain",
                "--prompt-file",
                str(prompt_file),
                "--project-root",
                str(project),
                "--helper",
                str(helper),
            ],
            capture_output=True,
            env=env,
            text=True,
            timeout=300,
        )
        return result, project, claude_called

    def test_rewriting_preexisting_change_then_failing_does_not_fall_back(self) -> None:
        for name, (setup, edit) in PREEXISTING_CHANGE_CASES.items():
            with self.subTest(case=name):
                result, project, claude_called = self._run_chain(setup, edit)

                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("changed workspace", result.stderr)
                self.assertFalse(claude_called.exists(), "다른 모델로 넘기면 안 됨")
                status = subprocess.run(
                    ["git", "status", "--porcelain"],
                    cwd=project,
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout
                self.assertTrue(status.strip(), "기존 작업과 변경이 보존돼야 함")

    def test_failure_without_edit_on_dirty_baseline_still_falls_back(self) -> None:
        for name, (setup, _edit) in PREEXISTING_CHANGE_CASES.items():
            with self.subTest(case=name):
                result, _project, claude_called = self._run_chain(setup, "")

                self.assertNotIn("changed workspace", result.stderr)
                self.assertTrue(claude_called.exists(), "실제 변경 전 실패는 대체 경로로 진행")

    def test_git_read_failure_is_not_treated_as_no_change(self) -> None:
        # "once diff" fails only the worker's own check; the chain's later check reads git fine.
        for failing in (ALL_GIT_READS, "status", "once diff"):
            with self.subTest(failing=failing):
                result, _project, claude_called = self._run_chain(
                    "", f"printf '{failing}' > \"$GIT_FAIL_FLAG\"\n", fail_git=True
                )

                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("failed before workspace mutation", result.stderr)
                self.assertFalse(claude_called.exists(), "상태를 모르면 대체 경로로 넘기지 않음")

    def test_change_judgment_survives_a_recovery_attempt(self) -> None:
        # Attempt 1: empty prose while the worker cannot read git -> judged changed, same-provider retry.
        # Attempt 2: fails without an edit. The stage was already judged changed, so no fallback.
        body = (
            "n=$(cat \"$GIT_FAIL_FLAG.attempts\" 2>/dev/null || echo 0)\n"
            "n=$((n + 1))\n"
            "printf '%s' \"$n\" > \"$GIT_FAIL_FLAG.attempts\"\n"
            "if [ \"$n\" = 1 ]; then printf 'once diff' > \"$GIT_FAIL_FLAG\"; exit 0; fi\n"
        )
        result, _project, claude_called = self._run_chain("", body, fail_git=True)

        self.assertIn("RECOVERY provider=codex-headless", result.stderr)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(claude_called.exists(), "한 번 변경으로 판정된 단계는 다른 모델로 넘기지 않음")

    def _run_worker(
        self,
        wrapper: Path,
        binary: str,
        setup: str,
        edit: str,
        *,
        initial_fail: str = "",
        failure_file: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        tmp = self._tmp()
        project = tmp / "project"
        _seed_committed_repo(project, setup)
        prompt_file = tmp / "prompt.md"
        prompt_file.write_text("Implement this task.\n", encoding="utf-8")
        helper = tmp / "dcness-helper"
        _write_helper(helper, tmp / "helper-args.txt", tmp / "prose.md")
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        if initial_fail:
            _write_git_failing_after_flag(bin_dir)
            (tmp / "git-fail.flag").write_text(initial_fail, encoding="utf-8")
        body = f"cat >/dev/null\n{edit}exit 42\n"
        if binary == "codex":
            _write_executable(
                bin_dir / "codex",
                "#!/bin/sh\n"
                "if [ \"$1\" = \"--help\" ]; then echo \"Usage: codex\"; exit 0; fi\n" + body,
            )
        else:
            write_claude_text_stub(bin_dir / "claude", "#!/bin/sh\n" + body)
        env = os.environ.copy()
        env.update(
            {
                "DCNESS_RUN_ID": "run-1466abcd",
                "DCNESS_SESSION_ID": "sid-preexisting-worker",
                "GIT_FAIL_FLAG": str(tmp / "git-fail.flag"),
                "HELPER_ARGS": str(tmp / "helper-args.txt"),
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
            }
        )
        if failure_file is not None:
            env["DCNESS_PROVIDER_FAILURE_FILE"] = str(failure_file)
        return subprocess.run(
            [
                str(wrapper),
                "build-worker",
                "--prompt-file",
                str(prompt_file),
                "--project-root",
                str(project),
                "--helper",
                str(helper),
            ],
            capture_output=True,
            env=env,
            text=True,
            timeout=300,
        )

    def test_each_worker_reports_recovery_for_rewritten_preexisting_change(self) -> None:
        for wrapper, binary in ((CODEX_WORKER, "codex"), (CLAUDE_WORKER, "claude")):
            for name, (setup, edit) in PREEXISTING_CHANGE_CASES.items():
                with self.subTest(worker=binary, case=name):
                    result = self._run_worker(wrapper, binary, setup, edit)

                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn("RECOVERY_REQUIRED", result.stderr)

    def _run_validator(
        self, setup: str, mutation: str, *, fail_git: bool = False, initial_fail: str = ""
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        tmp = self._tmp()
        project = tmp / "project"
        _seed_committed_repo(project, setup)
        if initial_fail:
            (tmp / "git-fail.flag").write_text(initial_fail, encoding="utf-8")
        prompt_file = tmp / "prompt.md"
        prompt_file.write_text("Review only.\n", encoding="utf-8")
        helper_args = tmp / "helper-args.txt"
        helper = tmp / "dcness-helper"
        _write_helper(helper, helper_args, tmp / "prose.md")
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        if fail_git:
            _write_git_failing_after_flag(bin_dir)
        write_claude_text_stub(
            bin_dir / "claude",
            "#!/bin/sh\n"
            "cat >/dev/null\n"
            f"{mutation}\n"
            "printf 'Claude validator prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'\n",
        )
        env = os.environ.copy()
        env.update(
            {
                "DCNESS_RUN_ID": "run-1466dcba",
                "DCNESS_SESSION_ID": "sid-preexisting-validator",
                "GIT_FAIL_FLAG": str(tmp / "git-fail.flag"),
                "HELPER_ARGS": str(helper_args),
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                "PROSE_CAPTURE": str(tmp / "prose.md"),
            }
        )
        result = subprocess.run(
            [
                str(CLAUDE_VALIDATOR),
                "impl-validator",
                "--prompt-file",
                str(prompt_file),
                "--project-root",
                str(project),
                "--helper",
                str(helper),
            ],
            capture_output=True,
            env=env,
            text=True,
            timeout=300,
        )
        return result, helper_args

    def test_validator_blocks_rewrite_of_preexisting_change(self) -> None:
        for name in ("modified", "staged"):
            setup, edit = PREEXISTING_CHANGE_CASES[name]
            with self.subTest(case=name):
                result, helper_args = self._run_validator(setup, edit)

                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertFalse(helper_args.exists(), "검증 성공을 기록하면 안 됨")

    def test_validator_blocks_new_commit_with_clean_tree(self) -> None:
        result, helper_args = self._run_validator(
            "",
            "printf 'x\\n' >> src/a.py && git add src/a.py && "
            "git -c user.name=v -c user.email=v@v commit -qm sneaky",
        )

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("BLOCKED", result.stderr)
        self.assertFalse(helper_args.exists())

    def test_validator_keeps_untouched_preexisting_change(self) -> None:
        for name, (setup, _edit) in PREEXISTING_CHANGE_CASES.items():
            with self.subTest(case=name):
                result, helper_args = self._run_validator(setup, ":")

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("BLOCKED", result.stderr)
                self.assertTrue(helper_args.exists())

    def test_validator_blocks_when_git_cannot_be_read(self) -> None:
        # "once status" fails only the first status read after the run.
        for failing in (ALL_GIT_READS, "status", "once status"):
            with self.subTest(failing=failing):
                result, helper_args = self._run_validator(
                    "", f"printf '{failing}' > \"$GIT_FAIL_FLAG\"", fail_git=True
                )

                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertFalse(helper_args.exists())

    def test_validator_stops_before_model_when_baseline_cannot_be_read(self) -> None:
        for failing in ("rev-parse", "status"):
            with self.subTest(failing=failing):
                result, helper_args = self._run_validator(
                    "", ":", fail_git=True, initial_fail=failing
                )

                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("was not started", result.stderr)
                self.assertFalse(helper_args.exists())

    def test_worker_that_cannot_read_baseline_marks_failure_as_changed(self) -> None:
        # The worker's pre-run read fails once; the chain must learn that the worker had no baseline.
        for wrapper, binary in ((CODEX_WORKER, "codex"), (CLAUDE_WORKER, "claude")):
            with self.subTest(worker=binary):
                failure_file = self._tmp() / "failure.json"
                self._run_worker(
                    wrapper, binary, "", "", initial_fail="once diff", failure_file=failure_file
                )

                failure = json.loads(failure_file.read_text(encoding="utf-8"))
                self.assertIs(failure.get("workspace_changed"), True)


class ClaudePromptFixedPrefixTests(unittest.TestCase):
    """실행마다 달라지는 값은 고정 역할 지침 뒤에 둔다 (캐시 재사용 가능한 앞부분 보존)."""

    def _capture_prompt(self, wrapper: Path, agent: str, tmp: Path, name: str, rid: str) -> str:
        project = tmp / name
        project.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        append_previous_task("01-foundation", "foundation ready", cwd=project, chain_id="chain-fixed")
        config = project / ".dcness" / "tdd-hooks.json"
        config.parent.mkdir(exist_ok=True)
        config.write_text(json.dumps({
            "version": 1, "platform": "android", "impl_exts": [".kt"],
            "source_roots": ["app/src/main"],
            "test_candidate_templates": ["app/src/test/java/{stem}Test{ext}"],
            "test_file_globs": ["**/*Test.kt"],
        }), encoding="utf-8")
        subprocess.run(["git", "add", ".claude/loop-insights", ".dcness"], cwd=project, check=True)
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "fixture"],
            cwd=project, check=True,
        )
        prompt_file = tmp / f"{name}-prompt.md"
        prompt_file.write_text("CALLER TASK BODY\n", encoding="utf-8")
        prompt_capture = tmp / f"{name}-capture.md"
        bin_dir = tmp / f"{name}-bin"
        bin_dir.mkdir()
        write_claude_text_stub(
            bin_dir / "claude",
            """\
            #!/bin/sh
            cat > "$PROMPT_CAPTURE"
            printf 'prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
            """,
        )
        helper = tmp / f"{name}-helper"
        _write_helper(helper, tmp / f"{name}-helper-args.txt", tmp / f"{name}-prose.md")
        env = os.environ.copy()
        env.update(
            {
                "DCNESS_CHAIN_ID": "chain-fixed",
                "DCNESS_RUN_ID": rid,
                "DCNESS_SESSION_ID": f"sid-{name}",
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                "PROMPT_CAPTURE": str(prompt_capture),
            }
        )
        result = subprocess.run(
            [
                str(wrapper),
                agent,
                "--prompt-file",
                str(prompt_file),
                "--project-root",
                str(project),
                "--helper",
                str(helper),
            ],
            capture_output=True,
            env=env,
            text=True,
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return prompt_capture.read_text(encoding="utf-8")

    def _assert_fixed_prefix(self, wrapper: Path, agent: str) -> tuple[str, str]:
        end_marker = f"----- END docs/plugin/agents/{agent}/{agent}-agent.md -----"
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            first = self._capture_prompt(wrapper, agent, tmp, "alpha", "run-aaaa1111")
            second = self._capture_prompt(wrapper, agent, tmp, "beta", "run-bbbb2222")
            self.assertIn(end_marker, first)
            prefix_first = first.split(end_marker)[0]
            prefix_second = second.split(end_marker)[0]
            self.assertEqual(prefix_first, prefix_second)
            for varying in ("run-aaaa1111", "sid-alpha", str(tmp / "alpha")):
                self.assertNotIn(varying, prefix_first)
            tail = first.split(end_marker)[1]
            self.assertIn(f"project/worktree root: {tmp / 'alpha'}", tail)
            self.assertIn("run id: run-aaaa1111", tail)
            self.assertIn("CALLER TASK BODY", tail)
            return first, tail

    def test_claude_worker_puts_role_guidance_before_run_context(self) -> None:
        _, tail = self._assert_fixed_prefix(CLAUDE_WORKER, "build-worker")
        self.assertIn("dcNess implementation mode: default", tail)
        self.assertNotIn("PROJECT TDD CONTRACT", tail)
        # 이전 작업 요약은 호출자 prompt 뒤에 그대로 붙는다.
        self.assertIn("[PREVIOUS_TASKS]\n- 01-foundation: foundation ready", tail)
        self.assertLess(tail.index("CALLER TASK BODY"), tail.index("[PREVIOUS_TASKS]"))

    def test_claude_validator_puts_role_guidance_before_run_context(self) -> None:
        _, tail = self._assert_fixed_prefix(CLAUDE_VALIDATOR, "impl-validator")
        self.assertIn("dcNess validation mode: default", tail)
        plugin_root = ROOT.resolve()
        self.assertIn(f"resolve from {plugin_root}/agents;", tail)
        self.assertIn(f"resolve from {plugin_root}/docs/plugin/agents/impl-validator)", tail)


if __name__ == "__main__":
    unittest.main()
