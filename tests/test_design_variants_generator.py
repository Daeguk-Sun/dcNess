"""Project-agnostic design-variants generator contract tests (#1207)."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts" / "design"
TEMPLATE = ROOT / "templates" / "design-variants"


def _screen(
    screen_id: str,
    variants: list[tuple[str, str]],
    *,
    representative: str | None = None,
) -> str:
    blocks = []
    for variant, axes in variants:
        marker = (
            ' data-journey-representative="true"'
            if variant == representative
            else ""
        )
        blocks.append(
            f'<section data-variant="{variant}" '
            f'data-variant-values="{axes}"{marker} '
            f'data-node-id="{screen_id}.{variant}">{variant}</section>'
        )
    blocks_html = "\n".join(blocks)
    return textwrap.dedent(
        f"""\
        <!doctype html>
        <html lang="ko">
        <head><meta charset="utf-8"><title>{screen_id}</title></head>
        <body>
          {blocks_html}
          <script defer src="../_lib/only-variant.js"></script>
          <script defer src="../_lib/report-size.js"></script>
          <script defer src="../_lib/show-ids.js"></script>
        </body>
        </html>
        """
    )


def _ux_flow(*, include_journeys: bool = True, ambiguous: bool = False) -> str:
    duplicate = "  Home --> Review: 보조 경로\n" if ambiguous else ""
    journey_contract = ""
    if include_journeys:
        journey_contract = textwrap.dedent(
            """\
            ```json dcness-journey-contract
            {
              "unit": "user-goal",
              "journeyHeadingPattern": "^Goal (?<id>[a-z0-9-]+)$",
              "nameSource": {
                "kind": "table",
                "path": "ux-flow.md",
                "section": "여정 카탈로그",
                "idColumn": "여정 ID",
                "nameColumn": "이름"
              }
            }
            ```

            ### 여정 카탈로그

            | 여정 ID | 이름 |
            |---|---|
            | review-notice | 알림 확인 |
            | missing-screen | 설정 진입 |

            ### 여정 경로

            #### Goal review-notice

            - Home --> Review
            - Review --> Detail

            #### Goal missing-screen

            - Home --> Settings
            - Settings --> Detail
            """
        )
    return textwrap.dedent(
        f"""\
        # UX flow

        ## 화면 인벤토리

        | 화면 ID | 화면명 | 역할 | 확정 목업 경로 |
        |---|---|---|---|
        | S01 | 홈 | 알림 목록 | `docs/design-variants/screens/home.html` |
        | S02 | 검토 | 알림 검토 | `docs/design-variants/screens/review.html` |
        | S03 | 상세 | 알림 상세 | `docs/design-variants/screens/detail.html` |
        | S04 | 설정 | 사용자 설정 | `docs/design-variants/screens/settings.html` |

        ## 화면 흐름

        ```mermaid
        stateDiagram-v2
          state "홈 (S01)" as Home
          state "검토 (S02)" as Review
          state "상세 (S03)" as Detail
          state "설정 (S04)" as Settings
          Home --> Review: 알림 선택
        {duplicate}  Review --> Detail: 검토 완료
          Home --> Settings: 설정 열기
          Settings --> Detail: 설정 완료
        ```

        {journey_contract}
        """
    )


def _second_ux_flow() -> str:
    return textwrap.dedent(
        """\
        # Second UX flow

        ## 화면 인벤토리

        | 화면 ID | 화면명 | 역할 | 확정 목업 경로 |
        |---|---|---|---|
        | S01 | 홈 | 알림 목록 | `docs/design-variants/screens/home.html` |
        | S02 | 검토 | 알림 검토 | `docs/design-variants/screens/review.html` |
        | S03 | 상세 | 알림 상세 | `docs/design-variants/screens/detail.html` |

        ## 화면 흐름

        ```mermaid
        stateDiagram-v2
          state "홈 (S01)" as Home
          state "검토 (S02)" as Review
          state "상세 (S03)" as Detail
          Home --> Review: 두 번째 진입
          Review --> Detail: 두 번째 완료
        ```

        ```json dcness-journey-contract
        {
          "unit": "user-goal",
          "journeyHeadingPattern": "^Goal (?<id>[a-z0-9-]+)$",
          "nameSource": {
            "kind": "table",
            "path": "ux-flow.md",
            "section": "여정 카탈로그",
            "idColumn": "여정 ID",
            "nameColumn": "이름"
          }
        }
        ```

        ### 여정 카탈로그

        | 여정 ID | 이름 |
        |---|---|
        | second-goal | 두 번째 목표 |

        ### 여정 경로

        #### Goal second-goal

        - Home --> Review
        - Review --> Detail
        """
    )


def _delta_ux_flow() -> str:
    return textwrap.dedent(
        """\
        # Delta UX flow

        ## 이번 epic 이 건드리는 화면

        상세 화면의 문구만 바꾼다. 화면 흐름은 첫 epic 문서와 같다.
        """
    )


class DesignVariantsGeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name)
        self.design = self.project / "docs" / "design-variants"
        shutil.copytree(TEMPLATE, self.design)
        (self.project / "CLAUDE.md").write_text("# Project\n", encoding="utf-8")
        (self.project / "docs" / "index.md").write_text(
            "# Documentation\n", encoding="utf-8"
        )
        epic = self.project / "docs" / "epics" / "epic-ui"
        epic.mkdir(parents=True)
        self.ux_flow = epic / "ux-flow.md"
        self.ux_flow.write_text(_ux_flow(), encoding="utf-8")
        screens = self.design / "screens"
        screens.mkdir()
        (screens / "home.html").write_text(
            _screen(
                "home",
                [
                    ("mobile-loading", "breakpoint=mobile;state=loading"),
                    ("desktop-loading", "breakpoint=desktop;state=loading"),
                    ("mobile-ready", "breakpoint=mobile;state=ready"),
                    ("desktop-ready", "breakpoint=desktop;state=ready"),
                ],
                representative="mobile-ready",
            ),
            encoding="utf-8",
        )
        for screen_id in ("review", "detail"):
            (screens / f"{screen_id}.html").write_text(
                _screen(screen_id, [("default", "state=default")]),
                encoding="utf-8",
            )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, name: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [
                "node",
                str(SCRIPTS / name),
                "--project-root",
                str(self.project),
                "--ux-flow",
                str(self.ux_flow.relative_to(self.project)),
                *args,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        if check and result.returncode != 0:
            self.fail(f"{name} failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")
        return result

    def _run_no_flow(
        self, name: str, *args: str, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [
                "node",
                str(SCRIPTS / name),
                "--project-root",
                str(self.project),
                *args,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        if check and result.returncode != 0:
            self.fail(
                f"{name} failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
            )
        return result

    def _generate_all(self) -> None:
        self._run("build-journey-boards.mjs")
        self._run("build-screen-states.mjs")
        self._run("build-design-index.mjs")
        self._run("build-prototype.mjs")

    def _add_gotos(self, screen_id: str, *targets: str) -> None:
        path = self.design / "screens" / f"{screen_id}.html"
        buttons = "".join(
            f'<button data-goto="{target}">{target}</button>' for target in targets
        )
        html = path.read_text(encoding="utf-8")
        path.write_text(html.replace("<script", buttons + "\n  <script", 1), encoding="utf-8")

    def _prototype_data(self) -> dict:
        text = (self.design / "prototype.html").read_text(encoding="utf-8")
        start = text.index('<script type="application/json" id="dcness-prototype-data">')
        body = text[start:].split(">", 1)[1].split("</script>", 1)[0]
        return json.loads(body)

    def test_generic_journey_contract_generates_boards_without_story_convention(self) -> None:
        self._generate_all()

        board = self.design / "boards" / "journey-review-notice.html"
        self.assertTrue(board.is_file())
        text = board.read_text(encoding="utf-8")
        self.assertIn("알림 확인", text)
        self.assertIn("home", text)
        self.assertIn("review", text)
        self.assertIn("detail", text)
        self.assertIn("screens/home.html#only=mobile-ready", text)
        self.assertNotIn("Story", text)
        for hand_value in ("data-pos=", "data-bend=", "data-gap-", "data-w=", "data-h="):
            self.assertNotIn(hand_value, text)
        self.assertFalse((self.design / "boards" / "journey-missing-screen.html").exists())

        readme = (self.design / "README.md").read_text(encoding="utf-8")
        self.assertIn("알림 확인", readme)
        self.assertIn("home → review → detail", readme)
        self.assertIn("설정 진입", readme)
        self.assertIn("확정본 없는 화면", readme)
        self.assertIn("진본과 파생 규칙", readme)
        self.assertIn("drafts/", readme)

    def test_heading_name_source_uses_declared_pattern(self) -> None:
        flow = _ux_flow().replace(
            '''"kind": "table",
                "path": "ux-flow.md",
                "section": "여정 카탈로그",
                "idColumn": "여정 ID",
                "nameColumn": "이름"''',
            '''"kind": "heading",
                "path": "ux-flow.md",
                "headingPattern": "^Journey (?<id>[a-z0-9-]+): (?<name>.+)$"''',
        ).replace(
            """### 여정 카탈로그

            | 여정 ID | 이름 |
            |---|---|
            | review-notice | 알림 확인 |
            | missing-screen | 설정 진입 |""",
            """### 여정 카탈로그

            #### Journey review-notice: 알림 확인

            #### Journey missing-screen: 설정 진입""",
        )
        self.ux_flow.write_text(flow, encoding="utf-8")

        self._generate_all()

        self.assertTrue(
            (self.design / "boards" / "journey-review-notice.html").is_file()
        )
        self.assertIn(
            "알림 확인",
            (self.design / "README.md").read_text(encoding="utf-8"),
        )

    def test_journey_node_order_follows_last_occurrence(self) -> None:
        flow = _ux_flow().replace(
            "Review --> Detail: 검토 완료",
            "Review --> Home: 다시 보기\n          Home --> Detail: 바로 완료",
            1,
        ).replace(
            "- Review --> Detail",
            "- Review --> Home\n- Home --> Detail",
        )
        self.ux_flow.write_text(flow, encoding="utf-8")

        self._run("build-journey-boards.mjs")

        board = (
            self.design / "boards" / "journey-review-notice.html"
        ).read_text(encoding="utf-8")
        self.assertLess(
            board.index('data-node-id="review"'),
            board.index('data-node-id="home"'),
        )
        self.assertLess(
            board.index('data-node-id="home"'),
            board.index('data-node-id="detail"'),
        )

    def test_journey_card_summary_follows_declared_travel_order(self) -> None:
        flow = _ux_flow().replace(
            "Review --> Detail: 검토 완료",
            "Review --> Detail: 검토 완료\n          Review --> Home: 다시 보기",
            1,
        ).replace(
            "- Home --> Review\n- Review --> Detail",
            "- Home --> Review\n- Review --> Home",
        )
        self.ux_flow.write_text(flow, encoding="utf-8")

        self._generate_all()

        index = (self.design / "index.html").read_text(encoding="utf-8")
        self.assertIn("<p>home → review → home</p>", index)
        readme = (self.design / "README.md").read_text(encoding="utf-8")
        self.assertIn("| home → review → home |", readme)
        board = (
            self.design / "boards" / "journey-review-notice.html"
        ).read_text(encoding="utf-8")
        self.assertLess(
            board.index('data-node-id="review"'),
            board.index('data-node-id="home"'),
        )

    def test_omitted_journeys_render_one_row_each_with_missing_screens(self) -> None:
        flow = _ux_flow().replace(
            "| missing-screen | 설정 진입 |",
            "| missing-screen | 설정 진입 |\n| settings-only | 설정만 보기 |",
        ).replace(
            "- Settings --> Detail\n",
            "- Settings --> Detail\n\n#### Goal settings-only\n\n- Home --> Settings\n",
        )
        self.ux_flow.write_text(flow, encoding="utf-8")

        self._generate_all()

        index = (self.design / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('<p class="note">보드를 만들지 않은 여정 —', index)
        self.assertIn("<details", index)
        self.assertIn("보드를 만들지 않은 여정 2개", index)
        rows = [
            row for row in index.split("<tr>")[1:]
            if "docs/epics/epic-ui/ux-flow.md" in row
        ]
        self.assertEqual(len(rows), 2)
        for name, row in zip(("설정 진입", "설정만 보기"), rows):
            self.assertIn(name, row)
            self.assertIn("S04", row)
            self.assertIn("2개 이상 필요", row)
        readme = (self.design / "README.md").read_text(encoding="utf-8")
        self.assertIn(
            "| `docs/epics/epic-ui/ux-flow.md` | 설정 진입 |", readme
        )
        self.assertIn("| S04 |", readme)

    def test_screen_states_uses_row_and_column_axes_without_copying_screens(self) -> None:
        self._run("build-screen-states.mjs")

        board = (self.design / "boards" / "screen-states.html").read_text(
            encoding="utf-8"
        )
        self.assertIn('data-column-axis="breakpoint"', board)
        self.assertIn('data-row-axis="state"', board)
        self.assertIn('data-screen-src="../screens/home.html"', board)
        self.assertIn('data-variant-id="mobile-loading"', board)
        self.assertIn("#only=mobile-loading", board)
        self.assertIn("#only=desktop-ready", board)
        self.assertEqual(len(list((self.design / "screens").glob("*.html"))), 3)
        self.assertNotIn("data-pos=", board)
        self.assertNotIn("data-w=", board)
        self.assertNotIn("data-h=", board)

    def test_multiple_epics_generate_and_check_one_project_wide_board_set(self) -> None:
        second = self.project / "docs" / "epics" / "epic-two" / "ux-flow.md"
        second.parent.mkdir(parents=True)
        second.write_text(_second_ux_flow(), encoding="utf-8")
        self.assertFalse((self.design / "README.md").exists())

        for generator in (
            "build-journey-boards.mjs",
            "build-screen-states.mjs",
            "build-design-index.mjs",
        ):
            self._run_no_flow(generator)
        for generator in (
            "build-journey-boards.mjs",
            "build-screen-states.mjs",
            "build-design-index.mjs",
        ):
            self._run_no_flow(generator, "--check")

        first_board = self.design / "boards" / "journey-review-notice.html"
        second_board = self.design / "boards" / "journey-second-goal.html"
        self.assertTrue(first_board.is_file())
        self.assertTrue(second_board.is_file())
        readme = (self.design / "README.md").read_text(encoding="utf-8")
        self.assertIn("epic-ui/ux-flow.md", readme)
        self.assertIn("epic-two/ux-flow.md", readme)
        self.assertIn("알림 확인", readme)
        self.assertIn("두 번째 목표", readme)

        self._run("build-journey-boards.mjs")
        self.assertTrue(first_board.is_file())
        self.assertTrue(second_board.is_file())

    def test_flowless_ux_flow_is_skipped_and_reported_without_failing(self) -> None:
        delta = self.project / "docs" / "epics" / "epic-two" / "ux-flow.md"
        delta.parent.mkdir(parents=True)
        delta.write_text(_delta_ux_flow(), encoding="utf-8")

        for generator in (
            "build-journey-boards.mjs",
            "build-screen-states.mjs",
            "build-design-index.mjs",
        ):
            with self.subTest(generator=generator):
                result = self._run_no_flow(generator, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("docs/epics/epic-two/ux-flow.md", result.stdout + result.stderr)
                self.assertNotIn(
                    "SKIP — 흐름도가 없어 건너뜀: docs/epics/epic-ui/ux-flow.md",
                    result.stdout + result.stderr,
                )
                self._run_no_flow(generator, "--check")

        self.assertTrue((self.design / "boards" / "journey-review-notice.html").is_file())
        self.assertTrue((self.design / "boards" / "screen-states.html").is_file())
        self.assertTrue((self.design / "index.html").is_file())

    def test_state_diagram_under_another_heading_is_read_as_the_flow(self) -> None:
        other_heading = _ux_flow().replace("## 화면 흐름", "## 내비게이션 플로우")
        sequence_first = (
            "```mermaid\nsequenceDiagram\n  User->>App: 열기\n```\n\n"
        )
        cases = {
            "plain": other_heading,
            "comment-before-diagram": other_heading.replace(
                "stateDiagram-v2", "%% 화면 전이 개요\nstateDiagram-v2"
            ),
            "config-before-diagram": other_heading.replace(
                "stateDiagram-v2", "---\ntitle: 개요\n---\nstateDiagram-v2"
            ),
            "other-diagram-first": other_heading.replace(
                "## 내비게이션 플로우", sequence_first + "## 내비게이션 플로우"
            ),
        }
        board = self.design / "boards" / "journey-review-notice.html"
        for name, markdown in cases.items():
            with self.subTest(case=name):
                self.ux_flow.write_text(markdown, encoding="utf-8")
                board.unlink(missing_ok=True)

                result = self._run("build-journey-boards.mjs")

                self.assertNotIn("SKIP", result.stderr)
                self.assertTrue(board.is_file())

    def test_project_without_any_flow_diagram_generates_screen_only_boards(self) -> None:
        self.ux_flow.write_text(_delta_ux_flow(), encoding="utf-8")

        for generator in (
            "build-journey-boards.mjs",
            "build-screen-states.mjs",
            "build-design-index.mjs",
        ):
            with self.subTest(generator=generator):
                result = self._run_no_flow(generator, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("docs/epics/epic-ui/ux-flow.md", result.stderr)

        self.assertTrue((self.design / "boards" / "screen-states.html").is_file())
        self.assertTrue((self.design / "index.html").is_file())
        self.assertEqual(list((self.design / "boards").glob("journey-*.html")), [])

    def test_shared_screen_metadata_difference_uses_first_flow_and_reports_each_value(self) -> None:
        second = self.project / "docs" / "epics" / "epic-two" / "ux-flow.md"
        second.parent.mkdir(parents=True)
        second.write_text(
            _second_ux_flow()
            .replace(
                "| S01 | 홈 | 알림 목록 |",
                "| S13 | 화면3 | 다른 역할 |",
            )
            .replace('state "홈 (S01)" as Home', 'state "화면3 (S13)" as Home'),
            encoding="utf-8",
        )

        for generator in (
            "build-journey-boards.mjs",
            "build-screen-states.mjs",
            "build-design-index.mjs",
        ):
            with self.subTest(generator=generator):
                result = self._run_no_flow(generator, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("화면 설명이 문서마다 다릅니다: home", result.stderr)
                self.assertIn("docs/epics/epic-ui/ux-flow.md", result.stderr)
                self.assertIn("S01 | 홈 | 알림 목록", result.stderr)
                self.assertIn("docs/epics/epic-two/ux-flow.md", result.stderr)
                self.assertIn("S13 | 화면3 | 다른 역할", result.stderr)

        board = (self.design / "boards" / "screen-states.html").read_text(encoding="utf-8")
        # 경로순 첫 문서는 epic-two 다 (epic-two < epic-ui).
        self.assertIn("S13 화면3", board)
        self.assertNotIn("S01 홈", board)

    def test_duplicate_journey_ids_are_scoped_and_scope_collision_fails(self) -> None:
        second_flow = _second_ux_flow().replace("second-goal", "review-notice")
        second = self.project / "docs" / "epics" / "epic-two" / "ux-flow.md"
        second.parent.mkdir(parents=True)
        second.write_text(second_flow, encoding="utf-8")

        self._run_no_flow("build-journey-boards.mjs")
        self._run_no_flow("build-screen-states.mjs")
        self._run_no_flow("build-design-index.mjs")

        boards = self.design / "boards"
        self.assertTrue(
            (boards / "journey-epic-ui-review-notice.html").is_file()
        )
        self.assertTrue(
            (boards / "journey-epic-two-review-notice.html").is_file()
        )
        self.assertFalse((boards / "journey-review-notice.html").exists())
        readme = (self.design / "README.md").read_text(encoding="utf-8")
        self.assertIn("journey-epic-ui-review-notice.html", readme)
        self.assertIn("journey-epic-two-review-notice.html", readme)

        colliding = self.project / "docs" / "epics" / "epic.two" / "ux-flow.md"
        colliding.parent.mkdir(parents=True)
        colliding.write_text(second_flow, encoding="utf-8")
        result = self._run_no_flow("build-journey-boards.mjs", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("여러 ux-flow의 여정 보드 파일명이 충돌합니다", result.stderr)

    def test_missing_journey_representative_falls_back_and_duplicate_fails(
        self,
    ) -> None:
        home = self.design / "screens" / "home.html"
        original = home.read_text(encoding="utf-8")
        home.write_text(
            original.replace(' data-journey-representative="true"', ""),
            encoding="utf-8",
        )

        missing = self._run("build-journey-boards.mjs", check=False)

        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.assertIn("home.html", missing.stderr)
        self.assertIn("data-journey-representative", missing.stderr)
        self.assertIn("mobile-loading", missing.stderr)
        board = (self.design / "boards" / "journey-review-notice.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("home.html#only=mobile-loading", board)

        home.write_text(
            original.replace(
                'data-variant="desktop-ready"',
                (
                    'data-variant="desktop-ready" '
                    'data-journey-representative="true"'
                ),
            ),
            encoding="utf-8",
        )
        duplicate = self._run("build-journey-boards.mjs", check=False)
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn("data-journey-representative", duplicate.stderr)
        self.assertIn("중복", duplicate.stderr)

    def test_labels_keep_project_text_and_canvas_measures_rendered_width(self) -> None:
        self.ux_flow.write_text(
            _ux_flow().replace("알림 선택", "AC-12 (중요) 알림 선택"),
            encoding="utf-8",
        )

        self._run("build-journey-boards.mjs")

        board = (
            self.design / "boards" / "journey-review-notice.html"
        ).read_text(encoding="utf-8")
        self.assertIn('data-label="AC-12 (중요) 알림 선택"', board)
        engine = (TEMPLATE / "_lib" / "canvas.js").read_text(encoding="utf-8")
        self.assertIn("labelTextWidth(spec.label)", engine)
        self.assertNotIn("spec.label.length * 7.5", engine)

    def test_screen_variant_inventory_is_runtime_reported_for_stale_board_recovery(
        self,
    ) -> None:
        self._run("build-screen-states.mjs")
        board_path = self.design / "boards" / "screen-states.html"
        board_before = board_path.read_text(encoding="utf-8")
        home = self.design / "screens" / "home.html"
        home.write_text(
            home.read_text(encoding="utf-8").replace(
                "</body>",
                (
                    '<section data-variant="tablet-ready" '
                    'data-variant-values="breakpoint=tablet;state=ready">'
                    "tablet</section></body>"
                ),
            ),
            encoding="utf-8",
        )

        self.assertEqual(board_path.read_text(encoding="utf-8"), board_before)
        report = (
            TEMPLATE / "_lib" / "report-size.js"
        ).read_text(encoding="utf-8")
        engine = (TEMPLATE / "_lib" / "canvas.js").read_text(encoding="utf-8")
        self.assertIn("variants: variants()", report)
        self.assertIn("dcness-request-frame-size", report)
        self.assertIn("syncVariantFrames(node, data.variants)", engine)
        self.assertIn("node.dataset.screenSrc", engine)
        self.assertIn("seedFrameSize(node, iframe)", engine)
        self.assertIn("measureSameOriginFrame(frame)", engine)
        self.assertIn("frame-size-warning", engine)
        self.assertIn("grid.moveBefore(frame, null)", engine)
        self.assertNotIn("frame.style.order", engine)
        self.assertNotIn("frame.clientWidth || 1", engine)
        self.assertNotIn(
            "querySelectorAll(':scope > .variant-grid, :scope > .variant-facet')",
            engine,
        )
        self.assertIn("new MutationObserver(records =>", engine)

    def test_check_detects_source_drift_and_stale_journey_board(self) -> None:
        self._generate_all()
        self.ux_flow.write_text(
            self.ux_flow.read_text(encoding="utf-8").replace(
                "- Review --> Detail", "- Review --> Detail (검토 완료)"
            ),
            encoding="utf-8",
        )

        stale = self._run("build-journey-boards.mjs", "--check", check=False)
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn("DRIFT", stale.stderr)

        self._run("build-journey-boards.mjs")
        self._run("build-journey-boards.mjs", "--check")
        extra = self.design / "boards" / "journey-obsolete.html"
        extra.write_text("stale", encoding="utf-8")
        stale_board = self._run("build-journey-boards.mjs", "--check", check=False)
        self.assertNotEqual(stale_board.returncode, 0)
        self.assertIn("journey-obsolete.html", stale_board.stderr)

    def test_no_journey_declaration_removes_journey_boards_and_cards(self) -> None:
        self._generate_all()
        self.ux_flow.write_text(_ux_flow(include_journeys=False), encoding="utf-8")

        self._generate_all()

        self.assertEqual(list((self.design / "boards").glob("journey-*.html")), [])
        index = (self.design / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('class="journey-card"', index)
        readme = (self.design / "README.md").read_text(encoding="utf-8")
        self.assertIn("선언된 여정 없음", readme)

    def test_ambiguous_journey_step_lists_candidates_and_fails(self) -> None:
        self.ux_flow.write_text(_ux_flow(ambiguous=True), encoding="utf-8")

        result = self._run("build-journey-boards.mjs", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("후보", result.stderr)
        self.assertIn("알림 선택", result.stderr)
        self.assertIn("보조 경로", result.stderr)

    def test_missing_variant_marker_and_promoted_draft_metadata_fail_check(self) -> None:
        bad = self.design / "screens" / "bad.html"
        bad.write_text(
            (
                '<html><body>'
                '<section data-variant="default" data-variant-values="state=default">'
                "ok</section>"
                '<section data-variant-values="state=error" data-node-id="bad.root">'
                "draft 2</section>"
                "</body></html>"
            ),
            encoding="utf-8",
        )
        (self.design / "drafts" / "bad-draft1.html").write_text(
            _screen("bad", [("default", "state=default")]),
            encoding="utf-8",
        )

        result = self._run("build-screen-states.mjs", "--check", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("data-variant가 없습니다", result.stderr)
        self.assertIn("draft", result.stderr)

    def test_empty_variant_id_fails_check(self) -> None:
        bad = self.design / "screens" / "empty-variant.html"
        bad.write_text(
            (
                '<html><body><section data-variant="" '
                'data-variant-values="state=default">bad</section></body></html>'
            ),
            encoding="utf-8",
        )

        result = self._run("build-screen-states.mjs", "--check", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("비어 있을 수 없습니다", result.stderr)

    def test_missing_screen_helpers_are_reported_without_failing(self) -> None:
        helperless = self.design / "screens" / "helperless.html"
        helperless.write_text(
            (
                '<html><body><section data-variant="default" '
                'data-variant-values="state=default">ok</section></body></html>'
            ),
            encoding="utf-8",
        )

        for generator in (
            "build-journey-boards.mjs",
            "build-screen-states.mjs",
            "build-design-index.mjs",
        ):
            with self.subTest(generator=generator):
                result = self._run(generator, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("helperless.html", result.stderr)
                for helper in ("only-variant.js", "report-size.js", "show-ids.js"):
                    self.assertIn(helper, result.stderr)
                self._run(generator, "--check")

        board = (self.design / "boards" / "screen-states.html").read_text(encoding="utf-8")
        self.assertIn("helperless.html", board)

    def test_malformed_or_duplicate_variant_axis_fails_check(self) -> None:
        bad = self.design / "screens" / "bad-axis.html"
        bad.write_text(
            _screen("bad-axis", [("default", "state=;state=ready")]),
            encoding="utf-8",
        )

        result = self._run("build-screen-states.mjs", "--check", check=False)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("잘못된 data-variant-values", result.stderr)
        bad.write_text(
            _screen("bad-axis", [("default", "state=ready;state=loading")]),
            encoding="utf-8",
        )
        duplicate = self._run("build-screen-states.mjs", "--check", check=False)
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn("축이 중복됩니다", duplicate.stderr)

    def test_promotion_check_preserves_other_screen_drafts(self) -> None:
        unrelated = self.design / "drafts" / "settings-draft1.html"
        unrelated.write_text(
            _screen("settings", [("default", "state=default")]),
            encoding="utf-8",
        )

        self._run("build-screen-states.mjs")

        self.assertTrue(unrelated.is_file())

    def test_engine_drift_warns_without_overwriting_project_copy(self) -> None:
        self._run("build-screen-states.mjs")
        engine = self.design / "_lib" / "canvas.js"
        original = engine.read_text(encoding="utf-8")
        engine.write_text(original + "\n// local edit\n", encoding="utf-8")

        result = self._run("build-screen-states.mjs", "--check", check=False)

        self.assertEqual(result.returncode, 0)
        self.assertIn("ENGINE WARNING", result.stderr)
        self.assertEqual(engine.read_text(encoding="utf-8"), original + "\n// local edit\n")

    def test_generated_outputs_include_regeneration_sources_and_hashes(self) -> None:
        self._generate_all()
        outputs = [
            self.design / "boards" / "journey-review-notice.html",
            self.design / "boards" / "screen-states.html",
            self.design / "README.md",
            self.design / "index.html",
            self.design / "prototype.html",
        ]
        for output in outputs:
            with self.subTest(output=output.name):
                text = output.read_text(encoding="utf-8")
                self.assertIn("재생성", text)
                self.assertIn("ux-flow.md", text)
                self.assertRegex(text, r"[a-f0-9]{12}")

    def test_index_generator_owns_one_project_pointer_per_entry_document(self) -> None:
        self._generate_all()
        self._run("build-design-index.mjs")

        claude = (self.project / "CLAUDE.md").read_text(encoding="utf-8")
        docs_index = (self.project / "docs" / "index.md").read_text(encoding="utf-8")
        self.assertEqual(claude.count("dcness-design-variants-entry"), 1)
        self.assertEqual(docs_index.count("dcness-design-variants-entry"), 1)
        self.assertIn("(docs/design-variants/README.md)", claude)
        self.assertIn("(design-variants/README.md)", docs_index)

        (self.project / "CLAUDE.md").write_text(
            claude + "\n",
            encoding="utf-8",
        )
        self._run("build-design-index.mjs", "--check")

        (self.project / "CLAUDE.md").write_text(
            claude + "- duplicate <!-- dcness-design-variants-entry -->\n",
            encoding="utf-8",
        )
        self._run("build-design-index.mjs")
        self.assertEqual(
            (self.project / "CLAUDE.md")
            .read_text(encoding="utf-8")
            .count("dcness-design-variants-entry"),
            1,
        )

        (self.project / "docs" / "index.md").write_text(
            docs_index.replace("design-variants/README.md", "stale.md"),
            encoding="utf-8",
        )
        drift = self._run("build-design-index.mjs", "--check", check=False)
        self.assertNotEqual(drift.returncode, 0)
        self.assertIn("DRIFT", drift.stderr)

    def test_prototype_goto_marker_moves_to_declared_screen_and_variant(self) -> None:
        self._add_gotos("home", "review", "home#desktop-ready")
        self._run("build-prototype.mjs")

        data = self._prototype_data()
        self.assertEqual(
            data["targets"]["review"],
            {"kind": "screen", "screen": "review", "variant": "default",
             "src": "screens/review.html#only=default"},
        )
        self.assertEqual(
            data["targets"]["home#desktop-ready"]["src"],
            "screens/home.html#only=desktop-ready",
        )
        # 시작 화면은 첫 전이의 출발 화면, 변형은 대표 변형이다.
        self.assertEqual(data["start"], "home")
        self.assertEqual(data["targets"]["home"]["variant"], "mobile-ready")
        # 이동 표시가 없는 화면도 ux-flow 전이로 다음 화면을 고를 수 있다.
        self.assertIn(
            {"label": "알림 선택", "target": "review"},
            data["outgoing"]["home"],
        )

        for broken in ("nowhere", "review#missing"):
            with self.subTest(goto=broken):
                self._add_gotos("detail", broken)
                result = self._run("build-prototype.mjs", check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("data-goto", result.stderr)
                self.assertIn(broken, result.stderr)
                (self.design / "screens" / "detail.html").write_text(
                    _screen("detail", [("default", "state=default")]),
                    encoding="utf-8",
                )

    def test_prototype_external_transition_is_placeholder_not_trigger_without_declaration(
        self,
    ) -> None:
        self.ux_flow.write_text(
            _ux_flow().replace(
                "  Settings --> Detail: 설정 완료\n",
                "  Settings --> Detail: 설정 완료\n"
                '  state "OS 알림 설정" as OS_settings\n'
                "  OS_push --> Detail: 알림 탭\n"
                "  Review --> OS_settings: 설정 화면 열기\n",
            ),
            encoding="utf-8",
        )
        self._add_gotos("review", "OS_settings", "Settings")
        self._run("build-prototype.mjs")

        data = self._prototype_data()
        # 외부 상황 버튼은 사람이 선언한 것만 보인다. 외부 출발 전이는 버튼이 되지 않는다.
        self.assertEqual(data["triggers"], [])
        self.assertEqual(data["targets"]["OS_settings"]["kind"], "placeholder")
        self.assertEqual(data["targets"]["OS_settings"]["title"], "OS 알림 설정")
        self.assertEqual(data["targets"]["OS_settings"]["reason"], "external")
        # 인벤토리에 있지만 확정본이 없는 화면은 외부 화면과 구분하고, 사람용 이름을 쓴다.
        self.assertEqual(data["targets"]["Settings"]["kind"], "placeholder")
        self.assertEqual(data["targets"]["Settings"]["reason"], "missing-mockup")
        self.assertEqual(data["targets"]["Settings"]["title"], "설정")

    def test_prototype_start_uses_unlabeled_start_transition(self) -> None:
        self.ux_flow.write_text(
            _ux_flow().replace(
                "  Home --> Review: 알림 선택\n",
                "  [*] --> Review\n  Home --> Review: 알림 선택\n",
            ),
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")
        self.assertEqual(self._prototype_data()["start"], "review")

    def test_prototype_start_keeps_declared_start_without_mockup(self) -> None:
        self.ux_flow.write_text(
            _ux_flow().replace(
                "  Home --> Review: 알림 선택\n",
                "  [*] --> Settings\n  Home --> Review: 알림 선택\n",
            ),
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(data["start"], "Settings")
        self.assertEqual(data["targets"]["Settings"]["kind"], "placeholder")
        # 확정본 없는 앱 화면에서도 다음 화면으로 갈 수 있어야 한다.
        self.assertEqual(
            data["outgoing"]["Settings"],
            [{"label": "설정 완료", "target": "detail"}],
        )

    def test_prototype_alias_with_different_targets_across_flows_fails(self) -> None:
        other = self.project / "docs" / "epics" / "epic-other" / "ux-flow.md"
        other.parent.mkdir(parents=True)
        other.write_text(
            _second_ux_flow().replace(
                '  state "상세 (S03)" as Detail\n',
                '  state "상세 (S03)" as Detail\n  state "상세 (S03)" as Settings\n'
                "  Review --> Settings: 다른 epic 의 설정\n",
            ),
            encoding="utf-8",
        )
        self._add_gotos("review", "Settings")
        result = self._run_no_flow("build-prototype.mjs", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Settings", result.stderr)
        self.assertIn("화면 ID", result.stderr)

    def test_prototype_app_screen_without_mockup_is_not_external(self) -> None:
        self.ux_flow.write_text(
            _ux_flow()
            .replace(
                "| S04 | 설정 | 사용자 설정 | `docs/design-variants/screens/settings.html` |\n",
                "| S04 | 설정 | 사용자 설정 | `docs/design-variants/screens/settings.html` |\n"
                "| S05 | 프로필 | 사용자 정보 | 확정본 없음 |\n",
            )
            .replace(
                "  Settings --> Detail: 설정 완료\n",
                "  Settings --> Detail: 설정 완료\n"
                '  state "프로필 (S05)" as Profile\n'
                "  Review --> Profile: 프로필 열기\n"
                "  Profile --> Detail: 프로필 저장\n",
            ),
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")

        data = self._prototype_data()
        self.assertEqual(data["triggers"], [])
        self.assertEqual(data["targets"]["Profile"]["reason"], "missing-mockup")

    def test_prototype_check_detects_mockup_change_until_regenerated(self) -> None:
        self._run("build-prototype.mjs")
        text = (self.design / "prototype.html").read_text(encoding="utf-8")
        self.assertIn("재생성", text)
        self.assertIn("ux-flow.md", text)
        self.assertRegex(text, r"진본 해시: [a-f0-9]{12}")
        self._run("build-prototype.mjs", "--check")

        self._add_gotos("review", "detail")
        drift = self._run("build-prototype.mjs", "--check", check=False)
        self.assertNotEqual(drift.returncode, 0)
        self.assertIn("DRIFT", drift.stderr)

        self._run("build-prototype.mjs")
        self._run("build-prototype.mjs", "--check")

    def test_prototype_lists_transitions_without_goto_marker(self) -> None:
        self._add_gotos("home", "review")
        result = self._run("build-prototype.mjs")

        data = self._prototype_data()
        self.assertEqual(
            data["unmarked"],
            [
                {"screen": "review", "label": "검토 완료", "target": "detail"},
                {"screen": "home", "label": "설정 열기", "target": "Settings"},
            ],
        )
        self.assertIn("이동 표시 없는 전이 2개", result.stdout)
        self.assertIn("review: 검토 완료 → detail", result.stdout)

    def test_prototype_uses_human_screen_names(self) -> None:
        self._run("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(data["screens"]["review"]["name"], "검토")
        self.assertEqual(data["screens"]["home"]["name"], "홈")
        html = (self.design / "prototype.html").read_text(encoding="utf-8")
        body = html.split("<body>", 1)[1].split('<script type="application/json"', 1)[0]
        # 전이 목록은 기본 화면에 두지 않고, 닫힌 검수 보기 안에만 둔다.
        self.assertNotIn("외부 상황 재현", body)
        self.assertIn("<details", body)
        # 상황 버튼은 마우스를 올리거나 누른 상태에서도 글자가 배경과 같은 색이 되지 않는다.
        self.assertRegex(
            html,
            r"\.controls \.situation:hover[^{]*\{[^}]*color: #fff",
        )

    def test_prototype_multi_target_goto_becomes_choice(self) -> None:
        self._add_gotos("home", "review Settings")
        self._run("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(
            data["targets"]["review Settings"],
            {"kind": "choice", "options": ["review", "Settings"]},
        )
        self.assertEqual(data["labels"]["home>review"], "알림 선택")
        self.assertEqual(data["labels"]["home>Settings"], "설정 열기")
        self.assertEqual(data["unmarked"], [
            {"screen": "review", "label": "검토 완료", "target": "detail"},
        ])

        # 공백이 든 변형 ID 는 한 대상으로 먼저 해석한다(기존 확정본 호환).
        (self.design / "screens" / "review.html").write_text(
            _screen("review", [("default", "state=default"), ("mobile ready", "state=ready")]),
            encoding="utf-8",
        )
        self._add_gotos("detail", "review#mobile ready")
        self._run("build-prototype.mjs")
        self.assertEqual(
            self._prototype_data()["targets"]["review#mobile ready"]["variant"], "mobile ready"
        )
        (self.design / "screens" / "detail.html").write_text(
            _screen("detail", [("default", "state=default")]), encoding="utf-8"
        )

        self._add_gotos("detail", "review back")
        result = self._run("build-prototype.mjs", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("back", result.stderr)

    def test_prototype_start_prefers_start_with_mockup_then_declaration(self) -> None:
        self.ux_flow.write_text(
            _ux_flow().replace(
                "  Home --> Review: 알림 선택\n",
                "  [*] --> Settings\n  [*] --> Review: 세션 있음\n  Home --> Review: 알림 선택\n",
            ),
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")
        self.assertEqual(self._prototype_data()["start"], "review")

        self.ux_flow.write_text(
            self.ux_flow.read_text(encoding="utf-8")
            + "\n### 프로토타입\n\n- 시작: home\n",
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")
        self.assertEqual(self._prototype_data()["start"], "home")

        # 시작 선언에 변형을 지정하면 그 변형으로 시작한다.
        self.ux_flow.write_text(
            self.ux_flow.read_text(encoding="utf-8").replace(
                "- 시작: home\n", "- 시작: home#desktop-ready\n"
            ),
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(data["start"], "home#desktop-ready")
        self.assertEqual(data["targets"][data["start"]]["variant"], "desktop-ready")

    def test_prototype_declared_situations_become_triggers(self) -> None:
        self.ux_flow.write_text(
            _ux_flow()
            + "\n### 프로토타입\n\n"
            "- 상황: 새 알림 도착 → review (겹쳐 띄움)\n"
            "- 상황: 상세 바로 열기 → detail\n",
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(data["triggers"], [
            {"name": "새 알림 도착", "target": "review", "overlay": True},
            {"name": "상세 바로 열기", "target": "detail", "overlay": False},
        ])

        self.ux_flow.write_text(
            _ux_flow() + "\n### 프로토타입\n\n- 상황: 깨진 선언 → nowhere\n",
            encoding="utf-8",
        )
        result = self._run("build-prototype.mjs", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nowhere", result.stderr)

        # 공백이 든 변형 ID 도 선언 대상으로 쓸 수 있다.
        (self.design / "screens" / "review.html").write_text(
            _screen("review", [("default", "state=default"), ("mobile ready", "state=ready")]),
            encoding="utf-8",
        )
        self.ux_flow.write_text(
            _ux_flow() + "\n### 프로토타입\n\n"
            "- 시작: review#mobile ready\n"
            "- 상황: 공백 변형 → review#mobile ready (겹쳐 띄움)\n",
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(data["start"], "review#mobile ready")
        self.assertEqual(data["triggers"], [
            {"name": "공백 변형", "target": "review#mobile ready", "overlay": True},
        ])

        # back 은 시작 화면이 될 수 없다.
        self.ux_flow.write_text(
            _ux_flow() + "\n### 프로토타입\n\n- 시작: back\n", encoding="utf-8"
        )
        result = self._run("build-prototype.mjs", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("back", result.stderr)

    def test_prototype_dedupes_same_transition_across_flows(self) -> None:
        other = self.project / "docs" / "epics" / "epic-other" / "ux-flow.md"
        other.parent.mkdir(parents=True)
        other.write_text(_second_ux_flow(), encoding="utf-8")
        self._run_no_flow("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(
            [move["target"] for move in data["outgoing"]["home"]].count("review"), 1
        )
        self.assertEqual(
            [move["target"] for move in data["outgoing"]["review"]].count("detail"), 1
        )

    def test_prototype_merges_external_alias_across_flows_and_uses_declared_label(self) -> None:
        self.ux_flow.write_text(
            _ux_flow().replace(
                "  Settings --> Detail: 설정 완료\n",
                "  Settings --> Detail: 설정 완료\n  Home --> OS_call: 전화\n",
            ),
            encoding="utf-8",
        )
        other = self.project / "docs" / "epics" / "epic-zz" / "ux-flow.md"
        other.parent.mkdir(parents=True)
        other.write_text(
            _second_ux_flow().replace(
                '  state "상세 (S03)" as Detail\n',
                '  state "상세 (S03)" as Detail\n'
                '  state "전화 통화 화면 (OS_call)" as OS_call\n'
                "  Review --> OS_call: 전화 걸기\n",
            ),
            encoding="utf-8",
        )
        self._add_gotos("home", "OS_call")
        self._run_no_flow("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(data["targets"]["OS_call"]["kind"], "placeholder")
        self.assertEqual(data["targets"]["OS_call"]["title"], "전화 통화 화면")

    def test_prototype_names_drop_revision_notes_and_prefer_latest_epic(self) -> None:
        self.ux_flow.write_text(
            _ux_flow()
            .replace("| S02 | 검토 |", "| S02 | 검토 (신규, 2026-12-01 사용자 확정) |")
            .replace(
                "  Settings --> Detail: 설정 완료\n",
                "  Settings --> Detail: 설정 완료\n  Home --> OS_role: 기본 앱 아님\n",
            ),
            encoding="utf-8",
        )
        self._run("build-prototype.mjs")
        data = self._prototype_data()
        self.assertEqual(data["screens"]["review"]["name"], "검토")
        # 라벨 선언이 없는 외부 화면은 내부 별칭 대신 사람용 일반 이름을 쓴다.
        self.assertEqual(data["targets"]["OS_role"]["title"], "앱 밖 화면")

        other = self.project / "docs" / "epics" / "epic-zz" / "ux-flow.md"
        other.parent.mkdir(parents=True)
        other.write_text(
            _second_ux_flow().replace("| S02 | 검토 |", "| S02 | 검토함 (S1 증분) (개정) |"),
            encoding="utf-8",
        )
        self._run_no_flow("build-prototype.mjs")
        self.assertEqual(self._prototype_data()["screens"]["review"]["name"], "검토함")

    def test_prototype_back_marker_covers_transition_to_previous_screen(self) -> None:
        self.ux_flow.write_text(
            _ux_flow().replace(
                "  Review --> Detail: 검토 완료\n",
                "  Review --> Detail: 검토 완료\n  Review --> Home: 닫기\n",
            ),
            encoding="utf-8",
        )
        self._add_gotos("home", "review Settings")
        self._add_gotos("review", "back")
        self._run("build-prototype.mjs")
        unmarked = self._prototype_data()["unmarked"]
        # review 로 오는 전이(Home --> Review)가 있으므로 back 이 Review --> Home 을 덮는다.
        self.assertNotIn({"screen": "review", "label": "닫기", "target": "home"}, unmarked)
        self.assertIn({"screen": "review", "label": "검토 완료", "target": "detail"}, unmarked)

    def test_goto_only_check_accepts_added_markers_and_rejects_other_changes(self) -> None:
        screen = self.design / "screens" / "review.html"
        original = screen.read_text(encoding="utf-8")
        draft = self.design / "drafts" / "review-goto.html"
        draft.write_text(
            original.replace(
                '<section data-variant="default"',
                '<section data-goto="detail" data-device-frame data-variant="default"',
            ),
            encoding="utf-8",
        )

        def check() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["node", str(SCRIPTS / "check-goto-only.mjs"), str(draft), str(screen)],
                text=True,
                capture_output=True,
                check=False,
            )

        accepted = check()
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

        draft.write_text(
            draft.read_text(encoding="utf-8").replace(">default<", ">changed<"),
            encoding="utf-8",
        )
        rejected = check()
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("data-goto 외의 변경", rejected.stderr)

    def test_index_links_prototype_as_human_entry(self) -> None:
        self._generate_all()
        self.assertIn('href="prototype.html"', (self.design / "index.html").read_text(encoding="utf-8"))
        self.assertIn("prototype.html", (self.design / "README.md").read_text(encoding="utf-8"))

    def test_release_artifact_packages_plugin_owned_generators(self) -> None:
        manifest = json.loads(
            (ROOT / "scripts" / "release_artifact.json").read_text(encoding="utf-8")
        )
        self.assertIn("scripts/design", manifest["include_paths"])
        doc_sync = (
            ROOT / ".github" / "actions" / "doc-sync" / "action.yml"
        ).read_text(encoding="utf-8")
        self.assertIn('screens/*.html', doc_sync)
        for generator in (
            "build-journey-boards.mjs",
            "build-screen-states.mjs",
            "build-design-index.mjs",
            "build-prototype.mjs",
        ):
            self.assertIn(generator, doc_sync)

        workflow = (
            ROOT / ".github" / "workflows" / "python-tests.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("tests/design_variants_browser_smoke.mjs", workflow)
        self.assertEqual(workflow.count("'templates/design-variants/**'"), 2)


if __name__ == "__main__":
    unittest.main()
