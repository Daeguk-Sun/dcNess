"""impl-validator 재리뷰 입력: 실행 도구가 직전 receipt 정보를 붙인다.

메인이 prompt 에 적지 않아도 같은 run 의 직전 impl-validator receipt 경로·sha256·
두 candidate identity 가 validator 입력에 들어가고, 첫 라운드에는 아무것도 붙지 않는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from contextlib import redirect_stdout
from io import StringIO

from harness.hooks import (
    _subagent_start_context,
    handle_posttooluse_agent,
    handle_pretooluse_agent,
    handle_subagent_start,
)
from harness.ledger import candidate_identity, read_events, read_step_completed
from harness.session_state import transition, write_pid_current_run
from tests.claude_stream_stub import write_claude_text_stub

ROOT = Path(__file__).resolve().parents[1]
CODEX_WRAPPER = ROOT / "scripts" / "dcness-codex-validator"
CLAUDE_WRAPPER = ROOT / "scripts" / "dcness-claude-validator"
SID, RID = "sid-prev-receipt", "run-prevrcpt"
# 지침 문서도 이 이름을 언급하므로 실제로 붙은 입력의 첫 줄로 판정한다.
NOTE = "[PREVIOUS_RECEIPT] 같은 run"

# 받은 prompt 를 순번 파일로 남기고 PASS prose 를 낸다.
FAKE_CODEX = """\
#!/bin/sh
[ "$1" = "--help" ] && { echo "Usage: codex"; exit 0; }
out=""
while [ "$#" -gt 0 ]; do
  [ "$1" = "--output-last-message" ] && out="$2"
  shift
done
n=$(ls "$PROMPT_DIR" | wc -l | tr -d ' ')
cat > "$PROMPT_DIR/$n.txt"
printf 'prose\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
"""
FAKE_CLAUDE = """\
#!/bin/sh
n=$(ls "$PROMPT_DIR" | wc -l | tr -d ' ')
cat > "$PROMPT_DIR/$n.txt"
printf 'prose\\n\\n결론: PASS\\nMUST FIX: 0\\n'
"""


def _git(project: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=project, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _commit(project: Path, text: str) -> tuple[str, str]:
    (project / "tracked.txt").write_text(text, encoding="utf-8")
    _git(project, "add", "tracked.txt")
    _git(project, "commit", "-qm", text)
    return _git(project, "rev-parse", "HEAD"), _git(project, "rev-parse", "HEAD^{tree}")


class WrapperPreviousReceiptTests(unittest.TestCase):
    # 마감 run 이 아닌 일반 /impl run 에서 wrapper 가 step 을 직접 연다.
    def _two_rounds(self, wrapper: Path) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "my project"
            project.mkdir()
            _git(project, "init", "-q")
            state_base = project / ".claude" / "harness-state"
            transition(SID, "run_started", run_id=RID, base_dir=state_base,
                       entry_point="impl", lane="lite")
            prompt_dir = tmp / "prompts"
            prompt_dir.mkdir()
            prompt = tmp / "prompt.md"
            prompt.write_text("이번 finding 만 다시 봐 주세요.\n", encoding="utf-8")
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            if wrapper == CODEX_WRAPPER:
                (bin_dir / "codex").write_text(FAKE_CODEX, encoding="utf-8")
                (bin_dir / "codex").chmod(0o755)
            else:
                write_claude_text_stub(bin_dir / "claude", FAKE_CLAUDE)
            env = os.environ.copy()
            env.pop("DCNESS_SESSION_ID", None)
            env.update({
                "CLAUDE_CODE_SESSION_ID": SID,
                "DCNESS_RUN_ID": RID,
                "PROMPT_DIR": str(prompt_dir),
                "PATH": f"{bin_dir}{os.pathsep}{env.get('PATH', '')}",
            })
            root = str(project.resolve())
            heads = []
            _commit(project, "interrupted")
            transition(SID, "step_started", run_id=RID, base_dir=state_base,
                       agent="impl-validator", mode=None, **candidate_identity(project))
            for text in ("round1\n", "round2\n"):
                heads.append(_commit(project, text))
                if len(heads) == 2:
                    # A caller may already have frozen this exact revision.
                    transition(SID, "step_started", run_id=RID, base_dir=state_base,
                               agent="impl-validator", mode=None, **candidate_identity(project))
                result = subprocess.run(
                    [str(wrapper), "impl-validator", "--prompt-file", str(prompt),
                     "--project-root", str(project)],
                    capture_output=True, env=env, text=True, cwd=project, timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

            first = (prompt_dir / "0.txt").read_text(encoding="utf-8")
            second = (prompt_dir / "1.txt").read_text(encoding="utf-8")
            self.assertNotIn(NOTE, first)
            prior = read_step_completed(SID, RID, base_dir=state_base)[0]
            self.assertEqual(prior["candidate_head"], heads[0][0])
            events = read_events(SID, RID, base_dir=state_base)
            self.assertEqual([e["event"] for e in events if e["event"].startswith("step_")],
                             ["step_started", "step_aborted", "step_started", "step_completed",
                              "step_started", "step_completed"])
            self.assertIn(NOTE, second)
            self.assertIn(prior["prose_file"], second)
            self.assertIn(prior["sha256"], second)
            for head, tree in heads:
                self.assertIn(f"{head} / {tree} / {root}", second)

    def test_codex_wrapper_attaches_previous_receipt_only_on_rereview(self) -> None:
        self._two_rounds(CODEX_WRAPPER)

    def test_claude_wrapper_attaches_previous_receipt_only_on_rereview(self) -> None:
        self._two_rounds(CLAUDE_WRAPPER)


class SubagentStartPreviousReceiptTests(unittest.TestCase):
    cc_pid = 54321

    def _round(self, base: Path, project: Path, n: int) -> str:
        """foreground Agent 한 라운드: PreToolUse → SubagentStart → PostToolUse. 주입 context 를 돌려준다."""
        tool = {"session_id": SID, "tool_use_id": f"tool-{n}", "tool_name": "Agent",
                "tool_input": {"subagent_type": "impl-validator"}}
        handle_pretooluse_agent(tool, cc_pid=self.cc_pid, base_dir=base)
        out = StringIO()
        with redirect_stdout(out):
            handle_subagent_start({"session_id": SID, "agent_id": f"agent-{n}",
                                   "agent_type": "impl-validator", "cwd": str(project)},
                                  cc_pid=self.cc_pid, base_dir=base)
        done = {**tool, "tool_response": {"status": "completed", "content": [
            {"type": "text", "text": "prose\n\n결론: FAIL\nMUST FIX: 1\n"}]}}
        with redirect_stdout(StringIO()):
            handle_posttooluse_agent(done, cc_pid=self.cc_pid, base_dir=base)
        emitted = out.getvalue()
        return json.loads(emitted)["hookSpecificOutput"]["additionalContext"] if emitted else ""

    def test_foreground_agent_gets_previous_receipt_only_on_rereview(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            project = Path(td)
            _git(project, "init", "-q")
            base = project / ".claude" / "harness-state"
            transition(SID, "session_initialized", base_dir=base)
            transition(SID, "run_started", run_id=RID, base_dir=base,
                       entry_point="impl", lane="lite")
            write_pid_current_run(self.cc_pid, RID, base_dir=base)
            head, tree = _commit(project, "round1\n")

            self.assertNotIn(NOTE, self._round(base, project, 1))
            receipt = read_step_completed(SID, RID, base_dir=base)[0]
            _commit(project, "round2\n")
            rereview = self._round(base, project, 2)

            self.assertIn(NOTE, rereview)
            self.assertIn(receipt["prose_file"], rereview)
            self.assertIn(receipt["sha256"], rereview)
            self.assertIn(f"직전 candidate HEAD/tree/workspace root: {head} / {tree}", rereview)
            # chain 이 연 run 처럼 메인 매핑이 없어도 메인이 begin-step 으로 연 run 을 쓴다.
            transition(SID, "step_started", run_id=RID, base_dir=base,
                       agent="impl-validator", mode=None)
            payload = {"cwd": str(project)}
            self.assertIn(NOTE, "\n".join(_subagent_start_context(
                "impl-validator", payload, sid=SID, rid="", base_dir=base
            )))
            # 다른 agent 에는 붙이지 않는다.
            self.assertNotIn(NOTE, "\n".join(_subagent_start_context(
                "build-worker", payload, sid=SID, rid=RID, base_dir=base
            )))


if __name__ == "__main__":
    unittest.main()
