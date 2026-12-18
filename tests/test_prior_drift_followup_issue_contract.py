"""리뷰어가 찾은 기존 불일치는 머지를 막지 않고 메인이 별도 이슈로 등록한다는 마감 지침 계약."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FINISH_DOCS = ("skills/impl/impl-finish.md", "skills/impl-loop/impl-loop-finish.md")


class PriorDriftFollowupIssueTests(unittest.TestCase):
    def test_both_finish_docs_register_prior_drift_as_a_separate_issue(self) -> None:
        for path in FINISH_DOCS:
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIn("이번 PR 이 만들지 않은 기존 문서·코드 불일치", text)
                self.assertIn("이번 PR 의 머지를 막지 않는다", text)
                self.assertIn("`/to-issue` 로 수정 이슈를 등록하고 링크를 최종 보고에 남긴다", text)


if __name__ == "__main__":
    unittest.main()
