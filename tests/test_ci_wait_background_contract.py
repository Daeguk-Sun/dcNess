"""CI 결과를 기다리는 동안 메인이 사용자 메시지에 답할 수 있게 백그라운드로 기다린다는 마감 지침 계약."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FINISH_DOCS = ("skills/impl/impl-finish.md", "skills/impl-loop/impl-loop-finish.md")


class CiWaitBackgroundTests(unittest.TestCase):
    def test_both_finish_docs_wait_for_ci_in_the_background(self) -> None:
        for path in FINISH_DOCS:
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIn("`run_in_background: true`로 실행한다", text)
                self.assertIn("기다리는 동안에도 사용자 메시지에 바로 답하고", text)

    def test_ci_check_step_does_not_point_to_the_merging_script(self) -> None:
        impl = (ROOT / "skills/impl/impl-finish.md").read_text(encoding="utf-8")
        self.assertIn("CI 결과를 기다리는 `gh pr checks --watch`는 Bash `run_in_background: true`로 실행한다", impl)
        ci_line = next(line for line in impl.splitlines() if "PR 생성 후 CI를 확인하고" in line)
        self.assertNotIn("pr-finalize.sh", ci_line)
        loop = (ROOT / "skills/impl-loop/impl-loop-finish.md").read_text(encoding="utf-8")
        self.assertIn("사용자 승인이 확인된 뒤에만 `$PLUGIN_ROOT/scripts/pr-finalize.sh`를 호출한다. `pr-finalize.sh`는 CI 결과를 기다리므로", loop)


if __name__ == "__main__":
    unittest.main()
