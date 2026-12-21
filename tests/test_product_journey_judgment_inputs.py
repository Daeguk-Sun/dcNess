"""Judgment inputs a journey run leaves for the agent that decides what to re-run."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess  # nosec B404
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness import epic_outcome
from harness.outcome_scorecard import build_scorecard
from harness.product_journey import (
    JourneyConfigError,
    journey_history,
    main,
    read_receipts,
    record_skip,
    run_from_config,
)


CONFIG_PATH = Path("app/.maestro/dcness-journey.json")
EVIDENCE = Path(".dcness-work/product-journey")


def _command(code: str) -> dict[str, object]:
    return {"argv": [sys.executable, "-c", code], "timeout_sec": 10}


def _scenario(scenario_id: str, target_ac: list[str], exit_code: int = 0) -> dict[str, object]:
    return {
        "scenario_id": scenario_id,
        "description": f"{scenario_id} 화면 흐름",
        **_command(f"raise SystemExit({exit_code})"),
        "target_ac": target_ac,
    }


def _config(*, exits: tuple[int, int] = (0, 0), epic: bool = False) -> dict[str, object]:
    payload: dict[str, object] = {
        "version": 1,
        "journey_id": "fixture-judgment-journey",
        "target_ac": ["AC-1", "AC-2"],
        "boundary": "cli",
        "assertion": {
            "description": "각 시나리오 명령이 담당 AC 동작을 판정한다",
            "source": "journey_exit",
        },
        "human_intervention_count": 0,
        "commands": {
            "start": {**_command("print('started')"), "mode": "command"},
            "health": _command("print('healthy')"),
            "cleanup": _command("print('cleaned')"),
        },
        "scenarios": [
            _scenario("scenario-one", ["AC-1"], exits[0]),
            _scenario("scenario-two", ["AC-2"], exits[1]),
        ],
        "evidence_dir": EVIDENCE.as_posix(),
    }
    if epic:
        payload["epic_scope"] = {
            "epic": "epic-01-messaging",
            "representative_story": "story-04-compose-and-send",
            "selection_rationale": "작성과 발신이 한 흐름으로 통과한다",
            "execution_environment": "fixture-cli",
        }
    return payload


def _write_config(root: Path, payload: dict[str, object]) -> Path:
    path = root / CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _git(root: Path, *argv: str) -> str:
    return subprocess.run(  # nosec B603 B607
        ["git", *argv], cwd=root, capture_output=True, text=True, check=True
    ).stdout.strip()


def _git_project(root: Path) -> str:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "fixture@example.com")
    _git(root, "config", "user.name", "fixture")
    (root / ".gitignore").write_text(".dcness-work/\n", encoding="utf-8")
    _write_config(root, _config())
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "fixture")
    return _git(root, "rev-parse", "HEAD")


def _run(root: Path, run_id: str, **kwargs: object):  # type: ignore[no-untyped-def]
    return run_from_config(root, config_path=root / CONFIG_PATH, run_id=run_id, **kwargs)  # type: ignore[arg-type]


class CodeRevisionTests(unittest.TestCase):
    def test_receipt_records_the_commit_the_journey_ran_against(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            head = _git_project(root)
            clean = _run(root, "clean-run").receipt
            (root / "README.md").write_text("uncommitted", encoding="utf-8")
            dirty = _run(root, "dirty-run").receipt
            valid = read_receipts(root)

        self.assertEqual(clean["code_revision"], head)
        self.assertIs(clean["uncommitted_changes"], False)
        self.assertEqual(dirty["code_revision"], head)
        self.assertIs(dirty["uncommitted_changes"], True)
        self.assertEqual(len(valid), 2)

    def test_project_without_git_records_unknown_revision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            receipt = _run(root, "no-git-run").receipt
            valid = read_receipts(root)

        self.assertEqual(receipt["code_revision"], "unknown")
        self.assertIsNone(receipt["uncommitted_changes"])
        self.assertEqual(len(valid), 1)

    def test_receipt_written_before_the_field_existed_is_still_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            path = _run(root, "old-run").receipt_path
            receipt = json.loads(path.read_text(encoding="utf-8"))
            del receipt["code_revision"]
            del receipt["uncommitted_changes"]
            path.write_text(json.dumps(receipt), encoding="utf-8")
            valid = read_receipts(root)

        self.assertEqual([item["run_id"] for item in valid], ["old-run"])
        self.assertNotIn("code_revision", valid[0])

    def test_receipt_with_a_malformed_revision_is_discarded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            path = _run(root, "bad-run").receipt_path
            receipt = json.loads(path.read_text(encoding="utf-8"))
            receipt["code_revision"] = "not a revision"
            path.write_text(json.dumps(receipt), encoding="utf-8")
            valid = read_receipts(root)

        self.assertEqual(valid, [])


class JourneyHistoryTests(unittest.TestCase):
    def test_history_accumulates_runs_and_duration_of_one_journey(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config(exits=(0, 3)))
            first = _run(root, "run-1", measured_at="2026-07-10T00:00:00Z").receipt
            _run(root, "run-2", measured_at="2026-07-10T00:01:00Z")
            _run(
                root,
                "run-3",
                measured_at="2026-07-10T00:02:00Z",
                scenarios=["scenario-two"],
            )
            other = _config()
            other["journey_id"] = "another-journey"
            _write_config(root, other)
            _run(root, "run-other", measured_at="2026-07-10T00:03:00Z")
            history = journey_history(root, "fixture-judgment-journey")

        first_ms = sum(
            item["duration_ms"]
            for item in [*first["commands"].values(), *first["scenarios"]]
        )
        self.assertEqual(history["runs"], 3)
        self.assertEqual(history["failed"], 3)
        self.assertEqual(history["partial"], 1)
        self.assertGreaterEqual(history["duration_ms"], first_ms)
        self.assertEqual(history["consecutive_failures"], 3)

    def test_same_failure_signal_is_counted_across_full_and_partial_runs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config(exits=(0, 3)))
            _run(root, "run-1", measured_at="2026-07-10T00:00:00Z")
            _run(
                root,
                "run-2",
                measured_at="2026-07-10T00:01:00Z",
                scenarios=["scenario-two"],
            )
            same = journey_history(root, "fixture-judgment-journey")
            _write_config(root, _config(exits=(4, 0)))
            _run(root, "run-3", measured_at="2026-07-10T00:02:00Z")
            different = journey_history(root, "fixture-judgment-journey")
            _write_config(root, _config())
            _run(root, "run-4", measured_at="2026-07-10T00:03:00Z")
            passed = journey_history(root, "fixture-judgment-journey")

        self.assertEqual(same["same_signal_streak"], 2)
        self.assertEqual(same["previous_outcome"], "FAIL")
        self.assertEqual(different["same_signal_streak"], 1)
        self.assertEqual(different["previous_outcome"], "FAIL")
        self.assertEqual(different["consecutive_failures"], 3)
        self.assertEqual(passed["same_signal_streak"], 0)
        self.assertEqual(passed["consecutive_failures"], 0)
        self.assertEqual(passed["runs"], 4)

    def test_malformed_past_receipts_never_change_the_run_result(self) -> None:
        malformed: list[dict[str, object]] = [
            {"outcome": []},
            {"failure_reasons": 5},
            {"commands": {"start": {"duration_ms": "slow"}}, "scenarios": [7]},
            {"scenarios": "none", "ux_integrity": {"snapshots": [{"elements": 3}]}},
            {"measured_at": {"when": "never"}},
            {"partial": "yes", "ui_evidence": {"steps": [{"evidence": [{"path": 9}]}]}},
            {"commands": {"start": {"duration_ms": float("nan")}}},
            {"commands": {"start": {"duration_ms": float("inf")}}},
            {"commands": {"start": {"duration_ms": 10**400}}},
            {"commands": {"start": {"duration_ms": -5}}},
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config(exits=(0, 3)))
            _run(root, "run-1", measured_at="2026-07-10T00:00:00Z")
            template = json.loads(
                (root / EVIDENCE / "run-1/receipt.json").read_text(encoding="utf-8")
            )
            for index, override in enumerate(malformed):
                broken_dir = root / EVIDENCE / f"broken-{index}"
                broken_dir.mkdir()
                (broken_dir / "receipt.json").write_text(
                    json.dumps({**template, "run_id": f"broken-{index}", **override}),
                    encoding="utf-8",
                )
            (root / EVIDENCE / "broken-text").mkdir()
            (root / EVIDENCE / "broken-text/receipt.json").write_text("[1, 2", encoding="utf-8")
            _write_config(root, _config())
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = main(
                    [
                        "run",
                        "--project-root", str(root),
                        "--config", str(root / CONFIG_PATH),
                        "--run-id", "run-2",
                    ]
                )
            history = journey_history(root, "fixture-judgment-journey")

        self.assertEqual(code, 0)
        self.assertIn("outcome=PASS", stream.getvalue())
        self.assertIn("cumulative runs=", stream.getvalue())
        self.assertLess(history["duration_ms"], 600_000)
        # Each record is judged on its own: unreadable ones are dropped, and a
        # readable one with an odd optional field still counts as a run.
        self.assertGreaterEqual(history["runs"], 2)
        self.assertLessEqual(history["runs"], 2 + len(malformed))
        self.assertEqual(history["consecutive_failures"], 0)

    def test_history_failure_never_changes_the_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            argv = ["run", "--project-root", str(root), "--config", str(root / CONFIG_PATH)]
            out, err = io.StringIO(), io.StringIO()
            with (
                mock.patch(
                    "harness.product_journey.journey_history",
                    side_effect=RuntimeError("boom"),
                ),
                contextlib.redirect_stdout(out),
                contextlib.redirect_stderr(err),
            ):
                code = main([*argv, "--run-id", "run-1"])

        self.assertEqual(code, 0)
        self.assertTrue(out.getvalue().splitlines()[0].endswith("run-1/receipt.json"))
        self.assertIn("history unavailable", err.getvalue())

    def test_missing_screen_evidence_is_compared_by_its_path_inside_the_run(self) -> None:
        def _receipt(run_id: str, minute: int, missing: str) -> dict[str, object]:
            run_dir = f"{EVIDENCE.as_posix()}/{run_id}"
            return {
                "receipt_type": "dcness.product-journey",
                "journey_id": "fixture-judgment-journey",
                "run_id": run_id,
                "measured_at": f"2026-07-10T00:0{minute}:00Z",
                "outcome": "FAIL",
                "failure_reasons": ["ui_evidence_missing"],
                "evidence_paths": {"receipt": f"{run_dir}/receipt.json"},
                "ui_evidence": {
                    "steps": [
                        {
                            "step_id": "result",
                            "evidence": [
                                {
                                    "path": f"{run_dir}/{name}/screenshot.png",
                                    "present": name != missing,
                                }
                                for name in ("before", "after")
                            ],
                        }
                    ]
                },
            }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, missing in enumerate(("before", "before", "after")):
                run_dir = root / EVIDENCE / f"run-{index}"
                run_dir.mkdir(parents=True)
                (run_dir / "receipt.json").write_text(
                    json.dumps(_receipt(f"run-{index}", index, missing)), encoding="utf-8"
                )
                if index == 1:
                    same = journey_history(root, "fixture-judgment-journey")
            different = journey_history(root, "fixture-judgment-journey")

        self.assertEqual(same["same_signal_streak"], 2)
        self.assertEqual(different["same_signal_streak"], 1)
        self.assertEqual(different["consecutive_failures"], 3)

    def test_runs_of_the_same_second_keep_the_order_they_were_written_in(self) -> None:
        same_second = "2026-07-10T00:00:00Z"
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch("harness.product_journey._now_iso", return_value=same_second),
        ):
            root = Path(directory)
            _write_config(root, _config(exits=(0, 3)))
            _run(root, "before-fix", measured_at=same_second)
            _write_config(root, _config())
            _run(root, "b-first-pass", measured_at=same_second)
            _run(root, "after-fix", measured_at=same_second)
            history = journey_history(root, "fixture-judgment-journey")

        self.assertEqual(history["consecutive_failures"], 0)
        self.assertEqual(history["previous_outcome"], "PASS")
        self.assertEqual(history["failed"], 1)

    def test_run_prints_cumulative_history_after_the_receipt_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config(exits=(0, 3)))
            argv = ["run", "--project-root", str(root), "--config", str(root / CONFIG_PATH)]
            outputs: list[str] = []
            for run_id in ("run-1", "run-2"):
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    code = main([*argv, "--run-id", run_id])
                self.assertEqual(code, 1)
                outputs.append(stream.getvalue())
            receipt_path = (root / EVIDENCE / "run-2/receipt.json").resolve()

        first, second = (text.splitlines() for text in outputs)
        self.assertEqual(Path(second[0]), receipt_path)
        self.assertIn("runs=1", outputs[0])
        self.assertIn("no previous run", outputs[0])
        self.assertIn("runs=2", outputs[1])
        self.assertIn("failed=2", outputs[1])
        self.assertIn("duration=", outputs[1])
        self.assertIn("same as the previous run", outputs[1])
        self.assertIn("2 runs in a row", outputs[1])
        self.assertTrue(all(line.startswith("[product-journey] ") for line in first[1:]))


_BUILD_STEP = """
import os, pathlib, sys
home = os.environ.get("GRADLE_USER_HOME") or os.path.join(os.environ["HOME"], ".gradle")
cache = pathlib.Path(home) / "caches" / "fixture"
cache.mkdir(parents=True, exist_ok=True)
(cache / "dep.jar").write_bytes(b"x" * 65536)
run_dir = pathlib.Path(os.environ["DCNESS_PRODUCT_JOURNEY_RUN_DIR"])
(run_dir / "assemble.log").write_text("BUILD SUCCESSFUL\\n", encoding="utf-8")
"""


def _build_step_config(runner_env: dict[str, str] | None = None) -> dict[str, object]:
    payload = _config()
    payload.pop("scenarios")
    payload["target_ac"] = ["AC-1"]
    payload["commands"]["journey"] = _command(_BUILD_STEP)  # type: ignore[index]
    if runner_env:
        payload["env"] = runner_env
    return payload


class RunDirContentTests(unittest.TestCase):
    """A run directory is created per run and kept, so only evidence belongs in it."""

    def _run_cli(self, root: Path, run_id: str) -> str:
        argv = ["run", "--project-root", str(root), "--config", str(root / CONFIG_PATH)]
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = main([*argv, "--run-id", run_id])
        self.assertEqual(code, 0, stream.getvalue())
        return stream.getvalue()

    def test_ten_runs_with_a_build_step_leave_no_tool_cache_in_run_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project"
            home = Path(directory) / "home"
            home.mkdir()
            _write_config(root, _build_step_config())
            env = {key: value for key, value in os.environ.items() if key != "GRADLE_USER_HOME"}
            env["HOME"] = str(home)
            with mock.patch.dict(os.environ, env, clear=True):
                for index in range(10):
                    self._run_cli(root, f"run-{index:02d}")
            run_dirs = sorted(path for path in (root / EVIDENCE).iterdir() if path.is_dir())
            leftover_dirs = [path for run_dir in run_dirs for path in run_dir.rglob("*") if path.is_dir()]
            cache_kept = (home / ".gradle/caches/fixture/dep.jar").is_file()

        self.assertEqual(len(run_dirs), 10)
        self.assertEqual(leftover_dirs, [])
        self.assertTrue(cache_kept)

    def test_each_run_reports_its_run_dir_size(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _build_step_config({"GRADLE_USER_HOME": str(Path(directory) / "gradle-home")}))
            output = self._run_cli(root, "run-1")

        line = next(text for text in output.splitlines() if "run_dir=" in text)
        self.assertEqual(
            line.split("run_dir=", 1)[1].split()[0],
            (EVIDENCE / "run-1").as_posix(),
        )
        self.assertRegex(line, r"size=\d+(\.\d)?(B|KB)\b")

    def test_a_tool_cache_kept_in_the_run_dir_shows_in_the_reported_size(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # The pattern that filled consumer disks: tool home inside the run directory.
            _write_config(
                root,
                _build_step_config({"GRADLE_USER_HOME": str(root / EVIDENCE / "run-1/.gradle-home")}),
            )
            output = self._run_cli(root, "run-1")
            run_dir = root / EVIDENCE / "run-1"
            actual = sum(path.stat().st_size for path in run_dir.rglob("*") if path.is_file())

        line = next(text for text in output.splitlines() if "run_dir=" in text)
        self.assertGreater(actual, 65536)
        self.assertIn(f"size={actual / 1024:.1f}KB", line)

    def test_unreadable_entries_mark_the_size_as_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _build_step_config({"GRADLE_USER_HOME": str(Path(directory) / "gradle-home")}))
            real_walk = os.walk

            def walk_with_error(path, onerror=None):  # type: ignore[no-untyped-def]
                if onerror is not None:
                    onerror(PermissionError(13, "Permission denied", str(path)))
                return real_walk(path, onerror=onerror)

            with mock.patch("harness.product_journey.os.walk", walk_with_error):
                output = self._run_cli(root, "run-1")

        line = next(text for text in output.splitlines() if "run_dir=" in text)
        self.assertIn("unreadable=1", line)


class SkipRecordTests(unittest.TestCase):
    """The agent decides what to skip; the record keeps its decision and the facts it weighed."""

    def _skip(
        self,
        root: Path,
        run_id: str,
        *,
        basis_run: str | None = None,
        scenarios: list[str] | None = None,
    ) -> dict[str, object]:
        path = record_skip(
            root,
            config_path=root / CONFIG_PATH,
            reason="변경이 닿지 않는다",
            scenarios=scenarios,
            run_id=run_id,
            basis_run=basis_run,
        )
        return json.loads(path.read_text(encoding="utf-8"))

    def test_skip_record_keeps_the_reason_and_the_run_the_agent_named(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            head = _git_project(root)
            _run(root, "pass-run", measured_at="2026-07-10T00:00:00Z")
            path = record_skip(
                root,
                config_path=root / CONFIG_PATH,
                reason="문서만 바뀌어 이 흐름이 지나는 화면 코드에 닿지 않는다",
                run_id="skip-1",
                basis_run="pass-run",
            )
            record = json.loads(path.read_text(encoding="utf-8"))
            valid = read_receipts(root)

        self.assertEqual(path.name, "skip.json")
        self.assertEqual(record["record_type"], "dcness.product-journey-skip")
        self.assertEqual(record["journey_id"], "fixture-judgment-journey")
        self.assertEqual(record["code_revision"], head)
        self.assertIn("문서만 바뀌어", record["reason"])
        self.assertEqual(record["scenarios"], ["scenario-one", "scenario-two"])
        self.assertEqual(record["basis"]["run_id"], "pass-run")
        self.assertEqual(record["basis"]["code_revision"], head)
        self.assertEqual([item["run_id"] for item in valid], ["pass-run"])

    def test_acceptance_can_distinguish_tested_commit_from_unconfirmed_code(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _git_project(root)
            source = root / "app.py"
            source.write_text("value = 1")
            _git(root, "add", "app.py")
            _git(root, "commit", "-qm", "implementation")
            _run(root, "tested")
            same = self._skip(root, "accepted", basis_run="tested")
            self.assertEqual(same["code_revision"], same["basis"]["code_revision"])
            self.assertIs(same["basis"]["uncommitted_changes"], False)
            self.assertIs(same["uncommitted_changes"], False)
            self.assertEqual(len(read_receipts(root)), 1)

            source.write_text("value = 2")
            _run(root, "dirty")
            _git(root, "commit", "-qam", "rework")
            changed = self._skip(root, "compare", basis_run="tested")
            self.assertNotEqual(changed["code_revision"], changed["basis"]["code_revision"])
            dirty = self._skip(root, "inspect", basis_run="dirty")
            self.assertIs(dirty["basis"]["uncommitted_changes"], True)

    def test_a_scenario_that_passed_inside_a_failed_run_can_be_the_basis(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config(exits=(0, 3)))
            _run(root, "full-fail", measured_at="2026-07-10T00:00:00Z")
            record = self._skip(
                root, "skip-one", basis_run="full-fail", scenarios=["scenario-one"]
            )

        self.assertEqual(record["basis"]["run_id"], "full-fail")
        self.assertEqual(record["basis"]["outcome"], "FAIL")
        self.assertEqual(
            record["latest_results"],
            {"scenario-one": {"run_id": "full-fail", "result": "PASS"}},
        )
        self.assertNotIn("later_failure", record)

    def test_a_manifest_change_after_the_run_does_not_erase_the_basis(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            _run(root, "full-pass", measured_at="2026-07-10T00:00:00Z")
            grown = _config()
            scenarios = grown["scenarios"]
            assert isinstance(scenarios, list)
            scenarios.append(_scenario("scenario-three", ["AC-3"]))
            grown["target_ac"] = ["AC-1", "AC-2", "AC-3"]
            _write_config(root, grown)
            record = self._skip(
                root, "skip-one", basis_run="full-pass", scenarios=["scenario-one"]
            )
            valid = [item["run_id"] for item in read_receipts(root)]

        # The aggregate no longer counts the old receipt, but the agent's basis stays.
        self.assertEqual(valid, [])
        self.assertEqual(record["basis"]["run_id"], "full-pass")

    def test_a_later_failure_is_kept_as_a_fact_and_the_basis_stays(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            _run(root, "full-pass", measured_at="2026-07-10T00:00:00Z")
            _write_config(root, _config(exits=(0, 3)))
            _run(
                root,
                "later-partial-fail",
                measured_at="2026-07-10T00:01:00Z",
                scenarios=["scenario-two"],
            )
            failed_one = self._skip(
                root, "skip-two", basis_run="full-pass", scenarios=["scenario-two"]
            )
            untouched = self._skip(
                root, "skip-one", basis_run="full-pass", scenarios=["scenario-one"]
            )
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = main(
                    [
                        "skip",
                        "--project-root", str(root),
                        "--config", str(root / CONFIG_PATH),
                        "--reason", "변경이 닿지 않는다",
                        "--scenario", "scenario-two",
                        "--basis-run", "full-pass",
                    ]
                )

        self.assertIn("uncommitted_changes=", stream.getvalue())
        self.assertEqual(failed_one["basis"]["run_id"], "full-pass")
        self.assertEqual(failed_one["later_failure"]["run_id"], "later-partial-fail")
        self.assertEqual(
            failed_one["latest_results"]["scenario-two"],
            {"run_id": "later-partial-fail", "result": "FAIL"},
        )
        self.assertNotIn("later_failure", untouched)
        self.assertEqual(code, 0)
        output = stream.getvalue()
        self.assertIn("later-partial-fail", output)
        self.assertNotIn("nothing backs this skip", output)

    def test_a_run_that_never_reached_the_scenarios_is_not_a_later_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            _run(root, "full-pass", measured_at="2026-07-10T00:00:00Z")
            broken = _config()
            commands = broken["commands"]
            assert isinstance(commands, dict)
            commands["health"] = _command("raise SystemExit(7)")
            _write_config(root, broken)
            _run(root, "health-fail", measured_at="2026-07-10T00:01:00Z")
            _write_config(root, _config())
            record = self._skip(
                root, "skip-one", basis_run="full-pass", scenarios=["scenario-one"]
            )

        # Health failed before any scenario ran, so it observed nothing about them.
        self.assertEqual(record["basis"]["run_id"], "full-pass")
        self.assertNotIn("later_failure", record)
        self.assertEqual(
            record["latest_results"], {"scenario-one": {"run_id": "full-pass", "result": "PASS"}}
        )

    def test_a_run_level_failure_is_not_reported_as_a_scenario_pass(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            broken = _config()
            commands = broken["commands"]
            assert isinstance(commands, dict)
            commands["cleanup"] = _command("raise SystemExit(5)")
            _write_config(root, broken)
            # Both scenarios exit 0, then cleanup fails: the run as a whole failed.
            _run(root, "cleanup-fail", measured_at="2026-07-10T00:00:00Z")
            _write_config(root, _config())
            record = self._skip(
                root, "skip-one", basis_run="cleanup-fail", scenarios=["scenario-one"]
            )

        self.assertEqual(
            record["latest_results"],
            {"scenario-one": {"run_id": "cleanup-fail", "result": "FAIL"}},
        )
        self.assertIs(record["basis"]["run_level_failure"], True)

    def test_journey_without_scenarios_reports_its_latest_outcome(self) -> None:
        def _plain(exit_code: int) -> dict[str, object]:
            payload = _config()
            del payload["scenarios"]
            commands = payload["commands"]
            assert isinstance(commands, dict)
            commands["journey"] = _command(f"raise SystemExit({exit_code})")
            return payload

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _plain(0))
            _run(root, "pass-1", measured_at="2026-07-10T00:00:00Z")
            _write_config(root, _plain(4))
            _run(root, "fail-2", measured_at="2026-07-10T00:01:00Z")
            record = self._skip(root, "skip-a", basis_run="pass-1")

        self.assertEqual(record["basis"]["run_id"], "pass-1")
        self.assertEqual(record["later_failure"]["run_id"], "fail-2")
        self.assertEqual(
            record["latest_results"], {"journey": {"run_id": "fail-2", "result": "FAIL"}}
        )
        self.assertNotIn("scenarios", record)

    def test_skip_without_a_named_basis_records_none_and_rejects_unknown_runs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            _run(root, "full-pass", measured_at="2026-07-10T00:00:00Z")
            record = self._skip(root, "skip-none", scenarios=["scenario-one"])
            with self.assertRaises(JourneyConfigError):
                self._skip(root, "skip-bad", basis_run="no-such-run")
            with self.assertRaises(JourneyConfigError):
                record_skip(
                    root,
                    config_path=root / CONFIG_PATH,
                    reason="없는 시나리오",
                    scenarios=["scenario-missing"],
                )
            with self.assertRaises(JourneyConfigError):
                record_skip(root, config_path=root / CONFIG_PATH, reason="  ")

        # The tool does not pick a basis on the agent's behalf.
        self.assertIsNone(record["basis"])
        self.assertEqual(
            record["latest_results"],
            {"scenario-one": {"run_id": "full-pass", "result": "PASS"}},
        )

    def test_cli_skip_writes_the_record_and_reports_the_facts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config())
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = main(
                    [
                        "skip",
                        "--project-root", str(root),
                        "--config", str(root / CONFIG_PATH),
                        "--reason", "문서만 바뀌었다",
                        "--run-id", "cli-skip",
                    ]
                )
            written = (root / EVIDENCE / "cli-skip/skip.json").is_file()
            missing_reason = main(
                ["skip", "--project-root", str(root), "--config", str(root / CONFIG_PATH), "--reason", ""]
            )

        self.assertEqual(code, 0)
        self.assertTrue(written)
        self.assertIn("no basis run named", stream.getvalue())
        self.assertEqual(missing_reason, 2)


class LinkedWorktreeHistoryTests(unittest.TestCase):
    """A fresh linked worktree still sees the runs recorded in the main worktree."""

    def test_history_and_skip_basis_read_the_main_worktree_runs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            main_root = Path(directory) / "main"
            main_root.mkdir()
            _git_project(main_root)
            _run(main_root, "main-pass", measured_at="2026-07-10T00:00:00Z")
            linked = Path(directory) / "linked"
            _git(main_root, "worktree", "add", "-q", str(linked), "-b", "work")
            _run(linked, "linked-fail-free", measured_at="2026-07-10T00:01:00Z")
            history = journey_history(linked, "fixture-judgment-journey")
            record = json.loads(
                record_skip(
                    linked,
                    config_path=linked / CONFIG_PATH,
                    reason="변경이 닿지 않는다",
                    scenarios=["scenario-one"],
                    run_id="skip-linked",
                    basis_run="main-pass",
                ).read_text(encoding="utf-8")
            )
            main_history = journey_history(main_root, "fixture-judgment-journey")

        self.assertEqual(history["runs"], 2)
        self.assertEqual(record["basis"]["run_id"], "main-pass")
        # The main worktree does not read linked worktrees' records.
        self.assertEqual(main_history["runs"], 1)

    def test_runs_of_both_worktrees_with_the_same_id_and_second_are_both_kept(self) -> None:
        same_second = "2026-07-10T00:00:00Z"
        with tempfile.TemporaryDirectory() as directory:
            main_root = Path(directory) / "main"
            main_root.mkdir()
            _git_project(main_root)
            linked = Path(directory) / "linked"
            _git(main_root, "worktree", "add", "-q", str(linked), "-b", "work")
            _run(main_root, "run-1", measured_at=same_second)
            _run(linked, "run-1", measured_at=same_second)
            history = journey_history(linked, "fixture-judgment-journey")
            with self.assertRaises(JourneyConfigError):
                record_skip(
                    linked,
                    config_path=linked / CONFIG_PATH,
                    reason="변경이 닿지 않는다",
                    basis_run="run-1",
                )

        self.assertEqual(history["runs"], 2)

    def test_an_evidence_dir_linked_to_the_main_worktree_is_read_once(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            main_root = Path(directory) / "main"
            main_root.mkdir()
            _git_project(main_root)
            _run(main_root, "main-pass", measured_at="2026-07-10T00:00:00Z")
            linked = Path(directory) / "linked"
            _git(main_root, "worktree", "add", "-q", str(linked), "-b", "work")
            (linked / ".dcness-work").symlink_to(main_root / ".dcness-work")
            history = journey_history(linked, "fixture-judgment-journey")

        self.assertEqual(history["runs"], 1)


class NotRerunIsNotAPassTests(unittest.TestCase):
    def test_epic_summary_ignores_partial_reruns_and_skip_records(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_config(root, _config(exits=(0, 3), epic=True))
            _run(root, "full-fail", measured_at="2026-07-10T00:00:00Z")
            _write_config(root, _config(epic=True))
            partial = _run(
                root,
                "partial-pass",
                measured_at="2026-07-10T00:01:00Z",
                scenarios=["scenario-two"],
            )
            record_skip(
                root,
                config_path=root / CONFIG_PATH,
                reason="scenario-one 은 바뀌지 않았다",
                scenarios=["scenario-one"],
                run_id="skip-one",
                recorded_at="2026-07-10T00:02:00Z",
            )
            summary = epic_outcome.collect(root, "epic-01-messaging")

        self.assertEqual(partial.exit_code, 0)
        self.assertFalse(summary["close_ready"])
        self.assertEqual(summary["confirmed_criteria"], 1)
        self.assertEqual(summary["total_criteria"], 2)
        self.assertEqual(
            [flow["evidence_path"] for flow in summary["flows"]],
            [(EVIDENCE / "full-fail/receipt.json").as_posix()],
        )

    def test_scorecard_ignores_partial_reruns_and_skip_records(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "project"
            root.mkdir()
            _write_config(root, _config(exits=(0, 3)))
            _run(root, "full-fail", measured_at="2026-07-10T00:00:00Z")
            _write_config(root, _config())
            _run(
                root,
                "partial-pass",
                measured_at="2026-07-10T00:01:00Z",
                scenarios=["scenario-two"],
            )
            record_skip(
                root,
                config_path=root / CONFIG_PATH,
                reason="scenario-one 은 바뀌지 않았다",
                scenarios=["scenario-one"],
                run_id="skip-one",
                recorded_at="2026-07-10T00:02:00Z",
            )
            projects_file = base / "projects.json"
            projects_file.write_text(
                json.dumps({"version": 1, "projects": [str(root)]}), encoding="utf-8"
            )
            outcome = build_scorecard(
                projects_file,
                measured_at="2026-07-11T00:00:00Z",
                as_of="2026-07-11T00:00:00Z",
                redact_paths=True,
            )["product_outcome"]

        self.assertEqual(outcome["numerator"], 0)
        self.assertEqual(outcome["denominator"], 1)
        self.assertEqual(outcome["product_ac"], {"passed": 1, "total": 2})


if __name__ == "__main__":
    unittest.main()
