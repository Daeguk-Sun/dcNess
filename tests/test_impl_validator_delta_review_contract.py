"""Contracts for issue #1201 impl-validator delta re-review."""
from __future__ import annotations

import hashlib
import json
import statistics
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import sys
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path
from unittest.mock import patch

from evals import replay_impl_validator_delta as replay


ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class ImplValidatorDeltaReviewContractTests(unittest.TestCase):
    def test_behavior_fixture_receipt_digest_matches_prompt(self) -> None:
        receipt = (
            ROOT
            / "evals/cases/impl-validator-delta-rereview/prior-receipt.md"
        ).read_bytes()
        digest = hashlib.sha256(receipt).hexdigest()
        prompt = read("evals/cases/impl-validator-delta-rereview/prompt.md")

        self.assertIn(f"receipt sha256: `{digest}`", prompt)

    def test_impl_loop_reentry_supplies_receipt_identity_and_candidate_delta(
        self,
    ) -> None:
        finish = read("skills/impl-loop/impl-loop-finish.md")

        for needle in (
            "첫 라운드",
            "전체 holistic",
            "`prose_file` + `sha256`",
            "직전 candidate HEAD/tree/workspace root",
            "현재 candidate HEAD/tree/workspace root",
            "validator 실행 도구가 같은 작업 폴더에서 이어진 커밋의 직전 receipt를 run이 달라도 `[PREVIOUS_RECEIPT]`로 붙인다",
            "재리뷰는 횟수 한도가 아니라 수렴 판단으로 이어가며",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, finish)

    def test_claude_and_codex_reviewers_define_bounded_delta_mode(self) -> None:
        prompts = (
            read("docs/plugin/agents/impl-validator/impl-validator-agent.md"),
            read("codex/skills/dcness-impl-validator/SKILL.md"),
        )

        for prompt in prompts:
            with self.subTest(prompt=prompt[:40]):
                for needle in (
                    "재리뷰 delta mode",
                    "`prose_file` + `sha256`",
                    "직전 candidate HEAD/tree/workspace root",
                    "현재 candidate HEAD/tree/workspace root",
                    "직전 candidate HEAD..현재 candidate HEAD",
                    "전체 재독으로 승격",
                    "판정 범위와 그 근거",
                    "안 본 영역을 새로 통과 처리",
                    "직전 라운드가 `PASS`든 `FAIL`이든",
                    "reviewer가 판단",
                ):
                    self.assertIn(needle, prompt)
                self.assertNotIn("첫 라운드가 `FAIL`", prompt)
                self.assertNotIn("첫 라운드 `FAIL` 뒤", prompt)

    def test_rereview_after_pass_supplies_receipt_identity(self) -> None:
        for path in (
            "skills/impl/impl-finish.md",
            "skills/impl-loop/impl-loop-finish.md",
        ):
            finish = read(path)
            with self.subTest(path=path):
                for needle in (
                    "직전 `PASS` 뒤",
                    "`prose_file` + `sha256`",
                    "직전 candidate HEAD/tree/workspace root",
                    "현재 candidate HEAD/tree/workspace root",
                ):
                    self.assertIn(needle, finish)
                self.assertNotIn("validator `FAIL` 뒤 재리뷰에서는", finish)

    def test_two_round_replay_records_material_speedup_without_quality_loss(
        self,
    ) -> None:
        evidence = json.loads(
            read("evals/impl-validator-delta-replay-metadata.json")
        )
        rounds = evidence["rounds"]

        self.assertGreaterEqual(len(rounds), 2)
        self.assertEqual(rounds[0]["review_scope"], "full")
        baseline = rounds[0]["elapsed_seconds"]
        reductions = []
        for replay_round in rounds[1:]:
            with self.subTest(round=replay_round["round"]):
                self.assertEqual(replay_round["review_scope"], "delta")
                self.assertTrue(replay_round["quality_contract_preserved"])
                self.assertLess(replay_round["elapsed_seconds"], baseline)
                reductions.append(
                    100
                    * (baseline - replay_round["elapsed_seconds"])
                    / baseline
                )

        self.assertGreaterEqual(statistics.median(reductions), 15)
        self.assertGreaterEqual(
            baseline
            - statistics.median(
                replay_round["elapsed_seconds"]
                for replay_round in rounds[1:]
            ),
            30,
        )
        self.assertIn("replay_command", evidence)
        self.assertTrue(evidence["limitations"])

    def test_live_replay_hides_future_delta_until_round_one_finishes(self) -> None:
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "replay"
            calls = 0

            def fake_run(
                prompt: str, model: str, case_dir: Path
            ) -> tuple[str, float]:
                nonlocal calls
                calls += 1
                self.assertEqual(model, "sonnet")
                candidate_files = list(
                    case_dir.joinpath("candidate-round1").glob("*.md")
                )
                self.assertEqual(len(candidate_files), 110)
                if calls == 1:
                    self.assertFalse(case_dir.joinpath("candidate-delta").exists())
                    return 'three findings\n\n결론: FAIL\nMUST FIX: 0\n', 200.0
                self.assertEqual(
                    len(list(case_dir.joinpath("candidate-delta").glob("*.md"))),
                    4,
                )
                return 'resolved and one new finding\n\n결론: FAIL\nMUST FIX: 0\n', 100.0

            argv = [
                "replay_impl_validator_delta.py",
                "--output-dir",
                str(output),
            ]
            with (
                patch.object(sys, "argv", argv),
                patch.object(replay.shutil, "which", return_value="/bin/claude"),
                patch.object(replay, "_run_claude", side_effect=fake_run),
                patch.object(replay, "_judge", return_value=(True, "RESULT: PASS")),
                redirect_stdout(StringIO()),
            ):
                result = replay.main()
                self.assertEqual(result, 0)
                self.assertIs(type(result), int)

            self.assertEqual(calls, 2)
            metadata = json.loads(
                output.joinpath("metadata.json").read_text(encoding="utf-8")
            )
            self.assertEqual(metadata["fixture"]["first_candidate_files"], 110)
            self.assertEqual(metadata["fixture"]["first_candidate_lines"], 5500)
            self.assertEqual(metadata["fixture"]["delta_files"], 4)
            self.assertEqual(metadata["reduction_seconds"], 100.0)
            self.assertEqual(metadata["reduction_percent"], 50.0)

    def test_live_replay_rejects_fixture_too_small_for_seeded_findings(
        self,
    ) -> None:
        argv = [
            "replay_impl_validator_delta.py",
            "--modules",
            "102",
            "--output-dir",
            "/tmp/not-created-by-replay-test",
        ]
        stderr = StringIO()
        with (
            patch.object(sys, "argv", argv),
            patch.object(replay.shutil, "which", return_value="/bin/claude"),
            redirect_stdout(StringIO()),
            redirect_stderr(stderr),
            self.assertRaises(SystemExit),
        ):
            replay.main()
        self.assertIn("--modules must be at least 103", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
