"""Public file/read/Bash/MCP boundary contracts."""
from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from harness import agent_boundary as boundary
from harness.agent_boundary import (
    ALLOW_MATRIX,
    check_bash_mutation,
    check_github_mcp_mutation,
    check_read_allowed,
    check_write_allowed,
    extract_bash_paths,
    is_infra_project,
    load_project_boundary_overrides,
    unresolved_bash_python_writes,
)


@contextmanager
def external_boundary():
    with (
        patch("harness.agent_boundary.is_infra_project", return_value=False),
        patch("harness.agent_boundary.is_opt_out", return_value=False),
    ):
        yield


class ActivationBoundaryTests(unittest.TestCase):
    def test_infra_project_uses_only_explicit_marker_signals(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            home = Path(directory) / "home"
            root.mkdir()
            home.mkdir()
            self.assertFalse(is_infra_project(root, env={}, home=home))
            self.assertTrue(is_infra_project(root, env={"DCNESS_INFRA": "1"}, home=home))

            marker = home / ".claude/.dcness-infra"
            marker.parent.mkdir()
            marker.touch()
            self.assertTrue(is_infra_project(root, env={}, home=home))

            marker.unlink()
            manifest = root / ".claude-plugin/plugin.json"
            manifest.parent.mkdir()
            manifest.write_text('{"name":"dcness"}', encoding="utf-8")
            self.assertTrue(is_infra_project(root / "child", env={}, home=home))

    def test_plugin_root_environment_is_not_an_infra_bypass(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "home"
            home.mkdir()
            env = {"CLAUDE_PLUGIN_ROOT": "/tmp/dcness"}
            self.assertFalse(is_infra_project(root, env=env, home=home))


class WriteBoundaryTests(unittest.TestCase):
    def test_allow_matrix_has_current_agents_and_no_retired_aliases(self) -> None:
        self.assertEqual(
            set(ALLOW_MATRIX),
            {
                "build-worker",
                "module-architect",
                "system-architect",
                "designer",
                "ux-architect",
                "tech-reviewer",
                "impl-validator",
                "architecture-validator",
                "product-acceptance",
            },
        )

    def test_main_unknown_and_opt_out_preserve_fail_open_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertIsNone(check_write_allowed(None, "CLAUDE.md", cwd=root))
            with external_boundary():
                self.assertIsNone(check_write_allowed("future-agent", "anywhere.txt", cwd=root))
            (root / ".no-dcness-guard").touch()
            with patch("harness.agent_boundary.is_infra_project", return_value=False):
                self.assertIsNone(check_write_allowed("build-worker", "CLAUDE.md", cwd=root))

    def test_role_matrix_is_table_driven(self) -> None:
        cases = [
            ("build-worker", "src/service.ts", True),
            ("build-worker", "apps/api/alembic/001.py", True),
            ("build-worker", "tests/test_service.py", True),
            ("build-worker", "app.py", True),
            ("build-worker", "docs/src/example.py", False),
            ("build-worker", "jest.config.ts", False),
            ("module-architect", "docs/architecture.md", True),
            ("system-architect", "docs/epics/42/architecture.md", True),
            ("module-architect", "docs/stories.md", False),
            ("ux-architect", "apps/web/docs/design.md", True),
            ("tech-reviewer", "docs/tech-review.md", True),
            ("tech-reviewer", ".dcness-work/reviews/42.md", True),
        ]
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            for agent, path, allowed in cases:
                with self.subTest(agent=agent, path=path):
                    reason = check_write_allowed(agent, path, cwd=root)
                    self.assertEqual(reason is None, allowed, reason)

    def test_design_agents_write_all_docs_but_not_code_or_protected_paths(self) -> None:
        allowed = (
            "docs/prd.md",
            "docs/epics/epic-01-login/stories.md",
            "docs/epics/epic-01-login/ux-flow.md",
            "docs/design.md",
            "docs/design-variants/screens/home.html",
            "docs/design-variants/drafts/home-draft1.html",
            "docs/design-variants/boards/screen-states.html",
            "docs/design-variants/README.md",
            "docs/design-variants/index.html",
            "docs/design-variants/prototype.html",
        )
        blocked = (
            "src/app.ts",
            "src/docs/Button.tsx",
            "apps/docs/src/app.ts",
            "app/src/main/java/Main.kt",
            "tests/test_app.py",
            "package.json",
            "README.md",
            "CLAUDE.md",
            "hooks/file-guard.sh",
            ".claude/settings.json",
            ".dcness/boundary.json",
            ".claude-plugin/plugin.json",
            "docs/../src/app.ts",
        )
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            for agent in ("ux-architect", "designer"):
                for path in allowed:
                    with self.subTest(agent=agent, path=path):
                        self.assertIsNone(check_write_allowed(agent, path, cwd=root))
                for path in blocked:
                    with self.subTest(agent=agent, path=path):
                        self.assertIsNotNone(check_write_allowed(agent, path, cwd=root))

    def test_write_zero_and_protected_paths_cannot_be_opened(self) -> None:
        protected = (
            "CLAUDE.md",
            "hooks/file-guard.sh",
            "harness/hooks.py",
            ".dcness/boundary.json",
            ".no-dcness-guard",
            ".claude-plugin/plugin.json",
        )
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            for agent in ("impl-validator", "architecture-validator", "product-acceptance"):
                self.assertIsNotNone(check_write_allowed(agent, "docs/report.md", cwd=root))
            for path in protected:
                with self.subTest(path=path):
                    self.assertIsNotNone(check_write_allowed("build-worker", path, cwd=root))

    def test_external_and_shell_expansion_paths_are_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            for path in ("../outside.ts", "/tmp/outside.ts", "~/secret.ts"):
                self.assertIsNotNone(check_write_allowed("build-worker", path, cwd=root))
            self.assertIsNotNone(
                check_write_allowed("build-worker", "$PWD/../src/x.ts", cwd=root, shell_context=True)
            )
            self.assertIsNone(
                check_write_allowed("build-worker", "src/users.$id.ts", cwd=root)
            )

    def test_temp_dir_write_is_allowed_and_project_write_is_unchanged(self) -> None:
        read_only = ("impl-validator", "architecture-validator", "product-acceptance", "tech-reviewer")
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            base = Path(directory).resolve()
            project = base / "project"
            temp = base / "tmp"
            (project / "src").mkdir(parents=True)
            temp.mkdir()
            (temp / "link").symlink_to(project / "src")
            with patch("harness.agent_boundary._TEMP_DIR_PREFIXES", (f"{temp}/",)):
                for agent in (*read_only, "build-worker"):
                    with self.subTest(agent=agent):
                        self.assertIsNone(
                            check_write_allowed(agent, str(temp / "session/notes.md"), cwd=project)
                        )
                for agent in read_only:
                    with self.subTest(agent=agent, target="project"):
                        self.assertIsNotNone(check_write_allowed(agent, "src/app.ts", cwd=project))
                        self.assertIsNotNone(
                            check_write_allowed(agent, str(project / "src/app.ts"), cwd=project)
                        )
                        self.assertIsNotNone(
                            check_write_allowed(agent, str(temp / "link/app.ts"), cwd=project)
                        )
                        self.assertIsNotNone(
                            check_write_allowed(agent, str(base / "other/notes.md"), cwd=project)
                        )

    def test_temp_dir_allowance_is_off_when_project_is_inside_temp_dir(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            base = Path(directory).resolve()
            project = base / "project"
            project.mkdir()
            with patch("harness.agent_boundary._TEMP_DIR_PREFIXES", (f"{base}/",)):
                self.assertIsNotNone(
                    check_write_allowed("impl-validator", str(base / "sibling/src/a.ts"), cwd=project)
                )

    def test_bash_variable_write_to_temp_dir_needs_a_resolved_value(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            base = Path(directory).resolve()
            project = base / "project"
            temp = base / "tmp"
            project.mkdir()
            temp.mkdir()
            with patch("harness.agent_boundary._TEMP_DIR_PREFIXES", (f"{temp}/",)):
                resolved = extract_bash_paths(f'D={temp}/evidence; echo note > "$D/a.md"')
                self.assertEqual(resolved, [f"{temp}/evidence/a.md"])
                self.assertIsNone(
                    check_write_allowed("impl-validator", resolved[0], cwd=project, shell_context=True)
                )
                unresolved = extract_bash_paths('D=$(mktemp -d); echo note > "$D/a.md"')
                self.assertEqual(unresolved, ["$D/a.md"])
                self.assertIsNotNone(
                    check_write_allowed("impl-validator", unresolved[0], cwd=project, shell_context=True)
                )

    def test_run_directory_records_are_not_writable_by_agents(self) -> None:
        run = ".claude/harness-state/.sessions/s/runs/run-1/"
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            self.assertIsNotNone(check_write_allowed("build-worker", run + "build-worker.md", cwd=root))
            self.assertIsNotNone(check_write_allowed("build-worker", run + "build-impl.md", cwd=root))
            self.assertIsNotNone(check_write_allowed("build-worker", run + "impl-validator.md", cwd=root))
            self.assertIsNotNone(check_write_allowed("module-architect", run + "build-impl.md", cwd=root))

    def test_impl_task_scope_opens_nonstandard_path_but_not_hard_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            scope = ("gradlew", "gradle/libs.versions.toml", "custom/**/*.kt")

            self.assertIsNotNone(
                check_write_allowed("build-worker", "gradlew", cwd=root)
            )
            self.assertIsNone(
                check_write_allowed(
                    "build-worker",
                    "gradlew",
                    cwd=root,
                    task_scope_paths=scope,
                )
            )
            self.assertIsNone(
                check_write_allowed(
                    "build-worker",
                    "custom/app/Main.kt",
                    cwd=root,
                    task_scope_paths=scope,
                )
            )
            self.assertIsNotNone(
                check_write_allowed(
                    "build-worker",
                    "custom/app/Nested.kt",
                    cwd=root,
                    task_scope_paths=("custom/*.kt",),
                )
            )
            for protected in ("hooks/file-guard.sh", ".dcness/boundary.json", "../outside.kt"):
                with self.subTest(protected=protected):
                    self.assertIsNotNone(
                        check_write_allowed(
                            "build-worker",
                            protected,
                            cwd=root,
                            task_scope_paths=scope + (protected,),
                        )
                    )

    def test_literal_route_parameter_does_not_grant_single_character_neighbors(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            for grant in ("custom/[id]/page.tsx", "custom/[id]/*.tsx", "docs/routes/[id].md"):
                for segment in ("[id]", "i", "d"):
                    with self.subTest(grant=grant, segment=segment):
                        result = check_write_allowed(
                            "build-worker", grant.replace("[id]", segment).replace("*", "page"),
                            cwd=root, task_scope_paths=(grant,),
                        )
                        self.assertEqual(result is None, segment == "[id]")

    def test_impl_task_scope_opens_only_listed_docs(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            scope = ("docs/api.md", "docs/site/", "docs/site", "docs/epics/*.md", "docs/plan.md")
            (root / "docs").mkdir()
            (root / "docs" / "plan.md").write_text(" ###  수정허용\n- docs/api.md\n", encoding="utf-8")
            (root / "docs" / "api.md").write_text("api\n", encoding="utf-8")
            (root / "docs" / "prd.md").symlink_to("api.md")
            (root / "docs" / "site").mkdir()
            self.assertIsNone(
                check_write_allowed("build-worker", scope[0], cwd=root, task_scope_paths=scope)
            )
            for other in (
                "docs/prd.md",
                "docs/design-variants/screens/home.html",
                "docs/epics/epic-01/impl/02-b.md",
                "docs/site/page.md",
                "docs/site/",
                "docs/site",
                "docs/epics/issue-1.md",
                "docs/epics/*.md",
                "docs/plan.md",
            ):
                with self.subTest(other=other):
                    self.assertIsNotNone(
                        check_write_allowed("build-worker", other, cwd=root, task_scope_paths=scope)
                    )

    def test_impl_task_scope_cannot_open_write_zero_agent(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            reason = check_write_allowed(
                "impl-validator",
                "custom/report.md",
                cwd=root,
                task_scope_paths=("custom/report.md",),
            )

            self.assertIsNotNone(reason)
            self.assertIn("write-zero", reason or "")


class DesignAgentEditBoundaryTests(unittest.TestCase):
    """ux-architect·designer 의 Edit 은 Write 와 같은 쓰기 허용 경로 안에서만 통과한다."""

    def test_entrypoint_tools_include_edit(self) -> None:
        agents = Path(__file__).resolve().parents[1] / "agents"
        for name in ("ux-architect", "designer"):
            with self.subTest(agent=name):
                text = (agents / f"{name}.md").read_text(encoding="utf-8")
                tools_line = next(line for line in text.splitlines() if line.startswith("tools:"))
                tools = {tool.strip() for tool in tools_line.split(":", 1)[1].split(",")}
                self.assertIn("Edit", tools)

    def test_edit_hook_uses_the_write_boundary_from_root_and_subdirectory(self) -> None:
        import os

        from harness import hooks
        from harness.hooks import handle_pretooluse_file_op, handle_session_start

        cases = (
            ("docs/prd.md", 0),
            ("docs/epics/epic-01-login/ux-flow.md", 0),
            ("docs/design-variants/prototype.html", 0),
            ("docs/design-variants/index.html", 0),
            ("src/app.ts", 1),
            (".dcness/boundary.json", 1),
        )
        prev = os.getcwd()
        with tempfile.TemporaryDirectory() as repo_dir, tempfile.TemporaryDirectory() as base_dir:
            repo = Path(repo_dir).resolve()
            base = Path(base_dir)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            sub = repo / "docs/design-variants"
            sub.mkdir(parents=True)
            handle_session_start({"session_id": "sid-design-edit"}, 12345, base_dir=base)
            try:
                for cwd in (repo, sub):
                    os.chdir(cwd)
                    for agent in ("ux-architect", "designer"):
                        for path, expected_rc in cases:
                            with self.subTest(cwd=cwd.name, agent=agent, path=path), \
                                    external_boundary(), \
                                    patch.object(hooks, "_record_guard_hit_safe"):
                                rc = handle_pretooluse_file_op(
                                    {
                                        "session_id": "sid-design-edit",
                                        "agent_type": f"dcness:{agent}",
                                        "tool_name": "Edit",
                                        "tool_input": {
                                            "file_path": str(repo / path),
                                            "old_string": "a",
                                            "new_string": "b",
                                        },
                                    },
                                    12345,
                                    base_dir=base,
                                )
                                self.assertEqual(rc, expected_rc)
                with external_boundary(), patch.object(hooks, "_record_guard_hit_safe"):
                    rc = handle_pretooluse_file_op(
                        {
                            "session_id": "sid-design-edit",
                            "agent_type": "dcness:designer",
                            "tool_name": "Bash",
                            "tool_input": {"command": "cd ../.. && echo x > README.md"},
                        },
                        12345,
                        base_dir=base,
                    )
                    self.assertEqual(rc, 1)
            finally:
                os.chdir(prev)


class SubdirectoryWorkingFolderTests(unittest.TestCase):
    """작업 폴더가 하위 폴더여도 그 폴더가 속한 worktree 루트를 기준으로 판단한다."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.main = base / "main"
        self.worktree = self.main / ".claude/worktrees/current"
        self.sibling = self.main / ".claude/worktrees/sibling"
        self.other = base / "other"
        git = ("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid")
        for repo in (self.main, self.other):
            subprocess.run([*git, "init", "-q", str(repo)], check=True)
        subprocess.run(
            [*git, "commit", "--allow-empty", "-q", "-m", "init"], cwd=self.main, check=True
        )
        for path in (self.worktree, self.sibling):
            subprocess.run(
                [*git, "worktree", "add", "-q", "-b", path.name, str(path)],
                cwd=self.main,
                check=True,
            )
        self.epic = self.worktree / "docs/epics/epic-01-login"
        (self.epic / "impl").mkdir(parents=True)
        self.variants = self.worktree / "docs/design-variants"
        self.variants.mkdir()
        (self.worktree / "src").mkdir()
        boundary._BOUNDARY_ROOT_CACHE.clear()
        guard = external_boundary()
        guard.__enter__()
        self.addCleanup(guard.__exit__, None, None, None)

    def test_docs_are_writable_by_absolute_and_relative_path(self) -> None:
        cases = (
            ("ux-architect", self.variants, "../epics/epic-01-login/ux-flow.md"),
            ("ux-architect", self.variants, "screens/home.html"),
            ("designer", self.variants, "prototype.html"),
            ("designer", self.epic, "../../prd.md"),
            ("module-architect", self.epic / "impl", "15-story4.md"),
            ("module-architect", self.epic / "impl", "../../../decisions/0043-x.md"),
        )
        for agent, cwd, relative in cases:
            for path in (relative, str((cwd / relative).resolve())):
                with self.subTest(agent=agent, path=path):
                    self.assertIsNone(check_write_allowed(agent, path, cwd=cwd))

    def _hook(
        self,
        tool: str,
        tool_input: dict,
        *,
        process: Path,
        payload_cwd: object,
        agent: str = "designer",
    ) -> int:
        from harness.hooks import handle_pretooluse_file_op, handle_session_start

        previous = Path.cwd()
        os.chdir(process)
        self.addCleanup(os.chdir, previous)
        state = self.main.parent / "state"
        if not state.exists():
            handle_session_start({"session_id": "sid-cwd"}, 12345, base_dir=state)
        self.stderr = io.StringIO()
        with patch("sys.stderr", self.stderr):
            return handle_pretooluse_file_op(
                {
                    "session_id": "sid-cwd",
                    "agent_type": f"dcness:{agent}",
                    "tool_name": tool,
                    "tool_input": tool_input,
                    "cwd": payload_cwd,
                },
                12345,
                base_dir=state,
            )

    def test_hook_uses_the_agent_folder_when_its_process_runs_in_the_main_repo(self) -> None:
        for folder in (self.worktree, self.variants):
            for process in (self.main, self.sibling):
                for tool, tool_input in (
                    ("Edit", {"file_path": str(self.worktree / "docs/prd.md")}),
                    ("Bash", {"command": f"echo x > {self.worktree}/docs/prd.md"}),
                ):
                    with self.subTest(folder=folder.name, process=process.name, tool=tool):
                        self.assertEqual(
                            self._hook(tool, tool_input, process=process, payload_cwd=str(folder)), 0
                        )

    def test_hook_keeps_blocking_files_outside_the_agent_worktree(self) -> None:
        for root in (self.main, self.sibling, self.other):
            with self.subTest(root=root.name):
                self.assertNotEqual(
                    self._hook(
                        "Edit",
                        {"file_path": str(root / "docs/prd.md")},
                        process=self.main,
                        payload_cwd=str(self.worktree),
                    ),
                    0,
                )

    def test_hook_follows_a_worktree_entered_during_the_session(self) -> None:
        doc = "docs/epics/epic-01-login/impl/01-login.md"
        for process in (self.main, self.sibling):
            entered = self.main / f".claude/worktrees/entered-{process.name}"

            def write(root: Path, folder: Path) -> int:
                return self._hook(
                    "Edit",
                    {"file_path": str(root / doc)},
                    process=process,
                    payload_cwd=str(folder),
                    agent="module-architect",
                )

            with self.subTest(process=process.name):
                self.assertEqual(write(self.sibling, self.sibling), 0)
                subprocess.run(
                    ["git", "worktree", "add", "-q", "-b", entered.name, str(entered)],
                    cwd=self.main,
                    check=True,
                )
                self.assertEqual(write(entered, entered), 0)
                self.assertNotEqual(write(self.sibling, entered), 0)

    def test_hook_keeps_blocking_protected_paths_inside_the_agent_worktree(self) -> None:
        for path in (".claude/settings.json", "CLAUDE.md", ".dcness/boundary.json", "src/app.ts"):
            target = self.worktree / path
            for tool, tool_input in (
                ("Edit", {"file_path": str(target)}),
                ("Bash", {"command": f"echo x > {target}"}),
            ):
                with self.subTest(path=path, tool=tool):
                    self.assertNotEqual(
                        self._hook(
                            tool, tool_input, process=self.main, payload_cwd=str(self.worktree)
                        ),
                        0,
                    )

    def test_block_message_names_the_base_folder(self) -> None:
        target = self.sibling / "docs/prd.md"
        for payload_cwd, base in (
            (self.worktree, self.worktree),
            (self.variants, self.worktree),
            (self.other, self.main),
        ):
            for tool, tool_input in (
                ("Edit", {"file_path": str(target)}),
                ("Bash", {"command": f"echo x > {target}"}),
            ):
                with self.subTest(payload_cwd=payload_cwd.name, tool=tool):
                    self.assertNotEqual(
                        self._hook(
                            tool, tool_input, process=self.main, payload_cwd=str(payload_cwd)
                        ),
                        0,
                    )
                    self.assertIn(f"(기준 폴더: {base})", self.stderr.getvalue())

    def test_shell_expansion_block_does_not_look_up_a_base_folder(self) -> None:
        with patch.object(boundary, "_git_worktree_toplevel") as lookup:
            reason = check_write_allowed(
                "designer", "$OUT/docs/prd.md", cwd=self.variants, shell_context=True
            )
        self.assertIn("셸 확장 경로 차단", reason or "")
        self.assertNotIn("기준 폴더", reason or "")
        lookup.assert_not_called()

    def test_hook_ignores_an_agent_folder_of_another_project(self) -> None:
        for folder in (str(self.other), str(self.main.parent / "absent"), "", None):
            with self.subTest(folder=folder):
                self.assertNotEqual(
                    self._hook(
                        "Edit",
                        {"file_path": str(self.other / "docs/prd.md")},
                        process=self.main,
                        payload_cwd=folder,
                    ),
                    0,
                )

    def test_paths_outside_the_worktree_stay_blocked(self) -> None:
        for root in (self.main, self.sibling, self.other):
            for agent in ("ux-architect", "designer", "module-architect"):
                with self.subTest(root=root.name, agent=agent):
                    self.assertIsNotNone(
                        check_write_allowed(agent, str(root / "docs/prd.md"), cwd=self.variants)
                    )
        self.assertIsNotNone(
            check_write_allowed("designer", "../../../sibling/docs/prd.md", cwd=self.variants)
        )
        # 메인 저장소에서 부른 agent 도 그 아래 놓인 worktree 는 고치지 못한다.
        self.assertIsNotNone(
            check_write_allowed("designer", str(self.worktree / "docs/prd.md"), cwd=self.main)
        )

    def test_code_and_protected_paths_stay_blocked(self) -> None:
        for path in ("../../src/app.ts", "../../CLAUDE.md", "../../.dcness/boundary.json"):
            with self.subTest(path=path):
                self.assertIsNotNone(check_write_allowed("designer", path, cwd=self.variants))
        # 하위 폴더에서도 루트 기준의 역할 경계가 그대로 적용된다.
        self.assertIsNotNone(
            check_write_allowed("build-worker", "src/x.py", cwd=self.worktree / "docs")
        )
        self.assertIsNotNone(
            check_read_allowed("designer", "App.tsx", cwd=self.worktree / "src")
        )

    def test_root_override_applies_even_when_a_subdirectory_has_its_own(self) -> None:
        for folder, payload in (
            (self.worktree, {"designer": {"remove": [r"^docs/prd\.md$"]}}),
            (self.variants, {"designer": {"add": [r"^src/"]}}),
        ):
            config = folder / ".dcness/boundary.json"
            config.parent.mkdir()
            config.write_text(json.dumps(payload), encoding="utf-8")
        self.assertIsNotNone(check_write_allowed("designer", "../prd.md", cwd=self.variants))
        self.assertIsNotNone(
            check_write_allowed("designer", "../../src/app.ts", cwd=self.variants)
        )

    def test_bash_relative_write_follows_a_leading_cd(self) -> None:
        cases = (
            ("designer", self.variants, "cd ../.. && echo x > README.md", False),
            ("designer", self.variants, "cd ../.. && echo x > docs/prd.md", True),
            ("designer", self.variants, f"cd {self.worktree} && echo x > src/app.ts", False),
            ("designer", self.variants, f"cd {self.sibling} && echo x > docs/prd.md", False),
            ("designer", self.worktree, "cd docs/design-variants && echo x > index.html", True),
            # 맨 앞의 cd 하나가 아니면 옮긴 위치를 추측하지 않는다.
            ("designer", self.worktree, "cd docs && cd - && echo x > README.md", False),
            ("designer", self.worktree, "cd docs/absent || echo x > README.md", False),
            ("designer", self.worktree, "cd docs | echo x > README.md", False),
            ("designer", self.worktree, "cd docs/absent; echo x > README.md", False),
            ("designer", self.worktree, "cd docs/absent\necho x > README.md", False),
            ("designer", self.worktree, "cd docs/absent && true || echo x > README.md", False),
            ("designer", self.worktree, "python3 -c 'open(\"README.md\", \"w\")' && cd docs", False),
            ("designer", self.worktree, "cd src && echo x > docs/prd.md", False),
            ("build-worker", self.worktree / "src", "cd .. && echo x > package.json", False),
            ("build-worker", self.worktree / "docs", f"cd {self.worktree} && echo x > src/a.ts", True),
        )
        for agent, cwd, command, allowed in cases:
            with self.subTest(agent=agent, command=command):
                paths = extract_bash_paths(command, follow_cd=True)
                self.assertEqual(len(paths), 1)
                reason = check_write_allowed(agent, paths[0], cwd=cwd, shell_context=True)
                self.assertEqual(reason is None, allowed, reason)

    def test_task_scope_is_matched_from_the_worktree_root(self) -> None:
        cwd = self.worktree / "src"
        scope = ("gradlew", "docs/runbook.md")
        for path in ("../gradlew", str(self.worktree / "docs/runbook.md")):
            with self.subTest(path=path):
                self.assertIsNone(
                    check_write_allowed("build-worker", path, cwd=cwd, task_scope_paths=scope)
                )


class ProjectOverrideTests(unittest.TestCase):
    def _repo(self, directory: str, payload: object) -> Path:
        root = Path(directory)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        config = root / ".dcness/boundary.json"
        config.parent.mkdir()
        config.write_text(json.dumps(payload), encoding="utf-8")
        boundary._BOUNDARY_ROOT_CACHE.clear()
        return root

    def test_add_remove_and_immutable_boundaries(self) -> None:
        payload = {
            "build-worker": {"add": [r"^custom/"], "remove": [r"^src/locked/"]},
            "impl-validator": {"add": [r".*"]},
        }
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = self._repo(directory, payload)
            self.assertIsNone(check_write_allowed("build-worker", "custom/x.kt", cwd=root))
            self.assertIsNotNone(check_write_allowed("build-worker", "src/locked/x.ts", cwd=root))
            self.assertIsNotNone(check_write_allowed("build-worker", ".dcness/override", cwd=root))
            self.assertIsNotNone(check_write_allowed("impl-validator", "custom/report.md", cwd=root))

    def test_malformed_fragments_degrade_safely_and_retired_keys_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self._repo(directory, {"build-worker": {"add": ["[bad", 1]}})
            self.assertEqual(load_project_boundary_overrides(root), {})

        with tempfile.TemporaryDirectory() as directory:
            root = self._repo(directory, {"engineer": {"add": [r"^src/"]}})
            with self.assertRaises(ValueError):
                load_project_boundary_overrides(root)

    def test_linked_worktree_uses_its_local_boundary_from_a_subdirectory(self) -> None:
        git_identity = (
            "-c",
            "user.name=dcness-test",
            "-c",
            "user.email=dcness-test@example.invalid",
        )
        with tempfile.TemporaryDirectory() as main_dir, tempfile.TemporaryDirectory() as worktree_dir:
            main = Path(main_dir)
            subprocess.run(["git", "init", "-q"], cwd=main, check=True)
            subprocess.run(
                ["git", *git_identity, "commit", "--allow-empty", "-q", "-m", "init"],
                cwd=main,
                check=True,
            )
            worktree = Path(worktree_dir) / "linked"
            subprocess.run(
                ["git", "worktree", "add", "-q", "-b", "boundary-fixture", str(worktree)],
                cwd=main,
                check=True,
            )
            config = worktree / ".dcness/boundary.json"
            config.parent.mkdir()
            config.write_text(
                json.dumps({"build-worker": {"add": [r"(^|/)custom-pkg/"]}}),
                encoding="utf-8",
            )
            boundary._BOUNDARY_ROOT_CACHE.clear()
            nested = worktree / "services/api"
            nested.mkdir(parents=True)
            with external_boundary():
                self.assertIsNone(
                    check_write_allowed("build-worker", "custom-pkg/x.go", cwd=nested)
                )


class ReadBoundaryTests(unittest.TestCase):
    def test_read_is_limited_only_by_agent_specific_deny(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            base = Path(directory)
            project = base / "project"
            plugin = base / ".claude/plugins/cache/dcness/dcness/1.0.0"
            stale = base / ".claude/plugins/cache/dcness/dcness/0.9.0"
            project.mkdir()
            plugin.mkdir(parents=True)
            cases = [
                ("designer", "src/App.tsx", False),
                ("designer", "docs/ux.md", True),
                ("module-architect", str(plugin / "agents/module-architect/SKILL.md"), True),
                ("module-architect", str(plugin / "docs/plugin/terms.md"), True),
                ("module-architect", str(plugin / "docs/plugin/loop-procedure.md"), True),
                ("module-architect", str(plugin / "hooks/file-guard.sh"), True),
                ("module-architect", str(stale / "agents/a.md"), True),
                ("module-architect", str(base / ".claude/history.jsonl"), True),
                ("module-architect", ".claude/harness-state/live.json", True),
                ("impl-validator", ".claude/worktrees/task/acceptance-result.json", True),
                ("impl-validator", "harness/agent_boundary.py", True),
                ("impl-validator", "skills/impl/impl-routing.md", True),
                ("impl-validator", "CLAUDE.md", True),
                ("impl-validator", ".dcness/boundary.json", True),
            ]
            for agent, path, allowed in cases:
                with self.subTest(path=path):
                    reason = check_read_allowed(agent, path, cwd=project, plugin_root=str(plugin))
                    self.assertEqual(reason is None, allowed, reason)

    def test_dot_claude_is_readable_but_still_not_writable(self) -> None:
        paths = (
            ".claude/settings.json",
            ".claude/harness-state/live.json",
            ".claude/worktrees/task/acceptance-result.json",
        )
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            root = Path(directory)
            for agent in ("build-worker", "impl-validator", "module-architect"):
                for path in paths:
                    with self.subTest(agent=agent, path=path):
                        self.assertIsNone(check_read_allowed(agent, path, cwd=root))
                        self.assertIsNotNone(check_write_allowed(agent, path, cwd=root))

    def test_agent_deny_uses_plugin_relative_path_for_plugin_instructions(self) -> None:
        with tempfile.TemporaryDirectory() as directory, external_boundary():
            base = Path(directory)
            project = base / "project"
            plugin = base / "src/dcness"
            project.mkdir()
            plugin.mkdir(parents=True)
            instruction = plugin / "docs/plugin/agents/designer/designer-agent.md"
            self.assertIsNone(
                check_read_allowed("designer", str(instruction), cwd=project, plugin_root=str(plugin))
            )
            self.assertIsNotNone(
                check_read_allowed(
                    "designer", str(plugin / "agents/designer/src/a.ts"), cwd=project, plugin_root=str(plugin)
                )
            )


class BashPathContractTests(unittest.TestCase):
    def test_write_target_extraction_is_table_driven(self) -> None:
        cases = [
            ("printf x > src/x.ts", ["src/x.ts"]),
            ("cat a | tee src/y.ts /dev/null", ["src/y.ts"]),
            ("cp source.ts src/copy.ts", ["src/copy.ts"]),
            ("rm -f src/a.ts src/b.ts", ["src/a.ts", "src/b.ts"]),
            ("sed -i '' s/x/y/ src/a.ts", ["src/a.ts"]),
            ("git status && cat README.md", []),
            ("printf x > /dev/null", []),
            ("pytest tests/ 2>&1 | tail -20", []),
            ("echo warn >&2", []),
            ("echo x > 1", ["1"]),
            ("cmd >& out.log", ["out.log"]),
            ("cmd 2> err.log", ["err.log"]),
            # `\` 줄 연속은 명령 경계가 아니다.
            ("sed -i '' \\\n  's/x/y/' \\\n  hooks/evil.sh", ["hooks/evil.sh"]),
            ("printf x \\\n  > src/x.ts", ["src/x.ts"]),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(extract_bash_paths(command), expected)

    def test_multiple_segments_are_deduplicated(self) -> None:
        self.assertEqual(
            extract_bash_paths("printf x > src/x.ts; tee src/x.ts < input"),
            ["src/x.ts"],
        )

    def test_python_file_writes_are_write_targets(self) -> None:
        cases = [
            (
                "python3 - <<'EOF'\np='src/a.kt'\ns=open(p).read()\n"
                "open(p,'w').write(s.replace('a','b'))\nEOF",
                ["src/a.kt"],
            ),
            ("python3 -c \"open('src/a.kt','w').write('x')\"", ["src/a.kt"]),
            (
                "python3 - <<'EOF'\nfrom pathlib import Path\n"
                "Path('src/a.kt').write_text('x')\nEOF",
                ["src/a.kt"],
            ),
            (
                "cd /repo && python3 <<'EOF'\nimport pathlib\n"
                "root = pathlib.Path('src')\n(root / 'b.kt').write_bytes(b'x')\n"
                "with open('src/c.kt', mode='a') as f:\n    f.write('x')\nEOF",
                ["src/b.kt", "src/c.kt"],
            ),
            ("python3 -c \"import os; open(os.path.join('src', 'd.kt'), 'w')\"", ["src/d.kt"]),
            ("python3 -c \"from pathlib import Path; Path('src/e.kt').open('w')\"", ["src/e.kt"]),
            ("cat <<'EOF' | python3 -\nopen('src/f.kt','w')\nEOF", ["src/f.kt"]),
            ("python3 -u - <<'EOF'\nopen('src/g.kt','w')\nEOF", ["src/g.kt"]),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(extract_bash_paths(command), expected)
                self.assertEqual(unresolved_bash_python_writes(command), [])

    def test_shell_variable_write_target_resolves_same_command_assignment(self) -> None:
        cases = [
            ("T=src/a.kt; sed -i '' -e 's/x/y/' \"$T\"", ["src/a.kt"]),
            ("export D=src && sed -i '' 's/x/y/' \"${D}/b.kt\"", ["src/b.kt"]),
            ("printf x > \"$UNSET\"", ["$UNSET"]),
            ("for T in a b; do sed -i '' s/x/y/ \"$T\"; done", ["$T"]),
            ("T=\"$HOME/a.kt\"; sed -i '' s/x/y/ \"$T\"", ["$T"]),
            ("T=src/a.kt; T=src/b.kt; sed -i '' s/x/y/ \"$T\"", ["src/b.kt"]),
            ("T=src/a.kt\nsed -i '' s/x/y/ \"$T\"", ["src/a.kt"]),
            ("T=$(mktemp); sed -i '' s/x/y/ \"$T\"", ["$T"]),
            # 실행 여부가 확정되지 않는 대입은 값으로 쓰지 않는다 — 원형 유지.
            ("T=hooks/evil.sh; false && T=src/a.ts; printf x > \"$T\"", ["$T"]),
            ("T=hooks/evil.sh; true || T=src/a.ts; printf x > \"$T\"", ["$T"]),
            ("T=hooks/evil.sh; (T=src/a.ts); printf x > \"$T\"", ["$T"]),
            ("T=hooks/evil.sh; if x; then T=src/a.ts; fi; printf x > \"$T\"", ["$T"]),
            ("T=hooks/evil.sh; T=src/a.ts | cat; printf x > \"$T\"", ["$T"]),
            # 백그라운드 대입은 부모 셸에 반영되지 않는다 — 붙은 연산자 토큰(`&\n`)도 같다.
            ("T=hooks/evil.sh; T=src/a.ts &\nprintf x > \"$T\"", ["$T"]),
            ("T=hooks/evil.sh; T=src/a.ts & printf x > \"$T\"", ["$T"]),
            ("T=src/a.ts &&\nprintf x > \"$T\"", ["src/a.ts"]),
            # 같은 segment 의 리다이렉션은 대입 전 값으로 확장된다.
            ("T=hooks/evil.sh; T=src/a.ts > \"$T\"", ["hooks/evil.sh"]),
            # 단어 분리·glob 결과가 하나로 확정되지 않는 값은 원형 유지.
            ("T='src/a.ts hooks/evil.sh'; rm $T", ["$T"]),
            ("T='src/*.ts'; rm $T", ["$T"]),
            ("T='~/a.ts'; rm $T", ["$T"]),
            # 인식하지 못한 형태로 다시 대입하면 이전 값을 쓰지 않는다.
            ("T=src/a.ts; declare -x T=hooks/evil.sh; printf x > \"$T\"", ["$T"]),
            ("T=src/a.ts; printf -v T hooks/evil.sh; printf x > \"$T\"", ["$T"]),
            ("T=src/a.ts; T+=.bak; printf x > \"$T\"", ["$T"]),
            ("T=src/a.ts; read T; printf x > \"$T\"", ["$T"]),
            ("T=src/a.ts; eval \"$CMD\"; printf x > \"$T\"", ["$T"]),
            # 작은따옴표·`\$` 안의 `$T` 는 확장되지 않는 글자다 — 값으로 바꾸지 않는다.
            ("T=src/a.ts; printf x > '$T'", ["$T"]),
            ("T=src/a.ts; printf x > \\$T", ["$T"]),
            ("T=src/a.ts; printf x > \"$T\"", ["src/a.ts"]),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(extract_bash_paths(command), expected)

    def test_python_without_project_write_has_no_target(self) -> None:
        commands = [
            "python3 - <<'EOF'\np='src/a.kt'\nprint(open(p).read())\nEOF",
            "python3 -c \"print(open('src/a.kt', 'r').read())\"",
            "python3 -c \"open('/tmp/x.txt','w').write('src/send.py')\"",
            "python3 - <<'EOF'\nfrom pathlib import Path\nPath('/private/tmp/x/y.json').write_text('{}')\nEOF",
            "cat > notes.md <<'EOF'\nopen('src/a.kt','w')\nEOF",
            # python 이 표준입력을 프로그램이 아니라 데이터로 읽는 경우.
            "python3 -c 'import sys; print(sys.stdin.read())' <<'EOF'\nopen('src/a.kt','w')\nEOF",
            "python3 -m json.tool <<'EOF'\nopen('src/a.kt','w')\nEOF",
            "python3 tools/x.py <<'EOF'\nopen('src/a.kt','w')\nEOF",
            "cat <<'EOF' | python3 tools/x.py\nopen('src/a.kt','w')\nEOF",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertNotIn("src/a.kt", extract_bash_paths(command))
                self.assertFalse(
                    any(p.startswith(("/tmp", "/private/tmp")) for p in extract_bash_paths(command))
                )
                self.assertEqual(unresolved_bash_python_writes(command), [])

    def test_unresolvable_python_write_is_reported_not_guessed(self) -> None:
        cases = [
            "python3 -c \"import sys; open(sys.argv[1], 'w').write('x')\" src/a.kt",
            "python3 - <<'EOF'\nimport sys\nfor p in sys.argv[1:]:\n    open(p, 'w').write('x')\nEOF",
            "python3 - <<'EOF'\nopen(f'src/{name}.kt', 'w')\nEOF",
            "python3 - <<'EOF'\nopen('src/a.kt', 'w'\nEOF",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(extract_bash_paths(command), [])
                self.assertNotEqual(unresolved_bash_python_writes(command), [])

    def test_literal_loop_and_concat_python_writes_are_resolved(self) -> None:
        cases = {
            "python3 - <<'EOF'\nfor p in ['src/a.kt', 'src/b.kt']:\n    open(p, 'w').write('x')\nEOF": [
                "src/a.kt",
                "src/b.kt",
            ],
            "python3 - <<'EOF'\nfiles = ('src/a.kt',)\nfor f in files:\n    open(f, 'w')\nEOF": ["src/a.kt"],
            "python3 - <<'EOF'\nroot = 'src/'\nopen(root + 'a.kt', 'w')\nEOF": ["src/a.kt"],
            "python3 - <<'EOF'\nd = 'src'\nfor n in ['a', 'b']:\n    open(f'{d}/{n}.kt', 'w')\nEOF": [
                "src/a.kt",
                "src/b.kt",
            ],
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(sorted(extract_bash_paths(command)), expected)
                self.assertEqual(unresolved_bash_python_writes(command), [])

    def test_reassigned_python_path_does_not_merge_past_values(self) -> None:
        # 실제로 쓰는 값은 마지막 대입(/tmp)뿐이다. 앞선 src 값으로 차단하지 않는다.
        command = "python3 - <<'EOF'\np = 'src/unused.ts'\np = '/tmp/out.txt'\nopen(p, 'w')\nEOF"
        self.assertEqual(extract_bash_paths(command), [])
        self.assertEqual(unresolved_bash_python_writes(command), [])

    def test_sequential_reassignment_uses_value_reaching_each_call(self) -> None:
        command = (
            "python3 - <<'EOF'\np = 'src/a.ts'\nopen(p, 'w')\np = 'src/b.ts'\nopen(p, 'w')\n"
            "for p in ['src/c.ts']:\n    open(p, 'w')\nEOF"
        )
        self.assertEqual(sorted(extract_bash_paths(command)), ["src/a.ts", "src/b.ts", "src/c.ts"])
        self.assertEqual(unresolved_bash_python_writes(command), [])

    def test_conditional_or_later_loop_reassignment_stays_unresolved(self) -> None:
        cases = [
            "python3 - <<'EOF'\np = 'src/a.ts'\nif x:\n    p = 'src/b.ts'\nopen(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nfor q in ['x']:\n    open(p, 'w')\n    p = 'src/b.ts'\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nwhile c:\n    open(p, 'w')\n    p = 'src/b.ts'\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nwith thing() as p:\n    open(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\ntry:\n    pass\nexcept E as p:\n    open(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nimport os as p\nopen(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\ndef p():\n    pass\nopen(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nmatch v:\n    case p:\n        open(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nfor p in ['src/b.ts']:\n    pass\nelse:\n    open(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\ntry:\n    p = '/tmp/x'\nfinally:\n    open(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\ntry:\n    p = '/tmp/x'\nexcept E:\n    open(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nfor q in ['x']:\n    p = '/tmp/x'\nelse:\n    open(p, 'w')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\n(p := '/tmp/out', open(p, 'w'))\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nwith ctx() as p, open(p, 'w'):\n    pass\nEOF",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(extract_bash_paths(command), [])
                self.assertNotEqual(unresolved_bash_python_writes(command), [])

    def test_same_loop_variable_keeps_one_value_per_iteration(self) -> None:
        command = "python3 - <<'EOF'\nfor n in ['a', 'b']:\n    open(f'src/{n}/{n}.ts', 'w')\nEOF"
        self.assertEqual(sorted(extract_bash_paths(command)), ["src/a/a.ts", "src/b/b.ts"])
        derived = (
            "python3 - <<'EOF'\nfor n in ['a', 'b']:\n    p = f'src/{n}.ts'\n"
            "    open(p + '', 'w')\n    open(f'{p}', 'w')\nEOF"
        )
        self.assertEqual(sorted(set(extract_bash_paths(derived))), ["src/a.ts", "src/b.ts"])

    def test_mutated_literal_list_loop_stays_unresolved(self) -> None:
        for mutation in (
            "files.append('src/b.ts')",
            "files[0] = 'src/b.ts'",
            "files.extend(more)",
            "alias = files\nalias.append('src/b.ts')",
            "grow(files)",
        ):
            command = (
                f"python3 - <<'EOF'\nfiles = ['src/a.ts']\n{mutation}\n"
                "for f in files:\n    open(f, 'w')\nEOF"
            )
            with self.subTest(mutation=mutation):
                self.assertEqual(extract_bash_paths(command), [])
                self.assertNotEqual(unresolved_bash_python_writes(command), [])

    def test_common_block_shapes_still_resolve(self) -> None:
        cases = {
            "python3 - <<'EOF'\np = 'src/a.ts'\nwith open(p, 'w') as f:\n    f.write('x')\nEOF": ["src/a.ts"],
            "python3 - <<'EOF'\np = 'src/a.ts'\ntry:\n    open(p, 'w')\nexcept OSError:\n    pass\nEOF": ["src/a.ts"],
            "python3 - <<'EOF'\np = 'src/a.ts'\nif c:\n    open(p, 'w')\nEOF": ["src/a.ts"],
            "python3 - <<'EOF'\nwhile c:\n    p = 'src/a.ts'\n    open(p, 'w')\nEOF": ["src/a.ts"],
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(sorted(extract_bash_paths(command)), expected)
                self.assertEqual(unresolved_bash_python_writes(command), [])

    def test_comprehension_generators_keep_their_own_values(self) -> None:
        command = (
            "python3 - <<'EOF'\n"
            "[open(f'src/{d}/{n}.ts', 'w') for d in ['a', 'c'] for n in ['b']]\nEOF"
        )
        self.assertEqual(sorted(extract_bash_paths(command)), ["src/a/b.ts", "src/c/b.ts"])
        self.assertEqual(unresolved_bash_python_writes(command), [])

    def test_generator_body_outer_name_stays_unresolved(self) -> None:
        # generator 본문은 소비 시점에 실행된다 — 생성 시점의 바깥 대입으로 확정하지 않는다.
        cases = [
            "python3 - <<'EOF'\np = '/tmp/out.ts'\nwrites = (open(p, 'w') for _ in ['once'])\n"
            "p = 'src/untested.ts'\nlist(writes)\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\nwrites = (open(p, 'w') for _ in ['once'])\n"
            "p = '/tmp/out.ts'\nlist(writes)\nEOF",
            "python3 - <<'EOF'\nd = 'src'\ng = (open(f'{d}/{n}.ts', 'w') for n in ['a'])\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\ng = ([open(p, 'w') for _ in 'x'] for _ in 'y')\nEOF",
            "python3 - <<'EOF'\np = 'src/a.ts'\ng = (open(n, 'w') for _ in ['x'] for n in [p])\nEOF",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(extract_bash_paths(command), [])
                self.assertNotEqual(unresolved_bash_python_writes(command), [])

    def test_generator_own_loop_values_still_resolve(self) -> None:
        cases = {
            "python3 - <<'EOF'\nlist(open(n, 'w') for n in ['src/a.ts'])\nEOF": ["src/a.ts"],
            "python3 - <<'EOF'\ng = (open(f'src/{d}/{n}.ts', 'w') for d in ['a'] for n in ['b'])\nEOF": [
                "src/a/b.ts"
            ],
            # 첫 반복 대상은 생성 시점에 즉시 계산된다.
            "python3 - <<'EOF'\np = 'src/a.ts'\ng = (open(n, 'w') for n in [p])\nEOF": ["src/a.ts"],
            "python3 - <<'EOF'\nfiles = ['src/a.ts']\ng = (open(n, 'w') for n in files)\nEOF": ["src/a.ts"],
            # 즉시 실행되는 list·set·dict comprehension 은 바깥 대입으로 확정한다.
            "python3 - <<'EOF'\np = 'src/a.ts'\n[open(p, 'w') for _ in ['x']]\nEOF": ["src/a.ts"],
            "python3 - <<'EOF'\np = 'src/a.ts'\n{open(p, 'w') for _ in ['x']}\nEOF": ["src/a.ts"],
            "python3 - <<'EOF'\np = 'src/a.ts'\n{k: open(p, 'w') for k in ['x']}\nEOF": ["src/a.ts"],
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(sorted(extract_bash_paths(command)), expected)
                self.assertEqual(unresolved_bash_python_writes(command), [])

    def test_imported_library_open_is_not_a_python_write(self) -> None:
        for command in (
            "python3 - <<'EOF'\nfrom PIL import Image\nImage.open(f).size\nEOF",
            "python3 - <<'EOF'\nimport sys\nfrom PIL import Image\nImage.open(sys.argv[1])\nEOF",
        ):
            with self.subTest(command=command):
                self.assertEqual(extract_bash_paths(command), [])
                self.assertEqual(unresolved_bash_python_writes(command), [])


class ExternalMutationContractTests(unittest.TestCase):
    def test_bash_mutation_matrix(self) -> None:
        cases = [
            ("git push origin main", True),
            ("sudo -E git push", True),
            ("bash -lc 'gh pr merge 12'", True),
            ("env -i GH_TOKEN=x gh issue create --title x", True),
            ("(git push origin main)", True),
            ("if true; then git push origin main; fi", True),
            ("nohup gh pr create --title x", True),
            ("command -- gh pr create --title x", True),
            ("gh pr create --title x", True),
            ("gh issue comment 12 --body x", True),
            ("gh api repos/o/r/issues -f title=x", True),
            ("gh api repos/o/r -X POST", True),
            ("dcness-helper end-run", True),
            ("bash scripts/pr-finalize.sh 12", True),
            ("git commit -m ok", False),
            ("gh pr view 12", False),
            ("gh issue list", False),
            ("gh api repos/o/r -X GET", False),
            ("dcness-helper run-dir", False),
            ("echo dcness-helper end-run", False),
            ("sudo git status", False),
            ("(gh issue list)", False),
        ]
        for command, blocked in cases:
            with self.subTest(command=command):
                reason = check_bash_mutation(command)
                self.assertEqual(reason is not None, blocked, reason)

    def test_github_mcp_matrix(self) -> None:
        cases = [
            ("mcp__github__merge_pull_request", True),
            ("mcp__github__push_files", True),
            ("mcp__github__get_pull_request", False),
            ("mcp__github__list_issues", False),
            ("mcp__github__update_issue", False),
            ("mcp__other__mutate", False),
        ]
        for tool, blocked in cases:
            with self.subTest(tool=tool):
                self.assertEqual(check_github_mcp_mutation(tool) is not None, blocked)


class TakesEffectWithoutCommitTests(unittest.TestCase):
    """headless worker 종료 검사가 추적 안 된 파일 중 차단을 유지할 대상 판정."""

    def test_build_output_inside_project_does_not_take_effect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertFalse(boundary.takes_effect_without_commit(".kotlin/errors/e.log", cwd=root))
            self.assertFalse(boundary.takes_effect_without_commit("dist/bundle.js", cwd=root))

    def test_infra_and_outside_root_take_effect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertTrue(boundary.takes_effect_without_commit("hooks/x.sh", cwd=root))
            self.assertTrue(boundary.takes_effect_without_commit("hooks/한글.sh", cwd=root))
            self.assertTrue(boundary.takes_effect_without_commit(".dcness/boundary.json", cwd=root))
            self.assertTrue(boundary.takes_effect_without_commit("../outside.txt", cwd=root))

    def test_symlink_to_infra_uses_resolved_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "hooks").mkdir()
            (root / "hooks" / "gate.sh").write_text("x\n", encoding="utf-8")
            (root / "innocent.log").symlink_to(root / "hooks" / "gate.sh")
            self.assertTrue(boundary.takes_effect_without_commit("innocent.log", cwd=root))

    def test_symlink_placed_in_infra_takes_effect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "notes.txt").write_text("x\n", encoding="utf-8")
            (root / "hooks").mkdir()
            (root / "hooks" / "gate.sh").symlink_to(root / "notes.txt")
            self.assertTrue(boundary.takes_effect_without_commit("hooks/gate.sh", cwd=root))

    def test_directory_link_named_like_infra_takes_effect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "plain").mkdir()
            (root / "hooks").symlink_to(root / "plain", target_is_directory=True)
            self.assertTrue(boundary.takes_effect_without_commit("hooks", cwd=root))

    def test_link_pointing_at_infra_directory_takes_effect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "hooks").mkdir()
            (root / "shortcut").symlink_to(root / "hooks", target_is_directory=True)
            self.assertTrue(boundary.takes_effect_without_commit("shortcut", cwd=root))


if __name__ == "__main__":
    unittest.main()
