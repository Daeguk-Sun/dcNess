"""`/run-review` story(chain) 단위 집계 계약 테스트 (#1204)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from harness import run_review  # noqa: E402
from harness.run_review import (  # noqa: E402
    find_story_runs,
    run_story_id,
)
from tests.run_fixtures import make_ledger_run_dir  # noqa: E402


def _write_task(root: Path, epic: str, filename: str, story: str) -> Path:
    directory = root / "docs" / "epics" / epic / "impl"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / filename
    path.write_text(
        f"---\ntitle: {filename}\nstory: {story}\ntask_index: 1\n---\n\n본문\n",
        encoding="utf-8",
    )
    return path


def _run(
    root: Path,
    sid: str,
    rid: str,
    *,
    design_doc: Path | None,
    started: str,
    agent: str = "build-worker",
    enum: str = "PASS",
    must_fix: bool = False,
    prose: str = '## 결론\n결론: PASS\nMUST FIX: 0\n',
) -> Path:
    started_event: dict[str, object] = {
        "event": "run_started",
        "ts": started,
        "entry_point": "impl",
    }
    if design_doc is not None:
        started_event["design_doc"] = str(design_doc)
    return make_ledger_run_dir(
        root,
        sid,
        rid,
        [
            started_event,
            {
                "event": "step_completed",
                "ts": started,
                "agent": agent,
                "mode": None,
                "enum": enum,
                "must_fix": must_fix,
                "prose_excerpt": prose,
                "prose_file": f"{agent}.md",
                "evidence_paths": [],
                "next_action": "",
            },
            {"event": "run_finished", "ts": started},
        ],
        prose_files={f"{agent}.md": prose},
    )


def _sessions_root(root: Path) -> Path:
    return root / ".claude" / "harness-state" / ".sessions"


class RunStoryResolutionTests(unittest.TestCase):
    """AC3 — 새 상태 파일 없이 기존 run 기록과 impl task frontmatter 로 story 를 확인한다."""

    def test_story_comes_from_recorded_design_doc_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task = _write_task(root, "epic-01-messaging", "02-send.md", "story-02-send")
            run_dir = _run(root, "sid", "run-a", design_doc=task, started="2026-09-01T10:00:00")
            self.assertEqual("story-02-send", run_story_id(run_dir, root))

    def test_run_without_design_doc_belongs_to_no_story(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run_dir = _run(root, "sid", "run-a", design_doc=None, started="2026-09-01T10:00:00")
            self.assertIsNone(run_story_id(run_dir, root))

    def test_unknown_story_frontmatter_is_not_treated_as_a_story(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task = _write_task(root, "epic-01-messaging", "02-send.md", "unknown")
            run_dir = _run(root, "sid", "run-a", design_doc=task, started="2026-09-01T10:00:00")
            self.assertIsNone(run_story_id(run_dir, root))

    def test_missing_worktree_path_is_recovered_under_the_current_repo(self) -> None:
        """begin-run 이 기록한 worktree 절대경로가 사라져도 같은 설계 경로로 다시 찾는다."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_task(root, "epic-01-messaging", "02-send.md", "story-02-send")
            stale = Path("/tmp/gone-worktree/docs/epics/epic-01-messaging/impl/02-send.md")
            run_dir = _run(root, "sid", "run-a", design_doc=stale, started="2026-09-01T10:00:00")
            self.assertEqual("story-02-send", run_story_id(run_dir, root))

    def test_path_outside_the_design_artifact_convention_is_not_recovered(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stale = Path("/tmp/gone/notes/02-send.md")
            run_dir = _run(root, "sid", "run-a", design_doc=stale, started="2026-09-01T10:00:00")
            self.assertIsNone(run_story_id(run_dir, root))


class StoryRunCollectionTests(unittest.TestCase):
    """AC1 — 여러 run 으로 나뉜 story 하나가 한 번의 명령으로 전부 포함된다."""

    def _fixture(self, root: Path) -> None:
        epic = "epic-01-messaging"
        first = _write_task(root, epic, "01-list.md", "story-02-send")
        second = _write_task(root, epic, "02-compose.md", "story-02-send")
        third = _write_task(root, epic, "03-status.md", "story-02-send")
        other = _write_task(root, epic, "04-notify.md", "story-03-notify")
        _run(root, "sid", "run-c", design_doc=third, started="2026-09-01T12:00:00")
        _run(root, "sid", "run-a", design_doc=first, started="2026-09-01T10:00:00")
        _run(root, "sid", "run-b", design_doc=second, started="2026-09-01T11:00:00")
        _run(root, "sid", "run-z", design_doc=other, started="2026-09-01T13:00:00")
        _run(root, "sid", "run-none", design_doc=None, started="2026-09-01T14:00:00")

    def test_all_runs_of_one_story_are_collected_in_start_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._fixture(root)
            found = find_story_runs(_sessions_root(root), "story-02-send", root)
            self.assertEqual(["run-a", "run-b", "run-c"], [p.name for p in found])

    def test_other_stories_and_storyless_runs_are_excluded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._fixture(root)
            import json
            from contextlib import redirect_stdout
            from io import StringIO

            out = StringIO()
            before = set(root.rglob("*"))
            with redirect_stdout(out):
                self.assertEqual(run_review.main(["--story", "story-02-send", "--repo", str(root)]), 0)
            self.assertEqual(set(root.rglob("*")), before)
            sources = [json.loads(line) for line in out.getvalue().splitlines()]
            self.assertEqual([Path(item["design_doc"]).name for item in sources],
                             ["01-list.md", "02-compose.md", "03-status.md"])
            for item in sources:
                self.assertTrue(Path(item["ledger"]).is_file())
                self.assertNotIn("wastes", item)

    def test_unknown_story_reports_no_runs_and_a_nonzero_exit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._fixture(root)
            self.assertEqual(
                1,
                run_review.main(["--story", "story-99-absent", "--repo", str(root)]),
            )
