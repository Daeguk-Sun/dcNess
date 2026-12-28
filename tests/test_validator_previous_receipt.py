"""impl-validator 재리뷰 입력: 실행 도구가 직전 receipt 정보를 붙인다.

메인이 prompt 에 적지 않아도 같은 작업 폴더에서 이어진 직전 impl-validator receipt 경로·sha256·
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
from itertools import count
from unittest.mock import patch

from harness.hooks import (
    _subagent_start_context,
    handle_posttooluse_agent,
    handle_pretooluse_agent,
    handle_subagent_start,
)
from harness.ledger import (
    candidate_identity, previous_receipt_note, read_events, read_step_completed,
)
from harness.session_state import transition, write_pid_current_run
from tests.claude_stream_stub import write_claude_text_stub

ROOT = Path(__file__).resolve().parents[1]
CODEX_WRAPPER = ROOT / "scripts" / "dcness-codex-validator"
CLAUDE_WRAPPER = ROOT / "scripts" / "dcness-claude-validator"
SID, RID = "sid-prev-receipt", "run-prevrcpt"
NEXT_SID, NEXT_RID = "sid-next-review", "run-0ac1b2c3"
# 지침 문서도 이 이름을 언급하므로 실제로 붙은 입력의 첫 줄로 판정한다.
NOTE = "[PREVIOUS_RECEIPT] 이 작업 폴더"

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

            # 앞 run 을 닫고 다른 세션에서 새 run 을 열어도 마지막 리뷰가 이어진다.
            last = read_step_completed(SID, RID, base_dir=state_base)[-1]
            transition(SID, "run_completed", run_id=RID, base_dir=state_base)
            transition(NEXT_SID, "run_started", run_id=NEXT_RID, base_dir=state_base,
                       entry_point="impl", lane="lite")
            _commit(project, "round3\n")
            env.update({"CLAUDE_CODE_SESSION_ID": NEXT_SID, "DCNESS_RUN_ID": NEXT_RID})
            result = subprocess.run(
                [str(wrapper), "impl-validator", "--prompt-file", str(prompt),
                 "--project-root", str(project)],
                capture_output=True, env=env, text=True, cwd=project, timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            third = (prompt_dir / "2.txt").read_text(encoding="utf-8")
            self.assertIn(last["prose_file"], third)
            self.assertIn(last["sha256"], third)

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

    def test_foreground_agent_gets_receipt_of_the_closed_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            project = Path(td)
            _git(project, "init", "-q")
            base = project / ".claude" / "harness-state"
            transition(SID, "run_started", run_id=RID, base_dir=base,
                       entry_point="impl", lane="lite")
            write_pid_current_run(self.cc_pid, RID, base_dir=base)
            _commit(project, "round1\n")
            self._round(base, project, 1)
            receipt = read_step_completed(SID, RID, base_dir=base)[-1]
            transition(SID, "run_completed", run_id=RID, base_dir=base)
            transition(SID, "run_started", run_id=NEXT_RID, base_dir=base,
                       entry_point="impl", lane="lite")
            write_pid_current_run(self.cc_pid, NEXT_RID, base_dir=base)
            _commit(project, "round2\n")
            self.assertIn(receipt["sha256"], self._round(base, project, 2))


class PreviousReceiptSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.project = Path(td.name).resolve() / "repo"
        self.project.mkdir()
        _git(self.project, "init", "-q", "-b", "work")
        self.base = self.project / ".claude" / "harness-state"
        # 기록 시각은 초 단위다. 연달아 만든 리뷰의 순서가 섞이지 않게 1초씩 늘린다.
        clock = (f"2026-01-01T00:{n // 60:02}:{n % 60:02}+00:00" for n in count())
        ticking = patch("harness.session_state._now_iso", side_effect=lambda: next(clock))
        ticking.start()
        self.addCleanup(ticking.stop)
        _commit(self.project, "base\n")

    def _review(self, cwd: Path, rid: str, text: str, mode: str | None = None) -> str:
        """cwd 의 현재 커밋을 리뷰한 run 하나를 남기고 sha256 을 돌려준다."""
        transition(SID, "run_started", run_id=rid, base_dir=self.base,
                   entry_point="impl", lane="lite")
        transition(SID, "step_started", run_id=rid, base_dir=self.base,
                   agent="impl-validator", mode=mode, **candidate_identity(cwd))
        prose = self.base / f"{rid}.md"
        prose.write_text(f"{text}\n\n결론: PASS\nMUST FIX: 0\n", encoding="utf-8")
        transition(SID, "step_completed", run_id=rid, base_dir=self.base,
                   agent="impl-validator", mode=mode, enum="PROSE_LOGGED",
                   prose=prose.read_text(encoding="utf-8"), prose_path=prose)
        return read_step_completed(SID, rid, base_dir=self.base)[-1]["sha256"]

    def _note(self, cwd: Path) -> str:
        return previous_receipt_note("impl-validator", cwd, base_dir=self.base)

    def test_review_of_another_worktree_is_not_attached(self) -> None:
        other = self.project.parent / "other"
        _git(self.project, "worktree", "add", "-q", "-b", "other", str(other))
        mine = self._review(self.project, "run-aaaaaaa1", "mine")
        self._review(other, "run-aaaaaaa2", "other")
        self.assertIn(mine, self._note(self.project))
        _git(self.project, "worktree", "add", "-q", "-b", "new", str(self.project.parent / "new"))
        self.assertEqual(self._note(self.project.parent / "new"), "")

    def test_review_of_a_commit_outside_the_history_is_not_attached(self) -> None:
        _commit(self.project, "task1\n")
        self._review(self.project, "run-aaaaaaa1", "task1")
        _git(self.project, "checkout", "-q", "-b", "task2", "HEAD~1")
        _commit(self.project, "task2\n")
        self.assertEqual(self._note(self.project), "")

    def test_review_already_merged_to_the_default_branch_is_not_attached(self) -> None:
        for ref in ("refs/remotes/origin/main", "refs/heads/main"):
            with self.subTest(ref=ref):
                _commit(self.project, f"task1 {ref}\n")
                rid = "run-aaaaaaa1" if "origin" in ref else "run-aaaaaaa2"
                sha = self._review(self.project, rid, ref)
                self.assertIn(sha, self._note(self.project))
                _git(self.project, "update-ref", ref, "HEAD")
                _commit(self.project, f"task2 {ref}\n")
                self.assertEqual(self._note(self.project), "")
                _git(self.project, "update-ref", "-d", ref)

    def test_amend_after_fail_does_not_fall_back_to_an_older_pass(self) -> None:
        self._review(self.project, "run-aaaaaaa1", "pass")
        _commit(self.project, "task\n")
        latest = self._review(self.project, "run-aaaaaaa2", "fail")
        (self.project / "tracked.txt").write_text("fixed\n", encoding="utf-8")
        _git(self.project, "commit", "-qa", "--amend", "-m", "fixed")
        self.assertIn(latest, self._note(self.project))

    def test_merged_task_with_amended_commits_is_not_attached(self) -> None:
        _git(self.project, "update-ref", "refs/remotes/origin/main", "HEAD")
        _commit(self.project, "task1\n")
        self._review(self.project, "run-aaaaaaa1", "fail")
        (self.project / "tracked.txt").write_text("fixed\n", encoding="utf-8")
        _git(self.project, "commit", "-qa", "--amend", "-m", "fixed")
        self._review(self.project, "run-aaaaaaa2", "pass")
        _git(self.project, "update-ref", "refs/remotes/origin/main", "HEAD")
        _commit(self.project, "task2\n")
        self.assertEqual(self._note(self.project), "")

    def _main(self) -> None:
        _git(self.project, "update-ref", "refs/remotes/origin/main", "HEAD")

    def test_rewriting_the_reviewed_commits_keeps_the_latest_review(self) -> None:
        self._main()
        _commit(self.project, "one\n")
        self._review(self.project, "run-aaaaaaa1", "pass")
        _commit(self.project, "two\n")
        latest = self._review(self.project, "run-aaaaaaa2", "fail")
        for target in ("HEAD~1", "origin/main"):  # 마지막 커밋만, 그다음 작업 전체를 합친다.
            with self.subTest(target=target):
                _git(self.project, "reset", "-q", "--soft", target)
                _git(self.project, "commit", "-qm", f"squashed {target}")
                self.assertIn(latest, self._note(self.project))
        # 브랜치 이동 기록은 판단에 쓰지 않는다.
        _git(self.project, "reflog", "expire", "--expire=now", "--all")
        self.assertIn(latest, self._note(self.project))

    def test_unreadable_latest_review_is_not_replaced_by_an_older_one(self) -> None:
        self._main()
        _commit(self.project, "one\n")
        self._review(self.project, "run-aaaaaaa1", "pass")
        _commit(self.project, "two\n")
        self._review(self.project, "run-aaaaaaa2", "fail")
        _git(self.project, "commit", "-q", "--amend", "-m", "fixed")
        _git(self.project, "reflog", "expire", "--expire=now", "--all")
        _git(self.project, "gc", "-q", "--prune=now")
        self.assertEqual(self._note(self.project), "")

    def test_rebase_onto_an_updated_default_branch_keeps_the_latest_review(self) -> None:
        start = _git(self.project, "rev-parse", "HEAD")
        (self.project / "task.txt").write_text("task\n", encoding="utf-8")
        _git(self.project, "add", "task.txt")
        _git(self.project, "commit", "-qm", "task")
        latest = self._review(self.project, "run-aaaaaaa1", "fail")
        _git(self.project, "checkout", "-q", "-b", "upstream", start)
        _commit(self.project, "upstream\n")
        self._main()
        _git(self.project, "checkout", "-q", "work")
        _git(self.project, "rebase", "-q", "upstream")
        self.assertIn(latest, self._note(self.project))
        # 기본 브랜치를 병합해 받아도 같다.
        _git(self.project, "merge", "-q", "--no-edit", "upstream")
        self.assertIn(latest, self._note(self.project))

    def test_stacked_branch_follows_only_the_work_it_still_contains(self) -> None:
        self._main()
        _commit(self.project, "story1\n")
        story1 = self._review(self.project, "run-aaaaaaa1", "story1")
        _git(self.project, "checkout", "-q", "-b", "story2")
        (self.project / "story2.txt").write_text("story2\n", encoding="utf-8")
        _git(self.project, "add", "story2.txt")
        _git(self.project, "commit", "-qm", "story2")
        self.assertIn(story1, self._note(self.project))
        # 앞 스토리에 더해진 커밋을 받아 온 뒤에 떼어 내도 같다.
        _git(self.project, "checkout", "-q", "work")
        _commit(self.project, "story1 more\n")
        self._review(self.project, "run-aaaaaaa2", "story1 more")
        _git(self.project, "checkout", "-q", "story2")
        _git(self.project, "rebase", "-q", "work")
        _git(self.project, "rebase", "-q", "--onto", "origin/main", "work", "story2")
        self.assertEqual(self._note(self.project), "")

    def test_retried_review_is_a_review(self) -> None:
        self._review(self.project, "run-aaaaaaa1", "first")
        retried = self._review(self.project, "run-aaaaaaa2", "retried", mode="retry")
        self.assertIn(retried, self._note(self.project))

    def test_codebase_sanity_check_does_not_replace_the_review(self) -> None:
        mine = self._review(self.project, "run-aaaaaaa1", "mine")
        self._review(self.project, "run-aaaaaaa2", "sanity", mode="CODEBASE_SANITY")
        self.assertIn(mine, self._note(self.project))

    def test_latest_review_is_kept_when_its_original_text_is_damaged(self) -> None:
        self._review(self.project, "run-aaaaaaa1", "pass")
        _commit(self.project, "two\n")
        latest = self._review(self.project, "run-aaaaaaa2", "fail")
        # 리뷰어는 sha256 이 다르면 전체를 다시 읽는다. 여기서 옛 리뷰로 바꾸면 그 판단을 할 수 없다.
        for damage in (lambda f: f.write_text("changed", encoding="utf-8"), Path.unlink):
            damage(self.base / "run-aaaaaaa2.md")
            self.assertIn(latest, self._note(self.project))

    def test_review_before_the_first_commit_is_followed(self) -> None:
        self._main()
        (self.project / "tracked.txt").write_text("draft\n", encoding="utf-8")
        draft = self._review(self.project, "run-aaaaaaa1", "fail")
        self.assertIn(draft, self._note(self.project))
        _commit(self.project, "fixed\n")
        self.assertIn(draft, self._note(self.project))
        merged = self._review(self.project, "run-aaaaaaa2", "pass")
        self.assertIn(merged, self._note(self.project))
        self._main()
        _commit(self.project, "next task\n")
        self.assertEqual(self._note(self.project), "")

    def test_one_broken_ledger_does_not_hide_the_previous_review(self) -> None:
        mine = self._review(self.project, "run-aaaaaaa1", "mine")
        self._review(self.project, "run-aaaaaaa2", "broken")
        broken = next(self.base.glob(".sessions/*/runs/run-aaaaaaa2/ledger.jsonl"))
        broken.write_text("{broken\n", encoding="utf-8")
        self.assertIn(mine, self._note(self.project))


if __name__ == "__main__":
    unittest.main()
