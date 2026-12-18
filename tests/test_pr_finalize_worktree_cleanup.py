"""pr-finalize 머지 후 기본 브랜치 갱신과 작업 폴더 정리 (임시 저장소에서만 재현)."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "pr-finalize.sh"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


class Fixture:
    """origin(bare) + 원래 저장소(root) + GitHub 머지를 흉내 내는 updater clone."""

    def __init__(self, td: str, *, root_branch: str = "docs/other") -> None:
        self.td = Path(td).resolve()
        self.origin = self.td / "origin.git"
        self.root = self.td / "repo"
        self.updater = self.td / "updater"
        self.bin = self.td / "bin"
        self.state = self.td / "gh-state"
        self.bin.mkdir()
        self.state.mkdir()

        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        self._identity(self.root)
        (self.root / "README.md").write_text("base\n", encoding="utf-8")
        git(self.root, "add", "README.md")
        git(self.root, "commit", "-q", "-m", "base")
        git(self.root, "remote", "add", "origin", str(self.origin))
        git(self.root, "push", "-q", "-u", "origin", "main")
        git(self.root, "remote", "set-head", "origin", "main")
        if root_branch != "main":
            git(self.root, "switch", "-q", "-c", root_branch)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.updater)], check=True)
        self._identity(self.updater)
        self._write_fake_gh()

    @staticmethod
    def _identity(path: Path) -> None:
        git(path, "config", "user.email", "test@example.com")
        git(path, "config", "user.name", "Test")

    def _write_fake_gh(self) -> None:
        gh = self.bin / "gh"
        gh.write_text(
            "#!/bin/sh\n"
            f"S='{self.state}'\n"
            "case \"$1 $2\" in\n"
            "  'repo view') echo main; exit 0 ;;\n"
            "  'pr merge') touch \"$S/$3.merged\"; exit 0 ;;\n"
            "  'pr checks')\n"
            "    if [ \"$4\" = '--watch' ]; then exit 0; fi\n"
            "    echo '[{\"bucket\": \"pass\", \"name\": \"ci\"}]'; exit 0 ;;\n"
            "  'pr view')\n"
            "    case \"$5\" in\n"
            "      baseRefName) echo main ;;\n"
            "      headRefName) cat \"$S/$3.head\" ;;\n"
            "      headRefOid) cat \"$S/$3.oid\" ;;\n"
            "      url) echo \"https://example.test/pull/$3\" ;;\n"
            "      state) if [ -f \"$S/$3.merged\" ]; then echo MERGED; else echo OPEN; fi ;;\n"
            "      statusCheckRollup) echo 1 ;;\n"
            "    esac\n"
            "    exit 0 ;;\n"
            "esac\n"
            "exit 0\n",
            encoding="utf-8",
        )
        gh.chmod(0o755)

    def add_worktree(self, name: str, *, commit: bool = True) -> Path:
        path = self.td / name
        branch = f"feature/{name}"
        git(self.root, "worktree", "add", "-q", "-b", branch, str(path), "origin/main")
        if commit:
            (path / f"{name}.txt").write_text(f"{name}\n", encoding="utf-8")
            git(path, "add", f"{name}.txt")
            git(path, "commit", "-q", "-m", name)
            git(path, "push", "-q", "origin", branch)
        return path

    def github_merge(self, name: str, pr: int) -> None:
        """GitHub 의 merge commit 머지를 흉내 낸다. PR 상태는 pr-finalize 가 머지할 때 MERGED 가 된다."""
        branch = f"feature/{name}"
        git(self.updater, "fetch", "-q", "origin", branch, "main")
        git(self.updater, "reset", "-q", "--hard", "origin/main")
        git(self.updater, "merge", "-q", "--no-ff", "-m", f"Merge {branch}", f"origin/{branch}")
        git(self.updater, "push", "-q", "origin", "HEAD:main")
        (self.state / f"{pr}.head").write_text(branch + "\n", encoding="utf-8")
        (self.state / f"{pr}.oid").write_text(git(self.root, "rev-parse", branch) + "\n", encoding="utf-8")

    def origin_main(self) -> str:
        return git(self.updater, "rev-parse", "HEAD")

    def env(self) -> dict[str, str]:
        return {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}"}

    def finalize(self, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(SCRIPT_PATH), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            env=self.env(),
            stdin=subprocess.DEVNULL,
            timeout=90,
        )

    def age(self, path: Path, *, seconds: int = 7200) -> None:
        """작업 폴더의 활동 흔적을 오래전으로 돌린다."""
        git_dir = Path(git(path, "rev-parse", "--absolute-git-dir"))
        old = time.time() - seconds
        for target in (path, git_dir / "HEAD", git_dir / "index", git_dir / "logs" / "HEAD"):
            if target.exists():
                os.utime(target, (old, old))

    def local_branches(self) -> list[str]:
        return git(self.root, "branch", "--format=%(refname:short)").splitlines()


class DefaultBranchSyncTests(unittest.TestCase):
    def test_two_worktrees_merged_in_turn_sync_local_main_without_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            wt_b = fx.add_worktree("b")

            fx.github_merge("a", 1)
            first = fx.finalize(wt_a, "1")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(git(fx.root, "rev-parse", "main"), fx.origin_main())
            self.assertIn("default_sync=ref:refs/heads/main", first.stdout)

            fx.github_merge("b", 2)
            second = fx.finalize(wt_b, "2")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(git(fx.root, "rev-parse", "main"), fx.origin_main())

            self.assertEqual(git(fx.root, "branch", "--show-current"), "docs/other")
            self.assertEqual(git(wt_a, "branch", "--show-current"), "feature/a")
            self.assertEqual(git(wt_b, "branch", "--show-current"), "feature/b")
            self.assertNotIn("branch refs/heads/main", git(fx.root, "worktree", "list", "--porcelain"))
            git(fx.root, "switch", "-q", "main")
            self.assertEqual(git(fx.root, "rev-parse", "HEAD"), fx.origin_main())

    def test_missing_local_main_is_not_created(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            git(fx.root, "branch", "-q", "-D", "main")
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)

            result = fx.finalize(wt_a, "1")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("main", fx.local_branches())
            self.assertIn("default_sync=skipped (no local main branch)", result.stdout)

    def test_diverged_local_main_ref_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            local_only = git(fx.root, "commit-tree", "-p", "main", "-m", "local", git(fx.root, "rev-parse", "main^{tree}"))
            git(fx.root, "update-ref", "refs/heads/main", local_only)
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)

            result = fx.finalize(wt_a, "1")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git(fx.root, "rev-parse", "main"), local_only)
            self.assertIn("refs/heads/main: local main has commits not on origin/main", result.stdout)

    def test_existing_default_worktree_is_fast_forwarded(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td, root_branch="main")
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)

            result = fx.finalize(wt_a, "1")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git(fx.root, "rev-parse", "HEAD"), fx.origin_main())
            self.assertIn(f"default_sync=worktree:{fx.root}", result.stdout)

    def test_diverged_default_worktree_keeps_local_commit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td, root_branch="main")
            (fx.root / "local.txt").write_text("local\n", encoding="utf-8")
            git(fx.root, "add", "local.txt")
            git(fx.root, "commit", "-q", "-m", "local only")
            local_head = git(fx.root, "rev-parse", "HEAD")
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)

            result = fx.finalize(wt_a, "1")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git(fx.root, "rev-parse", "HEAD"), local_head)
            self.assertIn("non-fast-forward default sync", result.stdout)

    def test_no_code_path_switches_a_worktree_to_the_default_branch(self) -> None:
        script = SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertNotIn("switch \"$DEFAULT_REF\"", script)
        self.assertNotIn("switch -c \"$DEFAULT_REF\"", script)
        self.assertNotIn("checkout \"$DEFAULT_REF\"", script)


class FinalizeCleanupTests(unittest.TestCase):
    def test_manual_worktree_is_removed_after_session_moves_to_original_folder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            other = fx.add_worktree("other")
            fx.github_merge("a", 1)

            first = fx.finalize(wt_a, "1")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertTrue(wt_a.exists())
            self.assertIn(f"current worktree kept; move the session to {fx.root}", first.stdout)
            self.assertIn(f"cd '{fx.root}' && '{SCRIPT_PATH}' 1", first.stdout)

            second = fx.finalize(fx.root, "1")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("이미 머지됨", second.stderr)
            self.assertFalse(wt_a.exists(), second.stdout)
            self.assertNotIn("feature/a", fx.local_branches())
            self.assertIn("local branch feature/a deleted", second.stdout)
            self.assertTrue(git(fx.root, "ls-remote", "origin", "feature/a"))
            self.assertTrue(other.exists())
            self.assertIn("feature/other", fx.local_branches())
            self.assertEqual(git(fx.root, "branch", "--show-current"), "docs/other")

    def test_rerun_keeps_worktree_with_commits_added_after_merge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)
            (fx.state / "1.merged").touch()
            (wt_a / "later.txt").write_text("later\n", encoding="utf-8")
            git(wt_a, "add", "later.txt")
            git(wt_a, "commit", "-q", "-m", "after merge")

            result = fx.finalize(fx.root, "1")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((wt_a / "later.txt").exists())
            self.assertIn("feature/a", fx.local_branches())
            self.assertIn("HEAD differs from merged PR head", result.stdout)

    def test_finalize_keeps_folder_that_contains_another_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)
            (fx.root / ".git" / "info" / "exclude").write_text("nested/\n", encoding="utf-8")
            inner = wt_a / "nested"
            git(fx.root, "worktree", "add", "-q", "-b", "feature/inner", str(inner), "origin/main")
            (inner / "work.txt").write_text("uncommitted\n", encoding="utf-8")

            result = fx.finalize(fx.root, "1")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((inner / "work.txt").exists())
            self.assertIn("contains another worktree", result.stdout)

    def test_finalize_keeps_branch_being_rebased_in_another_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)
            other = fx.add_worktree("other", commit=False)
            (other / "a.txt").write_text("conflict\n", encoding="utf-8")
            git(other, "add", "a.txt")
            git(other, "commit", "-q", "-m", "conflict")
            rebase = subprocess.run(
                ["git", "rebase", "feature/other"], cwd=wt_a, capture_output=True, text=True
            )
            self.assertNotEqual(rebase.returncode, 0, "rebase should stop on conflict")

            result = fx.finalize(fx.root, "1")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("feature/a", fx.local_branches())
            self.assertTrue(wt_a.exists())

    def test_locked_worktree_of_another_session_is_kept(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            git(fx.root, "worktree", "lock", "--reason", f"claude session x (pid {os.getpid()} start now)", str(wt_a))
            fx.github_merge("a", 1)

            result = fx.finalize(fx.root, "1")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(wt_a.exists())
            self.assertIn("feature/a", fx.local_branches())
            self.assertIn("owned by another session", result.stdout)


class SweepTests(unittest.TestCase):
    def _dead_pid(self) -> int:
        proc = subprocess.Popen(["true"])
        proc.wait()
        return proc.pid

    def test_sweep_removes_only_merged_clean_idle_worktrees(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            merged = fx.add_worktree("merged")
            dirty = fx.add_worktree("dirty")
            unmerged = fx.add_worktree("unmerged")
            fresh = fx.add_worktree("fresh", commit=False)
            live = fx.add_worktree("live")
            stale = fx.add_worktree("stale")
            recent = fx.add_worktree("recent")
            for pr, name in enumerate(["merged", "dirty", "live", "stale", "recent"], start=1):
                fx.github_merge(name, pr)
            git(fx.root, "fetch", "-q", "origin")
            git(fx.root, "worktree", "add", "-q", "--detach", str(fx.td / "detached"), "origin/main")
            (dirty / "note.txt").write_text("keep me\n", encoding="utf-8")
            # 로컬 전용 파일 링크(무시 대상)는 정리를 막지 않고, 원래 저장소의 원본은 남는다.
            (fx.root / ".git" / "info" / "exclude").write_text("local.env\n", encoding="utf-8")
            (fx.root / "local.env").write_text("secret\n", encoding="utf-8")
            (merged / "local.env").symlink_to(fx.root / "local.env")
            git(fx.root, "worktree", "lock", "--reason", f"claude agent x (pid {os.getpid()} start now)", str(live))
            git(fx.root, "worktree", "lock", "--reason", f"claude agent y (pid {self._dead_pid()} start then)", str(stale))
            for path in (merged, dirty, unmerged, fresh, live, stale):
                fx.age(path)

            result = fx.finalize(fx.root, "--sweep")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(merged.exists())
            self.assertEqual((fx.root / "local.env").read_text(encoding="utf-8"), "secret\n")
            # 세션 시작 정리는 작업 폴더만 지우고 로컬 브랜치는 남긴다.
            self.assertIn("feature/merged", fx.local_branches())
            for kept in (dirty, unmerged, fresh, live, stale, recent, fx.td / "detached"):
                self.assertTrue(kept.exists(), kept)
            self.assertTrue((dirty / "note.txt").exists())
            self.assertIn(f"머지된 작업 폴더 정리: {merged} (브랜치 feature/merged)", result.stdout)
            self.assertIn(f"미커밋 변경이 있어 보존: {dirty} (브랜치 feature/dirty, 파일 1개)", result.stdout)
            self.assertNotIn(str(unmerged), result.stdout)
            self.assertNotIn(str(live), result.stdout)
            self.assertEqual(git(fx.root, "branch", "--show-current"), "docs/other")

            fx.age(dirty)
            again = fx.finalize(fx.root, "--sweep")
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(again.stdout, "")
            self.assertTrue(dirty.exists())

    def test_sweep_keeps_unpushed_branch_started_from_merged_tip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)
            git(fx.root, "fetch", "-q", "origin")
            wt_b = fx.td / "b"
            git(fx.root, "worktree", "add", "-q", "-b", "feature/b", str(wt_b), "feature/a")
            (wt_a / ".dcness-work" / "handoffs").mkdir(parents=True)
            (wt_a / ".dcness-work" / "handoffs" / "next-session.md").write_text("next\n", encoding="utf-8")
            (fx.root / ".git" / "info" / "exclude").write_text(".dcness-work/\n", encoding="utf-8")
            fx.age(wt_a)
            fx.age(wt_b)

            result = fx.finalize(fx.root, "--sweep")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(wt_b.exists())
            self.assertIn("feature/b", fx.local_branches())
            self.assertTrue((wt_a / ".dcness-work" / "handoffs" / "next-session.md").exists())

    def test_sweep_keeps_folder_that_contains_another_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            outer = fx.add_worktree("outer")
            fx.github_merge("outer", 1)
            git(fx.root, "fetch", "-q", "origin")
            (fx.root / ".git" / "info" / "exclude").write_text("nested/\n", encoding="utf-8")
            inner = outer / "nested"
            git(fx.root, "worktree", "add", "-q", "-b", "feature/inner", str(inner), "origin/main")
            (inner / "work.txt").write_text("uncommitted\n", encoding="utf-8")
            fx.age(outer)

            result = fx.finalize(fx.root, "--sweep")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((inner / "work.txt").exists())
            self.assertNotIn(str(outer), result.stdout)

    def test_sweep_keeps_notice_record_of_folders_it_did_not_inspect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            dirty = fx.add_worktree("dirty")
            fx.github_merge("dirty", 1)
            git(fx.root, "fetch", "-q", "origin")
            (dirty / "note.txt").write_text("keep\n", encoding="utf-8")
            fx.age(dirty)

            first = fx.finalize(fx.root, "--sweep")
            self.assertIn("미커밋 변경이 있어 보존", first.stdout)
            from_inside = fx.finalize(dirty, "--sweep")
            self.assertEqual(from_inside.stdout, "")
            fx.age(dirty)
            again = fx.finalize(fx.root, "--sweep")

            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(again.stdout, "")

    def test_sweep_counts_untracked_files_even_when_status_hides_them(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)
            git(fx.root, "fetch", "-q", "origin")
            git(fx.root, "config", "status.showUntrackedFiles", "no")
            (wt_a / "new-dir").mkdir()
            (wt_a / "new-dir" / "one.txt").write_text("1\n", encoding="utf-8")
            (wt_a / "new-dir" / "two.txt").write_text("2\n", encoding="utf-8")
            fx.age(wt_a)

            result = fx.finalize(fx.root, "--sweep")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((wt_a / "new-dir" / "one.txt").exists())
            self.assertIn("파일 2개", result.stdout)

    def test_sweep_does_nothing_without_origin_head(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)
            git(fx.root, "fetch", "-q", "origin")
            git(fx.root, "remote", "set-head", "origin", "--delete")
            fx.age(wt_a)

            result = fx.finalize(fx.root, "--sweep")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(wt_a.exists())
            self.assertEqual(result.stdout, "")

    def test_sweep_never_removes_the_calling_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            wt_a = fx.add_worktree("a")
            fx.github_merge("a", 1)
            git(fx.root, "fetch", "-q", "origin")
            fx.age(wt_a)

            result = fx.finalize(wt_a, "--sweep")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(wt_a.exists())

    def test_session_start_hook_reports_sweep_result(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fx = Fixture(td)
            merged = fx.add_worktree("merged")
            fx.github_merge("merged", 1)
            git(fx.root, "fetch", "-q", "origin")
            fx.age(merged)
            env = {
                **fx.env(),
                "CLAUDE_PLUGIN_ROOT": str(REPO_ROOT),
                "DCNESS_FORCE_ENABLE": "1",
                "HOME": str(fx.td / "home"),
            }

            result = subprocess.run(
                ["bash", str(REPO_ROOT / "hooks" / "session-start.sh")],
                input=json.dumps({"sessionId": "sweep-hook"}),
                cwd=fx.root,
                capture_output=True,
                text=True,
                env=env,
                timeout=30,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(merged.exists())
            context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertIn(f"머지된 작업 폴더 정리: {merged}", context)

if __name__ == "__main__":
    unittest.main()
