"""Codex workspace-write sandbox permission recovery contract (#1113)."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from harness import codex_sandbox_permission as permission
from harness import ledger
from harness.session_state import run_dir, transition


ROOT = Path(__file__).resolve().parents[1]


class CodexSandboxPermissionClassificationTests(unittest.TestCase):
    def _assert_post_run_guard_preserves_permission_receipt(
        self, guard_kind: str
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            sid = f"sid-{guard_kind}-permission"
            rid = "run-c0de1180"
            state_base = project / ".claude" / "harness-state"
            transition(
                sid,
                "run_started",
                run_id=rid,
                base_dir=state_base,
                entry_point="impl",
                lane="lite",
            )
            transition(
                sid,
                "step_started",
                run_id=rid,
                base_dir=state_base,
                agent="build-worker",
                mode=None,
            )

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement and validate.\n", encoding="utf-8")
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      exit 0
                    fi
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *) shift ;;
                      esac
                    done
                    cat >/dev/null
                    case "$GUARD_KIND" in
                      boundary)
                        mkdir -p hooks
                        printf 'outside boundary\\n' > hooks/catastrophic-gate.sh
                        ;;
                      tdd)
                        mkdir -p src
                        printf 'export const value = 1;\\n' > src/feature.ts
                        git add src/feature.ts
                        ;;
                    esac
                    printf 'java.net.SocketException: Operation not permitted\\n' >&2
                    printf 'Validation could not run.\\n\\n결론: VALIDATION_BLOCKED\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            env = os.environ.copy()
            for key in (
                permission.NETWORK_ENV,
                permission.WRITABLE_ROOTS_ENV,
                permission.RETRY_RECEIPT_ENV,
            ):
                env.pop(key, None)
            env.update(
                {
                    "DCNESS_FORCE_ENABLE": "1",
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "GUARD_KIND": guard_kind,
                    "PATH": (
                        f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin"
                    ),
                }
            )

            result = subprocess.run(
                [
                    str(ROOT / "scripts" / "dcness-codex-worker"),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(ROOT / "scripts" / "dcness-helper"),
                ],
                capture_output=True,
                env=env,
                text=True,
                timeout=30,
            )

            self.assertEqual(result.returncode, 1)
            expected_guard = (
                "changed files outside build-worker boundary"
                if guard_kind == "boundary"
                else "TDD GUARD failed"
            )
            self.assertIn(expected_guard, result.stderr)
            self.assertIn("permission_required receipt", result.stderr)

            receipt_paths = list(
                run_dir(sid, rid, base_dir=state_base).glob(
                    "codex-sandbox-permission-build-worker-*.json"
                )
            )
            self.assertEqual(len(receipt_paths), 1)
            receipt = json.loads(receipt_paths[0].read_text(encoding="utf-8"))
            self.assertEqual(receipt["state"], "permission_required")
            self.assertEqual(receipt["capabilities"], ["network_access"])

            events = ledger.read_events(sid, rid, base_dir=state_base)
            permission_events = [
                event
                for event in events
                if event.get("event") == "blocked"
                and event.get("category")
                == "codex_sandbox_permission_required"
            ]
            self.assertEqual(len(permission_events), 1)
            if guard_kind == "boundary":
                boundary_events = [
                    event
                    for event in events
                    if event.get("event") == "blocked"
                    and event.get("category") == "worker_boundary"
                ]
                self.assertEqual(len(boundary_events), 1)

    def test_boundary_guard_preserves_sandbox_permission_receipt(self) -> None:
        self._assert_post_run_guard_preserves_permission_receipt("boundary")

    def test_tdd_guard_preserves_sandbox_permission_receipt(self) -> None:
        self._assert_post_run_guard_preserves_permission_receipt("tdd")

    def test_codex_worker_records_permission_receipt_and_ledger_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            sid = "sid-sandbox-permission"
            rid = "run-a11ce111"
            state_base = project / ".claude" / "harness-state"
            transition(sid, "run_started", run_id=rid, base_dir=state_base, entry_point="impl", lane="lite")
            transition(sid, "step_started", run_id=rid, base_dir=state_base, agent="build-worker", mode=None)

            prompt_file = tmp / "prompt.md"
            prompt_file.write_text("Implement and validate.\n", encoding="utf-8")
            gradle_home = tmp / "gradle-home"
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            codex.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    if [ "$1" = "--help" ]; then
                      echo "Usage: codex [OPTIONS]"
                      exit 0
                    fi
                    out=""
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --output-last-message)
                          out="$2"
                          shift 2
                          ;;
                        *) shift ;;
                      esac
                    done
                    cat >/dev/null
                    printf 'GRADLE_USER_HOME=%s\\n' "$GRADLE_TEST_HOME"
                    printf 'java.net.SocketException: Operation not permitted\\n'
                    printf 'Codex sandbox denied write to %s/caches/modules.lock\\n' "$GRADLE_TEST_HOME"
                    printf 'Gradle validation blocked.\\n\\n결론: VALIDATION_BLOCKED\\nMUST FIX: 0\\n' > "$out"
                    """
                ),
                encoding="utf-8",
            )
            codex.chmod(0o755)

            env = os.environ.copy()
            for key in (
                permission.NETWORK_ENV,
                permission.WRITABLE_ROOTS_ENV,
                permission.RETRY_RECEIPT_ENV,
            ):
                env.pop(key, None)
            env.update(
                {
                    "DCNESS_RUN_ID": rid,
                    "DCNESS_SESSION_ID": sid,
                    "GRADLE_TEST_HOME": str(gradle_home),
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                }
            )

            result = subprocess.run(
                [
                    str(ROOT / "scripts" / "dcness-codex-worker"),
                    "build-worker",
                    "--prompt-file",
                    str(prompt_file),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(ROOT / "scripts" / "dcness-helper"),
                ],
                capture_output=True,
                env=env,
                text=True,
                timeout=30,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            receipt_paths = list(
                run_dir(sid, rid, base_dir=state_base).glob(
                    "codex-sandbox-permission-build-worker-*.json"
                )
            )
            self.assertEqual(len(receipt_paths), 1)
            receipt_path = receipt_paths[0]
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertEqual(receipt["state"], "permission_required")
            self.assertEqual(
                receipt["capabilities"], ["network_access", "writable_roots"]
            )
            self.assertIn("permission_required receipt", result.stderr)
            events = ledger.read_events(sid, rid, base_dir=state_base)
            permission_events = [
                event
                for event in events
                if event.get("event") == "blocked"
                and event.get("category")
                == "codex_sandbox_permission_required"
            ]
            self.assertEqual(len(permission_events), 1)
            self.assertEqual(
                permission_events[0].get("receipt_file"), str(receipt_path)
            )

    def test_socket_denial_and_gradle_cache_evidence_create_permission_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            gradle_home = tmp / "gradle-home"
            prose = tmp / "build-worker.md"
            raw_log = tmp / "codex.log"
            receipt_path = tmp / "codex-sandbox-permission.json"
            prose.write_text(
                'Gradle 검증 프로세스를 시작하지 못했습니다.\n\n결론: VALIDATION_BLOCKED\nMUST FIX: 0\n',
                encoding="utf-8",
            )
            raw_log.write_text(
                "GRADLE_USER_HOME=" + str(gradle_home) + "\n"
                "java.net.SocketException: Operation not permitted\n"
                "Codex sandbox denied write to "
                + str(tmp / "unrelated-cache" / "state.bin")
                + "\n"
                "Codex sandbox denied write to "
                + str(gradle_home / "caches" / "modules.lock")
                + "\n",
                encoding="utf-8",
            )

            receipt = permission.record_permission_required(
                prose_path=prose,
                raw_log_path=raw_log,
                project_root=project,
                receipt_path=receipt_path,
            )

            self.assertIsNotNone(receipt)
            assert receipt is not None
            self.assertEqual(receipt["state"], "permission_required")
            self.assertEqual(
                receipt["capabilities"], ["network_access", "writable_roots"]
            )
            self.assertEqual(
                receipt["suggested_writable_roots"],
                [str(gradle_home.resolve())],
            )
            self.assertEqual(receipt["retry_count"], 0)
            self.assertEqual(receipt["sandbox"], "workspace-write")
            self.assertFalse(receipt["danger_full_access"])
            self.assertTrue(receipt_path.is_file())
            self.assertIn("SocketException", json.dumps(receipt["evidence"]))
            self.assertIn(
                str(gradle_home),
                receipt["evidence"][-1]["signature"],
            )
            self.assertNotIn("unrelated-cache", receipt["evidence"][-1]["signature"])

    def test_real_sandbox_write_denial_formats_detect_gradle_root(self) -> None:
        """#1240 — Codex 는 'sandbox denied write to' 를 출력하지 않는다. 도구가 남기는 실제 형식을 읽는다."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            gradle_root = tmp / "user" / ".gradle"
            lock = gradle_root / "wrapper" / "dists" / "gradle-9.3.1-bin" / "abc" / "gradle-9.3.1-bin.zip.lck"
            spaced_root = tmp / "build cache" / ".gradle"
            spaced_lock = spaced_root / "caches" / "modules-2" / "modules-2.lock"
            cases = {
                "bsd-touch": (f"touch: {lock}: Operation not permitted", gradle_root),
                "gnu-touch": (
                    f"touch: cannot touch '{lock}': Operation not permitted",
                    gradle_root,
                ),
                "gnu-touch-utf8-quotes": (
                    f"touch: cannot touch ‘{lock}’: Operation not permitted",
                    gradle_root,
                ),
                "python": (
                    f"PermissionError: [Errno 1] Operation not permitted: '{lock}'",
                    gradle_root,
                ),
                "java": (
                    f"java.io.FileNotFoundException: {lock} (Operation not permitted)",
                    gradle_root,
                ),
                "java-spaced-path": (
                    f"java.io.FileNotFoundException: {spaced_lock} (Operation not permitted)",
                    spaced_root,
                ),
                "bsd-touch-spaced-path": (
                    f"touch: {spaced_lock}: Operation not permitted",
                    spaced_root,
                ),
            }
            for name, (line, expected_root) in cases.items():
                with self.subTest(name=name):
                    prose = tmp / f"{name}.md"
                    raw_log = tmp / f"{name}.log"
                    prose.write_text('Blocked\n\n결론: VALIDATION_BLOCKED\nMUST FIX: 0\n', encoding="utf-8")
                    raw_log.write_text(line + "\n", encoding="utf-8")

                    receipt = permission.record_permission_required(
                        prose_path=prose,
                        raw_log_path=raw_log,
                        project_root=project,
                        receipt_path=tmp / f"{name}.json",
                    )

                    self.assertIsNotNone(receipt)
                    assert receipt is not None
                    self.assertEqual(receipt["capabilities"], ["writable_roots"])
                    self.assertEqual(
                        receipt["suggested_writable_roots"],
                        [str(expected_root.resolve())],
                    )

    def _write_rollout(self, codex_home: Path, sid: str, items: list[dict]) -> None:
        sessions = codex_home / "sessions" / "2026" / "09" / "29"
        sessions.mkdir(parents=True)
        rollout = sessions / f"rollout-2026-09-29T11-08-46-{sid}.jsonl"
        rollout.write_text(
            "".join(
                json.dumps({"type": "response_item", "payload": item}) + "\n"
                for item in items
            ),
            encoding="utf-8",
        )

    def test_rollout_tool_output_is_execution_evidence(self) -> None:
        """#1240 — code-mode tool 출력은 stdout 로그에 없고 rollout 에만 남는다."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            codex_home = tmp / "codex-home"
            sid = "01a0eaeb-f35c-7321-bd5d-2646bfddd296"
            gradle_root = tmp / "user" / ".gradle"
            lock = gradle_root / "wrapper" / "dists" / "gradle-9.3.1-bin.zip.lck"
            nested_output = json.dumps(
                {
                    "exit_code": 1,
                    "output": (
                        "> Task :app:compileDebugKotlin\n"
                        "java.net.SocketException: Operation not permitted\n"
                        f"java.io.FileNotFoundException: {lock} (Operation not permitted)\n"
                    ),
                }
            )
            self._write_rollout(
                codex_home,
                sid,
                [
                    {
                        "type": "custom_tool_call_output",
                        "output": [
                            {"type": "input_text", "text": "Script completed\nOutput:\n"},
                            {"type": "input_text", "text": nested_output},
                        ],
                    }
                ],
            )
            prose = tmp / "build-worker.md"
            raw_log = tmp / "codex.log"
            prose.write_text('Blocked\n\n결론: VALIDATION_BLOCKED\nMUST FIX: 0\n', encoding="utf-8")
            raw_log.write_text(
                "OpenAI Codex v0.155.1\n--------\n"
                f"session id: {sid}\n--------\ncodex\nGradle 을 실행합니다.\n",
                encoding="utf-8",
            )

            with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
                receipt = permission.record_permission_required(
                    prose_path=prose,
                    raw_log_path=raw_log,
                    project_root=project,
                    receipt_path=tmp / "receipt.json",
                )

            self.assertIsNotNone(receipt)
            assert receipt is not None
            self.assertEqual(
                receipt["capabilities"], ["network_access", "writable_roots"]
            )
            self.assertEqual(
                receipt["suggested_writable_roots"], [str(gradle_root.resolve())]
            )

    def test_rollout_assistant_message_is_not_execution_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            codex_home = tmp / "codex-home"
            sid = "01a0eaeb-0000-7000-8000-000000000001"
            self._write_rollout(
                codex_home,
                sid,
                [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "java.net.SocketException: Operation not permitted",
                            }
                        ],
                    }
                ],
            )
            prose = tmp / "build-worker.md"
            raw_log = tmp / "codex.log"
            prose.write_text('Blocked\n\n결론: VALIDATION_BLOCKED\nMUST FIX: 0\n', encoding="utf-8")
            raw_log.write_text(f"session id: {sid}\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
                receipt = permission.record_permission_required(
                    prose_path=prose,
                    raw_log_path=raw_log,
                    project_root=tmp,
                    receipt_path=tmp / "receipt.json",
                )

            self.assertIsNone(receipt)

    def test_pass_does_not_require_reading_raw_log(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prose = tmp / "build-worker.md"
            prose.write_text('All gates passed\n\n결론: PASS\nMUST FIX: 0\n', encoding="utf-8")

            receipt = permission.record_permission_required(
                prose_path=prose,
                raw_log_path=tmp / "missing.log",
                project_root=tmp,
                receipt_path=tmp / "receipt.json",
            )

            self.assertIsNone(receipt)

    def test_non_sandbox_failures_do_not_create_permission_receipt(self) -> None:
        cases = {
            "assertion": "AssertionError: expected 2 but was 3",
            "compile": "Compilation failed: unresolved reference",
            "test": "Tests failed: 2 failures",
            "generic-permission": "Permission denied: ./gradlew",
            "cli": "codex CLI not found",
            "auth": "401 Unauthorized: authentication required",
            "timeout": "idle timeout after 180s",
        }
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            for name, raw_text in cases.items():
                with self.subTest(name=name):
                    prose = tmp / f"{name}.md"
                    raw_log = tmp / f"{name}.log"
                    receipt_path = tmp / f"{name}.json"
                    prose.write_text(
                        '검증을 완료하지 못했습니다.\n\n결론: VALIDATION_BLOCKED\nMUST FIX: 0\n',
                        encoding="utf-8",
                    )
                    raw_log.write_text(raw_text + "\n", encoding="utf-8")

                    receipt = permission.record_permission_required(
                        prose_path=prose,
                        raw_log_path=raw_log,
                        project_root=project,
                        receipt_path=receipt_path,
                    )

                    self.assertIsNone(receipt)
                    self.assertFalse(receipt_path.exists())

    def test_unrelated_write_denial_is_not_attached_to_gradle_root(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            gradle_home = tmp / "gradle-home"
            prose = tmp / "build-worker.md"
            raw_log = tmp / "codex.log"
            prose.write_text('Blocked\n\n결론: VALIDATION_BLOCKED\nMUST FIX: 0\n', encoding="utf-8")
            raw_log.write_text(
                "GRADLE_USER_HOME=" + str(gradle_home) + "\n"
                "java.net.SocketException: Operation not permitted\n"
                "Codex sandbox denied write to "
                + str(tmp / "unrelated-cache" / "state.bin")
                + "\n",
                encoding="utf-8",
            )

            receipt = permission.record_permission_required(
                prose_path=prose,
                raw_log_path=raw_log,
                project_root=project,
                receipt_path=tmp / "receipt.json",
            )

            self.assertIsNotNone(receipt)
            assert receipt is not None
            self.assertEqual(receipt["capabilities"], ["network_access"])
            self.assertEqual(receipt["suggested_writable_roots"], [])

    def test_sandbox_signature_without_validation_blocked_is_not_classified(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prose = tmp / "build-worker.md"
            raw_log = tmp / "codex.log"
            prose.write_text('Tests failed\n\n결론: TESTS_FAIL\nMUST FIX: 0\n', encoding="utf-8")
            raw_log.write_text(
                "java.net.SocketException: Operation not permitted\n",
                encoding="utf-8",
            )

            receipt = permission.record_permission_required(
                prose_path=prose,
                raw_log_path=raw_log,
                project_root=tmp,
                receipt_path=tmp / "receipt.json",
            )

            self.assertIsNone(receipt)

    def test_signature_quoted_only_in_final_prose_is_not_execution_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prose = tmp / "build-worker.md"
            raw_log = tmp / "codex.log"
            prose.write_text(
                "java.net.SocketException: Operation not permitted\n\n"
                '결론: VALIDATION_BLOCKED\nMUST FIX: 0\n',
                encoding="utf-8",
            )
            raw_log.write_text(
                "Codex command output contained no sandbox denial.\n"
                + permission._FINAL_PROSE_MARKER
                + "\n"
                + prose.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

            receipt = permission.record_permission_required(
                prose_path=prose,
                raw_log_path=raw_log,
                project_root=tmp,
                receipt_path=tmp / "receipt.json",
            )

            self.assertIsNone(receipt)

    def test_retry_denial_updates_existing_receipt_without_new_request(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prose = tmp / "build-worker.md"
            raw_log = tmp / "codex.log"
            receipt_path = tmp / "receipt.json"
            prose.write_text('Blocked\n\n결론: VALIDATION_BLOCKED\nMUST FIX: 0\n', encoding="utf-8")
            raw_log.write_text(
                "java.net.SocketException: Operation not permitted\n",
                encoding="utf-8",
            )
            receipt_path.write_text(
                json.dumps(
                    {
                        "receipt_type": permission.RECEIPT_TYPE,
                        "receipt_version": permission.RECEIPT_VERSION,
                        "state": "retrying",
                        "retry_count": 1,
                        "capabilities": ["network_access"],
                        "suggested_writable_roots": [],
                        "project_root": str(tmp),
                    }
                ),
                encoding="utf-8",
            )

            receipt = permission.record_permission_required(
                prose_path=prose,
                raw_log_path=raw_log,
                project_root=tmp,
                receipt_path=receipt_path,
                retry_receipt_path=receipt_path,
            )

            self.assertIsNotNone(receipt)
            assert receipt is not None
            self.assertEqual(receipt["state"], "retry_blocked")
            self.assertEqual(receipt["retry_count"], 1)

    def test_unclassified_validation_blocked_retry_stops_without_new_request(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prose = tmp / "build-worker.md"
            raw_log = tmp / "codex.log"
            receipt_path = tmp / "receipt.json"
            prose.write_text('Still blocked\n\n결론: VALIDATION_BLOCKED\nMUST FIX: 0\n', encoding="utf-8")
            raw_log.write_text("No recognised permission signature\n", encoding="utf-8")
            receipt_path.write_text(
                json.dumps(
                    {
                        "receipt_type": permission.RECEIPT_TYPE,
                        "receipt_version": permission.RECEIPT_VERSION,
                        "state": "retrying",
                        "retry_count": 1,
                        "capabilities": ["network_access"],
                        "suggested_writable_roots": [],
                        "project_root": str(tmp),
                    }
                ),
                encoding="utf-8",
            )

            receipt = permission.record_permission_required(
                prose_path=prose,
                raw_log_path=raw_log,
                project_root=tmp,
                receipt_path=receipt_path,
                retry_receipt_path=receipt_path,
            )

            self.assertIsNotNone(receipt)
            assert receipt is not None
            self.assertEqual(receipt["state"], "retry_blocked")
            self.assertEqual(receipt["repeat_evidence"], [])


def _permission_receipt(project: Path, *, include_root: bool = True) -> dict:
    roots = [str(project.parent / "gradle-home")] if include_root else []
    capabilities = ["network_access"]
    if include_root:
        capabilities.append("writable_roots")
    return {
        "receipt_type": permission.RECEIPT_TYPE,
        "receipt_version": 1,
        "state": "permission_required",
        "project_root": str(project),
        "capabilities": capabilities,
        "suggested_writable_roots": roots,
        "retry_count": 0,
        "sandbox": "workspace-write",
        "danger_full_access": False,
        "evidence": [],
    }


class CodexSandboxPermissionRetryTests(unittest.TestCase):
    def _write_receipt(self, project: Path, *, include_root: bool = True) -> Path:
        receipt_path = project.parent / "receipt.json"
        receipt_path.write_text(
            json.dumps(_permission_receipt(project, include_root=include_root)),
            encoding="utf-8",
        )
        return receipt_path

    def _retry(
        self,
        *,
        receipt_path: Path,
        project: Path,
        decision: str,
        **env: str,
    ) -> tuple[int, mock.Mock]:
        runner = mock.Mock(return_value=mock.Mock(returncode=0))
        rc = permission.retry_main(
            receipt_path=receipt_path,
            decision=decision,
            project_root=project,
            prompt_file=project.parent / "prompt.md",
            worker_path=ROOT / "scripts" / "dcness-codex-worker",
            helper_path=ROOT / "scripts" / "dcness-helper",
            run=runner,
            environ={"PATH": os.environ.get("PATH", ""), **env},
        )
        return rc, runner

    def test_once_passes_approved_env_to_one_retry_without_writing_settings(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            (tmp / "prompt.md").write_text("retry", encoding="utf-8")
            receipt_path = self._write_receipt(project)

            rc, runner = self._retry(
                receipt_path=receipt_path, project=project, decision="once"
            )

            self.assertEqual(rc, 0)
            runner.assert_called_once()
            call = runner.call_args
            env = call.kwargs["env"]
            self.assertEqual(env["DCNESS_CODEX_NETWORK_ACCESS"], "1")
            self.assertEqual(
                env["DCNESS_CODEX_WRITABLE_ROOTS"],
                str((tmp / "gradle-home").resolve()),
            )
            self.assertEqual(env["DCNESS_CODEX_PERMISSION_RECEIPT"], str(receipt_path))
            self.assertFalse((project / ".claude" / "settings.local.json").exists())
            args = call.args[0]
            self.assertEqual(args[1], "build-worker")
            self.assertNotIn("danger-full-access", args)

            second_rc, second_runner = self._retry(
                receipt_path=receipt_path, project=project, decision="once"
            )
            self.assertEqual(second_rc, 2)
            second_runner.assert_not_called()

    def test_project_preserves_existing_json_and_passes_same_env_immediately(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            settings = project / ".claude" / "settings.local.json"
            settings.parent.mkdir(parents=True)
            settings.write_text(
                json.dumps(
                    {
                        "permissions": {"allow": ["Read"]},
                        "env": {"EXISTING": "keep", "DCNESS_CODEX_MODEL": "gpt"},
                    }
                ),
                encoding="utf-8",
            )
            (tmp / "prompt.md").write_text("retry", encoding="utf-8")
            receipt_path = self._write_receipt(project)

            rc, runner = self._retry(
                receipt_path=receipt_path, project=project, decision="project"
            )

            self.assertEqual(rc, 0)
            saved = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(saved["permissions"], {"allow": ["Read"]})
            self.assertEqual(saved["env"]["EXISTING"], "keep")
            self.assertEqual(saved["env"]["DCNESS_CODEX_MODEL"], "gpt")
            self.assertEqual(saved["env"]["DCNESS_CODEX_NETWORK_ACCESS"], "1")
            self.assertEqual(
                saved["env"]["DCNESS_CODEX_WRITABLE_ROOTS"],
                str((tmp / "gradle-home").resolve()),
            )
            retry_env = runner.call_args.kwargs["env"]
            self.assertEqual(
                retry_env["DCNESS_CODEX_WRITABLE_ROOTS"],
                saved["env"]["DCNESS_CODEX_WRITABLE_ROOTS"],
            )

    def test_linked_project_approval_is_shared_without_copying_local_settings(self) -> None:
        for separate in (False, True):
            with self.subTest(separate=separate):
                self._check_shared_approval(separate)

    def _check_shared_approval(self, separate: bool) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"HOME": td}):
            tmp = Path(td).resolve()
            main, first, other = (tmp / x for x in ("source", "first", "other"))
            options = [f"--separate-git-dir={tmp / 'metadata'}"] if separate else []
            subprocess.run(["git", "init", "-q", *options, str(main)], check=True)

            def git(*args):
                subprocess.run(
                    ["git", "-c", "user.name=test", "-c", "user.email=test@example.org", *args],
                    cwd=main,
                    check=True,
                )

            git("commit", "-q", "--allow-empty", "-m", "initial")
            for branch in [first, other]:
                git("worktree", "add", "-q", "-b", branch.name, str(branch))
            (tmp / "prompt.md").write_text("retry")
            local = first / ".claude/settings.local.json"
            local.parent.mkdir()
            local.write_text(
                '{"env":{"DCNESS_CODEX_WRITABLE_ROOTS":"/unapproved/root","OTHER":"secret"}}'
            )
            self.assertEqual(permission.project_permissions(first), {})
            rc, runner = self._retry(
                receipt_path=self._write_receipt(first), project=first, decision="project"
            )
            self.assertEqual(rc, 0)
            expected = {
                permission.NETWORK_ENV: "1",
                permission.WRITABLE_ROOTS_ENV: str(tmp / "gradle-home"),
            }
            for checkout in [first, other] + ([] if separate else [main]):
                self.assertEqual(permission.project_permissions(checkout), expected)
            unregistered = tmp / "unregistered"
            unregistered.mkdir()
            for gitfile in [
                (first / ".git").read_text(),
                f"gitdir: {tmp / 'metadata' if separate else main / '.git'}\n",
            ]:
                (unregistered / ".git").write_text(gitfile)
                self.assertEqual(permission.project_permissions(unregistered), {})
            registered_cr = tmp / "registered\rname"
            git("worktree", "add", "-q", "--detach", str(registered_cr))
            alias_lf = tmp / "registered\nname"
            alias_lf.mkdir()
            (alias_lf / ".git").write_bytes((registered_cr / ".git").read_bytes())
            self.assertEqual(permission.project_permissions(alias_lf), {})
            self.assertEqual(permission.project_permissions(registered_cr), expected)
            self.assertIn("OTHER", local.read_text())
            self.assertFalse((other / ".claude/settings.local.json").exists())
            self.assertNotIn("OTHER", runner.call_args.kwargs["env"])
            # Approving a different path for one retry must retain the existing grant.
            receipt = self._write_receipt(other)
            payload = json.loads(receipt.read_text())
            payload.update(
                capabilities=["writable_roots"], suggested_writable_roots=[str(tmp / "cache2")]
            )
            receipt.write_text(json.dumps(payload))
            rc, runner = self._retry(receipt_path=receipt, project=other, decision="once")
            env = runner.call_args.kwargs["env"]
            self.assertEqual(env[permission.NETWORK_ENV], "1")
            self.assertEqual(
                set(env[permission.WRITABLE_ROOTS_ENV].split(os.pathsep)),
                {str(tmp / "gradle-home"), str(tmp / "cache2")},
            )
            receipt.write_text(json.dumps(payload))
            rc, runner = self._retry(
                receipt_path=receipt, project=other, decision="once", DCNESS_CODEX_NETWORK_ACCESS="off"
            )
            self.assertEqual(rc, 0)
            self.assertEqual(runner.call_args.kwargs["env"][permission.NETWORK_ENV], "off")
            self.assertEqual(permission.project_permissions(first), expected)
            settings = (tmp / "metadata" if separate else main) / ".claude/settings.local.json"
            settings.write_text('{"env":{"DCNESS_CODEX_WRITABLE_ROOTS":"/unapproved/root"}}')
            self.assertEqual(permission.project_permissions(other), {})

    def test_replacing_git_metadata_does_not_transfer_project_approval(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"HOME": td}):
            tmp = Path(td).resolve()
            main = tmp / "project"
            main.mkdir()

            def init_repo(linked: Path) -> None:
                for args in (
                    ["init", "-q"],
                    ["-c", "user.name=test", "-c", "user.email=test@example.org",
                     "commit", "-q", "--allow-empty", "-m", linked.name],
                    ["worktree", "add", "-q", "--detach", str(linked)],
                ):
                    subprocess.run(["git", *args], cwd=main, check=True)

            init_repo(tmp / "first")
            network = {permission.NETWORK_ENV: "1"}
            cache = {permission.WRITABLE_ROOTS_ENV: str(tmp / "cache")}
            permission._save_permissions(main, {**network, **cache})
            self.assertEqual(permission.project_permissions(tmp / "first"), {**network, **cache})
            settings = main / ".claude/settings.local.json"
            original = settings.read_bytes()
            (main / ".git").rename(tmp / "old-git")
            init_repo(tmp / "second")
            self.assertEqual(settings.read_bytes(), original)
            self.assertEqual(permission.project_permissions(main), {})
            self.assertEqual(permission.project_permissions(tmp / "second"), {})
            permission._save_permissions(tmp / "second", cache)
            self.assertEqual(permission.project_permissions(main), cache)

    def test_saving_another_grant_keeps_roots_only_needed_by_linked_worktrees(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"HOME": td}):
            tmp = Path(td).resolve()
            main, linked = tmp / "project", tmp / "linked"
            subprocess.run(["git", "init", "-q", str(main)], check=True)
            subprocess.run(
                ["git", "-c", "user.name=test", "-c", "user.email=test@example.org",
                 "commit", "-q", "--allow-empty", "-m", "initial"], cwd=main, check=True,
            )
            subprocess.run(
                ["git", "worktree", "add", "-q", "--detach", str(linked)], cwd=main, check=True,
            )
            cache = {permission.WRITABLE_ROOTS_ENV: str(main / "cache")}
            network = {permission.NETWORK_ENV: "1"}
            permission._save_permissions(linked, cache)
            self.assertEqual(permission.project_permissions(main), {})
            permission._save_permissions(main, network)
            self.assertEqual(permission.project_permissions(main), network)
            self.assertEqual(permission.project_permissions(linked), {**cache, **network})

    def test_retry_drops_unverified_environment_and_never_persists_once(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td).resolve()
            project = tmp / "project"
            project.mkdir()
            (tmp / "prompt.md").write_text("retry")
            receipt = self._write_receipt(project, include_root=False)
            run = mock.Mock(return_value=mock.Mock(returncode=0))
            rc = permission.retry_main(
                receipt_path=receipt,
                decision="once",
                project_root=project,
                prompt_file=tmp / "prompt.md",
                worker_path=ROOT / "scripts/dcness-codex-worker",
                helper_path=ROOT / "scripts/dcness-helper",
                run=run,
                environ={permission.WRITABLE_ROOTS_ENV: str(tmp / "old cache")},
            )
            self.assertEqual(rc, 0)
            self.assertNotIn(permission.WRITABLE_ROOTS_ENV, run.call_args.kwargs["env"])
            self.assertFalse((project / ".claude/settings.local.json").exists())

    def test_malformed_settings_deny_and_unsafe_root_do_not_retry_or_mutate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            settings = project / ".claude" / "settings.local.json"
            settings.parent.mkdir(parents=True)
            settings.write_text("{ malformed", encoding="utf-8")
            (tmp / "prompt.md").write_text("retry", encoding="utf-8")
            receipt_path = self._write_receipt(project)
            original = settings.read_bytes()

            rc, runner = self._retry(
                receipt_path=receipt_path, project=project, decision="project"
            )

            self.assertEqual(rc, 2)
            runner.assert_not_called()
            self.assertEqual(settings.read_bytes(), original)

            receipt_path.write_text(
                json.dumps(_permission_receipt(project)), encoding="utf-8"
            )
            rc, runner = self._retry(
                receipt_path=receipt_path, project=project, decision="deny"
            )
            self.assertEqual(rc, 3)
            runner.assert_not_called()
            self.assertEqual(settings.read_bytes(), original)

            unsafe = _permission_receipt(project)
            unsafe["suggested_writable_roots"] = ["relative/cache"]
            receipt_path.write_text(json.dumps(unsafe), encoding="utf-8")
            rc, runner = self._retry(
                receipt_path=receipt_path, project=project, decision="once"
            )
            self.assertEqual(rc, 2)
            runner.assert_not_called()
            self.assertEqual(settings.read_bytes(), original)


class CodexSandboxPermissionSurfaceTests(unittest.TestCase):
    def test_impl_loop_and_user_docs_describe_the_approval_journey(self) -> None:
        impl_loop = (
            ROOT / "skills" / "impl-loop" / "impl-loop-routing.md"
        ).read_text(encoding="utf-8")
        hooks = (ROOT / "docs" / "plugin" / "hooks.md").read_text(encoding="utf-8")

        single = (ROOT / "skills/impl/impl-routing.md").read_text()
        self.assertIn("impl-loop-routing.md#검증-대행", single)
        self.assertIn("기존 권한", impl_loop)
        self.assertIn("hooks.md#codex-작업자-권한", impl_loop)
        for term in ("permission_required", "이번 실행에만 허용", "이 프로젝트에 저장",
                     "거부", "outbound network", "workspace-write", "danger-full-access"):
            self.assertIn(term, hooks)
        self.assertIn("새 세션", hooks)


if __name__ == "__main__":
    unittest.main()
