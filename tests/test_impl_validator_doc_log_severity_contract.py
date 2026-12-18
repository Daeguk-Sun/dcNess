"""문서·로그 지적의 머지 차단 기준이 Claude 와 Codex impl-validator 지침에 같이 있는지 확인한다."""
from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLAUDE_AGENT = ROOT / "docs" / "plugin" / "agents" / "impl-validator" / "impl-validator-agent.md"
FINDING_CLASSES = ROOT / "docs" / "plugin" / "agents" / "impl-validator" / "references" / "finding-classes.md"
CODEX_SKILL = ROOT / "codex" / "skills" / "dcness-impl-validator" / "SKILL.md"

# 두 provider 지침이 같은 판단 축을 쓰는지 보는 핵심 표현이다.
SHARED_CRITERION = (
    "문서·로그 영향",
    "잘못된 API 계약·데이터 처리·동작·진입점",
    "모니터링·집계가 깨질 때만 그 영향을 근거로 들어 `MUST FIX` 로 남긴다",
    "표현·표기·줄 번호 차이처럼 오해나 오동작으로 이어지지 않는 지적은 `NICE TO HAVE` 로 둔다",
    "합의한 AC 나 필수 계약을 어긴 서술은 표현 차이로 낮추지 않는다",
)


class ImplValidatorDocLogSeverityContractTest(unittest.TestCase):
    def test_claude_and_codex_validators_share_doc_log_criterion(self) -> None:
        for path in (CLAUDE_AGENT, CODEX_SKILL):
            text = path.read_text(encoding="utf-8")
            for needle in SHARED_CRITERION:
                with self.subTest(path=path.name, needle=needle):
                    self.assertIn(needle, text)

    def test_finding_class_keeps_notation_only_doc_findings_out_of_quality_gap(self) -> None:
        text = FINDING_CLASSES.read_text(encoding="utf-8")
        self.assertIn("모니터링·집계", text)
        self.assertIn("표현·표기 차이만 남으면 NICE TO HAVE", text)


if __name__ == "__main__":
    unittest.main()
