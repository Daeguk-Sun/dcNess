"""새 결정·AC 번호를 정할 때 안내하는 명령이 다른 브랜치와 작업 폴더의 번호까지 찾는지 확인한다."""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NextNumberCommandTests(unittest.TestCase):
    def git(self, cwd: Path, *args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=cwd, check=True, capture_output=True,
        )

    def write(self, root: Path, number: str, ac: str) -> None:
        for path, text in (
            (f"docs/decisions/{number}-x.md", "# 결정\n"),
            (f"docs/epics/epic-{number}/stories.md", f"- {ac}: Given\n"),
        ):
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")

    def commit(self, root: Path) -> None:
        self.git(root, "add", "-A")
        self.git(root, "commit", "-m", "x")

    def test_lists_unmerged_remote_uncommitted_worktree_and_deleted_numbers(self) -> None:
        guide = (ROOT / "docs/plugin/deliverables-map.md").read_text(encoding="utf-8")
        section = guide.split("### 다음 번호 정하기", 1)[1]
        match = re.search(r"```bash\n(.*?)```", section, re.S)
        assert match is not None
        with tempfile.TemporaryDirectory() as tmp:
            origin, repo, peer, other = (Path(tmp) / n for n in ("origin", "repo", "peer", "other tree"))
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
            self.git(Path(tmp), "clone", "-q", str(origin), str(repo))
            self.git(repo, "checkout", "-q", "-B", "main")
            self.write(repo, "0001", "AC-001")
            self.commit(repo)
            self.git(repo, "push", "-q", "origin", "main")
            # 다른 컴퓨터에서 push 했고 아직 병합하지 않은 브랜치
            self.git(Path(tmp), "clone", "-q", str(origin), str(peer))
            self.git(peer, "checkout", "-q", "-b", "feature/peer")
            self.write(peer, "0002", "AC-999")
            self.commit(peer)
            self.git(peer, "push", "-q", "origin", "feature/peer")
            # 같은 컴퓨터의 다른 작업 폴더에 있는 커밋 전 문서
            self.git(repo, "worktree", "add", "-q", "-b", "feature/other", str(other))
            self.write(other, "0003", "AC-1000")
            # 만들었다가 삭제한 번호
            self.write(repo, "0004", "AC-002")
            self.commit(repo)
            self.git(repo, "rm", "-rq", "docs/decisions/0004-x.md", "docs/epics/epic-0004")
            self.git(repo, "commit", "-m", "x")

            # 병합 충돌을 풀면서 새로 붙인 번호. 브랜치는 어느 작업 폴더에도 없다
            self.git(repo, "checkout", "-q", "-b", "feature/merge", "HEAD~2")
            self.git(repo, "merge", "--no-commit", "--no-ff", "main")
            self.write(repo, "0005", "AC-1001")
            self.commit(repo)
            self.git(repo, "checkout", "-q", "main")

            for shell in ("bash", "zsh"):
                try:
                    result = subprocess.run(
                        [shell, "-c", match.group(1)], cwd=repo, capture_output=True, text=True,
                        stdin=subprocess.DEVNULL, check=True,
                    )
                except FileNotFoundError:
                    continue
                with self.subTest(shell=shell):
                    self.assertEqual(
                        result.stdout.split(),
                        "결정 번호: 0001 0002 0003 0004 0005 "
                        "AC 번호: AC-001 AC-002 AC-999 AC-1000 AC-1001".split(),
                    )


if __name__ == "__main__":
    unittest.main()
