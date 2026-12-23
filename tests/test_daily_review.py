"""Daily review publishes a verified suggestion once, never a partial report."""

import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from harness.session_state import DEFAULT_RUN_DIR_TTL_SEC
from scripts import daily_review as daily


class DailyReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "secretproject"
        self.registry = self.root / "projects.json"
        self.registry.write_text(json.dumps({"projects": [str(self.project)]}))
        self.state = self.root / "state"
        self.run = self.project / ".claude/harness-state/.sessions/abcd/runs/run-12345678"
        self.run.mkdir(parents=True)
        self.prose = self.run / "impl-validator.md"
        self.prose.write_text("검증 실패\nMUST FIX: 2\n결론: FAIL\n")
        self.log = self.run / "ledger.jsonl"
        self.events = [
            dict(event="run_started", ts="2026-12-11T11:01:40Z"),
            dict(
                event="step_completed",
                ts="2026-12-11T11:01:59Z",
                agent="impl-validator",
                prose_file=str(self.prose),
                sha256=hashlib.sha256(self.prose.read_bytes()).hexdigest(),
            ),
            dict(event="run_finished", ts="2026-12-11T11:02:00Z"),
        ]
        self.save()
        self.draft = "[task] 반복 검증 개선\n\n## Issue Brief\n\nrun-12345678\n\n확인할 수치"
        self.issues = self.enter("issues", return_value=[])
        self.model = self.enter("analyze", return_value=self.draft)
        self.publish = self.enter(
            "publish", return_value="https://github.com/Daeguk-Sun/dcNess/issues/3"
        )

    def enter(self, name, **kwargs):
        p = patch.object(daily, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def save(self):
        self.log.write_text("".join(json.dumps(e) + "\n" for e in self.events))

    def go(self):
        return daily.run(self.registry, self.state)

    def wait(self, states, probes):
        with patch.object(daily.subprocess, "Popen") as popen, \
             patch.object(daily, "command", side_effect=states), \
             patch.object(daily.subprocess, "run", side_effect=probes) as probe, \
             patch.object(daily.time, "sleep") as sleep:
            daily.wait_until_awake(attempts=3)
        return popen, probe, sleep

    def test_waits_for_full_wake_and_network(self):
        dark, full = "Capabilities are: CPU Network", "Capabilities are: CPU Graphics Audio Network"
        offline = MagicMock(returncode=1, stderr="error connecting")
        popen, probe, sleep = self.wait([dark] * 5 + [full], [offline, MagicMock(returncode=0)])
        self.assertEqual(probe.call_count, 2)
        self.assertEqual(sleep.call_count, 6)  # DarkWake does not use up attempts
        started = [c.args[0] for c in popen.call_args_list]
        self.assertTrue(any("-u" in args for args in started))
        self.assertTrue(any("-i" in args and str(daily.os.getpid()) in args for args in started))

    def test_wait_gives_up_with_the_connection_error(self):
        with self.assertRaisesRegex(RuntimeError, "error connecting"):
            self.wait(["CPU Graphics Network"], [MagicMock(returncode=1, stderr="error connecting")] * 3)

    def test_hung_probe_is_retried_but_login_failure_is_not(self):
        full = "CPU Graphics Network"
        hung = daily.subprocess.TimeoutExpired("gh", 20)
        for denied in (MagicMock(returncode=4, stderr=""), MagicMock(returncode=1, stderr="gh: Bad credentials (HTTP 401)")):
            _, probe, sleep = self.wait([full], [hung, denied])
            self.assertEqual((probe.call_count, sleep.call_count), (2, 1))
            self.assertEqual(probe.call_args.kwargs["timeout"], 20)

    def test_no_new_run_finishes_without_waiting_for_the_network(self):
        self.log.unlink()
        self.assertEqual(self.go(), "새로 완료된 실행이 없습니다.")
        self.issues.assert_not_called()

    def test_failed_command_leaves_its_error_message_in_the_log(self):
        with patch("sys.stderr", new_callable=io.StringIO) as log, \
             self.assertRaises(daily.subprocess.CalledProcessError):
            daily.command([sys.executable, "-c", "import sys; sys.exit('error connecting')"])
        self.assertIn("error connecting", log.getvalue())

    def test_table_rules_are_not_private_worker_text(self):
        report = self.root / "worker.md"
        report.write_text("|---|---|---|\n|고객|회사|주소|\n| 🔑 | !%#&*$! |\n")
        daily.reject_worker_quotes(self.draft + "\n|---|---|---|", {report})
        with self.assertRaises(ValueError):
            daily.reject_worker_quotes(self.draft + "\n|고객|회사|주소|", {report})

        with self.assertRaises(ValueError):
            daily.reject_worker_quotes(self.draft + "\n| 🔑 | !%#&*$! |", {report})

    def test_colliding_runs_keep_separate_evidence_and_are_processed_once(self):
        import shutil
        other = self.run.parents[2] / "second-session" / "runs" / self.run.name
        shutil.copytree(self.run, other)
        review = other / self.prose.name
        review.write_text("결론: PASS\nMUST FIX: 0\n")
        self.events[1].update(prose_file=str(review), sha256=daily.digest(review.read_bytes()))
        (other / self.log.name).write_text("".join(json.dumps(e) + "\n" for e in self.events))

        def check(folder, titles):
            names = sorted(p.name for p in folder.glob("project-*/run-*"))
            self.assertEqual(names, ["run-12345678-1", "run-12345678-2"])
            return self.draft.replace(self.run.name, names[1])
        self.model.side_effect = check
        self.go()
        self.go()
        self.model.assert_called_once()
        body = self.publish.call_args.args[1]
        self.assertIn("결론: PASS", body)
        self.assertNotIn("결론: FAIL", body)
        self.assertNotIn("second-session", body)

    def test_new_input_only_and_duplicate_across_days(self):
        self.go()
        self.go()
        self.model.assert_called_once()
        self.publish.assert_called_once()
        self.events[-1]["ts"] = "2026-12-11T11:02:01Z"
        self.save()
        self.go()
        self.assertEqual(self.model.call_count, 2)
        self.publish.assert_called_once()

    def test_daily_and_manual_share_instructions_and_measurements(self):
        self.assertIn((daily.ROOT / "docs/plugin/run-review.md").read_text(), daily.instructions())
        from harness.run_review import source_index
        expected = source_index(self.run)
        def read(cwd, *args):
            data = json.loads(next(cwd.rglob("timings.json")).read_text())
            self.assertEqual(data["elapsed_s"], expected["elapsed_s"])
            self.assertEqual(data["steps"], expected["steps"])
            return daily.NONE
        self.model.side_effect = read
        self.go()

    def test_source_reads_original_and_counts_all_token_results(self):
        logs = self.run / "headless-logs"
        logs.mkdir()
        (logs / "codex-headless-impl-validator-1.log").write_text(
            "tokens used\n560,000\n" + "x" * 100000 + "\ntokens used\n154,000\n"
        )

        def read(cwd, *args):
            self.assertEqual(next(cwd.rglob(self.prose.name)).read_text(), self.prose.read_text())
            self.assertIn("560,000", next(cwd.rglob("*.log")).read_text())
            return daily.NONE

        self.model.side_effect = read
        self.go()
        self.model.assert_called_once()
        self.publish.assert_not_called()

    def test_failed_publication_does_not_acknowledge_input(self):
        self.publish.side_effect = [RuntimeError("unavailable"), "url"]
        with self.assertRaises(RuntimeError):
            self.go()
        self.go()
        self.assertEqual(self.publish.call_count, 2)

    def test_same_title_as_open_issue_is_not_reposted(self):
        self.issues.return_value = [{"title": "[task] 반복 검증 개선", "number": 33, "state": "OPEN", "body": ""}]
        self.go()
        self.publish.assert_not_called()

    def test_closed_title_can_recur_on_new_evidence(self):
        self.issues.return_value = [dict(title="[task] 반복 검증 개선", number=33, state="CLOSED")]
        self.go()
        self.go()
        self.publish.assert_called_once()

    def test_no_candidate_is_valid_but_invalid_output_retries(self):
        self.model.side_effect = ["", daily.NONE]
        with self.assertRaises(ValueError):
            self.go()
        self.go()
        self.go()
        self.assertEqual(self.model.call_count, 2)
        self.publish.assert_not_called()

    def worker_events(self):
        return [
            dict(event="step_started", agent="build-worker"),
            dict(event="blocked", category="worker_boundary", agent="build-worker",
                 provider="codex-headless", reason="secretproject", raw_log="/private/log"),
            dict(event="boundary_block_accepted", blocked_agent="build-worker",
                 blocked_provider="codex-headless", blocked_raw_log="/private/log",
                 blocked_reason="secretproject", reason="sensitive decision"),
        ]

    def test_worker_validation_block_needs_matching_evidence(self):
        work = self.run / 'build-worker.md'
        row = dict(event='step_completed', agent='build-worker', mode=None,
                   provider='codex-headless', prose_file=str(work))
        blocked = dict(row, event='blocked', category='headless_validation_blocked')
        for conclusion, change in [
            ('VALIDATION_BLOCKED', dict(provider='claude-headless')),
            ('VALIDATION_BLOCKED', dict(mode='OTHER')),
            ('VALIDATION_BLOCKED', dict(prose_file='other.md')),
            ('VALIDATION_BLOCKED', dict(agent='impl-validator')),
            ('TESTS_FAIL', {}), ('PASS', {}), ('VALIDATION_BLOCKED', None),
        ]:
            with self.subTest(conclusion=conclusion, change=change):
                work.write_text(f'결론: VALIDATION_BLOCKED\n결론: {conclusion}\n')
                row['sha256'] = daily.digest(work.read_bytes())
                self.events[1:-1] = [row, dict(blocked, **change)] if change is not None else [row]
                self.save()
                with self.assertRaises(ValueError):
                    self.go()
        self.events[1:-1] = [row, blocked]
        self.save()
        work.write_text('다른 내용')
        with self.assertRaises(ValueError):
            self.go()
        work.write_text('결론: VALIDATION_BLOCKED\n결론: VALIDATION_BLOCKED\n')
        self.publish.assert_not_called()
        daily.run(self.registry, self.state, preview=True)
        self.assertIn('검증을 실행하지 못했습니다', self.publish.call_args.args[1])
        self.assertFalse((self.state / 'processed.json').exists())
        self.go()
        self.go()
        self.assertEqual(self.publish.call_count, 2)

    def test_validation_report_and_log_cannot_be_quoted(self):
        report = self.run / 'build-worker.md'
        report.write_text('- 고객사 가상상사 정산번호 A218\n가상상사_정산번호_A218\n결론: VALIDATION_BLOCKED\n')
        logs = self.run / 'headless-logs'
        logs.mkdir()
        (logs / 'worker.log').write_text(
            'codex\ntokens used\n2\n## Issue Brief\n**IssueType:** task\n**Priority:** major\n'
            '**Acceptance criteria:**\n담당자 가상대리 요청번호 AX712\n'
        )
        worker = dict(agent="build-worker", provider="claude-headless", prose_file=str(report))
        self.events[1:-1] = [
            dict(worker, event="step_completed", sha256=daily.digest(report.read_bytes())),
            dict(worker, event="blocked", category="headless_validation_blocked"),
        ]
        self.save()
        for line in ('고객사 가상상사 정산번호 A218', '기록은 가상상사_정산번호_A218 입니다.',
                     '기록은 가상상사_정산번호_A218입니다.', '담당자 가상대리 요청번호 AX712를 확인했습니다.', '담당자 가상대리 요청번호 AX712',
                     '검증 기록에 담당자 가상대리 요청번호 AX712 문구가 있습니다.'):
            self.model.return_value = self.draft + '\n- ' + line
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.go()
        self.publish.assert_not_called()
        self.model.return_value = self.draft + (
            "\n**IssueType:** task\n**Priority:** major\nCodex 실행의 tokens used 합계를 확인했습니다."
        )
        self.go()
        self.publish.assert_called_once()

    def test_public_fields_and_citations_do_not_hide_private_content(self):
        log = self.run / 'worker.log'
        log.write_text("run-12345678\n**Summary:** 고객사 가상상사\n고객사 가상상사\n"
                       "담당자 가상대리 요청번호 AX712\n**Priority:** minor\n")
        sources = {"key": (self.run.name, ["검증 중단"])}
        draft = self.draft + "\n**Priority:** minor\n**Summary:** run-12345678에서 검증이 중단됐습니다."
        with self.subTest(public=True):
            daily.proposal(draft, sources, [self.project], {log})
        log.write_text(log.read_text().replace("run-12345678\n", ""))
        for field in ("**Summary:** 담당자 가상대리 요청번호 AX712 확인 중 중단됐습니다.",
                      "**Summary:** 고객사 가상상사", "로그에 ‘고객사 가상상사’가 있습니다."):
            with self.subTest(field=field), self.assertRaises(ValueError):
                daily.proposal(self.draft + "\n" + field, sources, [self.project], {log})

    def test_issue_context_is_available_on_demand_in_one_analysis(self):
        self.issues.return_value = [dict(number=17, state='CLOSED', title='[bug] 범위 오류',
                                         body='괄호 설명이 붙은 경로를 놓침')]

        def compare(folder, titles):
            self.assertIn('괄호 설명이 붙은 경로를 놓침', (folder / 'issues/17.md').read_text())
            self.assertIn('#17 CLOSED [bug] 범위 오류', titles)
            return daily.NONE

        self.model.side_effect = compare
        self.go()
        self.model.assert_called_once()
        self.publish.assert_not_called()

    def test_pre_review_block_is_evidence_without_exposing_ledger_values(self):
        self.events[1:-1] = self.worker_events()
        self.save()
        daily.run(self.registry, self.state, preview=True)
        _, body, preview = self.publish.call_args.args
        self.assertTrue(preview)
        self.assertFalse((self.state / "processed.json").exists())
        self.assertIn("run-12345678", body)
        self.assertIn("수정 범위", body)
        self.assertIn("수용", body)
        for value in ("secretproject", "/private/log", "sensitive decision", "PASS"):
            self.assertNotIn(value, body)
        self.publish.reset_mock()
        self.go()
        self.go()
        self.publish.assert_called_once()

    def test_unaccepted_worker_block_and_review_are_both_reported(self):
        self.events[1:1] = self.worker_events()[:2]
        self.save()
        self.go()
        body = self.publish.call_args.args[1]
        self.assertIn("수정 범위", body)
        self.assertNotIn("수용", body)
        self.assertIn("MUST FIX: 2", body)

    def test_each_block_in_one_open_step_retains_its_own_acceptance(self):
        start, first, accept_first = self.worker_events()
        second = dict(first, raw_log="retry.log")
        accept_second = dict(accept_first, blocked_raw_log="retry.log")
        for attempts, accepted in (
            ([dict(first, category="codex_sandbox_permission_required"), second, accept_second], [True]),
            ([first, dict(event="blocked", reason="pending"), accept_first], [True]),
            ([first, second, accept_second], [False, True]),
            ([first, accept_first, second], [True, False]),
            ([first, second, accept_first], [False, False]),
        ):
            with self.subTest(accepted=accepted):
                self.events[1:-1] = [start, *attempts]
                self.save()
                daily.run(self.registry, self.state, preview=True)
                lines = self.publish.call_args.args[1].splitlines()
                self.assertEqual(["수용" in line for line in lines if "수정 범위" in line], accepted)

    def test_cannot_attach_acceptance_to_previous_attempt_or_cite_unknown_run_in_title(self):
        start, block, accepted = self.worker_events()
        self.events[1:-1] = [start, block, start, accepted]
        self.save()
        daily.run(self.registry, self.state, preview=True)
        self.assertNotIn("수용", self.publish.call_args.args[1])
        for draft in (self.draft.replace("[task]", "[task] run-deadbeef"),
                      "[task] run-12345678\n\n## Issue Brief\n\n근거 누락"):
            self.model.return_value = draft
            with self.assertRaises(ValueError):
                self.go()

    def test_run_without_a_record_can_be_cited_only_beside_one_with_evidence(self):
        sources = {"a": ("run-12345678", ["impl-validator.md · 결론: FAIL"]), "b": ("run-87654321", [])}
        draft = self.draft + "\n\n비교 사례 run-87654321"
        _, body = daily.proposal(draft, sources, [], set())
        self.assertIn("- run-12345678 · impl-validator.md · 결론: FAIL", body)
        self.assertIn("- run-87654321 · 공개할 수 있는 리뷰·차단 근거 없음", body)
        only_unrecorded = self.draft.replace("12345678", "87654321")
        for rejected in (only_unrecorded, only_unrecorded.replace("[task]", "[task] run-12345678"),
                         draft + " run-deadbeef"):
            with self.assertRaises(ValueError):
                daily.proposal(rejected, sources, [], set())

    def test_unrelated_events_and_partial_evidence_cannot_authorize_publication(self):
        start, block, accepted = self.worker_events()
        for events in ([start], [accepted], [block], [start, dict(block, category="other")],
                       [start, dict(block, agent="other")]):
            self.events[1:-1] = events
            self.save()
            with self.assertRaises(ValueError):
                self.go()
        self.events[1:-1] = [start, dict(block, reason="deploy/Dockerfile: first line\ntest fixture process stopped")]
        self.save()
        for extra in ("run-deadbeef", "_run-deadbeef_", "/private/log",
                      "work/data/check.log", "test fixture process stopped",
                      "run-DEADBEEF", "deploy/Dockerfile", "app/[id]/page.tsx"):
            self.model.return_value = self.draft + " " + extra
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.go()
        self.publish.assert_not_called()

    def test_provider_and_verdict_comparisons_do_not_look_like_leaked_paths(self):
        self.events[1:-1] = self.worker_events()
        self.save()
        self.model.return_value = self.draft + " Claude/Codex 결과와 PASS/FAIL 판정을 비교했습니다."
        daily.run(self.registry, self.state, preview=True)
        self.publish.assert_called_once()

    def test_chain_block_keeps_paths_in_worker_logs_private_across_attempts(self):
        start, block, _ = self.worker_events()
        logs = self.run / "headless-logs"
        logs.mkdir()
        for n, path in enumerate(("build-private.yml", "x/Runfile", "deploy/Dockerfile")):
            log = logs / f"worker-{n}.log"
            log.write_text(
                "----- MUTATION-TIME BOUNDARY GUARD -----\n"
                "quoted.txt: 확인할 수치\noutput\n"
                f"----- MUTATION-TIME BOUNDARY GUARD -----\n{path}: local details\n"
            )
        self.events[1:-1] = [
            start, dict(block, reason="mutation-time boundary recovery exhausted", raw_log=str(log)),
        ]
        self.save()
        daily.run(self.registry, self.state, preview=True)
        self.publish.assert_called_once()
        self.publish.reset_mock()
        for text in ("build-private.yml", "x/Runfile", "deploy/Dockerfile", "local details"):
            self.model.return_value = self.draft + " " + text
            with self.subTest(text=text), self.assertRaises(ValueError):
                daily.run(self.registry, self.state, preview=True)
        self.publish.assert_not_called()

    def test_blocked_file_names_are_private_even_without_the_reason(self):
        start, block, _ = self.worker_events()
        for path in ("internal-release.yaml", "x/Dockerfile", "Makefile"):
            self.events[1:-1] = [start, dict(block, reason=f"{path}: blocked by worker boundary")]
            self.save()
            self.model.return_value = self.draft + " " + path
            with self.subTest(path=path), self.assertRaises(ValueError):
                daily.run(self.registry, self.state, preview=True)
        self.publish.assert_not_called()

    def test_attempt_paths_stay_private_even_if_a_retry_passes_before_review(self):
        logs = self.run / "headless-logs"
        logs.mkdir()
        (logs / "attempt.log").write_text(
            "----- MUTATION-TIME BOUNDARY GUARD -----\n"
            "config/internal-release.yaml: local details\n"
        )
        start, block, _ = self.worker_events()
        for extra in ([], [start, block]):
            self.events[1:-2] = extra
            self.save()
            for snippet in ("internal-release.yaml", "local details"):
                with self.subTest(events=len(extra), snippet=snippet):
                    self.model.return_value = self.draft + " " + snippet
                    with self.assertRaises(ValueError):
                        daily.run(self.registry, self.state, preview=True)
        self.publish.assert_not_called()

    def test_private_basename_must_not_match_part_of_a_verified_run_id(self):
        start, block, _ = self.worker_events()
        self.events[1:-1] = [start, dict(block, reason="bin/run: worker restricted")]
        self.save()
        daily.run(self.registry, self.state, preview=True)
        self.publish.assert_called_once()
        for suffix in (" `run`", " bin/run", " run-deadbeef"):
            self.model.return_value = self.draft + suffix
            with self.assertRaises(ValueError):
                daily.run(self.registry, self.state, preview=True)

    def test_run_id_inside_private_file_or_decision_still_blocks_publication(self):
        start, block, accepted = self.worker_events()
        reason = "run-12345678 결과는 다음 회의에서 검토"
        self.events[1:-1] = [
            start, dict(block, reason="out/run-12345678.log: restricted"),
            dict(accepted, blocked_reason="out/run-12345678.log: restricted", reason=reason),
        ]
        self.save()
        for suffix in ("run-12345678.log", reason):
            self.model.return_value = self.draft + " " + suffix
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                daily.run(self.registry, self.state, preview=True)
        self.publish.assert_not_called()

    def test_no_publication_with_unverified_source_or_private_details(self):
        for tail in (
            "secretproject",
            "/Users/dc/name",
            "a@b.com",
            "https://private.test",
            "@somebody",
            "password=short-secret",
            "--password short-secret",
            "--custom-flag private",
            "비밀번호 값",
            '{"api_key":"small"}',
        ):
            self.model.return_value = self.draft + " " + tail
            with self.assertRaises(ValueError):
                self.go()
        self.model.return_value = self.draft.replace("12345678", "99999999")
        with self.assertRaises(ValueError):
            self.go()
        self.publish.assert_not_called()

    def test_unfinished_and_corrupt_are_not_consumed(self):
        end = self.events.pop()
        self.save()
        self.go()
        self.model.assert_not_called()
        self.events.append(end)
        self.save()
        self.prose.write_text("different")
        with self.assertRaises(ValueError):
            self.go()
        self.publish.assert_not_called()

    def test_retention_covers_two_weeks(self):
        self.assertGreaterEqual(DEFAULT_RUN_DIR_TTL_SEC, 14 * 86400)

    def test_preview_keeps_input_and_crash_marker_prevents_second_charge(self):
        daily.run(self.registry, self.state, preview=True)
        self.assertFalse((self.state / "processed.json").exists())
        _, body, preview = self.publish.call_args.args
        self.assertTrue(preview)
        self.assertIn("MUST FIX: 2", body)
        self.issues.return_value = [{"title": "renamed", "body": body, "number": 13, "state": "CLOSED"}]
        self.go()
        self.go()
        self.model.assert_called_once()
        self.publish.assert_called_once()

    def test_corrupt_run_does_not_hide_other_runs(self):
        broken = self.run.with_name("run-98765432")
        broken.mkdir()
        report = broken / "build-worker.md"
        report.write_text("검증 중단\n결론: VALIDATION_BLOCKED\n")
        worker = dict(agent="build-worker", provider="claude-headless", prose_file=str(report))
        rows = [self.events[0], dict(worker, event="step_completed", sha256=daily.digest(report.read_bytes())),
                dict(worker, event="blocked", category="headless_validation_blocked"), *self.events[1:]]
        (broken / "ledger.jsonl").write_text("".join(json.dumps(e) + "\n" for e in rows))
        self.go()
        self.publish.assert_called_once()
        self.assertEqual(len(json.loads((self.state / "processed.json").read_text())["seen"]), 1)

    def test_non_review_filename_is_not_published(self):
        self.prose.rename(self.run / "secret-name.md")
        self.events[1]["prose_file"] = "secret-name.md"
        self.save()
        with self.assertRaises(ValueError):
            self.go()
        self.publish.assert_not_called()

    def test_editor_explains_no_candidate(self):
        self.model.return_value = "이미 등록된 문제입니다.\n결론: 없음"
        self.go()
        self.go()
        self.model.assert_called_once()
        self.publish.assert_not_called()

    def test_resume_publication_even_if_another_run_finished(self):
        import shutil

        self.publish.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.go()
        _, body, _ = self.publish.call_args.args
        self.issues.return_value = [{"title": "renamed", "body": body, "number": 13, "state": "CLOSED"}]
        shutil.copytree(self.run, self.run.with_name("run-98765432"))

        def check(folder, titles):
            self.assertEqual(
                [item.name for item in folder.glob("project-*/run-*")], ["run-98765432"]
            )
            return daily.NONE

        self.model.side_effect = check
        self.go()
        self.assertEqual(self.model.call_count, 2)
        self.publish.assert_called_once()
        self.assertFalse((self.state / "publishing.json").exists())

    def test_mode_review_and_guard_telemetry(self):
        name = "impl-validator-CODE_VALIDATION-1.md"
        self.prose.rename(self.run / name)
        self.events[1]["prose_file"] = name
        self.save()
        telemetry = self.run / "guard-telemetry.jsonl"
        telemetry.write_text('{"kind":"blocked"}')
        context = self.project / ".claude/harness-state/guard-telemetry.jsonl"
        context.write_text('{"kind":"pre-commit"}')

        def check(folder, titles):
            self.assertEqual(
                next(folder.glob("project-*/project-guard-telemetry.jsonl")).read_bytes(),
                context.read_bytes(),
            )
            self.assertEqual(
                next(folder.rglob(telemetry.name)).read_bytes(), telemetry.read_bytes()
            )
            return self.draft

        self.model.side_effect = check
        self.go()
        self.assertIn(name, self.publish.call_args.args[1])

    def test_public_option_name_and_isolated_guard_context(self):
        import shutil

        second = self.root / "another"
        idle = self.root / "idle"
        self.registry.write_text(
            json.dumps({"projects": list(map(str, [self.project, second, idle]))})
        )
        shutil.copytree(
            self.run, second / self.run.relative_to(self.project).with_name("run-1234abcd")
        )
        for project, kind in [(self.project, "a"), (second, "b"), (idle, "unused")]:
            path = project / ".claude/harness-state/guard-telemetry.jsonl"
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(kind)

        def check(folder, titles):
            group = {
                run.name: (run.parent / "project-guard-telemetry.jsonl").read_text()
                for run in folder.glob("project-*/run-*")
            }
            self.assertEqual(group, {"run-12345678": "a", "run-1234abcd": "b"})
            self.assertEqual(len(list(folder.rglob("project-guard-telemetry.jsonl"))), 2)
            return self.draft + " 공개 옵션 `--preview`"

        self.model.side_effect = check
        self.go()
        self.publish.assert_called_once()
