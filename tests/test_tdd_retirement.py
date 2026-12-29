"""이전 설치본의 설정을 보존하면서 파일명 검사만 제거한다."""
import hashlib
import json
from unittest.mock import patch
from pathlib import Path
import tempfile
import unittest

from harness import worktree_files


ROOT = Path(__file__).resolve().parents[1]


class RetirementTests(unittest.TestCase):
    def test_no_file_guard_or_installer(self):
        self.assertNotIn("tdd-guard", (ROOT / "hooks/hooks.json").read_text())
        self.assertFalse((ROOT / "scripts/dcness-tdd-hooks").exists())
        self.assertNotIn("dcness-tdd-hooks", (ROOT / "commands/init-dcness.md").read_text())

    def test_update_preserves_other_hooks_and_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder, name in [(".claude", "settings.json"), (".codex", "hooks.json")]:
                settings = root / folder / name
                settings.parent.mkdir()
                script = f"{folder}/hooks/dcness-tdd-guard.sh"
                old = {"type": "command", "timeout": 10,
                       "command": f'bash "$(git rev-parse --show-toplevel 2>/dev/null || pwd)/{script}"'}
                other = {"type": "command", "command": "bash my-dcness-tdd-guard.sh"}
                data = {"permissions": {"deny": ["Write(private/*)"]}, "hooks": {
                    "PreToolUse": [{"matcher": "Write", "hooks": [old, other]},
                                   {"matcher": "Edit", "hooks": [old]}], "Stop": []}}
                settings.write_text(json.dumps(data))
                settings.chmod(0o600)
                worktree_files.sync_all(root)
                data["hooks"]["PreToolUse"] = [{"matcher": "Write", "hooks": [other]}]
                self.assertEqual(json.loads(settings.read_text()), data)
                self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
                before = settings.stat().st_mtime_ns
                worktree_files.sync_all(root)
                self.assertEqual(settings.stat().st_mtime_ns, before)

    def test_shared_settings_keep_their_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shared = root / "shared.json"
            shared.write_text('{"hooks": {"PreToolUse": []}}')
            script = root / ".codex/hooks/dcness-tdd-guard.sh"
            script.parent.mkdir(parents=True)
            script.write_text("original")
            (root / ".codex/hooks.json").symlink_to(shared)
            with patch.dict(worktree_files._RETIRED_SCRIPTS, {
                ".codex/hooks.json": hashlib.sha256(script.read_bytes()).hexdigest()
            }):
                worktree_files.sync_all(root)
            self.assertTrue(script.is_file())
            self.assertEqual(shared.read_text(), '{"hooks": {"PreToolUse": []}}')

    def test_unrelated_settings_and_scripts_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / ".claude/hooks/dcness-tdd-guard.sh"
            script.parent.mkdir(parents=True)
            script.write_text("# project hook\n")
            settings = root / ".claude/settings.json"
            settings.write_text("{invalid")
            worktree_files.sync_all(root)
            self.assertEqual(settings.read_text(), "{invalid")
            self.assertEqual(script.read_text(), "# project hook\n")

    def test_review_requires_evidence_of_test_first(self):
        for path in ("docs/plugin/agents/impl-validator/impl-validator-agent.md",
                     "codex/skills/dcness-impl-validator/SKILL.md",
                     "docs/plugin/agents/build-worker/build-worker-agent.md", "skills/impl/SKILL.md", "skills/impl-loop/SKILL.md"):
            with self.subTest(path=path):
                text = (ROOT / path).read_text()
                self.assertIn("구현 전", text)
                self.assertIn("의도한 이유로 실패", text)
                self.assertIn("같은 테스트", text)
                if "validator" in path:
                    self.assertIn("근거가 없으면 PASS로 판정하지 않", text)

    def test_both_reviewers_share_the_test_evidence_rule(self):
        rules = []
        for path in ("docs/plugin/agents/impl-validator/impl-validator-agent.md",
                     "codex/skills/dcness-impl-validator/SKILL.md"):
            text = (ROOT / path).read_text()
            start = text.index("테스트 가능한 변경은 실행 기록을 대조한다.")
            rules.append(text[start:text.index("\n- ", start)])
        self.assertEqual(*rules)
        self.assertIn("구현 뒤에 재현한 실패도 인정한다", rules[0])
