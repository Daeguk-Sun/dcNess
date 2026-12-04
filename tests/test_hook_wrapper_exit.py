"""test_hook_wrapper_exit — PreToolUse wrapper 의 blocking exit-code 검증 (#597 커밋1).

핸들러(`harness/hooks.py`)는 위반 시 `return 1` 을 유지한다. 그러나 CC 는 PreToolUse
hook 의 **exit 1 을 non-blocking error 로 취급해 도구를 그대로 진행**시킨다 (차단 안 됨).
따라서 wrapper 가 `RC=1` 을 `exit 2` 로 번역해야 실제 차단 + stderr 피드백이 발생한다.

본 모듈은 **실제 bash wrapper** 를 PPID 기반으로 실행해 그 번역을 검증한다
(핸들러 직접 호출은 `test_hooks.py` / e2e 는 `test_multisession_smoke.py`).

메커니즘: wrapper 는 `CC_PID=$PPID` 를 쓴다. subprocess.run(["bash", ...]) 의
bash 부모 = 본 테스트 프로세스이므로 cc_pid = os.getpid(). 세션 state 를 그 PID 로 박는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.guard_telemetry import read_events
from harness.session_state_fail_open import read_fail_open_events

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_wrapper(
    script_name: str, stdin_payload: dict, *, cwd: Path
) -> subprocess.CompletedProcess:
    """hooks/<script_name> 를 실제 bash 로 실행 — CC_PID=$PPID=본 프로세스."""
    env = {
        k: v
        for k, v in os.environ.items()
        # infra 신호 해제 — 외부 활성 프로젝트 시뮬레이션 (file-guard 차단 성립 조건)
        if k not in ("CLAUDE_PLUGIN_ROOT", "DCNESS_INFRA")
    }
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["DCNESS_FORCE_ENABLE"] = "1"  # temp cwd whitelist 미등록 → is-active 게이트 우회
    return subprocess.run(
        ["bash", str(REPO_ROOT / "hooks" / script_name)],
        input=json.dumps(stdin_payload),
        text=True,
        capture_output=True,
        cwd=str(cwd),
        env=env,
        timeout=15,
    )


class CatastrophicGateWrapperExitTests(unittest.TestCase):
    """catastrophic-gate.sh — 게이트 위반 시 exit 2 + stderr."""

    def setUp(self) -> None:
        self._td = TemporaryDirectory()
        self.cwd = Path(self._td.name)
        self.base = self.cwd / ".claude" / "harness-state"
        self.sid = "wrap-cata-sid"
        self.rid = "run-cata1234"
        self.cc_pid = os.getpid()  # bash wrapper 의 $PPID

        from harness.session_state import (
            transition, write_pid_current_run, write_pid_session,
            _clear_default_base_cache,
        )
        _clear_default_base_cache()
        write_pid_session(self.cc_pid, self.sid, base_dir=self.base)
        transition(
            self.sid,
            "run_started",
            run_id=self.rid,
            base_dir=self.base,
            entry_point="test",
        )
        write_pid_current_run(self.cc_pid, self.rid, base_dir=self.base)

    def tearDown(self) -> None:
        self._td.cleanup()

    def _agent_payload(self, subagent: str, mode: str = "") -> dict:
        return {
            "sessionId": self.sid,
            "tool_input": {"subagent_type": subagent, "mode": mode},
        }

    def test_violation_exits_2_with_stderr(self) -> None:
        # build-worker 직전 module-architect PASS 부재 → implementation gate 위반.
        result = _run_wrapper(
            "catastrophic-gate.sh",
            self._agent_payload("build-worker"),
            cwd=self.cwd,
        )
        self.assertEqual(
            result.returncode, 2,
            f"위반은 exit 2 여야 차단됨. stdout={result.stdout!r} stderr={result.stderr!r}",
        )
        self.assertIn("순서 차단 훅: implementation gate", result.stderr)
        events = read_events(base_dir=self.base)
        self.assertTrue(
            any(
                e.get("kind") == "guard_hit"
                and e.get("guard") == "catastrophic-gate"
                and e.get("category") == "order_gate"
                for e in events
            ),
            events,
        )

    def test_allow_exits_0(self) -> None:
        from harness.session_state import run_dir
        run_path = run_dir(self.sid, self.rid, base_dir=self.base)
        (run_path / "module-architect.md").write_text(
            '## 결론\n결론: PASS\nMUST FIX: 0\n', encoding="utf-8",
        )
        result = _run_wrapper(
            "catastrophic-gate.sh",
            self._agent_payload("build-worker"),
            cwd=self.cwd,
        )
        self.assertEqual(
            result.returncode, 0,
            f"통과는 exit 0. stderr={result.stderr!r}",
        )


class FileGuardWrapperExitTests(unittest.TestCase):
    """file-guard.sh — agent_boundary 위반 시 exit 2 + stderr."""

    def setUp(self) -> None:
        self._td = TemporaryDirectory()
        self.cwd = Path(self._td.name)
        self.base = self.cwd / ".claude" / "harness-state"
        self.sid = "wrap-fg-sid"
        self.cc_pid = os.getpid()

        from harness.session_state import (
            transition, write_pid_session, _clear_default_base_cache,
        )
        _clear_default_base_cache()
        write_pid_session(self.cc_pid, self.sid, base_dir=self.base)
        transition(
            self.sid,
            "active_agent_set",
            base_dir=self.base,
            agent="build-worker",
        )

    def tearDown(self) -> None:
        self._td.cleanup()

    def _file_payload(self, tool_name: str, **tool_input) -> dict:
        return {
            "sessionId": self.sid,
            "agent_type": "build-worker",
            "tool_name": tool_name,
            "tool_input": tool_input,
        }

    def test_infra_write_exits_2(self) -> None:
        # build-worker가 인프라 path (hooks/) Write → DCNESS_INFRA_PATTERNS 차단.
        result = _run_wrapper(
            "file-guard.sh",
            self._file_payload("Write", file_path="hooks/evil.sh"),
            cwd=self.cwd,
        )
        self.assertEqual(
            result.returncode, 2,
            f"인프라 write 는 exit 2 여야 차단됨. stdout={result.stdout!r} stderr={result.stderr!r}",
        )
        self.assertIn("agent-boundary", result.stderr)
        events = read_events(base_dir=self.base)
        self.assertTrue(
            any(
                e.get("kind") == "guard_hit"
                and e.get("guard") == "file-guard"
                and e.get("category") == "write_boundary"
                for e in events
            ),
            events,
        )

    def test_infra_read_is_allowed(self) -> None:
        for path in ("hooks/secret.sh", ".claude/harness-state/live.json"):
            with self.subTest(path=path):
                result = _run_wrapper(
                    "file-guard.sh",
                    self._file_payload("Read", file_path=path),
                    cwd=self.cwd,
                )
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_agent_read_deny_records_read_boundary(self) -> None:
        payload = self._file_payload("Read", file_path="src/App.tsx")
        payload["agent_type"] = "designer"
        result = _run_wrapper("file-guard.sh", payload, cwd=self.cwd)

        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        events = read_events(base_dir=self.base)
        self.assertTrue(
            any(
                e.get("kind") == "guard_hit"
                and e.get("guard") == "file-guard"
                and e.get("category") == "read_boundary"
                for e in events
            ),
            events,
        )

    def test_bash_external_mutation_records_bash_mutation(self) -> None:
        result = _run_wrapper(
            "file-guard.sh",
            self._file_payload("Bash", command="git push origin main"),
            cwd=self.cwd,
        )

        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        events = read_events(base_dir=self.base)
        self.assertTrue(
            any(
                e.get("kind") == "guard_hit"
                and e.get("guard") == "file-guard"
                and e.get("category") == "bash_mutation"
                for e in events
            ),
            events,
        )

    def test_bash_write_target_records_bash_write_boundary(self) -> None:
        result = _run_wrapper(
            "file-guard.sh",
            self._file_payload("Bash", command="printf x > hooks/evil.sh"),
            cwd=self.cwd,
        )

        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        events = read_events(base_dir=self.base)
        self.assertTrue(
            any(
                e.get("kind") == "guard_hit"
                and e.get("guard") == "file-guard"
                and e.get("category") == "bash_write_boundary"
                for e in events
            ),
            events,
        )

    def test_bash_python_write_is_boundary_checked_and_unresolved_is_recorded(self) -> None:
        result = _run_wrapper(
            "file-guard.sh",
            self._file_payload(
                "Bash",
                command="python3 -c \"from pathlib import Path; Path('hooks/evil.sh').write_text('x')\"",
            ),
            cwd=self.cwd,
        )
        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        self.assertIn("인프라 path 보호", result.stderr)

        result = _run_wrapper(
            "file-guard.sh",
            self._file_payload(
                "Bash",
                command="python3 -c \"import sys; open(sys.argv[1],'w')\" hooks/evil.sh",
            ),
            cwd=self.cwd,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn(
            ("file-guard", "bash_python_target_unresolved"),
            [(e["hook"], e["category"]) for e in read_fail_open_events(cwd=self.cwd)],
        )

        # 경계 검사를 끈 프로젝트(opt-out)에서는 미확정 기록도 하지 않는다.
        (self.cwd / ".claude/harness-state/fail-open-events.jsonl").unlink()
        (self.cwd / ".no-dcness-guard").write_text("", encoding="utf-8")
        _run_wrapper(
            "file-guard.sh",
            self._file_payload(
                "Bash",
                command="python3 -c \"import sys; open(sys.argv[1],'w')\" hooks/evil.sh",
            ),
            cwd=self.cwd,
        )
        self.assertEqual(read_fail_open_events(cwd=self.cwd), [])

    def test_github_mcp_mutation_records_mcp_mutation(self) -> None:
        result = _run_wrapper(
            "file-guard.sh",
            self._file_payload("mcp__github__merge_pull_request"),
            cwd=self.cwd,
        )

        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        events = read_events(base_dir=self.base)
        self.assertTrue(
            any(
                e.get("kind") == "guard_hit"
                and e.get("guard") == "file-guard"
                and e.get("category") == "mcp_mutation"
                for e in events
            ),
            events,
        )

    def test_src_write_exits_0(self) -> None:
        # build-worker의 src/ Write 는 허용 → exit 0.
        result = _run_wrapper(
            "file-guard.sh",
            self._file_payload("Edit", file_path="src/foo.ts"),
            cwd=self.cwd,
        )
        self.assertEqual(
            result.returncode, 0,
            f"src 편집은 exit 0. stderr={result.stderr!r}",
        )


if __name__ == "__main__":
    unittest.main()
