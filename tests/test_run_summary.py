"""run 요약 기록 보존 계약 (#1331).

run 폴더(prose/ledger)는 14일 뒤 삭제되지만, 프로젝트 단위 요약 기록은 남아
cross-project outcome scorecard 가 과거 run 을 계속 집계한다.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from harness import session_state as state
from harness.outcome_scorecard import _read_run_summaries, build_scorecard
from harness.report_conclusion import ReportConclusion

SID = "11111111-2222-4333-8444-555555555555"
RID = "run-aaaa0001"


class RunSummaryRetentionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.project = self.root / "project"
        self.base = self.project / ".claude" / "harness-state"
        self.projects_file = self.root / "projects.json"
        self.projects_file.write_text(
            json.dumps({"version": 1, "projects": [str(self.project)]}), encoding="utf-8"
        )

    def tearDown(self) -> None:
        self._td.cleanup()

    def _run(
        self, rid: str = RID, *, pr_number: int = 7, pr_events: tuple[str, ...] = ("pr_created", "pr_merged")
    ) -> Path:
        state.transition(SID, "run_started", run_id=rid, base_dir=self.base, entry_point="impl")
        run_dir = state.run_dir(SID, rid, base_dir=self.base, create=True)
        prose = '독립 검토 결과\n결론: FAIL\nMUST FIX: 0\n'
        prose_path = run_dir / "impl-validator.md"
        prose_path.write_text(prose, encoding="utf-8")
        state.transition(
            SID,
            "step_completed",
            run_id=rid,
            base_dir=self.base,
            agent="impl-validator",
            mode=None,
            enum="PROSE_LOGGED",
            prose=prose,
            prose_path=prose_path,
        )
        url = f"https://example.invalid/repo/pull/{pr_number}"
        for event in pr_events:
            state.transition(
                SID,
                "ledger_checkpoint",
                run_id=rid,
                base_dir=self.base,
                event=event,
                pr_number=pr_number,
                url=url,
            )
        state.transition(SID, "run_completed", run_id=rid, base_dir=self.base)
        return run_dir

    def _expire(self, run_dir: Path) -> None:
        old = time.time() - state.DEFAULT_RUN_DIR_TTL_SEC - 3600
        for child in run_dir.iterdir():
            os.utime(child, (old, old))
        os.utime(run_dir, (old, old))

    def _process(self) -> dict:
        return build_scorecard(self.projects_file, redact_paths=True)["process_evidence"]

    def _summaries(self) -> list[dict]:
        path = self.base / "run-summaries.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_scorecard_recovers_only_matching_empty_conclusions_from_old_summaries(self) -> None:
        self.base.mkdir(parents=True)
        path = self.base / "run-summaries.jsonl"

        def summary(*values, sid=SID, rid=RID, mode=None, ts="2026-06-01T00:00:01Z"):
            return {
                "kind": "run_summary", "session_id": sid, "run_id": rid,
                "started_at": "2026-06-01T00:00:00Z", "finished_at": "2026-06-01T00:00:02Z",
                "steps": [
                    {"agent": "impl-validator", "mode": mode, "ts": ts, "conclusion": value}
                    for value in values
                ],
                "events": [],
            }

        first = summary("PASS", "PASS", "FAIL", "FAIL")
        first["events"] = [{"event": "blocked"}]
        latest = summary("", "", "PASS", "")
        latest["steps"][3]["agent"] = "build-worker"
        latest["steps"][0]["conclusion_error"] = "결론 줄 없음"
        records = [
            first, summary("FAIL", ""), summary("PASS", sid="another"),
            summary("PASS", rid="another"), summary("PASS", mode="CODEBASE_SANITY"),
            summary("PASS", ts="2026-06-01T00:00:02Z"), latest,
        ]
        original = "\n".join(json.dumps(r) for r in records)
        path.write_text(original, encoding="utf-8")
        result = _read_run_summaries(self.project)[SID, RID]
        self.assertEqual(result["steps"], summary("FAIL", "PASS", "PASS")["steps"] + [latest["steps"][3]])
        self.assertEqual(result["events"], [])
        self.assertEqual(path.read_text(encoding="utf-8"), original)
        self.assertEqual(self._process()["impl_validator_rework"]["numerator"], 1)

    def test_summary_matches_repeated_steps_without_a_timestamp_and_ignores_invalid_values(self) -> None:
        self.base.mkdir(parents=True)
        path = self.base / "run-summaries.jsonl"

        def snapshot(ts, *values):
            return json.dumps({
                "kind": "run_summary", "session_id": SID, "run_id": RID,
                "steps": [
                    {"agent": "impl-validator", "mode": None, "ts": ts, "conclusion": value}
                    for value in values
                ],
            })

        for ts in ("", None):
            with self.subTest(ts=ts):
                rows = [snapshot(ts, "FAIL", "PASS"), snapshot(ts, "BAD", "TESTS_FAIL"), snapshot(ts, "", "")]
                path.write_text("\n".join(rows), encoding="utf-8")
                steps = _read_run_summaries(self.project)[SID, RID]["steps"]
                self.assertEqual([s["conclusion"] for s in steps], ["FAIL", "PASS"])

    def test_deleted_run_dir_stays_in_scorecard_through_summary(self) -> None:
        run_dir = self._run()
        self._expire(run_dir)
        self.assertEqual(state.cleanup_stale_run_dirs(base_dir=self.base), 1)
        self.assertFalse(run_dir.exists())

        process = self._process()
        self.assertEqual(process["finished_runs"]["numerator"], 1)
        self.assertEqual(process["finished_runs"]["denominator"], 1)
        self.assertEqual(process["pr_merge_success"]["numerator"], 1)
        self.assertEqual(process["pr_merge_success"]["denominator"], 1)
        self.assertEqual(process["impl_validator_rework"]["numerator"], 1)

        serialized = json.dumps(self._summaries(), ensure_ascii=False)
        self.assertNotIn(str(self.project), serialized)
        self.assertNotIn("독립 검토 결과", serialized)

    def test_run_in_both_run_dir_and_summary_is_counted_once(self) -> None:
        self._run()
        self.assertTrue(self._summaries())

        process = self._process()
        self.assertEqual(process["finished_runs"]["numerator"], 1)
        self.assertEqual(process["finished_runs"]["denominator"], 1)
        self.assertEqual(process["pr_merge_success"]["denominator"], 1)

    def test_pr_created_in_deleted_run_matches_merge_in_live_run(self) -> None:
        old = self._run("run-aaaa0002", pr_events=("pr_created",))
        self._expire(old)
        state.cleanup_stale_run_dirs(base_dir=self.base)
        self._run("run-aaaa0003", pr_events=("pr_merged",))

        process = self._process()
        self.assertEqual(process["pr_merge_success"]["numerator"], 1)
        self.assertEqual(process["pr_merge_success"]["denominator"], 1)

    def test_summary_only_runs_are_not_counted_as_waste_free(self) -> None:
        run_dir = self._run()
        self._expire(run_dir)
        state.cleanup_stale_run_dirs(base_dir=self.base)

        waste = self._process()["waste_signals"]
        self.assertEqual(waste["denominator"], 0)
        self.assertEqual(waste["status"], "측정 불가")

    def test_cleanup_rerecord_keeps_conclusion_read_at_run_end(self) -> None:
        # 재현 조건: run 종료 때 읽힌 결론을 14일 청소 직전 재기록이 다시 읽지 못하면
        # (예: 결론 줄 계약이 바뀐 뒤 옛 보고) 마지막 기록의 결론이 빈 값으로 덮였다.
        run_dir = self._run()
        self.assertEqual(self._summaries()[-1]["steps"][0]["conclusion"], "FAIL")

        unreadable = ReportConclusion("", None, "결론 줄 없음")
        self._expire(run_dir)
        with mock.patch("harness.run_review.parse_report", return_value=unreadable):
            self.assertEqual(state.cleanup_stale_run_dirs(base_dir=self.base), 1)

        last = self._summaries()[-1]["steps"][0]
        self.assertEqual(last["conclusion"], "FAIL")
        self.assertNotIn("conclusion_error", last)

    def test_unreadable_conclusion_records_reason_instead_of_empty(self) -> None:
        # 앞선 기록이 없는 run 의 결론을 지금 읽을 수 없으면 빈 결론 대신 판정 불가 사유를 남긴다.
        self._run("run-aaaa0004")
        (self.base / "run-summaries.jsonl").unlink()

        unreadable = ReportConclusion("", None, "결론 줄 없음")
        with mock.patch("harness.run_review.parse_report", return_value=unreadable):
            self.assertTrue(state.record_run_summary(SID, "run-aaaa0004", base_dir=self.base))

        step = self._summaries()[-1]["steps"][0]
        self.assertEqual(step["conclusion"], "")
        self.assertEqual(step["conclusion_error"], "결론 줄 없음")

    def test_same_second_steps_keep_their_own_conclusions(self) -> None:
        # ts 는 초 단위라 같은 agent·mode·ts 가 겹칠 수 있다. 앞선 결론은 ledger 순서대로 짝지어야 한다.
        rid = "run-aaaa0005"
        with mock.patch.object(state, "_now_iso", return_value="2026-12-01T00:00:00+00:00"):
            state.transition(SID, "run_started", run_id=rid, base_dir=self.base, entry_point="impl")
            run_dir = state.run_dir(SID, rid, base_dir=self.base, create=True)
            for name, verdict, count in (("a.md", "FAIL", 1), ("b.md", "PASS", 0)):
                prose = f"검토\n결론: {verdict}\nMUST FIX: {count}\n"
                prose_path = run_dir / name
                prose_path.write_text(prose, encoding="utf-8")
                state.transition(
                    SID, "step_completed", run_id=rid, base_dir=self.base,
                    agent="impl-validator", mode=None, enum="PROSE_LOGGED",
                    prose=prose, prose_path=prose_path,
                )
            state.transition(SID, "run_completed", run_id=rid, base_dir=self.base)
        steps = self._summaries()[-1]["steps"]
        self.assertEqual([step["conclusion"] for step in steps], ["FAIL", "PASS"])
        self.assertEqual(steps[0]["ts"], steps[1]["ts"])

        unreadable = ReportConclusion("", None, "결론 줄 없음")
        with mock.patch("harness.run_review.parse_report", return_value=unreadable):
            self.assertTrue(state.record_run_summary(SID, rid, base_dir=self.base))
        self.assertEqual(
            [step["conclusion"] for step in self._summaries()[-1]["steps"]], ["FAIL", "PASS"]
        )

    def test_unreadable_reason_does_not_keep_report_text(self) -> None:
        # 공통 판정의 형식 오류 문구는 거부된 줄 전체를 담는다. 요약에는 사유만 남긴다.
        self._run("run-aaaa0006")
        (self.base / "run-summaries.jsonl").unlink()

        malformed = ReportConclusion("", None, f"결론 줄 형식 오류: 결론: PASS {self.project}/x.md")
        with mock.patch("harness.run_review.parse_report", return_value=malformed):
            self.assertTrue(state.record_run_summary(SID, "run-aaaa0006", base_dir=self.base))

        step = self._summaries()[-1]["steps"][0]
        self.assertEqual(step["conclusion_error"], "결론 줄 형식 오류")
        self.assertNotIn(str(self.project), json.dumps(self._summaries(), ensure_ascii=False))

    def test_summary_write_failure_does_not_block_run_completion(self) -> None:
        (self.base / "run-summaries.jsonl").mkdir(parents=True)
        run_dir = self._run()

        events = [json.loads(line) for line in (run_dir / "ledger.jsonl").read_text().splitlines()]
        self.assertEqual(events[-1]["event"], "run_finished")


if __name__ == "__main__":
    unittest.main()
