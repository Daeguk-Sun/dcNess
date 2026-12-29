"""pre-push hook 의 로컬 lint-build-test 실행 계약.

비공개 저장소에서 `/init-dcness` 가 workflow 대신 `.dcness/lint-build-test.sh` 를
설치하면, pre-push hook 이 push 직전에 그 스크립트를 실행하고 실패 시 push 를 막는다.
"""
from __future__ import annotations

import os
import shutil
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


class PrePushFixture(unittest.TestCase):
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
        (self.root / "app").mkdir(exist_ok=True)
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


class PrePushLocalChecksTests(PrePushFixture):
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


class DocsOnlyPushTests(PrePushFixture):
    """`docs/` 아래 문서만 바뀐 push 는 로컬 검사를 건너뛴다. 확실하지 않으면 모두 검사한다."""

    SKIPPED = "문서만 바뀌어"

    def setUp(self) -> None:
        super().setUp()
        self._script(f'touch "{self.root.parent}/ran"\nexit 3\n')
        self._write("app/Main.kt", "".join(f"val line{i} = {i}\n" for i in range(20)))
        self._write("docs/prd.md", "기획\n")
        # 검사가 실패하면 훅이 남기는 기록이 다음 커밋에 섞이지 않게 한다.
        exclude = self.root / ".git/info/exclude"
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text(".claude/\n")
        self._git("symbolic-ref", "HEAD", "refs/heads/main")
        self._commit("base")
        self._git("update-ref", "refs/remotes/origin/main", "HEAD")
        self._git("checkout", "-qb", "feature/local_checks")

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=self.root, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def _write(self, name: str, text: str = "변경\n") -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _commit(self, message: str = "change") -> str:
        self._git("add", "-A")
        self._git("commit", "-qm", message)
        return self._git("rev-parse", "HEAD")

    def _update(self, sha: str, branch: str = "feature/local_checks") -> str:
        return f"refs/heads/{branch} {sha} refs/heads/{branch} {ZERO}\n"

    def _assert_skipped(self, refs: str) -> None:
        result = self._push(refs)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.SKIPPED, result.stderr)
        self.assertFalse((self.root.parent / "ran").exists())

    def _assert_checked(self, refs: str) -> None:
        ran = self.root.parent / "ran"
        ran.unlink(missing_ok=True)
        result = self._push(refs)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn(self.SKIPPED, result.stderr)
        self.assertTrue(ran.exists())

    def test_real_push_of_docs_only_branch_skips_checks(self) -> None:
        remote = self.root.parent / "remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
        self._git("remote", "add", "origin", str(remote))
        self._git("push", "-q", "origin", "main")
        hook = self.root / ".git/hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(PRE_PUSH.read_bytes())
        hook.chmod(0o755)
        self._write("docs/prd.md")
        head = self._commit()

        pushed = subprocess.run(
            ["git", "push", "origin", "HEAD"],
            cwd=self.root, env=_env(), capture_output=True, text=True, timeout=30,
        )

        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        self.assertIn(self.SKIPPED, pushed.stderr)
        self.assertFalse((self.root.parent / "ran").exists())
        self.assertIn(head, self._git("ls-remote", "origin", "refs/heads/feature/local_checks"))

    def test_unusual_document_paths_are_still_documents(self) -> None:
        for name in ("docs/기획 문서.md", "docs/줄\n바꿈.md", "docs/epics/epic-01/stories.md"):
            self._write(name)
        self._assert_skipped(self._update(self._commit()))

    def test_non_document_change_runs_checks(self) -> None:
        base = self._git("rev-parse", "HEAD")
        for name in (
            "app/Main.kt", "settings.gradle", "README.md", "docs-tool/a.md", "app/docs/a.md",
            "docs/design-variants/home.html", "x\ndocs/a.md", "한글 코드.kt",
        ):
            with self.subTest(name=name):
                self._git("reset", "-q", "--hard", base)
                self._write("docs/prd.md")
                self._write(name)
                self._assert_checked(self._update(self._commit()))

    def test_code_only_change_in_an_earlier_commit_runs_checks(self) -> None:
        self._write("app/Main.kt")
        self._commit()
        self._git("update-ref", "refs/remotes/origin/feature/local_checks", "HEAD")
        self._write("docs/prd.md")
        self._assert_checked(self._update(self._commit()))

    def test_merging_main_with_code_changes_still_skips(self) -> None:
        self._write("docs/prd.md")
        self._commit()
        self._git("checkout", "-q", "main")
        self._write("app/Main.kt")
        self._git("update-ref", "refs/remotes/origin/main", self._commit("main code"))
        self._git("checkout", "-q", "feature/local_checks")
        self._git("merge", "-q", "--no-edit", "origin/main")
        self._assert_skipped(self._update(self._git("rev-parse", "HEAD")))

    def test_moving_or_deleting_code_runs_checks(self) -> None:
        base = self._git("rev-parse", "HEAD")
        self._git("config", "diff.renames", "copies")
        for args in (("mv", "app/Main.kt", "docs/Main.kt"), ("rm", "-q", "app/Main.kt")):
            with self.subTest(args=args):
                self._git("reset", "-q", "--hard", base)
                self._git(*args)
                self._write("docs/prd.md")
                self._assert_checked(self._update(self._commit()))

    def test_moving_mockup_to_documents_runs_checks(self) -> None:
        self._write("docs/design-variants/home.html", "<p>home</p>\n" * 20)
        self._git("update-ref", "refs/remotes/origin/main", self._commit())
        self._git("mv", "docs/design-variants/home.html", "docs/home.html")
        self._assert_checked(self._update(self._commit()))

    def test_unknown_changes_run_checks(self) -> None:
        base = self._git("rev-parse", "HEAD")
        with self.subTest("바뀐 파일 없음"):
            self._assert_checked(self._update(base))
        self._write("docs/prd.md")
        first = self._commit()
        self._write("docs/prd.md", "한 번 더\n")
        second = self._commit()
        with self.subTest("서로 다른 커밋"):
            self._assert_checked(self._update(first, "feature/first") + self._update(second))
        with self.subTest("공통 조상 없음"):
            orphan = self._git("commit-tree", f"{second}^{{tree}}", "-m", "orphan")
            self._assert_checked(self._update(orphan))
        with self.subTest("공통 조상 여러 개"):
            tree = f"{second}^{{tree}}"
            other = self._git("commit-tree", f"{base}^{{tree}}", "-p", base, "-m", "other")
            main = self._git("commit-tree", tree, "-p", other, "-p", first, "-m", "main merge")
            self._git("update-ref", "refs/remotes/origin/main", main)
            self._write("docs/prd.md", "마지막\n")
            final = self._commit()
            merged = self._git("commit-tree", f"{final}^{{tree}}", "-p", first, "-p", other, "-m", "merge")
            self.assertEqual(len(self._git("merge-base", "--all", main, merged).split()), 2)
            self._assert_checked(self._update(merged))
            self._git("update-ref", "refs/remotes/origin/main", base)
        with self.subTest("origin/main 없음"):
            self._git("update-ref", "-d", "refs/remotes/origin/main")
            self._git("branch", "origin/main", base)
            self._assert_checked(self._update(second))
            # Git 은 전체 이름을 받아도 같은 이름의 태그와 브랜치까지 찾는다.
            for kind in ("tags", "heads"):
                name = f"refs/{kind}/refs/remotes/origin/main"
                self._git("update-ref", name, base)
                self._assert_checked(self._update(second))
                self._git("update-ref", "-d", name)

    def test_only_the_exact_origin_main_ref_is_the_base(self) -> None:
        name = "refs/remotes/origin/main"
        base = self._git("rev-parse", "HEAD")
        self._write("app/Main.kt")
        code = self._commit("code")
        self._write("docs/prd.md")
        refs = self._update(self._commit())
        self._git("update-ref", "-d", name)

        def update(ref: str, sha: str) -> None:
            self._git("update-ref", ref, sha)

        # code 를 가리키는 ref 를 비교 기준으로 쓰면 앞선 코드 변경을 놓친다.
        # 대소문자만 다른 loose ref 는 macOS 처럼 대소문자를 구분하지 않는 곳에서 섞인다.
        # main/sub 은 어느 파일 시스템에서나 이름을 접두어로만 비교하면 섞인다.
        others = (
            "refs/remotes/origin/Main", "refs/remotes/Origin/main", f"{name}/sub", f"{name}2",
            f"refs/tags/{name}", f"refs/heads/{name}", "refs/heads/origin/main",
        )
        for other in others:
            for packed in (False, True):
                with self.subTest(other=other, packed=packed):
                    update(other, code)
                    if packed:
                        self._git("pack-refs", "--all")
                    self._assert_checked(refs)
                    self._git("update-ref", "-d", other)
        with self.subTest("main 과 Main 이 함께 있음"):
            update(name, base)
            self._git("pack-refs", "--all")
            update("refs/remotes/origin/Main", code)
            self._assert_checked(refs)
            self._git("update-ref", "-d", "refs/remotes/origin/Main")
        with self.subTest("심볼릭 ref 의 대상 없음"):
            self._git("symbolic-ref", name, "refs/remotes/origin/gone")
            self._assert_checked(refs)

    def test_origin_main_is_found_in_every_storage_form(self) -> None:
        name = "refs/remotes/origin/main"
        self._write("app/Main.kt")
        code = self._commit("code")
        self._write("docs/prd.md")
        refs = self._update(self._commit())
        self._git("pack-refs", "--all")
        with self.subTest("packed 뒤 loose 갱신"):
            self._git("update-ref", name, code)
            self._assert_skipped(refs)
        with self.subTest("packed"):
            self._git("pack-refs", "--all")
            self._assert_skipped(refs)
        with self.subTest("심볼릭 ref"):
            self._git("update-ref", "refs/remotes/origin/trunk", code)
            self._git("symbolic-ref", name, "refs/remotes/origin/trunk")
            self._assert_skipped(refs)

    def test_shallow_history_runs_checks(self) -> None:
        # main 의 코드 변경을 되돌린 커밋의 부모가 잘리면 더 오래된 공통 조상만 보인다.
        base = self._git("rev-parse", "HEAD")
        self._write("docs/prd.md")
        documents = self._commit()
        self._git("checkout", "-q", "main")
        self._write("app/Main.kt")
        main = self._commit("main code")
        self._git("update-ref", "refs/remotes/origin/main", main)
        reverted = self._git("commit-tree", f"{documents}^{{tree}}", "-p", main, "-m", "revert code")
        head = self._git("commit-tree", f"{documents}^{{tree}}", "-p", documents, "-p", reverted, "-m", "merge")
        self._git("reset", "-q", "--hard", head)
        self._assert_checked(self._update(head))
        (self.root / ".git/shallow").write_text(reverted + "\n")
        self.assertEqual(self._git("merge-base", "--all", main, head), base)
        self._assert_checked(self._update(head))

    def test_locally_replaced_history_does_not_hide_code(self) -> None:
        base = self._git("rev-parse", "HEAD")
        self._write("app/Main.kt")
        code = self._commit("code")
        self._write("docs/prd.md")
        head = self._commit()
        refs = self._update(head)
        # origin/main 이 code 를 이미 포함한 것처럼 로컬에서만 부모를 바꾼다.
        main = self._git("commit-tree", f"{base}^{{tree}}", "-p", base, "-m", "main")
        self._git("update-ref", "refs/remotes/origin/main", main)
        with self.subTest("replace"):
            self._git("replace", "--graft", main, code)
            self.assertEqual(self._git("merge-base", main, head), code)
            self._assert_checked(refs)
            self._git("replace", "-d", main)
        with self.subTest("grafts"):
            (self.root / ".git/info").mkdir(exist_ok=True)
            (self.root / ".git/info/grafts").write_text(f"{main} {code}\n")
            self.assertEqual(self._git("merge-base", main, head), code)
            self._assert_checked(refs)

    def test_same_commit_to_several_branches_and_deletion_skip(self) -> None:
        self._write("docs/prd.md")
        head = self._commit()
        self._assert_skipped(
            self._update(head) + f"(delete) {ZERO} refs/heads/feature/old {head}\n"
            + self._update(head, "feature/second")
        )

    def test_failed_comparison_runs_checks(self) -> None:
        self._write("docs/prd.md")
        refs = self._update(self._commit())
        fake = self.root.parent / "bin"
        fake.mkdir()
        wrapper = fake / "git"
        wrapper.write_text(
            '#!/bin/sh\ncase "$1" in diff*) printf "docs/prd.md\\0"; exit 128 ;; esac\n'
            f'exec "{shutil.which("git")}" "$@"\n'
        )
        wrapper.chmod(0o755)
        path = f"{fake}{os.pathsep}{os.environ['PATH']}"
        with unittest.mock.patch.dict(os.environ, {"PATH": path}):
            self._assert_checked(refs)

    def test_main_push_and_branch_name_are_still_blocked(self) -> None:
        self._write("docs/prd.md")
        head = self._commit()
        for branch, message in (("main", "main 직접 push 금지"), ("Bad_Name", "브랜치명 형식 위반")):
            with self.subTest(branch=branch):
                result = self._push(self._update(head, branch))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)

    def test_code_change_consumes_the_finish_result_once(self) -> None:
        refs = self._candidate()
        self._finish()
        for runs in (1, 2):
            result = self._push(refs)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(self.SKIPPED, result.stderr)
            self.assertEqual(self._counts(), TASKS * runs)


if __name__ == "__main__":
    unittest.main()
