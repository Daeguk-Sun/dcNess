"""마켓플레이스 이름(daeguk-sun) 기준 plugin data/cache 경로와 기존 설치 마이그레이션 회귀.

설치 식별자는 `dcness@daeguk-sun` 이다. Claude Code 는 이 식별자로 다음 경로를 만든다.
    plugin data : ~/.claude/plugins/data/dcness-daeguk-sun/
    cache       : ~/.claude/plugins/cache/daeguk-sun/dcness/<version>/
hook subprocess 는 `CLAUDE_PLUGIN_DATA` 를 받으므로 그 값을 먼저 쓰고, Claude Code 밖에서
실행되는 helper 는 새 식별자 경로만 fallback 으로 쓴다. 구 식별자(`dcness@dcness`)는
마이그레이션 fixture 에서만 쓴다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
NEW_DATA_REL = Path(".claude/plugins/data/dcness-daeguk-sun")
NEW_CACHE_REL = Path(".claude/plugins/cache/daeguk-sun/dcness")
# 마이그레이션 fixture 전용 구 식별자 경로.
OLD_DATA_REL = Path(".claude/plugins/data/dcness-dcness")
OLD_CACHE_REL = Path(".claude/plugins/cache/dcness/dcness")
NEW_READ_GRANT = "Read(~/.claude/plugins/cache/daeguk-sun/**)"
OLD_READ_GRANT = "Read(~/.claude/plugins/cache/dcness/**)"


def _clean_env(home: Path, **extra: str) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "CLAUDE_PLUGIN_DATA",
            "CLAUDE_PLUGIN_ROOT",
            "DCNESS_WHITELIST_PATH",
            "DCNESS_ROUTING_PATH",
            "DCNESS_PROJECTS_FILE",
            "DCNESS_TDD_PLUGIN_ROOT",
            "DCNESS_FORCE_ENABLE",
        }
    }
    env["HOME"] = str(home)
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra)
    return env


def _python_value(expr_setup: str, home: Path, **extra: str) -> str:
    result = subprocess.run(
        [sys.executable, "-c", expr_setup],
        cwd=str(ROOT),
        env=_clean_env(home, **extra),
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return result.stdout.strip()


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )


def _fenced_bash_blocks(text: str) -> list[str]:
    return re.findall(r"```(?:bash|sh)\n(.*?)```", text, flags=re.DOTALL)


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    rest = text[start + len(heading):]
    match = re.search(r"^#{1,3} ", rest, flags=re.MULTILINE)
    return rest[: match.start()] if match else rest


class PluginDataPathTests(unittest.TestCase):
    """plugin data 소비자는 CLAUDE_PLUGIN_DATA 를 먼저 쓰고 fallback 은 새 식별자다."""

    CONSUMERS = {
        "projects.json (whitelist)": (
            "from harness.session_state_activation import whitelist_path; print(whitelist_path())",
            "projects.json",
        ),
        "routing.json": (
            "from harness.agent_routing import routing_path; print(routing_path())",
            "routing.json",
        ),
        "outcome scorecard projects": (
            "from harness.outcome_scorecard import DEFAULT_PROJECTS_FILE; print(DEFAULT_PROJECTS_FILE)",
            "projects.json",
        ),
        "loop diagnose projects": (
            "from scripts.loop_diagnose import _projects_file_default; print(_projects_file_default())",
            "projects.json",
        ),
        "trial ledger": (
            "from evals.harness_experiment import DEFAULT_LEDGER; print(DEFAULT_LEDGER)",
            "harness-experiments/trial-ledger.jsonl",
        ),
    }

    def test_plugin_data_env_wins(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td) / "home"
            data = Path(td) / "cc-data"
            for name, (code, rel) in self.CONSUMERS.items():
                with self.subTest(name):
                    value = _python_value(code, home, CLAUDE_PLUGIN_DATA=str(data))
                    self.assertEqual(Path(value), data / rel)

    def test_standalone_fallback_uses_new_identity(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td) / "home"
            for name, (code, rel) in self.CONSUMERS.items():
                with self.subTest(name):
                    value = _python_value(code, home)
                    self.assertEqual(Path(value), home / NEW_DATA_REL / rel)

    def _session_start_output(self, home: Path, cache_dir: Path, **extra: str) -> str:
        project = home.parent / "project"
        project.mkdir()
        _git(project, "init", "-q")
        cache_dir.mkdir(parents=True)
        (cache_dir / "last-update-check.txt").write_text(
            f"{int(time.time())} 999.0.0\n", encoding="utf-8"
        )
        result = subprocess.run(
            ["bash", str(ROOT / "hooks" / "session-start.sh")],
            input=json.dumps({"sessionId": "identity-path-ses"}),
            cwd=str(project),
            env=_clean_env(
                home,
                CLAUDE_PLUGIN_ROOT=str(ROOT),
                DCNESS_FORCE_ENABLE="1",
                **extra,
            ),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_session_start_update_cache_prefers_plugin_data_env(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td) / "home"
            data = Path(td) / "cc-data"
            output = self._session_start_output(home, data, CLAUDE_PLUGIN_DATA=str(data))
            self.assertIn("999.0.0", output)

    def test_session_start_update_cache_fallback_uses_new_identity(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td) / "home"
            output = self._session_start_output(home, home / NEW_DATA_REL)
            self.assertIn("999.0.0", output)


class PluginCacheRootTests(unittest.TestCase):
    """CLAUDE_PLUGIN_ROOT 가 없을 때 thin shim 과 generated TDD hook 은 새 cache 경로를 찾는다."""

    DEPLOYED_SHIMS = (
        "scripts/hooks/pre-commit",
        "scripts/hooks/commit-msg",
        "scripts/hooks/post-checkout",
        "scripts/hooks/pre-push",
        "scripts/hooks/cc-pre-commit.sh",
    )

    def _install_plugin(self, home: Path, cache_rel: Path) -> Path:
        version_dir = home / cache_rel / "9.9.9"
        version_dir.parent.mkdir(parents=True)
        version_dir.symlink_to(ROOT, target_is_directory=True)
        return version_dir

    def test_deployed_shims_look_up_new_cache_only(self) -> None:
        for rel in self.DEPLOYED_SHIMS:
            with self.subTest(rel):
                text = (ROOT / rel).read_text(encoding="utf-8")
                self.assertIn('cache_dir="${HOME}/.claude/plugins/cache/daeguk-sun/dcness"', text)
                self.assertNotIn("plugins/cache/dcness/dcness", text)

    def _commit_msg(self, home: Path, project: Path) -> subprocess.CompletedProcess:
        msg = project / "COMMIT_MSG"
        msg.write_text("not a valid title\n", encoding="utf-8")
        return subprocess.run(
            ["sh", str(ROOT / "scripts" / "hooks" / "commit-msg"), str(msg)],
            cwd=str(project),
            env=_clean_env(home),
            capture_output=True,
            text=True,
            timeout=30,
        )

    @unittest.skipUnless(shutil.which("node"), "node 필요")
    def test_commit_msg_shim_resolves_new_cache(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td) / "home"
            project = Path(td) / "project"
            project.mkdir()
            _git(project, "init", "-q")
            self._install_plugin(home, NEW_CACHE_REL)
            result = self._commit_msg(home, project)
            self.assertEqual(result.returncode, 1, result.stderr + result.stdout)

    def test_commit_msg_shim_ignores_old_cache(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td) / "home"
            project = Path(td) / "project"
            project.mkdir()
            _git(project, "init", "-q")
            self._install_plugin(home, OLD_CACHE_REL)
            result = self._commit_msg(home, project)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertIn("plugin root 미발견", result.stderr)

    def _generated_hook_run(self, home: Path, cache_rel: Path) -> str:
        from harness.tdd_hooks import _generated_hook_text

        stub_root = home / cache_rel / "1.0.0"
        (stub_root / "scripts").mkdir(parents=True)
        stub = stub_root / "scripts" / "dcness-tdd-hooks"
        stub.write_text("echo STUB-TDD-HOOKS\n", encoding="utf-8")
        hook = home.parent / "dcness-tdd-guard.sh"
        hook.write_text(_generated_hook_text("cc"), encoding="utf-8")
        result = subprocess.run(
            ["bash", str(hook)],
            input="{}",
            cwd=str(home.parent),
            env=_clean_env(home),
            capture_output=True,
            text=True,
            timeout=30,
        )
        return result.stdout

    def test_generated_tdd_hook_resolves_new_cache(self) -> None:
        with TemporaryDirectory() as td:
            output = self._generated_hook_run(Path(td) / "home", NEW_CACHE_REL)
            self.assertIn("STUB-TDD-HOOKS", output)

    def test_generated_tdd_hook_ignores_old_cache(self) -> None:
        with TemporaryDirectory() as td:
            output = self._generated_hook_run(Path(td) / "home", OLD_CACHE_REL)
            self.assertNotIn("STUB-TDD-HOOKS", output)
            self.assertIn('"permissionDecision": "allow"', output)


class StaleGeneratedTddHookTests(unittest.TestCase):
    """이전 cache 경로를 찾는 generated TDD wrapper 는 설치됨으로 보지 않아 재생성 대상이 된다."""

    def _project(self, td: str, wrapper_text: str) -> Path:
        project = Path(td) / "project"
        (project / ".dcness").mkdir(parents=True)
        (project / ".dcness" / "tdd-hooks.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "platform": "python",
                    "source_roots": ["."],
                    "impl_exts": [".py"],
                    "registered": {"cc": True, "codex": False},
                }
            ),
            encoding="utf-8",
        )
        hook = project / ".claude" / "hooks" / "dcness-tdd-guard.sh"
        hook.parent.mkdir(parents=True)
        hook.write_text(wrapper_text, encoding="utf-8")
        (project / ".claude" / "settings.json").write_text(
            json.dumps(
                {
                    "hooks": {
                        "PreToolUse": [
                            {
                                "matcher": "Edit|Write",
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": "bash .claude/hooks/dcness-tdd-guard.sh",
                                    }
                                ],
                            }
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        return project

    def test_current_wrapper_counts_as_registered(self) -> None:
        from harness.tdd_hooks import _generated_hook_text, inspect_installation

        with TemporaryDirectory() as td:
            project = self._project(td, _generated_hook_text("cc"))
            self.assertTrue(inspect_installation(project)["cc_registered"])

    def test_pre_rename_wrapper_is_not_registered(self) -> None:
        from harness.tdd_hooks import _generated_hook_text, inspect_installation

        stale = _generated_hook_text("cc").replace(
            "plugins/cache/daeguk-sun/dcness", "plugins/cache/dcness/dcness"
        )
        with TemporaryDirectory() as td:
            project = self._project(td, stale)
            report = inspect_installation(project)
            self.assertFalse(report["cc_hook"])
            self.assertFalse(report["cc_registered"])


@unittest.skipUnless(shutil.which("jq"), "jq 필요")
class InitReadGrantTests(unittest.TestCase):
    """`/init-dcness` Core Step 3 는 dcNess 가 과거에 넣은 정확한 구 grant 만 새 grant 로 바꾼다."""

    @classmethod
    def setUpClass(cls) -> None:
        text = (ROOT / "commands" / "init-dcness.md").read_text(encoding="utf-8")
        section = _section(text, "### Core Step 3 - Read 권한 부여")
        blocks = _fenced_bash_blocks(section)
        assert len(blocks) == 1, blocks
        cls.script = blocks[0]

    def _run(self, home: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "-c", self.script],
            env=_clean_env(home),
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )

    def _allow(self, home: Path) -> list[str]:
        data = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
        return data["permissions"]["allow"]

    def _write_settings(self, home: Path, allow: list[str]) -> None:
        path = home / ".claude" / "settings.json"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps({"model": "keep", "permissions": {"allow": allow, "deny": ["X"]}}),
            encoding="utf-8",
        )

    def test_exact_old_grant_is_replaced(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            self._write_settings(home, ["Bash(ls)", OLD_READ_GRANT])
            self._run(home)
            allow = self._allow(home)
            self.assertIn(NEW_READ_GRANT, allow)
            self.assertNotIn(OLD_READ_GRANT, allow)
            self.assertIn("Bash(ls)", allow)
            data = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(data["model"], "keep")
            self.assertEqual(data["permissions"]["deny"], ["X"])

    def test_unrelated_entries_keep_order_and_duplicates(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            self._write_settings(home, ["Bash(z)", OLD_READ_GRANT, "Bash(a)", "Bash(z)"])
            self._run(home)
            self.assertEqual(self._allow(home), ["Bash(z)", "Bash(a)", "Bash(z)", NEW_READ_GRANT])

    def test_old_grant_removed_even_when_new_grant_exists(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            self._write_settings(home, [NEW_READ_GRANT, OLD_READ_GRANT])
            self._run(home)
            self.assertEqual(self._allow(home), [NEW_READ_GRANT])

    def test_similar_user_grant_is_not_touched(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            user_grant = "Read(~/.claude/plugins/cache/dcness/dcness/**)"
            self._write_settings(home, [user_grant])
            self._run(home)
            self.assertEqual(self._allow(home), [user_grant, NEW_READ_GRANT])

    def test_status_requests_cleanup_until_step3_runs(self) -> None:
        from harness.session_state_status import _check_read_permission

        with TemporaryDirectory() as td:
            home = Path(td)
            self._write_settings(home, [NEW_READ_GRANT, OLD_READ_GRANT])
            settings = home / ".claude" / "settings.json"
            self.assertFalse(_check_read_permission(settings))
            self._run(home)
            self.assertTrue(_check_read_permission(settings))

    def test_settings_created_when_absent(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            self._run(home)
            self.assertEqual(self._allow(home), [NEW_READ_GRANT])

    def test_already_migrated_is_noop(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            self._write_settings(home, [NEW_READ_GRANT])
            before = (home / ".claude" / "settings.json").read_bytes()
            result = self._run(home)
            self.assertIn("이미 존재", result.stdout)
            self.assertEqual((home / ".claude" / "settings.json").read_bytes(), before)


class DataDirectoryMigrationTests(unittest.TestCase):
    """마이그레이션 진본 문서의 data 디렉터리 이동 스니펫을 격리 HOME 에서 실제로 실행한다."""

    @classmethod
    def setUpClass(cls) -> None:
        text = (ROOT / "docs" / "plugin" / "init-dcness.md").read_text(encoding="utf-8")
        section = _section(text, "## 마켓플레이스 이름 변경 마이그레이션")
        blocks = [b for b in _fenced_bash_blocks(section) if "OLD_DATA=" in b]
        assert len(blocks) == 1, blocks
        assert "claude plugin" not in blocks[0]
        cls.script = blocks[0]

    FILES = {
        "projects.json": b'{"version":1,"projects":["/work/a","/work/b"]}\n',
        "routing.json": b'{"schema_version":3,"routes":{"impl-validator":"codex"}}\n',
        "harness-experiments/trial-ledger.jsonl": b'{"month":"2026-12","trial":1}\n',
        "last-update-check.txt": b"1700000000 0.38.0\n",
    }

    def _seed(self, root: Path, files: dict[str, bytes]) -> None:
        for rel, content in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    def _snapshot(self, root: Path) -> dict[str, bytes]:
        return {
            str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }

    def _run(self, home: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "-c", self.script],
            env=_clean_env(home),
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_whole_directory_moves_without_loss(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            self._seed(home / OLD_DATA_REL, self.FILES)
            result = self._run(home)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / OLD_DATA_REL).exists())
            self.assertEqual(self._snapshot(home / NEW_DATA_REL), self.FILES)

    def test_existing_target_blocks_without_overwrite(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            self._seed(home / OLD_DATA_REL, self.FILES)
            target_files = {"projects.json": b'{"version":1,"projects":["/new"]}\n'}
            self._seed(home / NEW_DATA_REL, target_files)
            result = self._run(home)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("migration blocked", result.stderr)
            self.assertEqual(self._snapshot(home / OLD_DATA_REL), self.FILES)
            self.assertEqual(self._snapshot(home / NEW_DATA_REL), target_files)

    def test_missing_old_directory_is_noop(self) -> None:
        with TemporaryDirectory() as td:
            home = Path(td)
            result = self._run(home)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / NEW_DATA_REL).exists())


if __name__ == "__main__":
    unittest.main()
