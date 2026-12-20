"""CLAUDE.md seed/migration helper tests."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "dcness-context-docs"
COLD_START_TITLE = "## dcNess Cold Start"
COMMANDS_PLACEHOLDER = "실제 build/test/lint 명령을 확인한 뒤"


class ContextDocsTests(unittest.TestCase):
    def test_missing_claude_md_is_seeded_with_official_structure(self) -> None:
        from harness.context_docs import ensure_claude_context

        with TemporaryDirectory() as td:
            root = Path(td)

            result = ensure_claude_context(root)

            claude = root / "CLAUDE.md"
            self.assertTrue(claude.exists())
            text = claude.read_text(encoding="utf-8")
            self.assertIn("## Commands", text)
            self.assertIn("## Architecture", text)
            self.assertIn("## Key Files", text)
            self.assertIn("## Code Style", text)
            self.assertIn("## Environment", text)
            self.assertIn("## Testing", text)
            self.assertIn("## Gotchas", text)
            self.assertIn("## Workflow", text)
            self.assertIn(COLD_START_TITLE, text)
            self.assertIn("`/next-work`", text)
            self.assertIn("live 상태 진본: GitHub issue 상태", text)
            self.assertLess(len(text.splitlines()), 200)
            self.assertNotRegex(text, r"TODO|TBD|<TODO>|<TBD>")
            self.assertIn("created", result.actions)
            self.assertTrue(result.audit.has_cold_start_anchor)

    def test_existing_claude_md_gets_additive_idempotent_cold_start_anchor(self) -> None:
        from harness.context_docs import ensure_claude_context

        with TemporaryDirectory() as td:
            root = Path(td)
            claude = root / "CLAUDE.md"
            original = "# Existing Rules\n\n- Keep this exact content.\n"
            claude.write_text(original, encoding="utf-8")

            first = ensure_claude_context(root)
            second = ensure_claude_context(root)

            text = claude.read_text(encoding="utf-8")
            self.assertTrue(text.startswith(original))
            self.assertEqual(text.count(COLD_START_TITLE), 1)
            self.assertIn("appended-cold-start", first.actions)
            self.assertEqual(second.actions, ["noop"])

    def test_seed_uses_only_declared_package_commands(self) -> None:
        from harness.context_docs import build_claude_seed

        with TemporaryDirectory() as td:
            root = Path(td)
            (root / "tests").mkdir()
            (root / "package.json").write_text(
                '{"scripts": {"test": "vitest"}}', encoding="utf-8"
            )

            seed = build_claude_seed(root)

            self.assertNotIn("unittest", seed)
            self.assertIn("npm run test", seed)
            self.assertNotIn(COMMANDS_PLACEHOLDER, seed)

    def test_seed_does_not_guess_python_test_command(self) -> None:
        # 프로젝트가 실제로 쓰는 테스트 명령(unittest/pytest 등)은 파일 구성으로 알 수 없다.
        from harness.context_docs import build_claude_seed

        for marker in ("pyproject.toml", "requirements.txt"):
            with self.subTest(marker=marker), TemporaryDirectory() as td:
                root = Path(td)
                (root / "tests").mkdir()
                (root / marker).write_text("pytest\n", encoding="utf-8")
                (root / "scripts").mkdir()
                (root / "scripts" / "check_static_quality.sh").write_text(
                    "#!/bin/sh\n", encoding="utf-8"
                )

                seed = build_claude_seed(root)

                self.assertNotIn("unittest", seed)
                self.assertNotIn("check_static_quality", seed)
                self.assertIn(COMMANDS_PLACEHOLDER, seed)

    def test_audit_does_not_judge_heading_names_or_mutate_existing_doc(self) -> None:
        from harness.context_docs import audit_claude_md_file

        with TemporaryDirectory() as td:
            root = Path(td)
            claude = root / "CLAUDE.md"
            original = "# Project Notes\n\nGeneral prose only.\n- TODO: 예시 문장\n"
            claude.write_text(original, encoding="utf-8")

            audit = audit_claude_md_file(root)

            self.assertFalse(hasattr(audit, "missing_sections"))
            self.assertFalse(
                any("섹션" in c for c in audit.improvement_candidates),
                audit.improvement_candidates,
            )
            self.assertFalse(audit.has_cold_start_anchor)
            self.assertEqual(claude.read_text(encoding="utf-8"), original)

    def test_references_under_declared_external_base_are_not_broken(self) -> None:
        """문서가 명시한 저장소 밖 기준 경로 아래 실존 파일은 broken 이 아니다 (#1203)."""
        from harness.context_docs import _broken_references

        with TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            repo.mkdir()
            external = root / "llm-wiki"
            (external / "wiki").mkdir(parents=True)
            (external / "wiki" / "index.md").write_text("x\n", encoding="utf-8")
            text = (
                f"세컨드 브레인은 `{external}` 에 둔다.\n"
                "- `wiki/index.md` 가 색인이다.\n"
            )

            self.assertEqual([], _broken_references(repo, text))

    def test_references_outside_repo_are_not_declared_broken(self) -> None:
        """기준을 알 수 없는 저장소 밖 경로는 존재 확인 없이 broken 으로 단정하지 않는다 (#1203)."""
        from harness.context_docs import _broken_references

        with TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()

            self.assertEqual([], _broken_references(repo, "- `../outside/thing.md`\n"))

    def test_audit_detects_common_monorepo_broken_paths(self) -> None:
        from harness.context_docs import audit_claude_md_file

        with TemporaryDirectory() as td:
            root = Path(td)
            existing = root / "packages" / "core" / "existing.ts"
            existing.parent.mkdir(parents=True)
            existing.write_text("export const ok = true;\n", encoding="utf-8")
            (root / "CLAUDE.md").write_text(
                "\n".join([
                    "# Project Instructions",
                    "",
                    "## Commands",
                    "- `npm run test`",
                    "",
                    "## Architecture",
                    "- packages/core/existing.ts is the module boundary.",
                    "- packages/core/missing.ts is stale.",
                    "",
                    "## Gotchas",
                    "- Keep generated files out of source.",
                    "",
                    COLD_START_TITLE,
                    "- 다음 작업 후보 확인: `/next-work`",
                    "",
                ]),
                encoding="utf-8",
            )

            audit = audit_claude_md_file(root)

            self.assertIn("packages/core/missing.ts", audit.broken_references)
            self.assertNotIn("packages/core/existing.ts", audit.broken_references)

    def test_broken_reference_candidate_shows_omitted_count_after_five(self) -> None:
        from harness.context_docs import audit_claude_md_file

        for count, expected_suffix in ((0, None), (1, ""), (5, ""), (6, " 외 1개"), (8, " 외 3개")):
            with self.subTest(count=count), TemporaryDirectory() as td:
                root = Path(td)
                refs = [f"docs/missing{i}.md" for i in range(count)]
                (root / "CLAUDE.md").write_text(
                    "".join(f"`{ref}`\n" for ref in refs), encoding="utf-8"
                )
                audit = audit_claude_md_file(root)
                self.assertEqual(audit.broken_references, refs)
                candidates = [
                    c for c in audit.improvement_candidates if c.startswith("깨진 path 참조")
                ]
                if expected_suffix is None:
                    self.assertEqual(candidates, [])
                    continue
                self.assertEqual(
                    candidates,
                    ["깨진 path 참조 수정 후보: " + ", ".join(refs[:5]) + expected_suffix],
                )
                self.assertNotIn("외 0개", candidates[0])

    def test_audit_line_count_threshold_and_cli_read_only(self) -> None:
        from harness.context_docs import audit_claude_md_file

        for count in (199, 200, 300):
            with self.subTest(count=count), TemporaryDirectory() as td:
                root = Path(td)
                original = "`docs/missing.md`\n" + "아키텍처 주의 함정\n" * (count - 1)
                (root / "CLAUDE.md").write_text(original, encoding="utf-8")
                audit = audit_claude_md_file(root)
                self.assertEqual(audit.line_count, count)
                self.assertEqual(audit.broken_references, ["docs/missing.md"])
                self.assertEqual("200줄 미만으로 압축 후보" in audit.improvement_candidates, count >= 200)
                proc = subprocess.run(
                    [str(SCRIPT), "--audit", "--repo", str(root)],
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertNotRegex(proc.stdout, r"(?i)score|grade|/100|등급|점수")
                self.assertIn(f"lines: {count}", proc.stdout)
                self.assertIn("docs/missing.md", proc.stdout)
                self.assertEqual((root / "CLAUDE.md").read_text(), original)

    def test_cli_ensure_prints_deterministic_report(self) -> None:
        with TemporaryDirectory() as td:
            root = Path(td)
            proc = subprocess.run(
                [str(SCRIPT), "--ensure", "--repo", str(root)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=10,
            )

            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("## CLAUDE.md seed/migration", proc.stdout)
            self.assertIn("lines:", proc.stdout)
            self.assertTrue((root / "CLAUDE.md").exists())


if __name__ == "__main__":
    sys.exit(unittest.main())
