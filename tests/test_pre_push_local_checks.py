"""pre-push hook 의 로컬 lint-build-test 실행 계약.

비공개 저장소에서 `/init-dcness` 가 workflow 대신 `.dcness/lint-build-test.sh` 를
설치하면, pre-push hook 이 push 직전에 그 스크립트를 실행하고 실패 시 push 를 막는다.
"""
from __future__ import annotations

import os
import signal
import subprocess
import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.ci_workflows import LOCAL_SCRIPT
from harness.guard_telemetry import read_events

ROOT = Path(__file__).resolve().parents[1]
PRE_PUSH = ROOT / "scripts" / "hooks" / "pre-push"
TASKS = [":app:lintDebug", ":app:assembleDebug", ":app:testDebugUnitTest"]
ZERO = "0" * 40
UPDATE = "refs/heads/feature/local_checks abc refs/heads/feature/local_checks def\n"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["CLAUDE_PLUGIN_ROOT"] = str(ROOT)
    env["DCNESS_FORCE_ENABLE"] = "1"
    return env


class PrePushLocalChecksTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        self.gradle_home = Path(self._tmp.name) / "gradle"
        self.gradle_home.mkdir()
        override = unittest.mock.patch.dict(os.environ, {"GRADLE_USER_HOME": str(self.gradle_home)})
        override.start()
        self.addCleanup(override.stop)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _script(self, body: str) -> Path:
        path = self.root / LOCAL_SCRIPT
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)
        return path

    def _push(self, refs: str = UPDATE) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(PRE_PUSH), "origin", "git@github.com:example/private.git"],
            input=refs,
            cwd=str(self.root),
            env=_env(),
            capture_output=True,
            text=True,
            timeout=30,
        )

    def _candidate(self, settings: str = "") -> str:
        template = ROOT / "templates/local-checks/lint-build-test/android.sh"
        self._script("").write_bytes(template.read_bytes())
        wrapper = self.root / "gradlew"
        wrapper.write_text(
            '#!/bin/sh\nset -e\nmkdir -p app/build/reports .gradle\n'
            'echo "$1" >> app/build/reports/tasks\necho "$1" >> .gradle/history\n'
            'test -d vendor\n'
            'test ! -f "$GRADLE_USER_HOME/init.d/fail.gradle"\n'
        )
        wrapper.chmod(0o755)
        (self.root / "vendor").mkdir()
        (self.root / "app").mkdir()
        (self.root / "code").write_text("original")
        (self.root / "settings.gradle.kts").write_text(settings)
        (self.root / ".gradle").mkdir()
        (self.root / ".gitignore").write_text("local.properties\napp/build/\n.gradle/\n.claude/harness-state/\n")
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"],
                       cwd=self.root, check=True)
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.root, text=True).strip()
        return UPDATE.replace(" abc ", f" {head} ")

    def _finish(self, *, project_inputs: bool = True) -> None:
        options = ["--project-inputs"] if project_inputs else []
        subprocess.run(["python3", str(ROOT / "harness/local_checks.py"), "finish", *options],
                       cwd=self.root, env=_env(), check=True, stdin=subprocess.DEVNULL)

    def _counts(self) -> list[str]:
        return (self.root / "app/build/reports/tasks").read_text().splitlines()

    def test_finish_and_push_run_the_installed_suite_once(self) -> None:
        refs = self._candidate()
        self._finish()
        pushed = self._push(refs)
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        self.assertEqual(self._counts(), TASKS, pushed.stderr)
        self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)

    def test_real_push_consumes_the_finish_result(self) -> None:
        self._candidate()
        with TemporaryDirectory() as bare:
            remote = Path(bare)
            subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
            hook = self.root / ".git/hooks/pre-push"
            hook.write_bytes(PRE_PUSH.read_bytes())
            hook.chmod(0o755)
            self._finish()
            evidence = self.root / ".claude/harness-state/run/validator.md"
            evidence.parent.mkdir(parents=True)
            evidence.write_text("PASS")
            journey = self.root / ".dcness-work/product-journey/receipt.json"
            journey.parent.mkdir(parents=True)
            journey.write_text("{}")
            pushed = subprocess.run(
                ["git", "push", str(remote), "HEAD:refs/heads/feature/local_checks"],
                cwd=self.root, env=_env(), capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(pushed.returncode, 0, pushed.stderr)
            self.assertEqual(self._counts(), TASKS, pushed.stderr)

    def test_project_gradle_settings_in_a_generated_directory_force_a_rerun(self) -> None:
        refs = self._candidate()
        self._finish()
        (self.root / ".gradle/local.gradle.kts").write_text("error(\"changed\")")
        self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)

    def test_removing_required_empty_directory_blocks_push(self) -> None:
        refs = self._candidate()
        self._finish()
        (self.root / "vendor").rmdir()
        self.assertEqual(self._push(refs).returncode, 1)

    def test_without_verified_scope_always_rechecks(self) -> None:
        refs = self._candidate()
        self._finish(project_inputs=False)
        self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)

    def test_external_inputs_require_recheck(self) -> None:
        refs = self._candidate('apply(from = "../local.gradle.kts")')
        config = self.root.parent / "local.gradle.kts"
        config.write_text("// original")
        self._finish(project_inputs=False)
        config.write_text("error(\"changed\")")
        self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)

    def test_mixed_gradle_inputs_and_outputs_cannot_seed_reuse(self) -> None:
        refs = self._candidate('apply(from = ".gradle/local.gradle.kts")')
        config = self.root / ".gradle/local.gradle.kts"
        config.write_text("// original")
        self._finish(project_inputs=False)
        self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)

    def test_gradle_user_settings_invalidate_the_result(self) -> None:
        refs = self._candidate()
        self._finish()
        (self.gradle_home / "gradle.properties").write_text("org.gradle.parallel=true")
        self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)
        self._finish()
        (self.gradle_home / "init.d").mkdir()
        (self.gradle_home / "init.d/fail.gradle").write_text("throw new Exception()")
        self.assertEqual(self._push(refs).returncode, 1)

    def test_launcher_override_cannot_hide_gradle_user_settings(self) -> None:
        refs = self._candidate()
        other = self.root.parent / "other-home"
        other.mkdir()
        with unittest.mock.patch.dict(os.environ, {"GRADLE_OPTS": f"-Dgradle.user.home={other}"}):
            self._finish()
            (other / "gradle.properties").write_text("org.gradle.parallel=true")
            self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)

    def test_ambiguous_or_failed_finish_cannot_leave_a_success(self) -> None:
        refs = self._candidate()
        self._finish()
        script = self.root / LOCAL_SCRIPT
        original = script.read_bytes()
        self._script("exit 1\n")
        with self.assertRaises(subprocess.CalledProcessError):
            self._finish()
        script.write_bytes(original)
        self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)
        self._finish()
        self.assertEqual(self._push(refs + UPDATE).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 4)

    def test_interrupted_finish_cannot_leave_a_success(self) -> None:
        refs = self._candidate()
        self._finish()
        script = self.root / LOCAL_SCRIPT
        original = script.read_bytes()
        # 검사 도중 마감 프로세스가 종료되면 이전 성공 기록도 남지 않아야 한다.
        self._script("kill -TERM $PPID $$\n")
        interrupted = subprocess.run(
            ["python3", str(ROOT / "harness/local_checks.py"), "finish", "--project-inputs"],
            cwd=self.root, env=_env(), stdin=subprocess.DEVNULL, timeout=30,
        )
        self.assertEqual(interrupted.returncode, -signal.SIGTERM)
        script.write_bytes(original)
        self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)

    def test_worktree_inputs_or_ref_changes_force_rerun(self) -> None:
        refs = self._candidate()
        for i, name in enumerate(("code", "local.properties", "new-source", "ref"), 1):
            with self.subTest(name=name):
                self._finish()
                if name != "ref":
                    (self.root / name).write_text("change")
                pushed = self._push(UPDATE if name == "ref" else refs)
                self.assertEqual(pushed.returncode, 0, pushed.stderr)
                self.assertEqual(self._counts(), TASKS * (2 * i))
                if name == "code":
                    (self.root / name).write_text("original")
                elif name != "ref":
                    (self.root / name).unlink()

    def test_environment_change_and_failed_recheck_block_reuse(self) -> None:
        refs = self._candidate()
        self._finish()
        with unittest.mock.patch.dict(os.environ, {"JAVA_HOME": "/different"}):
            self.assertEqual(self._push(refs).returncode, 0)
        self.assertEqual(self._counts(), TASKS * 2)
        self._finish()
        self._script("exit 3\n")
        self.assertEqual(self._push(refs).returncode, 1)

    def test_only_stock_checks_run_in_the_environment_used_for_comparison(self) -> None:
        refs = self._candidate()
        git_path = subprocess.check_output(["git", "--exec-path"], text=True).strip()
        with unittest.mock.patch.dict(os.environ, {"GIT_EXEC_PATH": git_path}):
            (self.root / "gradlew").write_text(
                '#!/bin/sh\ntest -z "$GIT_EXEC_PATH" || exit 1\n'
            )
            self._finish()
            self.assertEqual(self._push(refs).returncode, 0)
            self._script('test -n "$GIT_EXEC_PATH"\n')
            self._finish()
            self.assertEqual(self._push(refs).returncode, 0)

    def test_custom_script_can_resolve_siblings_after_changing_directory(self) -> None:
        (self.root / "app").mkdir()
        script = self._script(
            'dir=$(dirname "$0")\ncd app\n'
            'if [ -f "$dir/check.sh" ]; then sh "$dir/check.sh"; fi\n'
        )
        script.with_name("check.sh").write_text("exit 1\n")
        self.assertEqual(self._push().returncode, 1)

    def test_runs_local_script_and_allows_push_on_success(self) -> None:
        self._script('touch "$(git rev-parse --show-toplevel)/ran"\n')

        result = self._push()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / "ran").exists())

    def test_blocks_push_and_records_hit_when_script_fails(self) -> None:
        self._script("exit 3\n")

        result = self._push()

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("lint-build-test", result.stderr)
        events = read_events(cwd=self.root)
        self.assertTrue(
            any(
                e.get("guard") == "git-pre-push" and e.get("category") == "local_lint_build_test"
                for e in events
            ),
            events,
        )

    def test_script_does_not_consume_push_refs_stdin(self) -> None:
        self._script('cat > "$(git rev-parse --show-toplevel)/stdin"\n')

        result = self._push()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "stdin").read_text(encoding="utf-8"), "")

    def test_branch_delete_push_skips_script(self) -> None:
        self._script("exit 3\n")

        result = self._push(f"(delete) {ZERO} refs/heads/feature/old def\n")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_script_means_no_local_check(self) -> None:
        result = self._push()

        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
