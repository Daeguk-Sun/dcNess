"""상태 위생 청소 테스트 — run 디렉토리 14d TTL + SessionStart 와이어링.

cleanup_stale_pid_files / cleanup_stale_runs 는 정의만 있고 호출처가 없었고,
run 디렉토리(prose/ledger)는 삭제 로직 자체가 없어 무한 누적이었다.
본 테스트는 (1) 신규 cleanup_stale_run_dirs 의 mtime 기준 판정과
(2) handle_session_start 가 청소 3종을 fail-open 으로 수행하는지 검증한다.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from contextlib import redirect_stdout
from io import StringIO

from harness.hooks import handle_pretooluse_agent, handle_session_start
from harness.session_state import (
    DEFAULT_RUN_DIR_TTL_SEC,
    cleanup_stale_run_dirs,
    pid_run_path,
    pid_session_path,
    read_live,
    transition,
    write_pid_current_run,
    write_pid_session,
)

SID = "11111111-2222-4333-8444-555555555555"


def _set_old_mtime(path: Path, age_sec: float) -> None:
    old = time.time() - age_sec
    os.utime(path, (old, old))


def _dead_pid() -> int:
    """방금 끝난 자식 프로세스의 pid — 살아 있는 프로세스가 없는 pid."""
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


class CleanupStaleRunDirsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.base = Path(self._td.name) / ".claude" / "harness-state"

    def tearDown(self) -> None:
        self._td.cleanup()

    def _make_run_dir(self, sid: str, rid: str) -> Path:
        rdir = self.base / ".sessions" / sid / "runs" / rid
        rdir.mkdir(parents=True)
        (rdir / "engineer.md").write_text("prose\n", encoding="utf-8")
        return rdir

    def _age_run_dir(self, rdir: Path, age_sec: float) -> None:
        for child in rdir.iterdir():
            _set_old_mtime(child, age_sec)
        _set_old_mtime(rdir, age_sec)

    def test_removes_only_expired_run_dirs(self) -> None:
        old = self._make_run_dir(SID, "run-aaaaaaaa")
        recent = self._make_run_dir(SID, "run-bbbbbbbb")
        self._age_run_dir(old, DEFAULT_RUN_DIR_TTL_SEC + 3600)

        removed = cleanup_stale_run_dirs(base_dir=self.base)

        self.assertEqual(removed, 1)
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())

    def test_recent_child_write_preserves_old_dir(self) -> None:
        # 디렉토리 mtime 은 오래됐어도 직계 파일에 14일 내 쓰기가 있으면 보존.
        rdir = self._make_run_dir(SID, "run-cccccccc")
        self._age_run_dir(rdir, DEFAULT_RUN_DIR_TTL_SEC + 3600)
        (rdir / "impl-validator.md").write_text("late prose\n", encoding="utf-8")

        removed = cleanup_stale_run_dirs(base_dir=self.base)

        self.assertEqual(removed, 0)
        self.assertTrue(rdir.exists())

    def test_spans_all_sessions(self) -> None:
        other_sid = "99999999-8888-4777-8666-555555555555"
        old_a = self._make_run_dir(SID, "run-dddddddd")
        old_b = self._make_run_dir(other_sid, "run-eeeeeeee")
        self._age_run_dir(old_a, DEFAULT_RUN_DIR_TTL_SEC + 3600)
        self._age_run_dir(old_b, DEFAULT_RUN_DIR_TTL_SEC + 3600)

        removed = cleanup_stale_run_dirs(base_dir=self.base)

        self.assertEqual(removed, 2)

    def test_missing_sessions_dir_returns_zero(self) -> None:
        self.assertEqual(cleanup_stale_run_dirs(base_dir=self.base), 0)


class SessionStartCleanupWiringTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.base = Path(self._td.name) / ".claude" / "harness-state"

    def tearDown(self) -> None:
        self._td.cleanup()

    def _start(self) -> int:
        return handle_session_start(
            {"session_id": SID}, cc_pid=os.getpid(), base_dir=self.base
        )

    def test_session_start_removes_stale_pid_and_run_dir(self) -> None:
        stale_pid = self.base / ".by-pid" / str(_dead_pid())
        stale_pid.parent.mkdir(parents=True)
        stale_pid.write_text(SID, encoding="utf-8")
        _set_old_mtime(stale_pid, 25 * 3600)

        stale_run = self.base / ".sessions" / SID / "runs" / "run-ffffffff"
        stale_run.mkdir(parents=True)
        (stale_run / "engineer.md").write_text("old\n", encoding="utf-8")
        for p in (stale_run / "engineer.md", stale_run):
            _set_old_mtime(p, DEFAULT_RUN_DIR_TTL_SEC + 3600)

        rc = self._start()

        self.assertEqual(rc, 0)
        self.assertFalse(stale_pid.exists())
        self.assertFalse(stale_run.exists())
        # 본 세션의 by-pid 파일(살아 있는 프로세스)은 남아 있어야 한다.
        self.assertTrue((self.base / ".by-pid" / str(os.getpid())).exists())

    def test_session_start_removes_expired_tombstone_slot(self) -> None:
        with mock.patch(
            "harness.session_state._now_iso",
            return_value="2020-01-01T00:00:00+00:00",
        ):
            transition(
                SID,
                "run_started",
                run_id="run-abcd1234",
                entry_point="impl",
                base_dir=self.base,
            )

        rc = self._start()

        self.assertEqual(rc, 0)
        live_after = read_live(SID, base_dir=self.base)
        self.assertNotIn("run-abcd1234", live_after.get("active_runs", {}))

    def test_cleanup_failure_does_not_block_session_start(self) -> None:
        with mock.patch(
            "harness.hooks.cleanup_stale_run_dirs",
            side_effect=RuntimeError("simulated cleanup bug"),
        ):
            rc = self._start()
        self.assertEqual(rc, 0)
        self.assertTrue((self.base / ".by-pid" / str(os.getpid())).exists())



class PidMappingCleanupTests(unittest.TestCase):
    """pid 매핑 청소는 프로세스가 죽은 pid 의 매핑만 지운다."""

    MAIN_SID = "aaaaaaaa-1111-4222-8333-444444444444"
    RID = "run-a1b2c3d4"

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.base = Path(self._td.name) / ".claude" / "harness-state"

    def tearDown(self) -> None:
        self._td.cleanup()

    def _open_main_run(self, cc_pid: int) -> None:
        transition(self.MAIN_SID, "session_initialized", base_dir=self.base)
        transition(
            self.MAIN_SID, "run_started", run_id=self.RID,
            entry_point="impl", base_dir=self.base,
        )
        transition(
            self.MAIN_SID, "step_started", run_id=self.RID,
            agent="build-worker", base_dir=self.base,
        )
        write_pid_session(cc_pid, self.MAIN_SID, base_dir=self.base)
        write_pid_current_run(cc_pid, self.RID, base_dir=self.base)

    def _other_session_start(self) -> None:
        # 다른 세션의 메인 프로세스 — 살아 있는 pid 여야 자기 매핑이 남는다.
        handle_session_start({"session_id": SID}, cc_pid=os.getppid(), base_dir=self.base)

    def _main_agent_call(self, cc_pid: int) -> int:
        with redirect_stdout(StringIO()):
            return handle_pretooluse_agent(
                {
                    "session_id": self.MAIN_SID,
                    "tool_use_id": "tool-designer",
                    "tool_name": "Agent",
                    "tool_input": {"subagent_type": "dcness:designer"},
                },
                cc_pid,
                base_dir=self.base,
            )

    def test_live_main_mapping_older_than_24h_keeps_order_gate(self) -> None:
        main_pid = os.getpid()  # 살아 있는 프로세스
        self._open_main_run(main_pid)
        for path in (
            pid_session_path(main_pid, base_dir=self.base),
            pid_run_path(main_pid, base_dir=self.base),
        ):
            _set_old_mtime(path, 25 * 3600)

        self._other_session_start()

        self.assertTrue(pid_run_path(main_pid, base_dir=self.base).exists())
        self.assertTrue(pid_session_path(main_pid, base_dir=self.base).exists())
        self.assertEqual(self._main_agent_call(main_pid), 1)

    def test_dead_pid_mapping_is_removed_and_not_used(self) -> None:
        dead_pid = _dead_pid()
        self._open_main_run(dead_pid)  # 수정 시각은 방금 — 시간과 무관하게 정리돼야 함

        self._other_session_start()

        self.assertFalse(pid_run_path(dead_pid, base_dir=self.base).exists())
        self.assertFalse(pid_session_path(dead_pid, base_dir=self.base).exists())
        # 같은 pid 가 재사용돼도 죽은 프로세스의 run 으로 판정되지 않는다.
        self.assertEqual(self._main_agent_call(dead_pid), 0)

    def test_out_of_range_pid_file_is_removed_and_cleanup_continues(self) -> None:
        bogus = self.base / ".by-pid" / "99999999999"
        bogus.parent.mkdir(parents=True)
        bogus.write_text(SID, encoding="utf-8")
        dead_pid = _dead_pid()
        write_pid_current_run(dead_pid, self.RID, base_dir=self.base)

        self._other_session_start()

        self.assertFalse(bogus.exists())
        self.assertFalse(pid_run_path(dead_pid, base_dir=self.base).exists())

    def test_writer_temp_file_is_not_removed(self) -> None:
        # 다른 세션이 atomic_write 로 쓰는 중인 임시 파일은 pid 매핑이 아니므로 지우지 않는다.
        tmp = self.base / ".by-pid-current-run" / f"{_dead_pid()}.tmp.1.abcdef12"
        tmp.parent.mkdir(parents=True)
        tmp.write_text(self.RID, encoding="utf-8")

        self._other_session_start()

        self.assertTrue(tmp.exists())


if __name__ == "__main__":
    unittest.main()
