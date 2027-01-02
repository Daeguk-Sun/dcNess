"""Exercise the shipped Codex skill from an unrelated project."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = "codex/skills/dcness-herdr"


class HerdrTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.project = home / "external project"
        self.task = self.project
        self.project.mkdir()
        self.skill = home / "skills/dcness-herdr"
        self.env = dict(os.environ, CODEX_HOME=str(home), PLUGIN_ROOT=str(ROOT),
                        HC_TERMINAL_ID="tfa0", HELPER="true", PATH=f"{home}:{os.environ['PATH']}")
        hc = home / "hc"
        hc.write_text("""#!/bin/sh
[ "$1" = get ] && [ "$#" = 2 ] || exit 1
case "$2" in
  tfa0) echo "$MAIN" ;;
  tfa1) echo "$CHILD" ;;
  *) exit 3 ;;
esac
""")
        hc.chmod(0o755)
        self.main = dict(address="tfa0", created_ms=101, parent=None, cwd=str(self.project), state="live",
                         foreground={"cwd": str(self.project)}, status={"app": "codex", "state": "working"})
        self.child = dict(self.main, address="tfa1", created_ms=202, parent="tfa0", cwd=str(self.task),
                          foreground={"cwd": str(self.task)})

    def deploy(self, enabled="1"):
        step = (ROOT / "commands/init-dcness.md").read_text().split("### Core Step 5")[1]
        script = step.split("```bash")[1].split("```")[0]
        subprocess.run(["bash", "-ec", script], cwd=self.project, check=True, capture_output=True,
                       env=dict(self.env, DCNESS_HERDR=enabled), timeout=10)

    def check(self, child, main=None, *options):
        return subprocess.run(
            [sys.executable, str(self.skill / "check.py"), "tfa0", str(self.project),
             "tfa1", str(self.task), *options], cwd=self.project, capture_output=True, text=True, timeout=10,
            env=dict(self.env, MAIN=json.dumps(main or self.main), CHILD=json.dumps(child)))

    def test_optional_deployment(self):
        self.deploy("0")
        self.assertFalse(self.skill.exists())
        self.assertTrue((self.skill.parent / "dcness-impl-validator/SKILL.md").is_file())
        self.deploy()
        manifest = json.loads((ROOT / "scripts/release_artifact.json").read_text())
        self.assertIn(SKILL, manifest["include_paths"])
        for name in ("SKILL.md", "check.py"):
            self.assertEqual((self.skill / name).read_bytes(), (ROOT / SKILL / name).read_bytes())

    def test_main_only_and_empty_child(self):
        self.deploy()
        command = [sys.executable, str(self.skill / "check.py"), "tfa0", str(self.project)]
        for extra, ok in (([], True), (["", str(self.task)], False), (["tfa1"], False)):
            result = subprocess.run(command + extra, cwd=self.project, capture_output=True,
                                    env=dict(self.env, MAIN=json.dumps(self.main)), timeout=10)
            self.assertEqual(result.returncode == 0, ok, result.stderr)

    def test_pair(self):
        self.deploy()
        result = self.check(self.child)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_rejects_wrong_or_incomplete_sessions(self):
        self.deploy()
        for key, value in (("parent", "t2"), ("address", None), ("cwd", str(self.project.parent)),
                           ("foreground", {"cwd": str(self.project.parent)}), ("foreground", None),
                           ("state", "finished"),
                           ("status", {"app": "claude"})):
            with self.subTest(key=key):
                result = self.check(dict(self.child, **{key: value}))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(key, result.stderr)
        self.assertNotEqual(self.check(None).returncode, 0)
        self.assertNotEqual(self.check(self.child, dict(self.main, cwd=str(self.project.parent))).returncode, 0)

    def test_status_and_send_target(self):
        self.deploy()
        for state in ("blocked", "error", "unknown", None, "working", "idle", "done"):
            with self.subTest(state=state):
                child = dict(self.child, status={"app": "codex", "state": state})
                ready = state in ("idle", "done")
                self.assertEqual(self.check(child).returncode == 0, ready or state == "working")
                self.assertEqual(self.check(child, None, "--send-to", "child").returncode == 0, ready)
                self.assertNotEqual(self.check(child, None, "--send-to", "main").returncode, 0)
        blocked = dict(self.main, status={"app": "codex", "state": "blocked"})
        self.assertNotEqual(self.check(self.child, blocked).returncode, 0)

    def test_registration_and_current_main(self):
        self.deploy()
        options = ("--main-created-ms", "101", "--child-created-ms", "202", "--current-main")
        self.assertEqual(self.check(self.child, self.main, *options).returncode, 0)
        command = [sys.executable, str(self.skill / "check.py"), "tfa0", str(self.project),
                   "--main-created-ms", "101", "--current-main", "tfa1", str(self.task),
                   "--child-created-ms", "202", "--send-to", "child"]
        ready = dict(self.child, status={"app": "codex", "state": "done"})
        result = subprocess.run(command, cwd=self.project, capture_output=True, timeout=10,
                                env=dict(self.env, MAIN=json.dumps(self.main), CHILD=json.dumps(ready)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(self.check(self.child, dict(self.main, created_ms=102), *options).returncode, 0)
        for session in (dict(self.main, parent="tfa2"),
                        {k: v for k, v in self.main.items() if k != "parent"}):
            self.assertNotEqual(self.check(self.child, session).returncode, 0)
            self.assertNotEqual(self.check(self.child, session, *options).returncode, 0)
        registered = dict(self.main, parent="tfa2")
        self.assertEqual(self.check(self.child, registered, "--main-parent", "tfa2").returncode, 0)
        self.assertNotEqual(self.check(self.child, registered, "--main-parent", "tfa3").returncode, 0)
        self.assertNotEqual(self.check(dict(self.child, created_ms=203), None, *options).returncode, 0)
        self.env["HC_TERMINAL_ID"] = "tfa1"
        self.assertNotEqual(self.check(self.child, None, *options).returncode, 0)

    def test_worktree_before_launch_and_with_child(self):
        self.deploy()
        home = self.project.parent
        linked = self.project / "linked tree"
        other = home / "other"
        unrelated = home / "unrelated"
        unrelated.mkdir()
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        for args in (["clone", "--shared", "--no-checkout", str(ROOT), str(self.project)],
                     ["-C", str(self.project), "worktree", "add", "--detach", "--no-checkout", str(linked)],
                     ["init", str(other)]):
            subprocess.run(["git", *args], env=clean, cwd=home, check=True, capture_output=True, timeout=15)
        nested = linked / "subdirectory"
        nested.mkdir()
        copied = home / "copied"
        copied.mkdir()
        (copied / ".git").write_bytes((linked / ".git").read_bytes())
        self.env.update(GIT_DIR=str(self.project / ".git"), GIT_WORK_TREE=str(self.project),
                        GIT_COMMON_DIR=str(self.project / ".git"))
        for folder in (self.project, linked, nested, unrelated, other, copied):
            self.task = folder
            child = dict(self.child, cwd=str(folder), foreground={"cwd": str(folder)})
            expected = folder in (self.project, linked)
            with self.subTest(folder=folder, phase="pair"):
                result = self.check(child)
                self.assertEqual(result.returncode == 0, expected, result.stderr)
            with self.subTest(folder=folder, phase="launch"):
                result = subprocess.run(
                    [sys.executable, str(self.skill / "check.py"), "tfa0", str(self.project),
                     "--current-main", "--check-worktree", str(folder)],
                    cwd=home, env=dict(self.env, MAIN=json.dumps(self.main)),
                    capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode == 0, expected, result.stderr)

        # Git can still list a stale registration while discovery falls back to the parent.
        (linked / ".git").rename(linked / "stale")
        self.task = linked
        child = dict(self.child, cwd=str(linked), foreground={"cwd": str(linked)})
        self.assertNotEqual(self.check(child).returncode, 0)
