"""cross-ref 옛 명칭 금지 검사가 줄 안의 키워드로 검사를 건너뛰지 않는지 확인한다."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_cross_refs.mjs"


@unittest.skipUnless(shutil.which("node") and shutil.which("git"), "node/git 필요")
class CrossRefDenyListTest(unittest.TestCase):
    def _run(self, files: dict[str, str]) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            for rel, text in files.items():
                path = repo / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            return subprocess.run(
                ["node", str(SCRIPT)],
                cwd=repo,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
            )

    def test_keyword_on_same_line_does_not_exempt_old_name(self) -> None:
        for keyword in ("옛", "폐기", "legacy", "deprecated", "history"):
            with self.subTest(keyword=keyword):
                result = self._run({
                    "commands/sample.md": f"# 샘플\n\n{keyword} 명령 /auto-loop 를 사용함\n",
                })
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("commands/sample.md:3", result.stdout + result.stderr)

    def test_inline_code_still_exempts_section_number(self) -> None:
        result = self._run({
            "commands/sample.md": "# 샘플\n\n`§3` 표기는 코드 안이라 허용됨\n",
        })
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
