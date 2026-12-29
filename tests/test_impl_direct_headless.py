"""Direct /impl one-shot headless ownership and lifecycle contracts."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import textwrap
import unittest
from unittest import mock

from tests.claude_stream_stub import write_claude_text_stub


ROOT = Path(__file__).resolve().parents[1]
CHAIN = ROOT / "scripts" / "dcness-implementation-chain"
PASS_REPORT = """\
구현 전 `python3 -m unittest tests.test_count` 는 count 명령이 없어 종료 코드 1 로 실패했습니다.
구현 후 같은 명령이 종료 코드 0 으로 통과했습니다.

결론: PASS
"""


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _write_executable(path: Path, body: str) -> None:
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class DirectHeadlessImplTests(unittest.TestCase):
    def _fixture(self, base: Path) -> tuple[Path, Path]:
        primary = base / "primary"
        worktree = base / "worktree"
        primary.mkdir()
        _git(primary, "init", "-q", "-b", "main")
        _git(primary, "config", "user.name", "dcNess Test")
        _git(primary, "config", "user.email", "dcness-test@example.invalid")
        (primary / "README.md").write_text("fixture\n", encoding="utf-8")
        (primary / "docs" / "epics").mkdir(parents=True)
        (primary / "docs" / "epics" / "issue-1192.md").write_text(
            "# fixture design\n",
            encoding="utf-8",
        )
        _git(primary, "add", ".")
        _git(primary, "commit", "-qm", "fixture")
        _git(
            primary,
            "worktree",
            "add",
            "-q",
            "-b",
            "fix/issue1192_fixture",
            str(worktree),
            "main",
        )
        return primary, worktree

    def _provider_bin(self, base: Path) -> Path:
        bin_dir = base / "bin"
        bin_dir.mkdir(exist_ok=True)
        write_claude_text_stub(
            bin_dir / "claude",
            """\
            #!/bin/sh
            count="$(cat "$PROVIDER_COUNT" 2>/dev/null || printf 0)"
            count=$((count + 1))
            printf '%s' "$count" > "$PROVIDER_COUNT"
            cat > "$PROMPT_CAPTURE"
            [ -z "${WORKER_EDIT:-}" ] || sh -c "$WORKER_EDIT" >/dev/null
            printf '%s' "$FINAL_REPORT"
            """,
        )
        _write_executable(
            bin_dir / "codex",
            """\
            #!/bin/sh
            if [ "${1:-}" = "--help" ]; then
              printf 'codex fixture\\n'
              exit 0
            fi
            if [ "${CODEX_EXIT_CODE:-0}" -ne 0 ]; then
              exit "$CODEX_EXIT_CODE"
            fi
            output=""
            previous=""
            for argument in "$@"; do
              if [ "$previous" = "--output-last-message" ]; then
                output="$argument"
                break
              fi
              previous="$argument"
            done
            [ -n "$output" ] || exit 2
            count="$(cat "$PROVIDER_COUNT" 2>/dev/null || printf 0)"
            count=$((count + 1))
            printf '%s' "$count" > "$PROVIDER_COUNT"
            cat > "$PROMPT_CAPTURE"
            printf '%s' "$FINAL_REPORT" > "$output"
            """,
        )
        return bin_dir

    def _launch(
        self,
        *,
        primary: Path,
        project: Path,
        base: Path,
        provider: str | None = "claude-headless",
        codex_exit_code: int = 0,
        extra_args: tuple[str, ...] = (),
        run_id: str = "",
        limits: tuple[int, int] | None = None,
        final_report: str = PASS_REPORT,
    ) -> subprocess.CompletedProcess[str]:
        prompt = base / "prompt.md"
        prompt.write_text(
            "\n".join(
                [
                    "target: issue #1192 fixture",
                    "confirmed_choice: complex upfront-headless",
                    "scope: README.md",
                    "test: no product mutation in fixture",
                    "ssot_pointer: README.md",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        bin_dir = self._provider_bin(base)
        env = os.environ.copy()
        env.update(
            {
                "DCNESS_FORCE_ENABLE": "1",
                "DCNESS_SESSION_ID": "sid-direct-impl",
                "CODEX_EXIT_CODE": str(codex_exit_code),
                "FINAL_REPORT": final_report,
                "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                "PROMPT_CAPTURE": str(base / "provider-prompt.md"),
                "PROVIDER_COUNT": str(base / "provider-count.txt"),
            }
        )
        # 이어 쓸 run 은 메인이 chain 출력의 run id 로 명시한다 (#1397).
        env.pop("DCNESS_RUN_ID", None)
        if run_id:
            env["DCNESS_RUN_ID"] = run_id
        for name in ("CODEX", "CLAUDE"):
            env.pop(f"DCNESS_{name}_TIMEOUT", None)
            env.pop(f"DCNESS_{name}_IDLE_TIMEOUT", None)
            if limits is not None:
                env[f"DCNESS_{name}_TIMEOUT"] = str(limits[0])
                env[f"DCNESS_{name}_IDLE_TIMEOUT"] = str(limits[1])
        command = [
            str(CHAIN),
            "build-worker",
            "--direct-run",
            "--prompt-file",
            str(prompt),
            "--issue-num",
            "1192",
            "--project-root",
            str(project),
            "--helper",
            str(ROOT / "scripts" / "dcness-helper"),
            *extra_args,
        ]
        if provider is not None:
            command[3:3] = [
                "--provider",
                provider,
                "--provider-provenance",
                "explicit",
            ]
        result = subprocess.run(
            command,
            cwd=project,
            capture_output=True,
            env=env,
            text=True,
            timeout=30,
        )
        self.provider_count = base / "provider-count.txt"
        self.prompt_capture = base / "provider-prompt.md"
        return result

    def _launch_with_report(
        self, provider: str, report: str
    ) -> tuple[subprocess.CompletedProcess[str], list[str], list[dict]]:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                # headless-chain 은 codex-headless 를 먼저 실행한다.
                provider={"codex-headless": "headless-chain"}.get(provider, provider),
                final_report=report,
            )
            run_root = (
                primary / ".claude/harness-state/.sessions/sid-direct-impl/runs"
            )
            (run_dir,) = run_root.glob("run-*")
            events = [
                json.loads(line)
                for line in (run_dir / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            for event in events:
                if event["event"] == "step_completed":
                    event["prose"] = Path(event["prose_file"]).read_text(encoding="utf-8")
            files = sorted(path.name for path in run_dir.glob("build-*.md"))
        return result, files, events

    def test_pass_completes_with_evidence_only_in_the_final_report(self) -> None:
        for provider in ("codex-headless", "claude-headless"):
            with self.subTest(provider=provider):
                result, files, events = self._launch_with_report(provider, PASS_REPORT)

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(
                    f"IMPLEMENTATION_COMPLETED provider={provider}", result.stderr
                )
                self.assertEqual(files, ["build-worker.md"])
                self.assertEqual(events[-1]["event"], "step_completed")
                self.assertIn("구현 전", events[-1]["prose"])
                self.assertIn("종료 코드 1", events[-1]["prose"])

    def test_empty_or_unconcluded_report_is_never_completed(self) -> None:
        for provider in ("codex-headless", "claude-headless"):
            for report in ("", "작업을 마쳤습니다.\n"):
                with self.subTest(provider=provider, report=report):
                    result, _, events = self._launch_with_report(provider, report)

                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertNotIn("IMPLEMENTATION_COMPLETED", result.stderr)
                    self.assertNotIn(
                        "step_completed", [event["event"] for event in events]
                    )

    def test_direct_one_shot_creates_lite_run_and_opposite_review_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-direct-impl"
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
            self.assertEqual(events[0]["lane"], "lite")
            self.assertEqual(events[0]["issue_num"], 1192)
            self.assertEqual(events[2]["provider"], "claude-headless")
            self.assertIn(
                "IMPLEMENTATION_COMPLETED provider=claude-headless "
                "review_provider=codex fallback=none",
                result.stderr,
            )
            prompt = self.prompt_capture.read_text(encoding="utf-8")
            self.assertIn("target: issue #1192 fixture", prompt)
            self.assertIn("canonical run directory:", prompt)

            repeated = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                run_id=run_dirs[0].name,
            )
            self.assertEqual(repeated.returncode, 0, repeated.stderr)
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "1")

            unsafe_rework = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                extra_args=("--rework",),
            )
            self.assertEqual(unsafe_rework.returncode, 2)
            self.assertIn(
                "--rework requires --resume-provider",
                unsafe_rework.stderr,
            )
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "1")

            rework = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                provider=None,
                extra_args=(
                    "--rework",
                    "--resume-provider",
                    "claude-headless",
                ),
                run_id=run_dirs[0].name,
            )
            self.assertEqual(rework.returncode, 0, rework.stderr)
            self.assertEqual(self.provider_count.read_text(encoding="utf-8"), "2")
            rework_events = [
                json.loads(line)
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                [event["event"] for event in rework_events],
                [
                    "run_started",
                    "step_started",
                    "step_completed",
                    "step_started",
                    "step_completed",
                ],
            )
            self.assertEqual(rework_events[-1]["provider"], "claude-headless")

    def test_design_doc_rework_reuses_completed_run_without_repassing_doc(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                extra_args=("--design-doc", "docs/epics/issue-1192.md"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-direct-impl"
                / "runs"
            )
            run_dirs = list(run_root.glob("run-*"))
            self.assertEqual(len(run_dirs), 1)
            initial_events = [
                json.loads(line)
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                Path(initial_events[0]["design_doc"]).resolve(),
                (worktree / "docs" / "epics" / "issue-1192.md").resolve(),
            )
            self.assertNotIn("lane", initial_events[0])

            rework = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                provider=None,
                extra_args=(
                    "--rework",
                    "--resume-provider",
                    "claude-headless",
                ),
                run_id=run_dirs[0].name,
            )
            self.assertEqual(rework.returncode, 0, rework.stderr)
            self.assertEqual(len(list(run_root.glob("run-*"))), 1)
            events = [
                json.loads(line)
                for line in (run_dirs[0] / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                [event["event"] for event in events],
                [
                    "run_started",
                    "step_started",
                    "step_completed",
                    "step_started",
                    "step_completed",
                ],
            )
            self.assertEqual(events[-1]["provider"], "claude-headless")

    def _rework_that_edits_a_mockup(
        self, *, grant: str | None, commit_plan: bool = True
    ) -> tuple[subprocess.CompletedProcess[str], list[dict]]:
        """계획에 없던 목업을 고치라는 재작업. grant 는 재작업 전에 메인이 계획에 더하는 경로다."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)
            plan = worktree / "docs" / "epics" / "issue-1192.md"
            plan.write_text("### 수정 허용\n- src/\n", encoding="utf-8")
            _git(worktree, "commit", "-qam", "plan")
            first = self._launch(
                primary=primary, project=worktree, base=base,
                extra_args=("--design-doc", "docs/epics/issue-1192.md"),
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            (run_dir,) = (
                primary / ".claude/harness-state/.sessions/sid-direct-impl/runs"
            ).glob("run-*")
            if grant:
                with plan.open("a", encoding="utf-8") as handle:
                    handle.write(f"- {grant}\n")
                if commit_plan:
                    _git(worktree, "commit", "-qam", "plan scope")
            edit = (
                "mkdir -p src docs/design-variants/screens"
                " && echo app > src/editor.py"
                " && echo mock > docs/design-variants/screens/s30.html"
                " && git add src docs/design-variants && git commit -qm rework"
            )
            with mock.patch.dict(os.environ, {"WORKER_EDIT": edit}):
                rework = self._launch(
                    primary=primary, project=worktree, base=base, provider=None,
                    extra_args=("--rework", "--resume-provider", "claude-headless"),
                    run_id=run_dir.name,
                )
            events = [
                json.loads(line)
                for line in (run_dir / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            return rework, events

    def test_rework_outside_the_plan_scope_is_still_blocked_after_the_work(self) -> None:
        rework, events = self._rework_that_edits_a_mockup(grant=None)

        self.assertEqual(rework.returncode, 1, rework.stderr)
        self.assertIn("docs/design-variants/screens/s30.html", rework.stderr)
        self.assertEqual(events[-1]["event"], "blocked")
        self.assertEqual(events[-1]["category"], "worker_boundary")

    def test_same_rework_completes_after_the_plan_scope_is_corrected(self) -> None:
        rework, events = self._rework_that_edits_a_mockup(
            grant="docs/design-variants/screens/s30.html"
        )

        self.assertEqual(rework.returncode, 0, rework.stderr)
        self.assertNotIn("blocked", [event["event"] for event in events])
        self.assertEqual(events[-1]["event"], "step_completed")

    def test_plan_correction_must_be_a_committed_file_path(self) -> None:
        """폴더 경로나 커밋하지 않은 계획 수정은 문서 쓰기를 열지 않는다."""
        mockup = "docs/design-variants/screens/s30.html"
        for grant, commit_plan in (("docs/design-variants/screens/", True), (mockup, False)):
            with self.subTest(grant=grant, commit_plan=commit_plan):
                rework, _events = self._rework_that_edits_a_mockup(
                    grant=grant, commit_plan=commit_plan
                )
                self.assertEqual(rework.returncode, 1, rework.stderr)
                self.assertIn("category=boundary_violation", rework.stderr)

    def test_direct_pre_mutation_failure_falls_back_and_reports_actual_provider(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                provider="headless-chain",
                codex_exit_code=1,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(
                "provider codex-headless failed before workspace mutation",
                result.stderr,
            )
            self.assertIn(
                "IMPLEMENTATION_COMPLETED provider=claude-headless "
                "review_provider=codex fallback=none",
                result.stderr,
            )
            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-direct-impl"
                / "runs"
            )
            run_dir = next(run_root.glob("run-*"))
            events = [
                json.loads(line)
                for line in (run_dir / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(events[-1]["provider"], "claude-headless")

    def test_direct_codex_success_routes_review_to_claude(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, worktree = self._fixture(base)

            result = self._launch(
                primary=primary,
                project=worktree,
                base=base,
                provider="headless-chain",
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(
                "IMPLEMENTATION_COMPLETED provider=codex-headless "
                "review_provider=claude fallback=none",
                result.stderr,
            )
            run_root = (
                primary
                / ".claude"
                / "harness-state"
                / ".sessions"
                / "sid-direct-impl"
                / "runs"
            )
            run_dir = next(run_root.glob("run-*"))
            events = [
                json.loads(line)
                for line in (run_dir / "ledger.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(events[-1]["provider"], "codex-headless")

    def test_worker_prompt_shows_applied_limits_and_start_time(self) -> None:
        for provider in ("codex-headless", "claude-headless"):
            for limits, total, idle in ((None, 3000, 900), ((1234, 321), 1234, 321)):
                with self.subTest(provider=provider, limits=limits):
                    with tempfile.TemporaryDirectory() as td:
                        base = Path(td)
                        primary, worktree = self._fixture(base)
                        # 프롬프트의 시각은 초 단위이므로 비교 하한도 초 단위로 내린다.
                        before = datetime.now(timezone.utc).replace(microsecond=0)
                        result = self._launch(
                            primary=primary,
                            project=worktree,
                            base=base,
                            # headless-chain 은 Codex 를 먼저 실행한다.
                            provider=(
                                "headless-chain"
                                if provider == "codex-headless"
                                else provider
                            ),
                            limits=limits,
                        )
                        after = datetime.now(timezone.utc)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn(
                            f"IMPLEMENTATION_COMPLETED provider={provider} ",
                            result.stderr,
                        )
                        prompt = self.prompt_capture.read_text(encoding="utf-8")

                    started = re.search(r"^attempt started at: (\S+)$", prompt, re.M)
                    self.assertIsNotNone(started, prompt[-2000:])
                    started_at = datetime.strptime(
                        started.group(1), "%Y-%m-%dT%H:%M:%S%z"
                    )
                    self.assertLessEqual(before, started_at)
                    self.assertLessEqual(started_at, after)
                    ends = re.search(r"^attempt ends at: (\S+)$", prompt, re.M)
                    self.assertIsNotNone(ends, prompt[-2000:])
                    ends_at = datetime.strptime(ends.group(1), "%Y-%m-%dT%H:%M:%S%z")
                    self.assertEqual((ends_at - started_at).total_seconds(), total)
                    self.assertEqual(ends_at.utcoffset(), started_at.utcoffset())
                    self.assertIn(f"\nattempt time limit: {total} seconds\n", prompt)
                    self.assertIn(
                        "\nno-progress limit (no output or git status change): "
                        f"{idle} seconds\n",
                        prompt,
                    )
                    for phrase in (
                        "system clock",
                        "without skipping required checks",
                        "completion criteria are met",
                    ):
                        self.assertIn(phrase, prompt)
                    if provider == "claude-headless":
                        fixed_end = prompt.index(
                            "----- END docs/plugin/agents/build-worker/"
                            "build-worker-agent.md -----"
                        )
                        self.assertGreater(started.start(), fixed_end)

    def test_worker_prompt_leaves_journey_procedures_in_a_reachable_guide(self) -> None:
        for provider in ("codex-headless", "claude-headless"):
            with self.subTest(provider=provider), tempfile.TemporaryDirectory() as td:
                base = Path(td)
                primary, worktree = self._fixture(base)
                result = self._launch(
                    primary=primary,
                    project=worktree,
                    base=base,
                    provider=(
                        "headless-chain" if provider == "codex-headless" else provider
                    ),
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(
                    f"IMPLEMENTATION_COMPLETED provider={provider} ", result.stderr
                )
                prompt = self.prompt_capture.read_text(encoding="utf-8")

                for detail in (
                    "매니페스트",  # 매니페스트 작성
                    "JOURNEY_ENV_PREFLIGHT",  # 환경 사전 확인
                    "requirements[].probe",
                    "dcness-product-journey",  # 수렴 반복
                    "실행 → 관찰 → 수정·커밋 → 재실행",
                ):
                    self.assertNotIn(detail, prompt)

                # 프롬프트가 알려 준 기준 폴더에서 본문의 상대 링크가 실제 파일로 이어진다.
                link = re.search(r"\]\((references/journey\.md)\)", prompt)
                self.assertIsNotNone(link)
                folder = re.search(
                    r"links in docs/plugin/agents/build-worker/build-worker-agent\.md "
                    r"resolve from (.+)\)$",
                    prompt,
                    re.M,
                )
                self.assertIsNotNone(folder)
                self.assertTrue((Path(folder.group(1)) / link.group(1)).is_file())

    def test_direct_initial_launch_refuses_default_branch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            primary, _ = self._fixture(base)

            result = self._launch(
                primary=primary,
                project=primary,
                base=base,
            )

            self.assertEqual(result.returncode, 2)
            self.assertIn("enter an isolated feature worktree first", result.stderr)
            self.assertFalse(
                (
                    primary
                    / ".claude"
                    / "harness-state"
                    / ".sessions"
                    / "sid-direct-impl"
                ).exists()
            )


if __name__ == "__main__":
    unittest.main()
