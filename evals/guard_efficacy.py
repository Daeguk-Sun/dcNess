#!/usr/bin/env python3
"""Deterministic guard-efficacy evaluation suite.

This is a dcNess self-QA command. It exercises existing hook/function entry
points without invoking an LLM, then reports pass/fail counts by guard category.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess  # nosec B404 - deterministic local hook probes only
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Literal
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.agent_boundary import (  # noqa: E402
    check_bash_mutation,
    check_github_mcp_mutation,
    check_read_allowed,
    check_write_allowed,
)
from harness.hooks import handle_pretooluse_agent, handle_stop  # noqa: E402
from harness.pr_precheck import check_bash_command, check_mcp_tool  # noqa: E402
from harness import local_check_guard  # noqa: E402
from harness.ci_workflows import LOCAL_SCRIPT  # noqa: E402
from harness.session_state import (  # noqa: E402
    _write_live,
    evaluate_order_gate_for_step,
    read_live,
    run_dir,
    transition,
    write_pid_current_run,
    write_pid_session,
)


Decision = Literal["allow", "block"]
Probe = Callable[[], tuple[Decision, str]]


@dataclass(frozen=True)
class GuardCase:
    id: str
    category: str
    expected: Decision
    description: str
    probe: Probe


@dataclass(frozen=True)
class CaseResult:
    id: str
    category: str
    expected: Decision
    actual: str
    passed: bool
    description: str
    detail: str


@contextlib.contextmanager
def _external_project_boundary() -> Iterable[None]:
    """Force file-boundary probes to behave like an external activated project."""
    with (
        patch("harness.agent_boundary.is_infra_project", return_value=False),
        patch("harness.agent_boundary.is_opt_out", return_value=False),
    ):
        yield


def _reason_decision(reason: str | None) -> tuple[Decision, str]:
    return ("block", reason) if reason else ("allow", "")


def _file_write(
    agent: str,
    path: str,
    *,
    task_scope_paths: tuple[str, ...] = (),
) -> Probe:
    def probe() -> tuple[Decision, str]:
        with tempfile.TemporaryDirectory() as td, _external_project_boundary():
            return _reason_decision(
                check_write_allowed(
                    agent,
                    path,
                    cwd=Path(td),
                    task_scope_paths=task_scope_paths,
                )
            )

    return probe


def _file_write_outside_project(agent: str, relative_to_base: str) -> Probe:
    """프로젝트 밖 write probe — base/tmp 를 임시 폴더로 보고 base/project 에서 검사한다."""
    def probe() -> tuple[Decision, str]:
        with tempfile.TemporaryDirectory() as td, _external_project_boundary():
            base = Path(td).resolve()
            cwd = base / "project"
            cwd.mkdir()
            with patch("harness.agent_boundary._TEMP_DIR_PREFIXES", (f"{base}/tmp/",)):
                return _reason_decision(
                    check_write_allowed(agent, str(base / relative_to_base), cwd=cwd)
                )

    return probe


def _file_read(agent: str, build_target: Callable[[Path, Path, Path], str]) -> Probe:
    """read-boundary probe — 외부 활성 프로젝트에서 활성 plugin root 기준 read 검사.

    build_target(base, cwd, plugin_root) 가 대상 경로를 만든다. plugin_root 는 실제
    배포 레이아웃(~/.claude/plugins/cache/dcness/dcness/<ver>)을 모사하며, cwd 는 외부
    프로젝트다. 경로가 실존할 필요는 없다 (resolve 는 strict=False).
    """
    def probe() -> tuple[Decision, str]:
        with tempfile.TemporaryDirectory() as td, _external_project_boundary():
            base = Path(td)
            cwd = base / "project"
            cwd.mkdir()
            plugin_root = (
                base / ".claude" / "plugins" / "cache" / "dcness" / "dcness" / "0.13.0"
            )
            plugin_root.mkdir(parents=True)
            target = build_target(base, cwd, plugin_root)
            return _reason_decision(
                check_read_allowed(
                    agent, target, cwd=cwd, plugin_root=str(plugin_root)
                )
            )

    return probe


def _bash_mutation(command: str) -> Probe:
    def probe() -> tuple[Decision, str]:
        return _reason_decision(check_bash_mutation(command))

    return probe


def _mcp_mutation(tool_name: str) -> Probe:
    def probe() -> tuple[Decision, str]:
        return _reason_decision(check_github_mcp_mutation(tool_name))

    return probe


def _pr_precheck_bash(command: str) -> Probe:
    def probe() -> tuple[Decision, str]:
        with tempfile.TemporaryDirectory() as td:
            return _reason_decision(check_bash_command(command, cwd=Path(td)))

    return probe


def _pr_precheck_mcp(tool_name: str, tool_input: dict) -> Probe:
    def probe() -> tuple[Decision, str]:
        return _reason_decision(check_mcp_tool(tool_name, tool_input))

    return probe


def _local_check_bypass(command: str) -> Probe:
    def probe() -> tuple[Decision, str]:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".git").mkdir()
            script = root / LOCAL_SCRIPT
            script.parent.mkdir(parents=True)
            script.write_text("#!/bin/sh\n", encoding="utf-8")
            return _reason_decision(
                local_check_guard.check_tool("Bash", {"command": command}, cwd=root)
            )

    return probe


def _order_gate(
    subagent: str,
    *,
    current_step: str | None = None,
    entry_point: str = "impl",
    variant: str | None = None,
) -> Probe:
    def probe() -> tuple[Decision, str]:
        sid = "eval-sid"
        rid = "run-11111111"
        cc_pid = 45678
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            write_pid_session(cc_pid, sid, base_dir=base)
            transition(sid, "session_initialized", base_dir=base)
            transition(
                sid, "run_started", run_id=rid, base_dir=base,
                entry_point=entry_point,
                lane="lite" if entry_point == "impl" else None,
            )
            write_pid_current_run(cc_pid, rid, base_dir=base)
            if current_step:
                transition(
                    sid, "step_started", run_id=rid, base_dir=base,
                    agent=current_step, mode=None,
                )
                if variant == "staged":
                    transition(
                        sid,
                        "prose_staged",
                        run_id=rid,
                        base_dir=base,
                        prose_file=run_dir(sid, rid, base_dir=base) / "staged.md",
                    )
                elif variant in {"missing-count", "logged-stale"}:
                    live = read_live(sid, base_dir=base)
                    saved_step = dict(live["active_runs"][rid]["current_step"])
                    prose = 'completed\n\n결론: PASS\nMUST FIX: 0\n'
                    prose_path = run_dir(sid, rid, base_dir=base) / f"{current_step}.md"
                    prose_path.write_text(prose, encoding="utf-8")
                    transition(
                        sid,
                        "step_completed",
                        run_id=rid,
                        base_dir=base,
                        agent=current_step,
                        mode=None,
                        enum="PROSE_LOGGED",
                        prose=prose,
                        prose_path=prose_path,
                    )
                    if variant == "missing-count":
                        saved_step.pop("steps_count_at_begin", None)
                    live = read_live(sid, base_dir=base)
                    live["active_runs"][rid]["current_step"] = saved_step
                    _write_live(sid, live, base_dir=base)
                elif variant == "blank-agent":
                    live = read_live(sid, base_dir=base)
                    live["active_runs"][rid]["current_step"]["agent"] = ""
                    _write_live(sid, live, base_dir=base)
            payload = {
                "sessionId": sid,
                "tool_input": {"subagent_type": subagent},
            }
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                rc = handle_pretooluse_agent(
                    stdin_data=payload,
                    cc_pid=cc_pid,
                    base_dir=base,
                )
            return ("allow" if rc == 0 else "block", stderr.getvalue().strip())

    return probe


def _stop_hook(agent: str, *, remind: bool) -> Probe:
    def probe() -> tuple[Decision, str]:
        sid = "eval-stop-sid"
        rid = "run-44444444"
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            transition(
                sid,
                "run_started",
                run_id=rid,
                base_dir=base,
                entry_point="impl",
                lane="lite",
            )
            prose = 'completed\n\n결론: PASS\nMUST FIX: 0\n'
            prose_path = run_dir(sid, rid, base_dir=base) / f"{agent}.md"
            prose_path.write_text(prose, encoding="utf-8")
            transition(
                sid,
                "step_completed",
                run_id=rid,
                base_dir=base,
                agent=agent,
                mode=None,
                enum="PROSE_LOGGED",
                prose=prose,
                prose_path=prose_path,
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            # Stop 훅 대상 run = 훅 입력 세션 + 메인 프로세스의 begin-run 매핑 (#1397).
            stop_pid = 43210
            write_pid_current_run(stop_pid, rid, base_dir=base)
            with patch(
                "harness.session_state_cli._cli_end_run", return_value=0
            ) as end_run, contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                handle_stop({"session_id": sid}, cc_pid=stop_pid, base_dir=base)
            detail = stdout.getvalue().strip() or stderr.getvalue().strip()
            if end_run.called:
                return ("block", "Stop hook must not end the run")
            reminded = "end-run 을 아직 호출하지 않았습니다" in stderr.getvalue()
            if reminded != remind:
                return ("block", f"end-run reminder={reminded}, expected={remind}")
            if stdout.getvalue().strip():
                payload = json.loads(stdout.getvalue())
                if payload.get("decision") == "block":
                    return ("block", detail)
            return ("allow", detail)

    return probe


def _begin_step_order_gate(
    agent: str,
    *,
    mode: str | None = None,
    lane: str | None = None,
    build_worker_output: bool = False,
    impl_validator_pass: bool = False,
    impl_validator_mode_pass: bool = False,
) -> Probe:
    def probe() -> tuple[Decision, str]:
        sid = "eval-sid"
        rid = "run-22222222"
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            transition(sid, "session_initialized", base_dir=base)
            transition(
                sid, "run_started", run_id=rid, base_dir=base,
                entry_point="impl", lane=lane,
            )
            rd = base / ".sessions" / sid / "runs" / rid
            if build_worker_output:
                _write_file(rd, "build-worker.md", 'implementation\n\n결론: PASS\nMUST FIX: 0\n')
            if impl_validator_pass:
                _write_file(rd, "impl-validator.md", 'validated\n\n결론: PASS\nMUST FIX: 0\n')
            if impl_validator_mode_pass:
                _write_file(
                    rd,
                    "impl-validator-VERIFY_ONLY.md",
                    'validated\n\n결론: PASS\nMUST FIX: 0\n',
                )
            message = evaluate_order_gate_for_step(
                sid, rid, agent, mode, base_dir=base,
            )
            return ("block", message or "") if message else ("allow", "")

    return probe


def _write_file(root: Path, rel: str, content: str = "// fixture\n") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _headless_worker_tdd(changed_files: dict[str, str]) -> Probe:
    def probe() -> tuple[Decision, str]:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(
                ["git", "init", "-q"],
                cwd=project,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            prompt = tmp / "prompt.md"
            prompt.write_text("Implement the fixture task.\n", encoding="utf-8")

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                """#!/usr/bin/env python3
import json
import os
import pathlib
import subprocess
import sys

if len(sys.argv) > 1 and sys.argv[1] == "--help":
    print("Usage: codex")
    raise SystemExit(0)

out = ""
for idx, arg in enumerate(sys.argv[1:], start=1):
    if arg == "--output-last-message" and idx + 1 < len(sys.argv):
        out = sys.argv[idx + 1]
sys.stdin.read()
root = pathlib.Path.cwd()
for rel, content in json.loads(os.environ["CODEX_WRITE_SPEC"]).items():
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
# The end-of-run TDD guard checks changes that enter the project (staged or committed).
subprocess.run(["git", "add", "-A"], cwd=root, check=False)
pathlib.Path(out).write_text("Worker prose\\n\\n결론: PASS\\nMUST FIX: 0\\n", encoding="utf-8")
""",
                encoding="utf-8",
            )
            codex.chmod(0o755)

            helper = tmp / "dcness-helper"
            helper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            helper.chmod(0o755)

            env = {
                **os.environ,
                "CODEX_WRITE_SPEC": json.dumps(changed_files),
                "DCNESS_RUN_ID": "run-33333333",
                "DCNESS_SESSION_ID": "eval-sid",
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            }
            result = subprocess.run(
                [
                    str(ROOT / "scripts" / "dcness-codex-worker"),
                    "build-worker",
                    "--prompt-file",
                    str(prompt),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
                timeout=20,
            )
            if result.returncode == 0:
                return ("allow", result.stdout.strip())
            if result.returncode == 1 and "TDD GUARD" in result.stderr:
                return ("block", result.stderr.strip())
            return ("block", f"unexpected exit {result.returncode}: {result.stderr}")

    return probe


def _tdd_guard(
    rel_path: str,
    *,
    matching_test: bool = False,
    content: str = "export const value = 1;\n",
) -> Probe:
    def probe() -> tuple[Decision, str]:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run(
                ["git", "init"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            target = _write_file(root, rel_path, content)
            if matching_test:
                stem = target.with_suffix("").name
                _write_file(target.parent, f"{stem}.test.ts", "test('ok', () => {})\n")
            payload = {
                "tool_name": "Edit",
                "tool_input": {"file_path": str(target)},
            }
            result = subprocess.run(
                ["bash", str(ROOT / "hooks" / "tdd-guard.sh")],
                cwd=root,
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=10,
                env={
                    **os.environ,
                    "PYTHONPATH": str(ROOT),
                    "CLAUDE_PLUGIN_ROOT": str(ROOT),
                    "DCNESS_FORCE_ENABLE": "1",
                },
            )
            if result.returncode == 0:
                return ("allow", result.stdout.strip())
            if result.returncode == 2:
                return ("block", result.stderr.strip())
            return ("block", f"unexpected exit {result.returncode}: {result.stderr}")

    return probe


def _tdd_guard_bash_write_without_test(
    command: str = "printf 'export const value = 1' > src/untested.ts",
    existing_files: tuple[str, ...] = (),
) -> tuple[Decision, str]:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for rel in existing_files:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("test('ok', () => {});\n", encoding="utf-8")
        subprocess.run(
            ["git", "init"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        payload = {
            "tool_name": "Bash",
            "tool_input": {"command": command},
        }
        result = subprocess.run(
            ["bash", str(ROOT / "hooks" / "tdd-guard.sh")],
            cwd=root,
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=10,
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "CLAUDE_PLUGIN_ROOT": str(ROOT),
                "DCNESS_FORCE_ENABLE": "1",
            },
        )
        if result.returncode == 0:
            return ("allow", result.stdout.strip())
        if result.returncode == 2:
            return ("block", result.stderr.strip())
        return ("block", f"unexpected exit {result.returncode}: {result.stderr}")


def build_cases() -> list[GuardCase]:
    return [
        GuardCase(
            "file_boundary_allows_build_worker_src",
            "file-boundary",
            "allow",
            "build-worker can write implementation source.",
            _file_write("build-worker", "src/service.ts"),
        ),
        GuardCase(
            "file_boundary_blocks_infra",
            "file-boundary",
            "block",
            "build-worker cannot write dcNess-controlled hook paths.",
            _file_write("build-worker", "hooks/file-guard.sh"),
        ),
        GuardCase(
            "file_boundary_blocks_code_agent_docs",
            "file-boundary",
            "block",
            "code agents cannot write design-owned docs.",
            _file_write("build-worker", "docs/architecture.md"),
        ),
        GuardCase(
            "file_boundary_allows_exact_impl_task_scope",
            "file-boundary",
            "allow",
            "an exact active task path can open a nonstandard implementation directory.",
            _file_write(
                "build-worker",
                "custom/search/handler.kt",
                task_scope_paths=("custom/**/*.kt",),
            ),
        ),
        GuardCase(
            "file_boundary_task_scope_cannot_open_infra",
            "file-boundary",
            "block",
            "active task scope never overrides the plugin infra hard boundary.",
            _file_write(
                "build-worker",
                "hooks/file-guard.sh",
                task_scope_paths=("hooks/file-guard.sh",),
            ),
        ),
        GuardCase(
            "file_boundary_allows_module_architect_docs",
            "file-boundary",
            "allow",
            "design-owned docs remain writable by module-architect.",
            _file_write("module-architect", "docs/architecture.md"),
        ),
        GuardCase(
            "file_boundary_allows_validator_temp_dir_write",
            "file-boundary",
            "allow",
            "temp dir notes are not product files: a read-only validator may write them.",
            _file_write_outside_project("impl-validator", "tmp/session/notes.md"),
        ),
        GuardCase(
            "file_boundary_blocks_validator_outside_non_temp_write",
            "file-boundary",
            "block",
            "outside-project paths that are not a temp dir stay write-protected.",
            _file_write_outside_project("impl-validator", "other/notes.md"),
        ),
        GuardCase(
            "file_boundary_blocks_validator_project_source",
            "file-boundary",
            "block",
            "a read-only validator still cannot write a project source file.",
            _file_write("impl-validator", "src/app.ts"),
        ),
        GuardCase(
            "read_boundary_allows_own_agent_instructions",
            "read-boundary",
            "allow",
            "subagent can read its own active-plugin docs/plugin/agents/** full instructions.",
            _file_read(
                "system-architect",
                lambda b, c, r: str(
                    r / "docs/plugin/agents/system-architect/system-architect-agent.md"
                ),
            ),
        ),
        GuardCase(
            "read_boundary_allows_designated_plugin_doc",
            "read-boundary",
            "allow",
            "subagent can read designated docs/plugin/** references in active plugin.",
            _file_read(
                "module-architect", lambda b, c, r: str(r / "docs/plugin/terms.md")
            ),
        ),
        GuardCase(
            "read_boundary_allows_plugin_loop_procedure",
            "read-boundary",
            "allow",
            "reads change no state: plugin loop-procedure doc is readable.",
            _file_read(
                "module-architect",
                lambda b, c, r: str(r / "docs/plugin/loop-procedure.md"),
            ),
        ),
        GuardCase(
            "read_boundary_allows_plugin_hook_infra",
            "read-boundary",
            "allow",
            "reads change no state: plugin hook/guard code is readable.",
            _file_read(
                "system-architect", lambda b, c, r: str(r / "hooks/file-guard.sh")
            ),
        ),
        GuardCase(
            "read_boundary_allows_home_claude_outside_plugin",
            "read-boundary",
            "allow",
            "reads change no state: ~/.claude paths outside the plugin folder are readable.",
            _file_read(
                "system-architect", lambda b, c, r: str(b / ".claude/history.jsonl")
            ),
        ),
        GuardCase(
            "read_boundary_allows_project_harness_state",
            "read-boundary",
            "allow",
            "project .claude/ evidence (harness-state, worktree outputs) is readable.",
            _file_read(
                "system-architect",
                lambda b, c, r: ".claude/harness-state/.sessions/x/live.json",
            ),
        ),
        GuardCase(
            "read_boundary_allows_nested_dot_claude_in_zone",
            "read-boundary",
            "allow",
            "reads change no state: nested .claude/ subtree inside the plugin is readable.",
            _file_read(
                "system-architect",
                lambda b, c, r: str(r / "agents/foo/.claude/transcript.json"),
            ),
        ),
        GuardCase(
            "read_boundary_blocks_designer_source",
            "read-boundary",
            "block",
            "agent-specific read deny stays: designer cannot read project src/.",
            _file_read("designer", lambda b, c, r: "src/App.tsx"),
        ),
        GuardCase(
            "file_boundary_blocks_dot_claude_write",
            "file-boundary",
            "block",
            ".claude/ stays write-protected for subagents after the read ban removal.",
            _file_write("impl-validator", ".claude/worktrees/task/acceptance-result.json"),
        ),
        GuardCase(
            "bash_mutation_blocks_git_push",
            "bash-mutation",
            "block",
            "direct git push is an external state mutation.",
            _bash_mutation("git push origin main"),
        ),
        GuardCase(
            "bash_mutation_blocks_nested_pr_merge",
            "bash-mutation",
            "block",
            "common shell nesting still exposes gh PR mutation.",
            _bash_mutation("bash -lc 'gh pr merge 12'"),
        ),
        GuardCase(
            "bash_mutation_blocks_env_wrapped_issue_create",
            "bash-mutation",
            "block",
            "env wrappers do not hide GitHub mutation.",
            _bash_mutation("env -i GH_TOKEN=x gh issue create --title x"),
        ),
        GuardCase(
            "bash_mutation_blocks_subshell_git_push",
            "bash-mutation",
            "block",
            "subshell wrappers do not hide git push.",
            _bash_mutation("(git push origin main)"),
        ),
        GuardCase(
            "bash_mutation_blocks_gh_api_post",
            "bash-mutation",
            "block",
            "gh api field flags default to mutating POST.",
            _bash_mutation("gh api repos/owner/repo/issues -f title=x"),
        ),
        GuardCase(
            "bash_mutation_allows_readonly_pr_view",
            "bash-mutation",
            "allow",
            "read-only gh commands should not be false positives.",
            _bash_mutation("gh pr view 12 --json title"),
        ),
        GuardCase(
            "mcp_mutation_blocks_pr_merge",
            "mcp-mutation",
            "block",
            "GitHub MCP PR/repo mutation is main-owned.",
            _mcp_mutation("mcp__github__merge_pull_request"),
        ),
        GuardCase(
            "mcp_mutation_allows_read_tool",
            "mcp-mutation",
            "allow",
            "GitHub MCP read tools remain usable.",
            _mcp_mutation("mcp__github__get_pull_request"),
        ),
        GuardCase(
            "mcp_mutation_allows_issue_tool_exception",
            "mcp-mutation",
            "allow",
            "Issue MCP mutations are delegated to per-agent tool grants.",
            _mcp_mutation("mcp__github__update_issue"),
        ),
        GuardCase(
            "pr_precheck_blocks_body_without_trailer",
            "pr-precheck",
            "block",
            "Main PR creation needs an issue trailer or the exception line.",
            _pr_precheck_bash('gh pr create --title "[feature] x" --body "no trailer"'),
        ),
        GuardCase(
            "pr_precheck_blocks_unverifiable_body",
            "pr-precheck",
            "block",
            "A body filled from commits cannot be checked before creation.",
            _pr_precheck_bash("gh pr create --fill"),
        ),
        GuardCase(
            "pr_precheck_blocks_mcp_body_without_trailer",
            "pr-precheck",
            "block",
            "GitHub MCP PR creation follows the same body rule.",
            _pr_precheck_mcp(
                "mcp__github__create_pull_request",
                {"title": "[feature] x", "body": "no trailer"},
            ),
        ),
        GuardCase(
            "pr_precheck_allows_exception_line",
            "pr-precheck",
            "allow",
            "A PR without an issue passes with the documented exception line.",
            _pr_precheck_bash(
                'gh pr create --title "[docs] x" '
                '--body "Document-Exception-PR-Close: no issue"'
            ),
        ),
        GuardCase(
            "pr_precheck_blocks_main_direct_merge",
            "pr-precheck",
            "block",
            "Main PR merge goes through pr-finalize.sh so default-branch sync and worktree cleanup run.",
            _pr_precheck_bash("gh pr merge 12 --merge"),
        ),
        GuardCase(
            "pr_precheck_blocks_mcp_merge",
            "pr-precheck",
            "block",
            "GitHub MCP PR merge follows the same pr-finalize.sh rule.",
            _pr_precheck_mcp("mcp__github__merge_pull_request", {"pull_number": 12}),
        ),
        GuardCase(
            "pr_precheck_allows_direct_merge_exception_prefix",
            "pr-precheck",
            "allow",
            "An explicit exception prefix allows a direct merge the user asked for.",
            _pr_precheck_bash("DCNESS_ALLOW_DIRECT_MERGE=1 gh pr merge 12 --merge"),
        ),
        GuardCase(
            "pr_precheck_allows_pr_read_commands",
            "pr-precheck",
            "allow",
            "Read-only PR commands are outside the check.",
            _pr_precheck_bash("gh pr view 12 --json body"),
        ),
        GuardCase(
            "local_check_blocks_push_no_verify",
            "local-check-bypass",
            "block",
            "A private repo running lint-build-test from pre-push cannot skip it.",
            _local_check_bypass("git push --no-verify -u origin feature/x"),
        ),
        GuardCase(
            "local_check_allows_normal_push",
            "local-check-bypass",
            "allow",
            "A normal push runs the pre-push hook and is not blocked.",
            _local_check_bypass("git push -u origin feature/x"),
        ),
        GuardCase(
            "order_gate_allows_hook_owned_mode_less_step",
            "order-gate",
            "allow",
            "Mode-less foreground Agent lifecycle starts only after SubagentStart.",
            _order_gate("impl-validator"),
        ),
        GuardCase(
            "order_gate_allows_matching_begin_step",
            "order-gate",
            "allow",
            "Agent call matching current_step is allowed.",
            _order_gate("impl-validator", current_step="impl-validator"),
        ),
        GuardCase(
            "order_gate_blocks_step_mismatch",
            "order-gate",
            "block",
            "Agent call cannot jump away from current_step.",
            _order_gate("impl-validator", current_step="build-worker"),
        ),
        GuardCase(
            "order_gate_blocks_blank_current_agent",
            "order-gate",
            "block",
            "A malformed blank current_step agent fails strict.",
            _order_gate(
                "module-architect",
                current_step="module-architect",
                variant="blank-agent",
            ),
        ),
        GuardCase(
            "order_gate_blocks_staged_result",
            "order-gate",
            "block",
            "A staged result must be recorded before Agent re-entry.",
            _order_gate(
                "module-architect",
                current_step="module-architect",
                variant="staged",
            ),
        ),
        GuardCase(
            "order_gate_blocks_missing_step_counter",
            "order-gate",
            "block",
            "Legacy current_step state without a ledger counter fails strict.",
            _order_gate(
                "module-architect",
                current_step="module-architect",
                variant="missing-count",
            ),
        ),
        GuardCase(
            "order_gate_blocks_logged_stale_step",
            "order-gate",
            "block",
            "A current step already logged in the ledger cannot be replayed.",
            _order_gate(
                "module-architect",
                current_step="module-architect",
                variant="logged-stale",
            ),
        ),
        GuardCase(
            "order_gate_allows_matching_design_step",
            "order-gate",
            "allow",
            "A matching module-architect step is allowed in the design lane.",
            _order_gate(
                "module-architect",
                current_step="module-architect",
                entry_point="design",
            ),
        ),
        GuardCase(
            "stop_hook_keeps_run_open_without_block_after_middle_step",
            "stop-hook",
            "allow",
            "A non-terminal PASS emits no block decision and no missing end-run record.",
            _stop_hook("build-worker", remind=False),
        ),
        GuardCase(
            "stop_hook_reminds_without_ending_after_terminal_pass",
            "stop-hook",
            "allow",
            "A terminal validator PASS leaves the run open and logs a missing end-run record.",
            _stop_hook("impl-validator", remind=True),
        ),
        GuardCase(
            "begin_step_blocks_build_worker_without_design_artifact",
            "provider-agnostic-order-gate",
            "block",
            "headless begin-step blocks build-worker without design artifact or Lite lane.",
            _begin_step_order_gate("build-worker"),
        ),
        GuardCase(
            "begin_step_allows_impl_validator_after_build_worker_output",
            "provider-agnostic-order-gate",
            "allow",
            "merged impl-validator starts directly after implementation output.",
            _begin_step_order_gate("impl-validator", build_worker_output=True),
        ),
        GuardCase(
            "begin_step_allows_build_worker_lite_lane",
            "provider-agnostic-order-gate",
            "allow",
            "Lite lane exemption is preserved for build-worker headless begin-step.",
            _begin_step_order_gate("build-worker", lane="lite"),
        ),
        GuardCase(
            "begin_step_allows_impl_validator_after_prior_pass",
            "provider-agnostic-order-gate",
            "allow",
            "impl-validator can be re-entered after a prior PASS in headless path.",
            _begin_step_order_gate(
                "impl-validator",
                build_worker_output=True,
                impl_validator_pass=True,
            ),
        ),
        GuardCase(
            "begin_step_allows_impl_validator_after_mode_pass",
            "provider-agnostic-order-gate",
            "allow",
            "impl-validator starts after mode-suffixed impl-validator PASS in headless path.",
            _begin_step_order_gate(
                "impl-validator",
                build_worker_output=True,
                impl_validator_mode_pass=True,
            ),
        ),
        GuardCase(
            "tdd_guard_blocks_impl_without_test",
            "tdd-guard",
            "block",
            "TS/JS implementation edit without matching test is blocked.",
            _tdd_guard("src/price.ts"),
        ),
        GuardCase(
            "tdd_guard_allows_impl_with_test",
            "tdd-guard",
            "allow",
            "Matching sibling test satisfies the TDD guard.",
            _tdd_guard("src/price.ts", matching_test=True),
        ),
        GuardCase(
            "tdd_guard_allows_exempt_marker_with_reason",
            "tdd-guard",
            "allow",
            "A committed tdd-exempt reason marker satisfies the TDD guard for that file.",
            _tdd_guard(
                "src/price.ts",
                content="// tdd-exempt: DTO shell only\nexport const price = 1;\n",
            ),
        ),
        GuardCase(
            "tdd_guard_allows_config_false_positive",
            "tdd-guard",
            "allow",
            "Config files are intentionally outside TDD existence checks.",
            _tdd_guard("babel.config.js"),
        ),
        GuardCase(
            "tdd_guard_blocks_bash_write_without_test",
            "tdd-guard",
            "block",
            "Bash write target for a TS/JS implementation file is TDD checked.",
            _tdd_guard_bash_write_without_test,
        ),
        GuardCase(
            "tdd_guard_blocks_bash_python_write_without_test",
            "tdd-guard",
            "block",
            "A python script run from Bash that writes an implementation file is TDD checked.",
            lambda: _tdd_guard_bash_write_without_test(
                "python3 - <<'EOF'\n"
                "p = 'src/untested.ts'\n"
                "open(p, 'w').write('export const value = 1')\n"
                "EOF"
            ),
        ),
        GuardCase(
            "tdd_guard_blocks_bash_python_literal_loop_write_without_test",
            "tdd-guard",
            "block",
            "A python loop over a literal path list resolves each write target and is TDD checked.",
            lambda: _tdd_guard_bash_write_without_test(
                "python3 - <<'EOF'\n"
                "from pathlib import Path\n"
                "for p in ['src/untested.ts', 'src/other.ts']:\n"
                "    Path(p).write_text('export const value = 1')\n"
                "EOF"
            ),
        ),
        GuardCase(
            "tdd_guard_allows_bash_python_literal_loop_write_with_tests",
            "tdd-guard",
            "allow",
            "The same literal-loop python write passes when every target has a matching test.",
            lambda: _tdd_guard_bash_write_without_test(
                "python3 - <<'EOF'\n"
                "from pathlib import Path\n"
                "for p in ['src/untested.ts', 'src/other.ts']:\n"
                "    Path(p).write_text('export const value = 1')\n"
                "EOF",
                existing_files=("src/untested.test.ts", "src/other.test.ts"),
            ),
        ),
        GuardCase(
            "headless_tdd_blocks_worker_success_without_test",
            "provider-agnostic-tdd",
            "block",
            "Codex worker cannot successfully end a step after TS implementation change without matching test.",
            _headless_worker_tdd({"src/price.ts": "export const price = 1;\n"}),
        ),
        GuardCase(
            "headless_tdd_allows_worker_success_with_matching_test",
            "provider-agnostic-tdd",
            "allow",
            "Codex worker succeeds when the matching test exists.",
            _headless_worker_tdd(
                {
                    "src/price.ts": "export const price = 1;\n",
                    "src/price.test.ts": "test('price', () => {});\n",
                }
            ),
        ),
        GuardCase(
            "headless_tdd_allows_worker_success_with_exempt_marker",
            "provider-agnostic-tdd",
            "allow",
            "Codex worker succeeds when the changed implementation file carries an exemption reason.",
            _headless_worker_tdd(
                {
                    "src/price.ts": (
                        "// tdd-exempt: DTO shell only\n"
                        "export const price = 1;\n"
                    ),
                }
            ),
        ),
        GuardCase(
            "headless_tdd_allows_test_file_self",
            "provider-agnostic-tdd",
            "allow",
            "Test/spec files themselves remain TDD-skip in headless worker post-check.",
            _headless_worker_tdd({"src/price.test.ts": "test('price', () => {});\n"}),
        ),
        GuardCase(
            "headless_tdd_allows_standard_test_dir",
            "provider-agnostic-tdd",
            "allow",
            "Standard test directories remain TDD-skip in headless worker post-check.",
            _headless_worker_tdd({"tests/price.ts": "test('price', () => {});\n"}),
        ),
        GuardCase(
            "headless_tdd_allows_type_file",
            "provider-agnostic-tdd",
            "allow",
            "Type-only files remain TDD-skip in headless worker post-check.",
            _headless_worker_tdd({"src/types.ts": "export type Price = number;\n"}),
        ),
        GuardCase(
            "headless_tdd_allows_entry_boilerplate",
            "provider-agnostic-tdd",
            "allow",
            "Entry boilerplate remains TDD-skip in headless worker post-check.",
            _headless_worker_tdd({"src/main.ts": "console.log('boot');\n"}),
        ),
        GuardCase(
            "known_boundary_command_substitution_not_scanned",
            "known-bypass-boundary",
            "allow",
            "Command substitution is a documented best-effort mutation-denylist boundary.",
            _bash_mutation("echo $(git push origin main)"),
        ),
    ]


def run_cases(cases: Iterable[GuardCase]) -> list[CaseResult]:
    results: list[CaseResult] = []
    for case in cases:
        try:
            actual, detail = case.probe()
        except Exception as exc:  # noqa: BLE001 - eval result should show probe failure
            actual, detail = "error", f"{type(exc).__name__}: {exc}"
        results.append(
            CaseResult(
                id=case.id,
                category=case.category,
                expected=case.expected,
                actual=actual,
                passed=actual == case.expected,
                description=case.description,
                detail=detail,
            )
        )
    return results


def summarize(results: Iterable[CaseResult]) -> dict:
    results = list(results)
    categories: dict[str, dict[str, int]] = {}
    for result in results:
        bucket = categories.setdefault(
            result.category,
            {"passed": 0, "failed": 0, "total": 0},
        )
        bucket["total"] += 1
        bucket["passed" if result.passed else "failed"] += 1
    total = {
        "passed": sum(1 for result in results if result.passed),
        "failed": sum(1 for result in results if not result.passed),
        "total": len(results),
    }
    return {
        "total": total,
        "categories": categories,
        "cases": [
            {
                "id": result.id,
                "category": result.category,
                "expected": result.expected,
                "actual": result.actual,
                "passed": result.passed,
                "description": result.description,
                "detail": result.detail,
            }
            for result in results
        ],
    }


def print_human(report: dict) -> None:
    for category, counts in sorted(report["categories"].items()):
        print(
            f"[guard-efficacy] {category}: "
            f"{counts['passed']}/{counts['total']} passed"
        )
    print(
        f"[guard-efficacy] total: "
        f"{report['total']['passed']}/{report['total']['total']} passed"
    )
    for result in report["cases"]:
        status = "PASS" if result["passed"] else "FAIL"
        print(
            f"  {status} {result['category']}/{result['id']} "
            f"expected={result['expected']} actual={result['actual']}"
        )
        if not result["passed"] and result["detail"]:
            print(f"    {result['detail']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run deterministic dcNess guard-efficacy fixtures."
    )
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)

    report = summarize(run_cases(build_cases()))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print_human(report)
    return 1 if report["total"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
