"""Public impl-task parsing and parallel-wave planning contracts."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from harness.parallel_wave import (
    ImplTask,
    compute_waves,
    normalize_scope_file,
    normalize_scope_text,
    parse_impl_task,
    scope_path_matches,
    scopes_disjoint,
    wave_plan_from_paths,
)


def task(
    slug: str,
    depends_on: tuple[str, ...] | None,
    scope: set[str],
    *,
    ambiguous: bool = False,
    serial: bool = False,
) -> ImplTask:
    return ImplTask(slug, f"{slug}.md", depends_on, frozenset(scope), ambiguous, serial)


def write_task(root: Path, name: str, frontmatter: str, scope: str) -> Path:
    path = root / name
    path.write_text(
        f"---\n{frontmatter}\n---\n\n## Scope\n\n### 수정 허용\n\n{scope}\n"
        "### 수정 금지\n\n-\n",
        encoding="utf-8",
    )
    return path


class ParseContractTests(unittest.TestCase):
    def test_depends_on_three_state_and_comments(self) -> None:
        cases = [
            ("story: 1", None),
            ("depends_on:             # placeholder", None),
            ("depends_on: [<NN-slug>]", None),
            ("depends_on: [] # independent", ()),
            ("depends_on: [01-a, 02-b] # deps", ("01-a", "02-b")),
            ("depends_on:\n  - 01-a # first\n  # note\n  - 02-b", ("01-a", "02-b")),
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, (frontmatter, expected) in enumerate(cases):
                with self.subTest(frontmatter=frontmatter):
                    parsed = parse_impl_task(
                        write_task(root, f"{index:02}-task.md", frontmatter, "- src/a.py")
                    )
                    self.assertEqual(parsed.depends_on, expected)

    def test_scope_paths_and_ambiguity_are_table_driven(self) -> None:
        cases = [
            ("- src/a.py\n- `harness/b.py` # note", {"src/a.py", "harness/b.py"}, False),
            ("> note\n- .github/workflows/ci.yml\n- ./src/a.py", {".github/workflows/ci.yml", "src/a.py"}, False),
            ("- docs/plugin/parallel-policy.md\n- package-lock.json", {"docs/plugin/parallel-policy.md", "package-lock.json"}, False),
            ("- src/a.py\n- 사용자 입력 파서 전반", {"src/a.py"}, True),
            ("핵심 파서 전반\n- src/a.py", {"src/a.py"}, True),
            ("-", set(), True),
            ("- .", set(), True),
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, (scope, paths, ambiguous) in enumerate(cases):
                with self.subTest(scope=scope):
                    parsed = parse_impl_task(
                        write_task(root, f"{index:02}-task.md", "depends_on: []", scope)
                    )
                    self.assertEqual(parsed.scope_paths, frozenset(paths))
                    self.assertEqual(parsed.scope_ambiguous, ambiguous)

    def test_scope_annotations_preserve_only_the_explicit_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in ("qa/ios/", "shared/schemas/app.db/1.json", "src/a__b.py"):
                for suffix in ("", "#설명", "  # note", " (입력/출력)", " (입력/출력, 오류 처리)", " (이슈 #12 대응)",
                               " (v1.2 지원)", " (중복 제외 로직 검증)", " (설명. 버전 1.2 유지)",
                               " (내용 보존 — 삭제/변경 금지)", " (note) # more"):
                    with self.subTest(path=path, suffix=suffix):
                        bullet = f"- `{path}`{suffix}"
                        doc = write_task(root, "01-task.md", "depends_on: []", bullet)
                        task = parse_impl_task(doc)
                        self.assertEqual(task.scope_paths, {path})
                        self.assertFalse(task.scope_ambiguous)
                        self.assertIn(bullet, doc.read_text())

    def test_literal_routing_segments_and_root_files_are_valid_at_launch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for path in ("app/[id]/page.tsx", "app/(group)/page.tsx", "routes/+page.svelte",
                         "routes/$name.tsx"):
                for bullet in (f"- {path}", f"- `{path}` (구현)"):
                    with self.subTest(bullet=bullet):
                        doc = write_task(Path(directory), "01-task.md", "depends_on: []", bullet)
                        self.assertEqual(parse_impl_task(doc, check_scope=True).scope_paths, {path})

    def test_annotation_on_a_single_file_and_root_deletion_are_stable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for note in ("중복 호출 금지", "입력/출력, 오류 처리", "Python 3.11에서 실행"):
                doc = write_task(root, "01-task.md", "depends_on: []", f"- qa/a.py ({note})")
                self.assertEqual(parse_impl_task(doc, check_scope=True).scope_paths, {"qa/a.py"})
            for name in ("Dockerfile", "gradlew"):
                for spelling in (name, f"`{name}`", f"./{name}"):
                    target = root / name
                    target.touch()
                    doc = write_task(root, "01-task.md", "depends_on: []", f"- {spelling} (삭제)")
                    before = parse_impl_task(doc)
                    target.unlink()
                    after = parse_impl_task(doc)
                    self.assertEqual(before, after)
                    if spelling != name:
                        self.assertEqual(parse_impl_task(doc, check_scope=True).scope_paths, {name})

    def test_explicit_comment_disambiguates_slash_text_without_guessing_acronyms(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for text in ("I/O 처리", "GET/POST 처리", "QA/README 수정 금지"):
                doc = write_task(Path(folder), "01-task.md", "depends_on: []", f"- qa/a.py ({text})")
                with self.assertRaisesRegex(ValueError, "#"):
                    parse_impl_task(doc, check_scope=True)
                self.assertEqual(normalize_scope_text(doc.read_text())[1], [])
                doc = write_task(Path(folder), "01-task.md", "depends_on: []", f"- qa/a.py # {text}")
                self.assertEqual(parse_impl_task(doc, check_scope=True).scope_paths, {"qa/a.py"})

    def test_root_glob_survives_normalization_and_launch(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for pattern in ("*.py", "**/*.kt"):
                for suffix in ("", " (변경)"):
                    doc = write_task(Path(folder), "01-task.md", "depends_on: []", f"- ./{pattern}{suffix}")
                    self.assertEqual(parse_impl_task(doc, check_scope=True).scope_paths, {pattern})
                    normalize_scope_file(doc)
                    self.assertEqual(parse_impl_task(doc, check_scope=True).scope_paths, {pattern})

    def test_standalone_comment_keeps_following_paths_in_scope_and_conflict_checks(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            doc = write_task(Path(folder), "01-task.md", "depends_on: []",
                             "- src/a/\n# 사유: 공통 기반\n- qa/ios/ (검증)")
            for normalized in (False, True):
                if normalized:
                    normalize_scope_file(doc)
                task = parse_impl_task(doc, check_scope=True)
                self.assertEqual(task.scope_paths, {"src/a/", "qa/ios/"})
                self.assertFalse(scopes_disjoint(task.scope_paths, {"qa/ios/test.swift"}))
                self.assertIn("# 사유: 공통 기반", doc.read_text())
            doc.write_text("### 수정 허용\n- src/a/\n# 주석\n- qa/b/ qa/c/\n")
            with self.assertRaisesRegex(ValueError, "01-task.md:4"):
                parse_impl_task(doc, check_scope=True)

    def test_unmarked_words_need_file_evidence_before_parallel_or_worker_start(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for word in ("미정", "없음", "TBD", "pending"):
                with self.subTest(word=word):
                    doc = write_task(root, "01-task.md", "depends_on: []", f"- {word}")
                    self.assertTrue(parse_impl_task(doc).scope_ambiguous)
                    with self.assertRaisesRegex(ValueError, "01-task.md:"):
                        parse_impl_task(doc, check_scope=True)
            for bullet in ("- `buildfile` (신규)", "- ./buildfile", "- `buildfile`\n---"):
                doc = write_task(root, "01-task.md", "depends_on: []", bullet)
                self.assertEqual(parse_impl_task(doc, check_scope=True).scope_paths, {"buildfile"})
                normalize_scope_file(doc)
                self.assertEqual(parse_impl_task(doc, check_scope=True).scope_paths, {"buildfile"})

    def test_invalid_or_duplicate_lists_identify_the_document_and_line(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            doc = Path(folder) / "plan.md"
            for lines, number in (("## 수정 허용\n- src/a.py src/b.py", 2),
                                  ("### 수정 허용\n- qa/\n### 수정 허용\n- bad path", 3),
                                  ("### 수정 허용\n\n### 다음", 1)):
                doc.write_text(lines)
                with self.subTest(lines=lines):
                    with self.assertRaisesRegex(ValueError, f"plan.md:{number} "):
                        parse_impl_task(doc, check_scope=True)

    def test_conflicting_or_partial_paths_stay_unresolved(self) -> None:
        for line in (
            "- src/a.py (src/b.py)", "- src/a.py (또는 `src/b.py`)",
            "- src/a.py src/b.py", "- src/a.py (설명) src/b.py",
            "- 자료/ (자료/내부/원본 수정 금지)", "- 자료/ (자료/내부 수정 금지)",
            "- QA/ (QA/README 수정 금지)", "- QA/a.py (QA/README 함께 수정)",
            "- qa/ (생성 파일 제외)",
            "- qa/a.py (또는 QA/README)", "- qa/a.py (QA/README)",
            "- qa/build.py (또는 qa/tools/gradlew)", "- qa/build.py (또는 qa/gradlew)",
            "- qa/ (배포/ 제외)", "- qa/ (Dockerfile 제외)", "- qa/ (except cache)",
            "- qa/ (`snapshot.001` 제외)", "- qa/ (snapshot.001 제외)",
            "- .//src/", "- src/a.py (.env)", "- `src/a`, `src/b` (설명)",
            "- src/a.py (미완성", "- src/a.py(설명)", "- src/a.py (../other/)",
        ):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as directory:
                doc = write_task(Path(directory), "01-task.md", "depends_on: []", line)
                self.assertTrue(parse_impl_task(doc).scope_ambiguous)
                self.assertEqual(normalize_scope_text(doc.read_text())[1], [])

    def test_explicit_and_inherent_high_risk_force_serial(self) -> None:
        scopes = (
            "- migrations/001.py",
            "- alembic/versions/001.py",
            "- config/.env.local",
            "- app/secrets/key.json",
            "- src/credentials.py",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            explicit = parse_impl_task(
                write_task(root, "00-explicit.md", "depends_on: []\nparallel: serial", "- src/a.py")
            )
            self.assertTrue(explicit.force_serial)
            for index, scope in enumerate(scopes, start=1):
                self.assertTrue(
                    parse_impl_task(
                        write_task(root, f"{index:02}-risk.md", "depends_on: []", scope)
                    ).force_serial
                )
            self.assertFalse(
                parse_impl_task(
                    write_task(root, "99-safe.md", "depends_on: []\nrisk: high", "- src/env_utils.py")
                ).force_serial
            )

    def test_scope_normalization_is_narrow_and_convergent(self) -> None:
        text = (
            "## Scope\n\n### 수정 허용\n\n"
            "- **API**: src/api.py\n- `src/model.py` (domain model)\n"
            "- src/a.py src/b.py\n"
        )
        normalized, changes = normalize_scope_text(text)
        self.assertIn("- src/api.py", normalized)
        self.assertIn("- src/model.py", normalized)
        self.assertIn("- src/a.py src/b.py", normalized)
        self.assertEqual(len(changes), 2)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = write_task(
                root,
                "01-task.md",
                "depends_on: []",
                "- **API**: src/api.py\n- src/model.py (domain)",
            )
            self.assertTrue(parse_impl_task(path).scope_ambiguous)
            receipt = normalize_scope_file(path)
            self.assertTrue(receipt["changed"])
            self.assertFalse(receipt["unresolved"])


class ScopeCollisionTests(unittest.TestCase):
    def test_scope_collision_matrix(self) -> None:
        cases = [
            ({"a.py"}, {"b.py"}, True),
            ({"custom/[id]/page.tsx"}, {"custom/i/page.tsx"}, True),
            ({"custom/*/page.tsx"}, {"custom/[id]/"}, False),
            ({"custom/[id]/"}, {"custom/*/page.tsx"}, False),
            ({"custom/[id]/"}, {"custom/i/*.tsx"}, True),
            ({"a.py"}, {"a.py"}, False),
            ({"src/"}, {"src/a.py"}, False),
            ({"src/a/"}, {"src/b/"}, True),
            ({"src/*.py"}, {"src/a.py"}, False),
            ({"src/*.py"}, {"src/sub/a.py"}, True),
            ({"src/*.py"}, {"src/a*"}, False),
            ({"src/**/*.py"}, {"src/a.py"}, False),
        ]
        for left, right, expected in cases:
            with self.subTest(left=left, right=right):
                self.assertEqual(scopes_disjoint(left, right), expected)

    def test_glob_matching_is_segment_aware(self) -> None:
        cases = [
            ("src/a.py", "src/[ab].py", True),
            ("src/c.py", "src/[ab].py", False),
            ("src/sub/a.py", "src/*.py", False),
            ("src/a.py", "src/**/*.py", True),
            ("src/x/y/a.py", "src/**/*.py", True),
            ("src/[x.py", "src/[x.py", True),
        ]
        for path, pattern, expected in cases:
            self.assertEqual(scope_path_matches(path, pattern), expected)


class WavePlanContractTests(unittest.TestCase):
    def test_parallel_dependency_overlap_and_cap_scenarios(self) -> None:
        scenarios = [
            (
                [task("01-a", (), {"a.py"}), task("02-b", (), {"b.py"})],
                2,
                [("parallel", ("01-a", "02-b"))],
            ),
            (
                [task("01-a", (), {"same.py"}), task("02-b", (), {"same.py"})],
                2,
                [("serial", ("01-a",)), ("serial", ("02-b",))],
            ),
            (
                [task("01-a", (), {"a.py"}), task("02-b", ("01-a",), {"b.py"})],
                2,
                [("serial", ("01-a",)), ("serial", ("02-b",))],
            ),
            (
                [
                    task("01-a", (), {"a.py"}),
                    task("02-b", (), {"b.py"}),
                    task("03-c", (), {"c.py"}),
                ],
                2,
                [("parallel", ("01-a", "02-b")), ("serial", ("03-c",))],
            ),
        ]
        for tasks, cap, expected in scenarios:
            plan = compute_waves(tasks, max_parallel_workers=cap)
            actual = [(step.mode, tuple(t.slug for t in step.tasks)) for step in plan.steps]
            self.assertEqual(actual, expected)

    def test_serial_causes_and_public_diagnostics(self) -> None:
        tasks = [
            task("01-unknown", None, {"a.py"}),
            task("02-format", (), set(), ambiguous=True),
            task("03-forced", (), {"c.py"}, serial=True),
            task("04-high", (), {"d.py"}),
        ]
        plan = compute_waves(tasks, high_risk_slugs={"04-high"})
        payload = plan.to_dict()
        causes = {row["slug"]: row["cause"] for row in payload["serial_demotions"]}
        self.assertEqual(
            causes,
            {
                "01-unknown": "unknown_deps",
                "02-format": "scope_unnormalized",
                "03-forced": "forced",
                "04-high": "high_risk",
            },
        )
        self.assertEqual(payload["format_unnormalized_slugs"], ["02-format"])

    def test_blocked_intervening_task_is_an_order_barrier(self) -> None:
        tasks = [
            task("01-a", (), {"a.py"}),
            task("02-blocked", ("01-a",), {"b.py"}),
            task("03-c", (), {"c.py"}),
        ]
        plan = compute_waves(tasks)
        order = [t.slug for step in plan.steps for t in step.tasks]
        self.assertEqual(order, ["01-a", "02-blocked", "03-c"])
        self.assertEqual([t.slug for t in plan.steps[0].tasks], ["01-a"])

    def test_cycle_falls_back_to_deterministic_serial_order(self) -> None:
        plan = compute_waves(
            [task("01-a", ("02-b",), {"a.py"}), task("02-b", ("01-a",), {"b.py"})]
        )
        self.assertEqual([step.cause for step in plan.steps], ["dep_unresolved", "no_disjoint_pair"])
        self.assertEqual([step.tasks[0].slug for step in plan.steps], ["01-a", "02-b"])

    def test_directory_glob_and_explicit_paths_share_one_plan(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = write_task(root, "01-a.md", "depends_on: []", "- src/a.py")
            second = write_task(root, "02-b.md", "depends_on: []", "- src/b.py")
            for paths in (
                [str(root)],
                [str(root / "*.md")],
                [str(second), str(first), str(first)],
            ):
                with self.subTest(paths=paths):
                    plan = wave_plan_from_paths(paths)
                    self.assertTrue(plan.has_parallel)
                    self.assertEqual(
                        [task.slug for task in plan.steps[0].tasks], ["01-a", "02-b"]
                    )


if __name__ == "__main__":
    unittest.main()
