"""현재 세션에 열린 run 이 있으면 run id 없는 headless validator 는 모델 호출 전에 멈춘다."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness import ledger
from harness.session_state import transition
from tests.claude_stream_stub import write_claude_text_stub


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SID = "sid-current"
OTHER_SID = "sid-other"
RID = "run-aaaa1111"
RID2 = "run-bbbb2222"

FAKE_CODEX = """\
#!/bin/sh
[ "$1" = "--help" ] && exit 0
out=""
while [ "$#" -gt 0 ]; do
  [ "$1" = "--output-last-message" ] && out="$2"
  shift
done
printf called > "$PROVIDER_CALLED"
cat >/dev/null
printf 'Review prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
"""
FAKE_CLAUDE = """\
#!/bin/sh
printf called > "$PROVIDER_CALLED"
cat >/dev/null
printf 'Review prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
"""


class ValidatorRunIdRequiredTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.project = self.tmp / "project"
        self.project.mkdir()
        self._git("init", "-q")
        (self.project / "tracked.txt").write_text("ok\n", encoding="utf-8")
        self._git("add", "tracked.txt")
        self._git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        self.state = self.project / ".claude" / "harness-state"
        self.called = self.tmp / "provider-called"
        self.prompt = self.tmp / "prompt.md"
        self.prompt.write_text("Review.\n", encoding="utf-8")
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        codex = self.bin_dir / "codex"
        codex.write_text(FAKE_CODEX, encoding="utf-8")
        codex.chmod(0o755)
        write_claude_text_stub(self.bin_dir / "claude", FAKE_CLAUDE)

    def _git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.project, check=True, capture_output=True)

    def _open(self, sid: str, rid: str, entry_point: str = "impl") -> None:
        transition(
            sid, "run_started", run_id=rid, base_dir=self.state, entry_point=entry_point
        )

    def _run(
        self,
        provider: str,
        agent: str = "impl-validator",
        *,
        kind: str = "validator",
        cwd: Path | None = None,
        sid: str | None = SID,
        rid: str | None = None,
    ) -> subprocess.CompletedProcess:
        self.called.unlink(missing_ok=True)
        env = os.environ.copy()
        for key in ("DCNESS_SESSION_ID", "DCNESS_RUN_ID", "CLAUDE_CODE_SESSION_ID"):
            env.pop(key, None)
        env["PATH"] = f"{self.bin_dir}{os.pathsep}{env['PATH']}"
        env["PROVIDER_CALLED"] = str(self.called)
        if sid:
            env["CLAUDE_CODE_SESSION_ID"] = sid
        if rid:
            env["DCNESS_RUN_ID"] = rid
        root = cwd or self.project
        return subprocess.run(
            [
                str(SCRIPTS / f"dcness-{provider}-{kind}"), agent,
                "--prompt-file", str(self.prompt), "--project-root", str(root),
            ],
            cwd=root, env=env, capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=120,
        )

    def _assert_ran_unrecorded(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.called.exists())
        self.assertIn("NOT RECORDED", result.stderr)

    def test_open_runs_without_run_id_stop_before_provider(self) -> None:
        self._open(SID, RID)
        for opened in ([RID], [RID, RID2]):
            if RID2 in opened:
                self._open(SID, RID2)
            for provider in ("codex", "claude"):
                for agent in ("impl-validator", "architecture-validator"):
                    with self.subTest(opened=opened, provider=provider, agent=agent):
                        result = self._run(provider, agent)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertFalse(self.called.exists())
                        for rid in opened:
                            self.assertIn(f"run_id={rid} session_id={SID}", result.stderr)
                        self.assertIn(
                            "DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid>", result.stderr
                        )
                        self.assertNotIn("continuing degraded", result.stderr)
                        for rid in opened:
                            events = ledger.read_events(SID, rid, base_dir=self.state)
                            self.assertEqual([e["event"] for e in events], ["run_started"])

    def test_without_open_run_in_current_session_provider_runs(self) -> None:
        for provider in ("codex", "claude"):
            with self.subTest(provider=provider, runs="none"):
                self._assert_ran_unrecorded(self._run(provider))
        self._open(SID, RID)
        transition(SID, "run_completed", run_id=RID, base_dir=self.state)
        for provider in ("codex", "claude"):
            with self.subTest(provider=provider, runs="closed"):
                self._assert_ran_unrecorded(self._run(provider))

    def test_other_session_run_does_not_stop_review(self) -> None:
        """worktree 마다 세션이 열려도 실행 상태 폴더는 하나다. 남의 run 은 세지 않는다."""
        self._open(OTHER_SID, RID)
        worktree = self.tmp / "worktree"
        self._git("worktree", "add", "-q", str(worktree), "-b", "other")
        for provider in ("codex", "claude"):
            for cwd in (self.project, worktree):
                with self.subTest(provider=provider, cwd=cwd.name):
                    result = self._run(provider, cwd=cwd)
                    self._assert_ran_unrecorded(result)
                    self.assertNotIn(RID, result.stderr)
            with self.subTest(provider=provider, owner="worktree session"):
                self.assertNotEqual(
                    self._run(provider, cwd=worktree, sid=OTHER_SID).returncode, 0
                )
                self.assertFalse(self.called.exists())

    def test_unknown_session_does_not_stop_review(self) -> None:
        self._open(OTHER_SID, RID)
        for provider in ("codex", "claude"):
            for rid in (None, RID):
                with self.subTest(provider=provider, rid=rid):
                    self._assert_ran_unrecorded(self._run(provider, sid=None, rid=rid))

    def test_given_run_id_is_recorded(self) -> None:
        for provider, rid in (("codex", RID), ("claude", RID2)):
            with self.subTest(provider=provider):
                self._open(SID, rid)
                result = self._run(provider, rid=rid)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(self.called.exists())
                self.assertNotIn("NOT RECORDED", result.stderr)
                events = [
                    e["event"]
                    for e in ledger.read_events(SID, rid, base_dir=self.state)
                    if e.get("agent") == "impl-validator"
                ]
                self.assertEqual(events.count("step_started"), 1)
                self.assertEqual(events.count("step_completed"), 1)

    def test_worker_without_run_id_still_runs(self) -> None:
        self._open(SID, RID)
        for provider in ("codex", "claude"):
            with self.subTest(provider=provider):
                result = self._run(provider, "build-worker", kind="worker")
                self.assertTrue(self.called.exists(), result.stderr)
                self.assertIn("continuing degraded", result.stderr)


if __name__ == "__main__":
    unittest.main()
