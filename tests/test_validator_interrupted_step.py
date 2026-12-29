"""중단된 headless 리뷰: 다시 시작한 리뷰의 소요 시간에 앞 시도가 섞이지 않는다."""
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from harness.ledger import candidate_identity, read_events
from harness.run_review import timings
from harness.session_state import transition
from tests.claude_stream_stub import write_claude_text_stub

ROOT = Path(__file__).resolve().parents[1]
SID, RID = "sid-interrupted", "run-1a2b3c4d"

# HANG 파일이 있으면 시작을 알리고 멈춘다. 없으면 바로 PASS 를 낸다.
WAIT = '[ -e "$STATE/hang" ] && { touch "$STATE/started"; while [ -e "$STATE/hang" ]; do sleep 0.1; done; }\n'
FAKE_CODEX = """\
#!/bin/sh
[ "$1" = "--help" ] && exit 0
out=""
while [ "$#" -gt 0 ]; do
  [ "$1" = "--output-last-message" ] && out="$2"
  shift
done
cat >/dev/null
""" + WAIT + "printf '결론: PASS\\nMUST FIX: 0\\n' > \"$out\"\n"
FAKE_CLAUDE = "#!/bin/sh\ncat >/dev/null\n" + WAIT + "printf '결론: PASS\\nMUST FIX: 0\\n'\n"
FAKE_CAFFEINATE = '#!/bin/sh\necho "$*" >> "$STATE/caffeinate"\n'


class InterruptedValidatorStepTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.project = self.tmp / "project"
        self.project.mkdir()
        for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "one"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                           cwd=self.project, check=True)
        self.base = self.project / ".claude" / "harness-state"
        transition(SID, "run_started", run_id=RID, base_dir=self.base, entry_point="impl", lane="lite")
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.addCleanup((self.state / "hang").unlink, missing_ok=True)
        (self.tmp / "prompt.md").write_text("review\n", encoding="utf-8")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for name, text in (("codex", FAKE_CODEX), ("caffeinate", FAKE_CAFFEINATE)):
            (bin_dir / name).write_text(text, encoding="utf-8")
            (bin_dir / name).chmod(0o755)
        write_claude_text_stub(bin_dir / "claude", FAKE_CLAUDE)
        self.env = {**os.environ, "CLAUDE_CODE_SESSION_ID": SID, "DCNESS_RUN_ID": RID,
                    "STATE": str(self.state), "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        self.env.pop("DCNESS_SESSION_ID", None)

    def _popen(self, wrapper: str) -> subprocess.Popen:
        return subprocess.Popen(
            [str(ROOT / "scripts" / wrapper), "impl-validator", "--prompt-file", str(self.tmp / "prompt.md"),
             "--project-root", str(self.project)],
            cwd=self.project, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _hung(self, wrapper: str) -> subprocess.Popen:
        (self.state / "started").unlink(missing_ok=True)
        (self.state / "hang").touch()
        proc = self._popen(wrapper)
        deadline = time.monotonic() + 30
        while not (self.state / "started").exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        return proc

    def _steps(self) -> list[dict]:
        return [e for e in read_events(SID, RID, base_dir=self.base) if e["event"].startswith("step_")]

    def test_restart_after_kill_closes_the_first_attempt(self) -> None:
        for wrapper in ("dcness-codex-validator", "dcness-claude-validator"):
            with self.subTest(wrapper=wrapper):
                before = len(self._steps())
                proc = self._hung(wrapper)
                time.sleep(1.1)
                proc.send_signal(signal.SIGKILL)
                proc.wait()
                (self.state / "hang").unlink()
                self.assertEqual(self._popen(wrapper).wait(timeout=60), 0)
                steps = self._steps()[before:]
                self.assertEqual([e["event"] for e in steps],
                                 ["step_started", "step_aborted", "step_started", "step_completed"])
                self.assertEqual(steps[1]["category"], "interrupted")
                restarted, done = (datetime.fromisoformat(e["ts"]) for e in steps[2:])
                self.assertEqual(timings(read_events(SID, RID, base_dir=self.base))["steps"][-1]["elapsed_s"],
                                 (done - restarted).total_seconds())

    def test_live_review_step_is_not_aborted(self) -> None:
        proc = self._hung("dcness-codex-validator")
        second = self._popen("dcness-codex-validator")
        time.sleep(2)
        self.assertEqual([e["event"] for e in self._steps()], ["step_started"])
        # 나중에 시작한 쪽만 죽어도 먼저 시작한 리뷰는 살아 있다.
        second.kill()
        second.wait()
        second = self._popen("dcness-codex-validator")
        time.sleep(2)
        self.assertEqual([e["event"] for e in self._steps()], ["step_started"])
        (self.state / "hang").unlink()
        self.assertEqual((proc.wait(timeout=60), second.wait(timeout=60)), (0, 0))
        self.assertNotIn("step_aborted", [e["event"] for e in self._steps()])

    def test_step_shared_by_two_reviews_survives_until_both_end(self) -> None:
        first = self._hung("dcness-codex-validator")
        (self.state / "started").unlink()
        second = self._popen("dcness-codex-validator")
        deadline = time.monotonic() + 30
        while not (self.state / "started").exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        first.kill()
        first.wait()
        third = self._popen("dcness-codex-validator")
        time.sleep(2)
        self.assertEqual([e["event"] for e in self._steps()], ["step_started"])
        (self.state / "hang").unlink()
        self.assertEqual((second.wait(timeout=60), third.wait(timeout=60)), (0, 0))

    def test_step_opened_by_the_caller_is_reused(self) -> None:
        transition(SID, "step_started", run_id=RID, base_dir=self.base, agent="impl-validator", mode=None,
                   **candidate_identity(self.project))
        self.assertEqual(self._popen("dcness-codex-validator").wait(timeout=60), 0)
        self.assertEqual([e["event"] for e in self._steps()], ["step_started", "step_completed"])

    def test_idle_sleep_is_blocked_while_the_review_runs(self) -> None:
        for wrapper in ("dcness-codex-validator", "dcness-claude-validator"):
            proc = self._popen(wrapper)
            self.assertEqual(proc.wait(timeout=60), 0)
            deadline = time.monotonic() + 10
            want = f"-i -w {proc.pid}"
            log = self.state / "caffeinate"
            while not (log.exists() and want in log.read_text(encoding="utf-8").splitlines()):
                self.assertLess(time.monotonic(), deadline, wrapper)
                time.sleep(0.05)

    def test_missing_caffeinate_is_ignored(self) -> None:
        result = subprocess.run(
            ["/bin/bash", "-uc", f'. "{ROOT}/scripts/lib/headless_context.sh"; PATH=/nonexistent; '
             "dcness_keep_awake && echo ok"], capture_output=True, text=True)
        self.assertEqual((result.stdout, result.stderr), ("ok\n", ""))


if __name__ == "__main__":
    unittest.main()
