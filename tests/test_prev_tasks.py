"""test_prev_tasks — prev_tasks 모듈 단위 테스트 (#525, #1467).

Coverage:
    prev_tasks_path:
        - .claude/loop-insights/prev-tasks/<chain_id>.md 경로 규칙
        - chain_id 없음·형식 오류 → None

    read / append / reset (chain 별):
        - 한 줄 형식, 누적 순서, 같은 slug 재append 시 최신만, FIFO cap
        - 빈 slug / 빈 summary / chain 미특정 → noop
        - 서로 다른 chain 은 섞이지 않고, 한쪽 reset 이 다른 쪽을 지우지 않음
        - 출처를 알 수 없는 예전 공용 파일(.prev-tasks.md)은 읽지 않음

    chain 해석:
        - DCNESS_CHAIN_ID, 형식 오류면 None
        - chain 이 step 에 기록한 state 의 chain_id, 기록·chain_id 없으면 None

    CLI (prev-tasks-append / prev-tasks-reset):
        - env chain 으로 기록, chain 미해결이면 skip (다른 chain 보존)

    worktree root 해석:
        - 하위 디렉토리 cwd 여도 같은 파일 (git 리포 환경)
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness.prev_tasks import (
    PREV_TASKS_FIFO_CAP,
    append,
    chain_id_from_state,
    prev_tasks_path,
    read,
    reset,
    resolve_chain_id,
)

ROOT = Path(__file__).resolve().parents[1]
A = "chain-a"
B = "chain-b"


class TestPrevTasksPath(unittest.TestCase):
    def test_path_rule(self):
        p = prev_tasks_path(cwd=Path("/tmp"), chain_id=A)
        self.assertEqual(p.name, f"{A}.md")
        self.assertIn(".claude/loop-insights/prev-tasks", str(p))

    def test_missing_or_invalid_chain_has_no_path(self):
        self.assertIsNone(prev_tasks_path(cwd=Path("/tmp")))
        self.assertIsNone(prev_tasks_path(cwd=Path("/tmp"), chain_id="../escape"))


class TestRead(unittest.TestCase):
    def test_missing_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(read(cwd=Path(td), chain_id=A), "")

    def test_existing_file_returns_content(self):
        with tempfile.TemporaryDirectory() as td:
            append("01-foo", "도메인 모델 추가", cwd=Path(td), chain_id=A)
            self.assertIn("01-foo", read(cwd=Path(td), chain_id=A))

    def test_without_chain_returns_empty(self):
        with tempfile.TemporaryDirectory() as td:
            append("01-foo", "도메인 모델 추가", cwd=Path(td), chain_id=A)
            self.assertEqual(read(cwd=Path(td)), "")

    def test_legacy_shared_file_is_not_read(self):
        with tempfile.TemporaryDirectory() as td:
            legacy = Path(td) / ".claude" / "loop-insights" / ".prev-tasks.md"
            legacy.parent.mkdir(parents=True)
            legacy.write_text("- 01-old: 출처 모름\n", encoding="utf-8")
            self.assertEqual(read(cwd=Path(td)), "")
            self.assertEqual(read(cwd=Path(td), chain_id=A), "")


class TestAppend(unittest.TestCase):
    def test_creates_new_file_line_format(self):
        with tempfile.TemporaryDirectory() as td:
            append("01-domain", "pydantic 도메인 모델 추가", cwd=Path(td), chain_id=A)
            p = prev_tasks_path(cwd=Path(td), chain_id=A)
            self.assertTrue(p.exists())
            self.assertEqual(
                p.read_text(encoding="utf-8").strip(),
                "- 01-domain: pydantic 도메인 모델 추가",
            )

    def test_accumulates_in_order(self):
        with tempfile.TemporaryDirectory() as td:
            append("01-a", "first", cwd=Path(td), chain_id=A)
            append("02-b", "second", cwd=Path(td), chain_id=A)
            lines = read(cwd=Path(td), chain_id=A).splitlines()
            self.assertEqual(lines, ["- 01-a: first", "- 02-b: second"])

    def test_same_slug_reappend_moves_latest_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            append("01-a", "first", cwd=Path(td), chain_id=A)
            append("02-b", "second", cwd=Path(td), chain_id=A)
            append("01-a", "retried", cwd=Path(td), chain_id=A)  # 재시도
            lines = read(cwd=Path(td), chain_id=A).splitlines()
            self.assertEqual(lines, ["- 02-b: second", "- 01-a: retried"])

    def test_empty_slug_noop(self):
        with tempfile.TemporaryDirectory() as td:
            append("", "summary", cwd=Path(td), chain_id=A)
            self.assertFalse(prev_tasks_path(cwd=Path(td), chain_id=A).exists())

    def test_empty_summary_noop(self):
        with tempfile.TemporaryDirectory() as td:
            append("01-a", "   ", cwd=Path(td), chain_id=A)
            self.assertFalse(prev_tasks_path(cwd=Path(td), chain_id=A).exists())

    def test_without_chain_noop(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(append("01-a", "summary", cwd=Path(td)))
            self.assertFalse((Path(td) / ".claude").exists())

    def test_multiline_summary_first_line_only(self):
        with tempfile.TemporaryDirectory() as td:
            append("01-a", "first line\nsecond line\nthird", cwd=Path(td), chain_id=A)
            self.assertEqual(read(cwd=Path(td), chain_id=A).strip(), "- 01-a: first line")

    def test_fifo_cap_drops_oldest(self):
        with tempfile.TemporaryDirectory() as td:
            for i in range(PREV_TASKS_FIFO_CAP + 5):
                append(f"{i:02d}-task", f"summary {i}", cwd=Path(td), chain_id=A)
            lines = read(cwd=Path(td), chain_id=A).splitlines()
            self.assertEqual(len(lines), PREV_TASKS_FIFO_CAP)
            self.assertEqual(lines[0], "- 05-task: summary 5")
            self.assertEqual(
                lines[-1],
                f"- {PREV_TASKS_FIFO_CAP + 4:02d}-task: summary {PREV_TASKS_FIFO_CAP + 4}",
            )


class TestChainIsolation(unittest.TestCase):
    """같은 main repo 를 쓰는 두 worktree chain 이 같은 task 이름을 번갈아 써도 섞이지 않는다."""

    def test_alternating_chains_keep_own_summaries(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            append("01-fast", "A first", cwd=root, chain_id=A)
            append("01-fast", "B first", cwd=root, chain_id=B)
            append("02-fast", "A second", cwd=root, chain_id=A)
            self.assertEqual(
                read(cwd=root, chain_id=A).splitlines(),
                ["- 01-fast: A first", "- 02-fast: A second"],
            )
            self.assertEqual(read(cwd=root, chain_id=B).splitlines(), ["- 01-fast: B first"])

    def test_reset_keeps_other_chain(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            append("01-fast", "A first", cwd=root, chain_id=A)
            append("01-fast", "B first", cwd=root, chain_id=B)
            reset(cwd=root, chain_id=B)
            self.assertEqual(read(cwd=root, chain_id=B), "")
            self.assertEqual(read(cwd=root, chain_id=A), "- 01-fast: A first")

    def test_reset_without_chain_removes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            append("01-fast", "A first", cwd=root, chain_id=A)
            reset(cwd=root)
            self.assertEqual(read(cwd=root, chain_id=A), "- 01-fast: A first")

    def test_reset_missing_file_no_error(self):
        with tempfile.TemporaryDirectory() as td:
            reset(cwd=Path(td), chain_id=A)


def _write_state(path: Path, chain_id: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 2, "chain_id": chain_id}), encoding="utf-8")
    return path


class TestChainResolution(unittest.TestCase):
    def setUp(self):
        self._env = patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop("DCNESS_CHAIN_ID", None)

    def tearDown(self):
        self._env.stop()

    def test_env_chain(self):
        os.environ["DCNESS_CHAIN_ID"] = A
        self.assertEqual(resolve_chain_id(), A)

    def test_invalid_env_chain_is_ignored(self):
        os.environ["DCNESS_CHAIN_ID"] = "../escape"
        self.assertIsNone(resolve_chain_id())

    def test_no_env_is_unresolved(self):
        self.assertIsNone(resolve_chain_id())

    def test_recorded_chain_state_resolves(self):
        with tempfile.TemporaryDirectory() as td:
            state = _write_state(Path(td) / "custom" / "story-run.json", A)
            self.assertEqual(chain_id_from_state(str(state)), A)

    def test_chain_id_with_newline_is_invalid(self):
        with tempfile.TemporaryDirectory() as td:
            state = _write_state(Path(td) / "story-run.json", "chain-a\ninvalid")
            self.assertIsNone(chain_id_from_state(str(state)))
            self.assertIsNone(prev_tasks_path(cwd=Path(td), chain_id="chain-a\n"))

    def test_missing_or_old_chain_state_is_unresolved(self):
        """step 에 chain state 기록이 없거나 chain_id 없는 예전 state 면 chain 미특정."""
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(chain_id_from_state(None))
            self.assertIsNone(chain_id_from_state(str(Path(td) / "absent.json")))
            old = _write_state(Path(td) / "old.json", None)
            self.assertIsNone(chain_id_from_state(str(old)))


class TestCli(unittest.TestCase):
    def _helper(self, cwd: Path, *args: str, env_extra: dict) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        for key in ("DCNESS_CHAIN_ID", "DCNESS_SESSION_ID", "DCNESS_RUN_ID", "CLAUDE_CODE_SESSION_ID"):
            env.pop(key, None)
        env.update(env_extra)
        env["PYTHONPATH"] = str(ROOT)
        return subprocess.run(
            [sys.executable, "-m", "harness.session_state", *args],
            cwd=cwd,
            capture_output=True,
            env=env,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=30,
        )

    def test_append_and_reset_use_env_chain(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            append("01-fast", "B keeps", cwd=root, chain_id=B)
            r = self._helper(root, "prev-tasks-append", "01-fast", "A done", env_extra={"DCNESS_CHAIN_ID": A})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(read(cwd=root, chain_id=A), "- 01-fast: A done")
            r = self._helper(root, "prev-tasks-reset", env_extra={"DCNESS_CHAIN_ID": A})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(read(cwd=root, chain_id=A), "")
            self.assertEqual(read(cwd=root, chain_id=B), "- 01-fast: B keeps")

    def test_reset_without_chain_keeps_every_chain(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            append("01-fast", "A keeps", cwd=root, chain_id=A)
            r = self._helper(root, "prev-tasks-reset", env_extra={})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("skipped", r.stderr)
            self.assertEqual(read(cwd=root, chain_id=A), "- 01-fast: A keeps")

    def test_empty_explicit_chain_does_not_fall_back_to_env(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            append("01-fast", "A keeps", cwd=root, chain_id=A)
            for args in (("prev-tasks-reset", "--chain-id", ""), ("prev-tasks-append", "01-fast", "x", "--chain-id", "")):
                r = self._helper(root, *args, env_extra={"DCNESS_CHAIN_ID": A})
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("skipped", r.stderr)
            self.assertEqual(read(cwd=root, chain_id=A), "- 01-fast: A keeps")

    def test_append_uses_chain_state_recorded_on_current_step(self):
        """foreground build-worker 는 env 없이도 chain 이 step 에 남긴 state 로 기록한다."""
        from harness.session_state import transition

        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            state = _write_state(root / "custom" / "story-run.json", A)
            base = root / ".claude" / "harness-state"
            sid, rid = "sid-prev-tasks", "run-0badf00d"
            transition(sid, "session_initialized", base_dir=base)
            transition(sid, "run_started", run_id=rid, entry_point="impl", base_dir=base)
            transition(
                sid, "step_started", run_id=rid, agent="build-worker", mode=None,
                chain_state=str(state), base_dir=base,
            )
            append("01-fast", "B keeps", cwd=root, chain_id=B)
            # 상속한 env 가 다른 chain(B)을 가리켜도 현재 step 기록(A)에 쓴다.
            env = {"DCNESS_SESSION_ID": sid, "DCNESS_RUN_ID": rid, "DCNESS_CHAIN_ID": B}
            r = self._helper(root, "prev-tasks-append", "01-fast", "foreground done", env_extra=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(read(cwd=root, chain_id=A), "- 01-fast: foreground done")
            self.assertEqual(read(cwd=root, chain_id=B), "- 01-fast: B keeps")

            # 기록된 state 를 읽지 못하면 상속한 env(B)로 대체하지 않고 건너뛴다.
            state.unlink()
            r = self._helper(root, "prev-tasks-append", "01-fast", "unreadable state", env_extra=env)
            self.assertIn("skipped", r.stderr)
            self.assertEqual(read(cwd=root, chain_id=B), "- 01-fast: B keeps")

            # chain state 기록이 없는 run(독립 /impl)에서는 기록하지 않는다.
            rid2 = "run-0badf00e"
            transition(sid, "run_started", run_id=rid2, entry_point="impl", base_dir=base)
            transition(sid, "step_started", run_id=rid2, agent="build-worker", mode=None, base_dir=base)
            r = self._helper(
                root, "prev-tasks-append", "02-fast", "direct impl",
                env_extra={"DCNESS_SESSION_ID": sid, "DCNESS_RUN_ID": rid2},
            )
            self.assertIn("skipped", r.stderr)
            self.assertNotIn("direct impl", read(cwd=root, chain_id=A))

    def test_append_without_chain_skips(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            r = self._helper(root, "prev-tasks-append", "01-fast", "orphan", env_extra={})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("skipped", r.stderr)
            self.assertFalse((root / ".claude" / "loop-insights" / "prev-tasks").exists())


class TestWorktreeRootResolution(unittest.TestCase):
    """worktree / 하위 디렉토리 cwd 여도 main repo root 기준 저장 (#306 패턴 정합)."""

    def test_subdir_cwd_resolves_to_repo_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subdir = root / "src" / "deep"
            subdir.mkdir(parents=True)

            append("01-a", "from root", cwd=root, chain_id=A)
            self.assertIn("01-a", read(cwd=subdir, chain_id=A))
            self.assertEqual(
                prev_tasks_path(cwd=subdir, chain_id=A),
                prev_tasks_path(cwd=root, chain_id=A),
            )


if __name__ == "__main__":
    unittest.main()
