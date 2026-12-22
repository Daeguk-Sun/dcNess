"""Smoke tests for the Codex validator wrapper."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from harness.ledger import candidate_identity
from harness.session_state import transition


ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts" / "dcness-codex-validator"
WORKER = ROOT / "scripts" / "dcness-codex-worker"


class CodexValidatorWrapperTests(unittest.TestCase):
    def test_embeds_plugin_skill_and_mode_before_prompt_when_installed_copy_is_stale(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this implementation.\n", encoding="utf-8")

            codex_home = tmp / "codex-home"
            skill_dir = codex_home / "skills" / "dcness-architecture-validator"
            skill_dir.mkdir(parents=True)
            skill_dir.joinpath("SKILL.md").write_text(
                "# Installed Skill\n\nSTALE_INSTALLED_CHECKLIST\n",
                encoding="utf-8",
            )

            prompt_capture = tmp / "captured-prompt.md"
            prose_capture = tmp / "captured-prose.md"
            helper_args = tmp / "helper-args.txt"
            codex_env_capture = tmp / "codex-env.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      exit 0
                    fi
                    if [ "$1" = "exec" ] && [ "${2:-}" = "--help" ]; then
                      echo "Usage: codex exec"
                      exit 0
                    fi
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat > "$PROMPT_CAPTURE"
                    printf '%s\\n%s\\n' "$DCNESS_SESSION_ID" "$DCNESS_RUN_ID" > "$CODEX_ENV_CAPTURE"
                    printf 'Codex prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "CODEX_HOME": str(codex_home),
                    "CODEX_ENV_CAPTURE": str(codex_env_capture),
                    "DCNESS_RUN_ID": "run-1234abcd",
                    "DCNESS_SESSION_ID": "sid-test",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROMPT_CAPTURE": str(prompt_capture),
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(WRAPPER),
                    "architecture-validator",
                    "SECOND",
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
            prompt = prompt_capture.read_text(encoding="utf-8")
            self.assertIn("dcNess validation agent: architecture-validator", prompt)
            self.assertIn("dcNess validation mode: SECOND", prompt)
            self.assertIn("# dcness-architecture-validator", prompt)
            skill_dir = ROOT / "codex" / "skills" / "dcness-architecture-validator"
            self.assertIn(f"skill directory (references/ paths above resolve here): {skill_dir}", prompt)
            self.assertNotIn("STALE_INSTALLED_CHECKLIST", prompt)
            self.assertIn("Review this implementation.", prompt)
            self.assertIn("stale installed skill ignored", result.stderr)
            self.assertIn("/init-dcness Core Step 5", result.stderr)
            self.assertTrue(
                helper_args.read_text(encoding="utf-8")
                .strip()
                .startswith(
                    "end-step architecture-validator SECOND "
                    "--provider codex-headless --prose-file "
                ),
            )
            self.assertEqual(
                prose_capture.read_text(encoding="utf-8"),
                'Codex prose\n\n결론: PASS\nMUST FIX: 0\n',
            )
            self.assertEqual(
                codex_env_capture.read_text(encoding="utf-8"),
                "sid-test\nrun-1234abcd\n",
            )

            source = ROOT / "codex/skills/dcness-impl-validator"
            installed = codex_home / "skills/dcness-impl-validator"
            (installed / "references").mkdir(parents=True)
            (installed / "SKILL.md").write_bytes((source / "SKILL.md").read_bytes())
            for state in ("missing", "stale", "current"):
                with self.subTest(references=state):
                    for ref in (source / "references").glob("*.md"):
                        if state != "missing":
                            (installed / "references" / ref.name).write_bytes(
                                ref.read_bytes() if state == "current" else b"old"
                            )
                    review = subprocess.run(
                        [str(WRAPPER), "impl-validator", "--prompt-file", str(prompt_file),
                         "--project-root", str(project), "--helper", str(helper)],
                        capture_output=True, env=env, text=True,
                    )
                    self.assertEqual(review.returncode, 0, review.stderr)
                    self.assertEqual("stale installed skill ignored" in review.stderr, state != "current")
                    self.assertIn(str(source), prompt_capture.read_text(encoding="utf-8"))

    def test_passes_model_and_effort_overrides_when_env_is_set(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this implementation.\n", encoding="utf-8")

            args_capture = tmp / "codex-args.txt"
            prose_capture = tmp / "captured-prose.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      echo "  -a, --ask-for-approval <APPROVAL_POLICY>"
                      exit 0
                    fi
                    printf '%s\\n' "$@" > "$ARGS_CAPTURE"
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    printf 'Codex prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    [ "$1" = "begin-step" ] && exit 0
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "ARGS_CAPTURE": str(args_capture),
                    "DCNESS_CODEX_EFFORT": "xhigh",
                    "DCNESS_CODEX_MODEL": "gpt-test-model",
                    "DCNESS_RUN_ID": "run-abcdef01",
                    "DCNESS_SESSION_ID": "sid-model",
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(WRAPPER),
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
            args = args_capture.read_text(encoding="utf-8")
            self.assertIn("-m\ngpt-test-model\n", args)
            self.assertIn("-c\nmodel_reasoning_effort=xhigh\n", args)

    def test_inherits_model_and_effort_when_env_is_unset(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this implementation.\n", encoding="utf-8")

            args_capture = tmp / "codex-args.txt"
            prose_capture = tmp / "captured-prose.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      exit 0
                    fi
                    printf '%s\\n' "$@" > "$ARGS_CAPTURE"
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    printf 'Codex prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    [ "$1" = "begin-step" ] && exit 0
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.pop("DCNESS_CODEX_EFFORT", None)
            env.pop("DCNESS_CODEX_MODEL", None)
            env.update(
                {
                    "ARGS_CAPTURE": str(args_capture),
                    "DCNESS_RUN_ID": "run-abcdef02",
                    "DCNESS_SESSION_ID": "sid-inherit",
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(WRAPPER),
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
            args = args_capture.read_text(encoding="utf-8").splitlines()
            self.assertNotIn("-m", args)
            self.assertNotIn("model_reasoning_effort=xhigh", args)

    def test_resolves_sid_rid_without_caller_env(self) -> None:
        """issue #625 — Codex subprocess PPID/env 단절 전 wrapper 가 sid/rid 를 export.

        메인은 run id 만 명시하고 세션 id 는 Claude Code 가 넣는 환경값으로 정한다 (#1397).
        """
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)
            state_base = project / ".claude" / "harness-state"
            transition(
                "sid-auto",
                "run_started",
                run_id="run-a1b2c3d4",
                base_dir=state_base,
                entry_point="impl",
            )

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this implementation.\n", encoding="utf-8")

            codex_env_capture = tmp / "codex-env.txt"
            prose_capture = tmp / "captured-prose.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      exit 0
                    fi
                    if [ "$1" = "exec" ] && [ "${2:-}" = "--help" ]; then
                      echo "Usage: codex exec"
                      exit 0
                    fi
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    printf '%s\\n%s\\n' "$DCNESS_SESSION_ID" "$DCNESS_RUN_ID" > "$CODEX_ENV_CAPTURE"
                    printf 'Codex prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    [ "$1" = "begin-step" ] && exit 0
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.pop("DCNESS_SESSION_ID", None)
            env.update(
                {
                    "CLAUDE_CODE_SESSION_ID": "sid-auto",
                    "DCNESS_RUN_ID": "run-a1b2c3d4",
                    "CODEX_ENV_CAPTURE": str(codex_env_capture),
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(WRAPPER),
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
            self.assertEqual(
                codex_env_capture.read_text(encoding="utf-8"),
                "sid-auto\nrun-a1b2c3d4\n",
            )

    def test_timeout_retries_once_and_logs_escalate_prose(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this implementation.\n", encoding="utf-8")

            attempts_file = tmp / "attempts.txt"
            prose_capture = tmp / "timeout-prose.md"
            helper_args = tmp / "helper-args.txt"
            wrapper_tmpdir = tmp / "wrapper-tmp"
            wrapper_tmpdir.mkdir()

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      exit 0
                    fi
                    if [ "$1" = "exec" ] && [ "${2:-}" = "--help" ]; then
                      echo "Usage: codex exec"
                      exit 0
                    fi
                    n=0
                    if [ -f "$ATTEMPTS_FILE" ]; then
                      n=$(cat "$ATTEMPTS_FILE")
                    fi
                    n=$((n + 1))
                    printf '%s' "$n" > "$ATTEMPTS_FILE"
                    sleep 30
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "ATTEMPTS_FILE": str(attempts_file),
                    "DCNESS_CODEX_TIMEOUT": "1",
                    "DCNESS_RUN_ID": "run-deadbeef",
                    "DCNESS_SESSION_ID": "sid-timeout",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROSE_CAPTURE": str(prose_capture),
                    "TMPDIR": str(wrapper_tmpdir),
                }
            )

            result = subprocess.run(
                [
                    str(WRAPPER),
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
                timeout=10,
            )

            self.assertEqual(result.returncode, 124, result.stderr)
            self.assertEqual(attempts_file.read_text(encoding="utf-8"), "2")
            self.assertIn("timed out after 1s (attempt 1/2)", result.stderr)
            self.assertIn("timed out after 1s (attempt 2/2)", result.stderr)
            self.assertTrue(
                helper_args.read_text(encoding="utf-8")
                .strip()
                .startswith(
                    "end-step impl-validator --provider codex-headless --prose-file "
                ),
            )
            prose = prose_capture.read_text(encoding="utf-8")
            self.assertIn("did not finish within 1s", prose)
            self.assertTrue(prose.rstrip().endswith("ESCALATE"))
            # issue #723 — the timeout/retry path must clean up its temp files so
            # no residue pollutes the next run (the EXIT trap fires on exit 124).
            residue = sorted(p.name for p in wrapper_tmpdir.iterdir())
            self.assertEqual(
                residue, [], f"wrapper left temp residue after timeout: {residue}"
            )


class CodexValidatorStepLifecycleTests(unittest.TestCase):
    """Codex validator 경로도 Claude Agent 경로처럼 시작·완료 step 기록을 남긴다."""

    FAKE_CODEX = textwrap.dedent(
        """\
        #!/bin/sh
        if [ "$1" = "--help" ]; then
          echo "Usage: codex [OPTIONS]"
          exit 0
        fi
        if [ "$1" = "exec" ] && [ "${2:-}" = "--help" ]; then
          echo "Usage: codex exec"
          exit 0
        fi
        out=""
        while [ "$#" -gt 0 ]; do
          case "$1" in
            --output-last-message)
              out="$2"
              shift 2
              ;;
            *)
              shift
              ;;
          esac
        done
        cat >/dev/null
        __MUTATION__
        printf 'Codex prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
        """
    )

    def _run(
        self,
        *,
        begin_first: bool,
        mutation: str = "",
        setup: str = "",
        extra_env: dict[str, str] | None = None,
    ) -> tuple[subprocess.CompletedProcess, list[dict]]:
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
            if setup:
                subprocess.run(["/bin/sh", "-c", setup], cwd=project, check=True)
            state_base = project / ".claude" / "harness-state"
            sid, rid = "sid-lifecycle", "run-1349abcd"
            transition(
                sid,
                "run_started",
                run_id=rid,
                base_dir=state_base,
                entry_point="impl",
                lane="lite",
            )
            if begin_first:
                transition(
                    sid,
                    "step_started",
                    run_id=rid,
                    base_dir=state_base,
                    agent="impl-validator",
                    mode=None,
                    **candidate_identity(project),
                )

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this implementation.\n", encoding="utf-8")
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(self.FAKE_CODEX.replace("__MUTATION__", mutation), encoding="utf-8")
            codex.chmod(0o755)

            env = os.environ.copy()
            env.pop("DCNESS_SESSION_ID", None)
            # 메인이 대화 맥락의 run id 를 명시하고, 세션 id 는 Claude Code 환경값을 쓴다 (#1397).
            env["CLAUDE_CODE_SESSION_ID"] = sid
            env["DCNESS_RUN_ID"] = rid
            env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
            env.update(extra_env or {})
            result = subprocess.run(
                [
                    str(WRAPPER),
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
                timeout=120,
            )
            ledger_file = state_base / ".sessions" / sid / "runs" / rid / "ledger.jsonl"
            events = []
            if ledger_file.exists():
                events = [
                    json.loads(line)
                    for line in ledger_file.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
            return result, events

    @staticmethod
    def _validator_events(events: list[dict], kind: str) -> list[dict]:
        return [
            event
            for event in events
            if event.get("event") == kind and event.get("agent") == "impl-validator"
        ]

    def test_records_step_start_and_completion_without_drift_warning(self) -> None:
        result, events = self._run(begin_first=False)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("DRIFT WARN", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_started")), 1)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 1)

    def test_reuses_step_already_started_by_caller(self) -> None:
        result, events = self._run(begin_first=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("DRIFT WARN", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_started")), 1)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 1)

    def test_untracked_build_output_is_reported_not_blocked(self) -> None:
        # 검증 중 빌드 도구가 만든 추적 안 된 파일은 차단하지 않고 메인 판단 목록으로 넘긴다.
        result, events = self._run(
            begin_first=False,
            mutation="mkdir -p .kotlin/errors && printf 'daemon\\n' > .kotlin/errors/err.log",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("BLOCKED", result.stderr)
        self.assertIn("UNTRACKED_REMAINING", result.stderr)
        self.assertIn(".kotlin/errors/err.log", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 1)

    def test_untracked_files_are_reported_when_codex_fails(self) -> None:
        # 실패한 시도가 남긴 파일도 재시도 기준선에 묻히기 전에 목록으로 넘긴다.
        result, events = self._run(
            begin_first=False,
            mutation="printf 'daemon\\n' > build.log; exit 3",
        )

        self.assertEqual(result.returncode, 1)
        self.assertIn("UNTRACKED_REMAINING", result.stderr)
        self.assertIn("build.log", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 0)

    def test_tracked_file_change_still_blocks(self) -> None:
        result, events = self._run(begin_first=False, mutation="printf 'after\\n' > tracked.txt")

        self.assertEqual(result.returncode, 1)
        self.assertIn("changed git status", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 0)

    def test_rewriting_preexisting_change_blocks(self) -> None:
        # 시작 전부터 수정·스테이징된 파일을 다시 고치면 git status 표시가 같아도 차단한다.
        cases = {
            "modified": ("printf 'dirty\\n' >> tracked.txt", "printf 'again\\n' >> tracked.txt"),
            "staged": (
                "printf 'dirty\\n' >> tracked.txt && git add tracked.txt",
                "printf 'again\\n' >> tracked.txt && git add tracked.txt",
            ),
        }
        for name, (setup, mutation) in cases.items():
            with self.subTest(case=name):
                result, events = self._run(begin_first=False, setup=setup, mutation=mutation)

                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertEqual(len(self._validator_events(events, "step_completed")), 0)

    def test_new_commit_with_clean_tree_blocks(self) -> None:
        result, events = self._run(
            begin_first=False,
            mutation=(
                "printf 'x\\n' >> tracked.txt && git add tracked.txt && "
                "git -c user.name=v -c user.email=v@v commit -qm sneaky"
            ),
        )

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("BLOCKED", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 0)

    def test_timeout_after_change_blocks_without_step_record(self) -> None:
        # 시간 초과로 끝나도 작업 공간이 바뀌었으면 완료 기록 없이 차단한다.
        result, events = self._run(
            begin_first=False,
            setup="printf 'dirty\\n' >> tracked.txt",
            mutation="printf 'again\\n' >> tracked.txt; sleep 30",
            extra_env={"DCNESS_CODEX_TIMEOUT": "1"},
        )

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("BLOCKED", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 0)

    def test_failure_or_empty_prose_after_change_reports_blocked(self) -> None:
        # 실행 실패나 빈 응답으로 끝나도 작업 공간을 바꿨으면 차단 진단을 남긴다.
        for name, tail in (("failure", "exit 3"), ("empty-prose", "exit 0")):
            with self.subTest(case=name):
                result, events = self._run(
                    begin_first=False,
                    setup="printf 'dirty\\n' >> tracked.txt",
                    mutation=f"printf 'again\\n' >> tracked.txt; {tail}",
                )

                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertEqual(len(self._validator_events(events, "step_completed")), 0)

    def test_timed_out_attempt_that_changed_files_is_not_retried(self) -> None:
        # 재시도가 첫 시도의 변경을 되돌려도 첫 시도의 변경을 놓치지 않는다.
        mutation = (
            "n=$(cat .git/attempts 2>/dev/null || echo 0); n=$((n + 1)); "
            "printf '%s' \"$n\" > .git/attempts; "
            "if [ \"$n\" = 1 ]; then printf 'again\\n' >> tracked.txt; sleep 30; fi; "
            "printf 'before\\ndirty\\n' > tracked.txt"
        )
        result, events = self._run(
            begin_first=False,
            setup="printf 'dirty\\n' >> tracked.txt",
            mutation=mutation,
            extra_env={"DCNESS_CODEX_TIMEOUT": "1"},
        )

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("BLOCKED", result.stderr)
        self.assertNotIn("attempt 2/2", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 0)

    def test_untouched_preexisting_change_is_not_blocked(self) -> None:
        result, events = self._run(begin_first=False, setup="printf 'dirty\\n' >> tracked.txt")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("BLOCKED", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 1)

    def test_staged_new_file_still_blocks(self) -> None:
        result, events = self._run(
            begin_first=False,
            mutation="printf 'x\\n' > staged.txt && git add staged.txt",
        )

        self.assertEqual(result.returncode, 1)
        self.assertIn("changed git status", result.stderr)
        self.assertEqual(len(self._validator_events(events, "step_completed")), 0)


class CodexWorkerWrapperTests(unittest.TestCase):
    @staticmethod
    def _seed_repo(path: Path) -> None:
        subprocess.run(["git", "init", "-q"], cwd=path, check=True)
        (path / "README.md").write_text("seed\n", encoding="utf-8")
        subprocess.run(["git", "add", "README.md"], cwd=path, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.email=worker@example.com",
                "-c",
                "user.name=worker",
                "commit",
                "-q",
                "-m",
                "seed",
            ],
            cwd=path,
            check=True,
        )

    @staticmethod
    def _plain_checkout_git_root(project: str) -> str:
        """The single git directory a plain checkout contributes."""
        return str(Path(project).resolve() / ".git")

    @staticmethod
    def _writable_roots_from_args(args: list[str]) -> list[str]:
        prefix = "sandbox_workspace_write.writable_roots="
        for index, arg in enumerate(args):
            if arg == "-c" and args[index + 1].startswith(prefix):
                return json.loads(args[index + 1][len(prefix) :])
        raise AssertionError(f"no writable_roots config in codex args: {args}")

    def _run_worker_for_args(
        self,
        *,
        network_access: str | None = None,
        writable_roots: list[str] | None = None,
        project_kind: str = "plain",
        project_approval: bool = False,
        gradle_opts: str | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], list[str], str]:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            if project_kind == "plain":
                self._seed_repo(project)
            elif project_kind == "worktree":
                self._seed_repo(project)
                linked = tmp / "linked"
                subprocess.run(
                    [
                        "git",
                        "worktree",
                        "add",
                        "-q",
                        str(linked),
                        "-b",
                        "linked-branch",
                    ],
                    cwd=project,
                    check=True,
                )
                project = linked
            elif project_kind != "non-git":
                raise AssertionError(f"unknown project_kind: {project_kind}")

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement the task.\n", encoding="utf-8")
            args_capture = tmp / "codex-args.txt"
            prose_capture = tmp / "captured-prose.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      echo "  -a, --ask-for-approval <APPROVAL_POLICY>"
                      exit 0
                    fi
                    printf '%s\\n' "$@" > "$ARGS_CAPTURE"
                    printf '%s' "${GRADLE_OPTS-}" > "$ARGS_CAPTURE.gradle-opts"
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    printf 'Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            for key in (
                "DCNESS_CODEX_EFFORT",
                "DCNESS_CODEX_MODEL",
                "DCNESS_CODEX_NETWORK_ACCESS",
                "DCNESS_CODEX_WRITABLE_ROOTS",
            ):
                env.pop(key, None)
            env.update(
                {
                    "ARGS_CAPTURE": str(args_capture),
                    "DCNESS_RUN_ID": "run-sandbox1",
                    "DCNESS_SESSION_ID": "sid-worker-sandbox",
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )
            if project_approval:
                from unittest.mock import patch
                from harness.codex_sandbox_permission import (
                    _save_permissions, NETWORK_ENV, WRITABLE_ROOTS_ENV,
                )
                env["HOME"] = str(tmp)
                with patch.dict(os.environ, {"HOME": str(tmp)}):
                    _save_permissions((tmp / "project").resolve(), {
                        NETWORK_ENV: "1",
                        WRITABLE_ROOTS_ENV: str((tmp / "approved cache").resolve()),
                    })

            if network_access is not None:
                env["DCNESS_CODEX_NETWORK_ACCESS"] = network_access
            if writable_roots is not None:
                env["DCNESS_CODEX_WRITABLE_ROOTS"] = os.pathsep.join(writable_roots)
            env.pop("GRADLE_OPTS", None)
            if gradle_opts is not None:
                env["GRADLE_OPTS"] = gradle_opts

            result = subprocess.run(
                [
                    str(WORKER),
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

            args = (
                args_capture.read_text(encoding="utf-8").splitlines()
                if args_capture.exists()
                else []
            )
            gradle_capture = Path(f"{args_capture}.gradle-opts")
            self.last_gradle_opts = (
                gradle_capture.read_text(encoding="utf-8")
                if gradle_capture.exists()
                else None
            )
            return result, args, str(project)

    def _capture_worker_args(
        self,
        *,
        network_access: str | None = None,
        writable_roots: list[str] | None = None,
        project_kind: str = "plain",
    ) -> tuple[list[str], str]:
        result, args, project = self._run_worker_for_args(
            network_access=network_access,
            writable_roots=writable_roots,
            project_kind=project_kind,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return args, project

    def test_worker_disables_gradle_daemon_inside_codex_sandbox(self) -> None:
        """#1226 — sandbox 안에서 뜬 Gradle 데몬이 worker 뒤까지 남아 호스트 빌드를 막지 않는다."""
        for existing, expected in (
            (None, "-Dorg.gradle.daemon=false"),
            ("-Xmx2g", "-Xmx2g -Dorg.gradle.daemon=false"),
        ):
            with self.subTest(existing=existing):
                result, _, _ = self._run_worker_for_args(gradle_opts=existing)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.last_gradle_opts, expected)

    def test_worker_default_sandbox_adds_canonical_run_and_git_writable_roots(
        self,
    ) -> None:
        for network_access in (None, "0", "false", "off"):
            with self.subTest(network_access=network_access):
                args, project = self._capture_worker_args(
                    network_access=network_access,
                )
                canonical_run_dir = str(
                    Path(project).resolve()
                    / ".claude"
                    / "harness-state"
                    / ".sessions"
                    / "sid-worker-sandbox"
                    / "runs"
                    / "run-sandbox1"
                )

                self.assertEqual(
                    args[:9],
                    [
                        "-a",
                        "never",
                        "-c",
                        "sandbox_workspace_write.writable_roots="
                        + json.dumps(
                            [
                                canonical_run_dir,
                                self._plain_checkout_git_root(project),
                            ],
                            ensure_ascii=False,
                        ),
                        "exec",
                        "-C",
                        project,
                        "-s",
                        "workspace-write",
                    ],
                )
                self.assertEqual(args[9], "--output-last-message")
                self.assertTrue(args[10])
                self.assertEqual(args[11:], ["-"])
                self.assertEqual(args.count("-c"), 1)

    def test_worker_adds_only_opted_in_sandbox_config_with_toml_escaping(self) -> None:
        writable_roots = [
            "/tmp/gradle cache",
            '/tmp/quoted"cache',
            "/tmp/back\\slash",
        ]

        args, project = self._capture_worker_args(
            network_access="true",
            writable_roots=writable_roots,
        )
        canonical_run_dir = str(
            Path(project).resolve()
            / ".claude"
            / "harness-state"
            / ".sessions"
            / "sid-worker-sandbox"
            / "runs"
            / "run-sandbox1"
        )

        self.assertEqual(
            args[:11],
            [
                "-a",
                "never",
                "-c",
                "sandbox_workspace_write.network_access=true",
                "-c",
                "sandbox_workspace_write.writable_roots="
                + json.dumps(
                    [
                        *writable_roots,
                        canonical_run_dir,
                        self._plain_checkout_git_root(project),
                    ],
                    ensure_ascii=False,
                ),
                "exec",
                "-C",
                project,
                "-s",
                "workspace-write",
            ],
        )
        self.assertEqual(args[11], "--output-last-message")
        self.assertTrue(args[12])
        self.assertEqual(args[13:], ["-"])

    def test_worker_sandbox_opt_ins_are_independent(self) -> None:
        writable_roots = ["/tmp/gradle cache"]
        cases = (
            (
                "network-only",
                "on",
                None,
                ["sandbox_workspace_write.network_access=true"],
            ),
            (
                "roots-only",
                None,
                writable_roots,
                [],
            ),
        )

        for name, network_access, roots, expected_configs in cases:
            with self.subTest(name=name):
                args, project = self._capture_worker_args(
                    network_access=network_access,
                    writable_roots=roots,
                )
                canonical_run_dir = str(
                    Path(project).resolve()
                    / ".claude"
                    / "harness-state"
                    / ".sessions"
                    / "sid-worker-sandbox"
                    / "runs"
                    / "run-sandbox1"
                )
                expected_configs.append(
                    "sandbox_workspace_write.writable_roots="
                    + json.dumps(
                        [
                            *(roots or []),
                            canonical_run_dir,
                            self._plain_checkout_git_root(project),
                        ],
                        ensure_ascii=False,
                    )
                )
                actual_configs = [
                    args[index + 1]
                    for index, arg in enumerate(args)
                    if arg == "-c"
                ]
                self.assertEqual(actual_configs, expected_configs)
                self.assertEqual(args.count("-c"), len(expected_configs))
                self.assertIn("workspace-write", args)

    def test_worker_receives_project_approval_and_respects_network_opt_out(self):
        for network in (None, "off"):
            result, args, _ = self._run_worker_for_args(
                project_kind="worktree", network_access=network, project_approval=True,
                writable_roots=["/tmp/caller"],
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            roots = self._writable_roots_from_args(args)
            self.assertIn("/tmp/caller", roots)
            self.assertTrue(any(root.endswith("/approved cache") for root in roots))
            self.assertEqual("sandbox_workspace_write.network_access=true" in args, network is None)

    # issue #1223 — a linked worktree keeps its real git metadata outside the
    # workspace, so the worker must open it itself or local commits fail while
    # implementation, tests and build all succeed.
    def test_worker_opens_linked_worktree_git_metadata(self) -> None:
        caller_root = "/tmp/gradle cache"

        args, project = self._capture_worker_args(
            writable_roots=[caller_root],
            project_kind="worktree",
        )
        main_repo = Path(project).parent / "project"
        roots = self._writable_roots_from_args(args)
        resolved = {str(Path(root).resolve()) for root in roots}

        self.assertIn(str((main_repo / ".git").resolve()), resolved)
        self.assertIn(
            str((main_repo / ".git" / "worktrees" / "linked").resolve()),
            resolved,
        )
        # the caller-provided root survives alongside the resolved git metadata
        self.assertIn(caller_root, roots)
        self.assertTrue(
            any(root.endswith("runs/run-sandbox1") for root in roots),
            f"canonical run dir dropped from writable roots: {roots}",
        )
        # the sandbox mode is unchanged by opening git metadata
        self.assertEqual(args[args.index("-s") + 1], "workspace-write")
        self.assertNotIn("danger-full-access", args)

    def test_worker_opens_plain_checkout_git_metadata(self) -> None:
        args, project = self._capture_worker_args()
        roots = self._writable_roots_from_args(args)
        resolved = [str(Path(root).resolve()) for root in roots]

        self.assertIn(str((Path(project) / ".git").resolve()), resolved)
        # a plain checkout has one git directory, so it is not listed twice
        self.assertEqual(len(resolved), len(set(resolved)))

    def test_worker_runs_outside_git_repository(self) -> None:
        result, _, _ = self._run_worker_for_args(project_kind="non-git")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_worker_rejects_invalid_network_access_before_codex(self) -> None:
        result, args, _project = self._run_worker_for_args(
            network_access="enabled",
        )

        self.assertEqual(result.returncode, 2)
        self.assertEqual(args, [])
        self.assertIn(
            "DCNESS_CODEX_NETWORK_ACCESS must be one of "
            "1/true/on or 0/false/off: enabled",
            result.stderr,
        )

    def test_worker_embeds_agent_docs_writes_workspace_and_stores_prose(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement the task from docs/impl.md.\n", encoding="utf-8")

            prompt_capture = tmp / "captured-prompt.md"
            args_capture = tmp / "codex-args.txt"
            prose_capture = tmp / "captured-prose.md"
            helper_args = tmp / "helper-args.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      echo "  -a, --ask-for-approval <APPROVAL_POLICY>"
                      exit 0
                    fi
                    printf '%s\\n' "$@" > "$ARGS_CAPTURE"
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat > "$PROMPT_CAPTURE"
                    mkdir -p src
                    printf 'print("ok")\\n' > src/generated.py
                    printf 'Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "ARGS_CAPTURE": str(args_capture),
                    "DCNESS_RUN_ID": "run-feedface",
                    "DCNESS_SESSION_ID": "sid-worker",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROMPT_CAPTURE": str(prompt_capture),
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(WORKER),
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
            prompt = prompt_capture.read_text(encoding="utf-8")
            self.assertIn("dcNess implementation agent: build-worker", prompt)
            self.assertIn("build-worker 지침", prompt)
            self.assertIn("Implement the task from docs/impl.md.", prompt)
            captured_args = args_capture.read_text(encoding="utf-8")
            self.assertIn("-a\nnever", captured_args)
            self.assertIn("exec", captured_args)
            self.assertIn("workspace-write", captured_args)
            self.assertTrue((project / "src" / "generated.py").exists())
            self.assertTrue(
                helper_args.read_text(encoding="utf-8")
                .strip()
                .startswith(
                    "end-step build-worker --provider codex-headless --prose-file "
                ),
            )
            self.assertEqual(
                prose_capture.read_text(encoding="utf-8"),
                'Worker prose\n\n결론: PASS\nMUST FIX: 0\n',
            )

    def test_worker_passes_model_and_effort_overrides_when_env_is_set(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement the task.\n", encoding="utf-8")

            args_capture = tmp / "codex-args.txt"
            prose_capture = tmp / "captured-prose.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      echo "  -a, --ask-for-approval <APPROVAL_POLICY>"
                      exit 0
                    fi
                    printf '%s\\n' "$@" > "$ARGS_CAPTURE"
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    printf 'Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "ARGS_CAPTURE": str(args_capture),
                    "DCNESS_CODEX_EFFORT": "high",
                    "DCNESS_CODEX_MODEL": "gpt-worker-model",
                    "DCNESS_RUN_ID": "run-abcdef03",
                    "DCNESS_SESSION_ID": "sid-worker-model",
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROSE_CAPTURE": str(prose_capture),
                }
            )

            result = subprocess.run(
                [
                    str(WORKER),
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
            self.assertIn("-m\ngpt-worker-model\n", args)
            self.assertIn("-c\nmodel_reasoning_effort=high\n", args)

    def test_worker_success_blocks_boundary_violation_without_end_step(self) -> None:
        # 범위 밖 파일을 staged 하면 차단한다. 추적 안 된 채 남은 범위 밖 파일은
        # 빌드 도구 산출물일 수 있어 차단 대신 메인 판단으로 넘긴다(test_provider_chain).
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement the task.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex"
                      exit 0
                    fi
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    mkdir -p docs
                    printf 'bad\\n' > docs/bad.md
                    git add docs/bad.md
                    printf 'Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    printf '%s\\n' "$*" > "$HELPER_ARGS"
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": "run-badbad00",
                    "DCNESS_SESSION_ID": "sid-worker",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                }
            )

            result = subprocess.run(
                [
                    str(WORKER),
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
            self.assertIn("outside build-worker boundary", result.stderr)
            self.assertFalse(helper_args.exists())

    def test_worker_does_not_block_based_on_test_filename(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement the task.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex"
                      exit 0
                    fi
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    mkdir -p src
                    printf 'export const price = 1;\\n' > src/price.ts
                    git add src/price.ts
                    printf 'Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    printf '%s\\n' "$*" > "$HELPER_ARGS"
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": "run-tddblock",
                    "DCNESS_SESSION_ID": "sid-worker",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                }
            )

            result = subprocess.run(
                [
                    str(WORKER),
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
            self.assertNotIn("TDD GUARD", result.stderr)
            self.assertTrue(helper_args.exists())

    def test_worker_success_allows_ts_impl_with_matching_test(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement the task.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex"
                      exit 0
                    fi
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    mkdir -p src
                    printf 'export const price = 1;\\n' > src/price.ts
                    printf 'test("price", () => {});\\n' > src/price.test.ts
                    printf 'Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    printf '%s\\n' "$*" > "$HELPER_ARGS"
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": "run-tddallow",
                    "DCNESS_SESSION_ID": "sid-worker",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                }
            )

            result = subprocess.run(
                [
                    str(WORKER),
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
            self.assertTrue(
                helper_args.read_text(encoding="utf-8")
                .strip()
                .startswith(
                    "end-step build-worker --provider codex-headless --prose-file "
                ),
            )

    def test_worker_failure_after_mutation_does_not_fallback_or_end_step(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement the task.\n", encoding="utf-8")
            helper_args = tmp / "helper-args.txt"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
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
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    printf '%s\\n' "$*" > "$HELPER_ARGS"
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": "run-partial1",
                    "DCNESS_SESSION_ID": "sid-worker",
                    "HELPER_ARGS": str(helper_args),
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                }
            )

            result = subprocess.run(
                [
                    str(WORKER),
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
            self.assertIn("failed after changing workspace", result.stderr)
            self.assertFalse(helper_args.exists())


class CodexValidatorWrapperMktempTests(unittest.TestCase):
    def test_mktemp_templates_use_trailing_random_field(self) -> None:
        """issue #723 — BSD(macOS) mktemp only randomizes a trailing run of X's;
        a suffix after the X-field (e.g. '.md') makes literal, colliding temp
        files. GNU mktemp on Linux CI tolerates embedded X's, so only this static
        check catches reintroduction across platforms."""
        text = WRAPPER.read_text(encoding="utf-8")
        templates = re.findall(r'mktemp\s+(?:-\S+\s+)?"([^"]+)"', text)
        self.assertTrue(
            templates, "expected at least one mktemp template in the wrapper"
        )
        for tpl in templates:
            self.assertRegex(
                tpl,
                r"X{6,}$",
                f"mktemp template must end with the trailing random field: {tpl!r}",
            )

    def test_tempfiles_unique_and_cleaned_in_isolated_tmpdir(self) -> None:
        """issue #723 — temp file creation must succeed uniquely and leave no
        residue regardless of prior TMPDIR state (deterministic across runs)."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            wrapper_tmpdir = tmp / "wrapper-tmp"
            wrapper_tmpdir.mkdir()
            # Residue a prior SIGKILLed run could leave under the broken
            # embedded-suffix template; the wrapper must not collide with it.
            seed = wrapper_tmpdir / "dcness-codex-impl-validator.XXXXXX"
            seed.write_text("stale", encoding="utf-8")

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Review this implementation.\n", encoding="utf-8")
            prose_capture = tmp / "prose.md"

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "exec" ] && [ "${2:-}" = "--help" ]; then
                      echo "Usage: codex exec"
                      exit 0
                    fi
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *)
                          shift
                          ;;
                      esac
                    done
                    cat >/dev/null
                    printf 'Codex prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    [ "$1" = "begin-step" ] && exit 0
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
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "DCNESS_RUN_ID": "run-13572468",
                    "DCNESS_SESSION_ID": "sid-iso",
                    "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    "PROSE_CAPTURE": str(prose_capture),
                    "TMPDIR": str(wrapper_tmpdir),
                }
            )

            # Two consecutive runs: the broken embedded-suffix template would make
            # the second mktemp fail with 'File exists'; trailing X's stay unique.
            for _ in range(2):
                result = subprocess.run(
                    [
                        str(WRAPPER),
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
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

            self.assertEqual(
                prose_capture.read_text(encoding="utf-8"), 'Codex prose\n\n결론: PASS\nMUST FIX: 0\n'
            )
            # Only the pre-seeded residue remains; the wrapper cleaned its own files.
            leftovers = sorted(p.name for p in wrapper_tmpdir.iterdir())
            self.assertEqual(
                leftovers,
                ["dcness-codex-impl-validator.XXXXXX"],
                f"wrapper left unexpected temp residue: {leftovers}",
            )


if __name__ == "__main__":
    unittest.main()
