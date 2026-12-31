"""Canvas design SSOT workflow regression tests (#843)."""
from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CanvasDesignWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.impl = (ROOT / "skills" / "impl" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        self.impl_routing = (
            ROOT / "skills" / "impl" / "impl-routing.md"
        ).read_text(encoding="utf-8")
        self.impl_finish = (
            ROOT / "skills" / "impl" / "impl-finish.md"
        ).read_text(encoding="utf-8")
        self.impl_contract = self.impl + self.impl_routing + self.impl_finish
        self.impl_loop = (
            ROOT / "skills" / "impl-loop" / "SKILL.md"
        ).read_text(encoding="utf-8")
        self.impl_loop_routing = (
            ROOT / "skills" / "impl-loop" / "impl-loop-routing.md"
        ).read_text(encoding="utf-8")
        self.impl_loop_finish = (
            ROOT / "skills" / "impl-loop" / "impl-loop-finish.md"
        ).read_text(encoding="utf-8")
        self.impl_loop_contract = (
            self.impl_loop + self.impl_loop_routing + self.impl_loop_finish
        )
        self.ux = (ROOT / "skills" / "ux" / "SKILL.md").read_text(encoding="utf-8")
        self.ux_routing = (
            ROOT / "skills" / "ux" / "ux-routing.md"
        ).read_text(encoding="utf-8")
        self.design = (
            ROOT / "skills" / "design" / "SKILL.md"
        ).read_text(encoding="utf-8")
        self.design_routing = (
            ROOT / "skills" / "design" / "design-routing.md"
        ).read_text(encoding="utf-8")
        self.spec_routing = (
            ROOT / "skills" / "spec" / "spec-routing.md"
        ).read_text(encoding="utf-8")
        self.designer = (
            ROOT / "docs" / "plugin" / "agents" / "designer" / "designer-agent.md"
        ).read_text(encoding="utf-8")
        self.ux_architect = (
            ROOT / "docs" / "plugin" / "agents" / "ux-architect" / "ux-architect-agent.md"
        ).read_text(encoding="utf-8")
        self.ux_flow_template = (
            ROOT / "docs" / "plugin" / "agents" / "ux-architect" / "templates" / "ux-flow.md"
        ).read_text(encoding="utf-8")
        self.build_worker = (
            ROOT / "docs" / "plugin" / "agents" / "build-worker" / "build-worker-agent.md"
        ).read_text(encoding="utf-8")
        self.impl_template = (
            ROOT / "docs" / "plugin" / "agents" / "module-architect" / "templates" / "impl-task.md"
        ).read_text(encoding="utf-8")
        self.init_skill = (ROOT / "commands" / "init-dcness.md").read_text(
            encoding="utf-8"
        )
        self.init_ref = (
            ROOT / "docs" / "plugin" / "init-dcness.md"
        ).read_text(encoding="utf-8")
        self.loop_procedure = (
            ROOT / "docs" / "plugin" / "loop-procedure.md"
        ).read_text(encoding="utf-8")
        self.positioning = (
            ROOT / "docs" / "plugin" / "positioning.md"
        ).read_text(encoding="utf-8")
        self.public_surface = (
            ROOT / "scripts" / "check_public_surface.mjs"
        ).read_text(encoding="utf-8")
        self.doc_path_integrity = (
            ROOT / "scripts" / "check_doc_path_integrity.mjs"
        ).read_text(encoding="utf-8")

    def test_canvas_design_is_internal_skill_and_single_promotion_path(self) -> None:
        skill_path = ROOT / "skills" / "canvas-design" / "SKILL.md"
        self.assertTrue(skill_path.is_file())
        skill = skill_path.read_text(encoding="utf-8")

        for needle in (
            "공개 진입점이 아니다",
            "docs/design-variants/",
            "docs/design-variants/drafts/",
            "templates/design-variants/",
            "templates/design-variants/",
            "screens/<screen-id>.html",
            "사용자 PICK",
            "순수 이동",
            "보드·진입점",
            "PASS",
            "ESCALATE",
            "helper begin/end-step 비대상",
            "SubagentStart/PostToolUse lifecycle hook",
            "designer:",
            "메인",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, skill)
        self.assertLessEqual(len(skill.splitlines()), 80)
        self.assertIn("docs/plugin/design-variants.md", skill)

        self.assertIn("canvas-design", self.impl_contract)
        self.assertIn("canvas-design", self.impl_loop_contract)
        self.assertNotIn("/canvas-design", self.positioning)

        defaults = self._array(self.public_surface, "defaultSkills")
        advanced = self._array(self.public_surface, "advancedSkills")
        utility_skills = self._array(self.public_surface, "utilitySkills")
        internal = self._array(self.public_surface, "internalSkills")
        self.assertEqual(["spec", "design", "impl", "acceptance"], defaults)
        self.assertEqual(["impl-loop", "tech-review"], advanced)
        self.assertEqual(["ux"], utility_skills)
        self.assertEqual(
            ["canvas-design", "design-system", "design-ux"],
            sorted(internal),
        )

    def test_ux_is_thin_canvas_design_wrapper_with_confirmed_outputs(self) -> None:
        for needle in (
            "얇은 wrapper",
            "canvas-design",
            "구현 없이 디자인만",
            "drafts 반복",
            "사용자 PICK",
            "확정본 승격",
            "보드·진입점·프로토타입 LLM 작성·검증",
            "docs/design-variants/screens/<screen-id>.html",
            "docs/design-variants/README.md",
            "후속 `/impl` 은 머지된 확정본만 `기준 있음`",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.ux)

        for stale in ("DESIGN_HANDOFF", "이슈 코멘트", "독자 handoff", "자체 승격 절차"):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, self.ux)

    def test_ux_natural_language_routes_design_baseline_requests(self) -> None:
        """#957 — design system/baseline requests route to /ux instead of ad-hoc docs."""
        for needle in ("디자인 시스템", "디자인 토큰", "베이스라인"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.ux)

    def test_ux_flow_inventory_tracks_mockup_need_and_confirmed_path(self) -> None:
        for text in (self.ux_architect, self.ux_flow_template):
            with self.subTest(text=text[:30]):
                self.assertIn("hi-fi 목업 필요", text)
                self.assertIn("필요/불필요", text)
                self.assertIn("확정 목업 경로", text)

        self.assertIn(
            "| 화면 ID | 화면명 | 역할 | PRD 근거 | hi-fi 목업 필요 | 확정 목업 경로 | 우선순위 |",
            self.ux_flow_template,
        )
        self.assertIn("확정본 없음", self.ux_flow_template)

        for text in (self.ux, self.designer):
            with self.subTest(text=text[:30]):
                self.assertIn("hi-fi 목업 필요", text)
                self.assertIn("필요로 표시된 화면", text)
                self.assertNotIn("필요 로 표시된 화면", text)
                self.assertIn("전 화면 일괄 목업화 금지", text)

        self.assertNotIn("필요 로 표시된 화면", self.ux_architect)

    def test_ux_standalone_run_commits_confirmed_artifacts_via_pr(self) -> None:
        for needle in (
            "`/impl` · `/impl-loop` · `/design` · `/ux`",
            "EnterWorktree(name=\"<skill>-{ts_short}\")",
            "impl / impl-loop / design / ux",
            "`/spec` / `/tech-review` / `/to-issue` (commit 없음)",
            "ux = epic `ux-flow.md`, 변경된 `docs/prd.md`·epic `stories.md`, `docs/design.md`, "
            "`docs/design-variants/screens/**`, `boards/**`, "
            "`README.md`, `index.html`",
            "해당 loop 산출물만 명시 pathspec",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.loop_procedure)

        self.assertNotIn(
            "`/spec` / `/tech-review` / `/ux` / `/to-issue` (commit 없음)",
            self.loop_procedure,
        )

        for needle in (
            "worktree",
            "commit/PR",
            "docs-only branch + PR",
            "후속 `/impl` 은 머지된 확정본만 `기준 있음` 으로 이어받는다",
            "merge",
            "main sync",
            "확정본을 uncommitted 상태로 남긴 채 종료하지 않는다",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.ux)

    def test_canvas_design_keeps_seed_detail_in_ssot_and_requires_enum(self) -> None:
        skill = (ROOT / "skills" / "canvas-design" / "SKILL.md").read_text(
            encoding="utf-8"
        )

        for needle in (
            "docs/plugin/design-variants.md",
            "templates/design-variants/",
            "기존 파일은 보존",
            "사용자 PICK 대기 중",
            "결론 줄에 결론 enum",
            "PASS",
            "ESCALATE",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, skill)

        escalate_line = next(
            line for line in skill.splitlines() if line.startswith("- `ESCALATE`")
        )
        self.assertNotIn("사용자 PICK 대기", escalate_line)
        self.assertIn("사용자 PICK 대기 중에는 결론", skill)

    def test_canvas_design_is_main_owned_not_strict_agent_step(self) -> None:
        text = self.impl_loop
        self.assertIn("main-owned", text)
        self.assertIn("helper begin/end-step 비대상", text)
        self.assertIn("mode 없는 foreground designer Agent", text)
        self.assertIn("lifecycle hook", text)
        self.assertNotIn("begin-step designer", text)
        self.assertNotIn("begin-step canvas-design", text)

    def test_impl_loop_enters_worktree_before_canvas_design_mutation(self) -> None:
        worktree = self.impl_loop.index("### 2. worktree가 첫 mutation보다 먼저")
        canvas = self.impl_loop.index("main-owned `canvas-design`", worktree)

        self.assertLess(worktree, canvas)
        self.assertIn(
            "canvas-design의 seed·draft·확정본 mutation도 worktree 안에서만",
            self.impl_loop,
        )

    def test_impl_has_three_way_visual_baseline_branch_and_echo(self) -> None:
        text = self.impl_routing
        self.assertIn("UI 기준 확보 분기", text)
        self.assertIn("기준 있음", text)
        self.assertIn("신규 시각 구조 + 기준 없음", text)
        self.assertIn("시각 구조 불변", text)
        self.assertIn("목업 없이", text)
        self.assertIn("UI 기준:", text)
        self.assertIn("사용자 제공 이미지", text)
        self.assertIn("대화 중 사용자가 고른 시안", text)
        self.assertIn("기존 확정본", text)
        self.assertIn("impl-routing.md", self.impl)

    def test_impl_loop_uses_canvas_design_with_build_worker(self) -> None:
        for needle in (
            "canvas-design",
            "docs/design-variants/screens/<screen-id>.html",
            "build-worker",
            "확정본 승격",
            "단일 구현 엔진",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.impl_loop_contract)
        self.assertNotIn("test-engineer", self.impl_loop)
        self.assertNotIn("engineer:IMPL", self.impl_loop)

    def test_design_reference_contract_is_in_impl_template(self) -> None:
        self.assertIn("design: optional|required", self.impl_template)
        self.assertIn("## 디자인 참조", self.impl_template)
        self.assertIn("확정 목업 경로", self.impl_template)
        self.assertIn("data-node-id", self.impl_template)
        self.assertIn("구현 컴포넌트", self.impl_template)

    def test_agents_use_confirmed_mockup_as_design_alignment_axis(self) -> None:
        for needle in (
            "디자인 정합",
            "docs/design-variants/screens/<screen-id>.html",
            "레이아웃 계층",
            "상태",
            "토큰",
            "의도적 차이",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.build_worker)

        self.assertIn("docs/design-variants/drafts/", self.designer)
        self.assertNotIn("design-variants/<screen>-v<N>.html", self.designer)

    def test_draft_before_pick_has_no_confirmed_format(self) -> None:
        """고르기 전 시안은 무엇을 정하는지에 따라 만들고, 고른 안만 확정본 규격으로 옮긴다 (#1604)."""
        contract = (ROOT / "docs" / "plugin" / "design-variants.md").read_text(encoding="utf-8")
        draft = contract.split("## 고르기 전 시안\n", 1)[1].split("\n## ", 1)[0]
        before, convert = draft.split("### 고른 안을 확정본으로 옮기기\n", 1)
        for needle in ("모양이나 배치", "2~3개", "지금 화면", "동작", "눌러 볼 수 있는 목업 하나",
                       "다른 앱 사례", "상황을 3개 이상", "추천", "요구하지 않는다"):
            with self.subTest(needle=needle):
                self.assertIn(needle, before)
        self.assertIn("[화면 확정본](#화면-확정본) 규격", convert)
        self.assertIn("모양과 문구", convert)

        work = self.designer.split("## 작업 흐름\n", 1)[1].split("### 고른 안 옮기기\n", 1)
        for spec in ("data-node-id", "data-variant", "data-device-frame"):
            with self.subTest(spec=spec):
                self.assertNotIn(spec, work[0])
        self.assertIn("화면 확정본 규격", work[1].split("\n### ", 1)[0])
        for text in (self.ux, (ROOT / "docs" / "plugin" / "design.md").read_text(encoding="utf-8")):
            self.assertNotIn("draft 산출물은 `docs/design-variants/drafts/<screen-id>-draft<N>.html`, `data-node-id`", text)
            self.assertNotIn("HTML 시안은 다음을 포함한다", text)

    def test_picked_draft_becomes_confirmed_before_worker(self) -> None:
        """대화에서 고른 시안은 확정본으로 옮기고 커밋한 뒤 구현 작업자를 부른다 (#1604)."""
        canvas = (ROOT / "skills" / "canvas-design" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`picked-draft`", canvas)
        self.assertIn("구현 작업자를 부르기 전에", canvas)
        self.assertIn("메인이 직접 그리고 고친다", canvas)
        self.assertIn("여러 화면을 한꺼번에", canvas)
        self.assertIn("프로토타입과 보드가 이미 있으면", canvas)
        self.assertIn("화면 인벤토리의 `확정 목업 경로`", canvas)
        self.assertIn("고른 동작", canvas)
        self.assertLess(canvas.index("고른 동작"), canvas.index("고르기 전 시안을 지운다"))
        self.assertLess(canvas.index("verify-boards.mjs"), canvas.index("고르기 전 시안을 지운다"))
        self.assertIn("원인, 참고한 앱 사례와 출처, 확인하지 못한 것", canvas)
        self.assertLess(self.impl.index("`picked-draft`"), self.impl.index("headless one-shot이면 worktree 진입 직후"))
        self.assertIn("`picked-draft`", self.impl_loop)

    def test_init_dcness_deploys_canonical_docs_design_variants_seed(
        self,
    ) -> None:
        for text in (self.init_skill, self.init_ref):
            with self.subTest(doc=text[:30]):
                self.assertIn("docs/design-variants/", text)
                self.assertIn("docs/design-variants/drafts/", text)
                self.assertNotIn("과거 루트 `design-variants/`", text)
        self.assertIn("boards/screen-states.html", self.init_skill)
        self.assertIn("_lib/only-variant.js", self.init_skill)
        self.assertIn("_lib/report-size.js", self.init_skill)
        self.assertIn("templates/design-variants/**", self.init_ref)
        self.assertNotIn('TARGET="$PROJECT_ROOT/design-variants/$FILE"', self.init_skill)
        self.assertTrue((ROOT / "templates" / "design-variants" / ".gitignore").is_file())
        self.assertTrue(
            (ROOT / "templates" / "design-variants" / "drafts" / ".gitkeep").is_file()
        )

    def test_support_gates_treat_docs_design_variants_as_canonical_path(self) -> None:
        self.assertIn("'docs/design-variants/'", self.doc_path_integrity)
        self.assertNotIn("LEGACY_PATH_PREFIXES", self.doc_path_integrity)
        self.assertNotIn("\n  'design-variants/',", self.doc_path_integrity)


    def test_every_designer_entry_seeds_design_variants_first(self) -> None:
        for needle in (
            "designer 진입 공통 preflight",
            "templates/design-variants/.gitignore",
            "templates/design-variants/boards/screen-states.html",
            "templates/design-variants/_lib/show-ids.js",
            "templates/design-variants/_lib/canvas.js",
            "templates/design-variants/_lib/only-variant.js",
            "templates/design-variants/_lib/report-size.js",
            "templates/design-variants/drafts/.gitkeep",
            "덮어쓰지 않는다",
            "designer-ROUND",
            "UX_REFINE",
            "docs/design-variants/drafts/<screen-id>-draft<N>.html",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.ux)

        self.assertIn("design-variants seed 보장", self.ux_routing)
        self.assertIn("designer-ROUND", self.ux_routing)
        self.assertIn("UX_REFINE_READY` → design-variants seed 보장 후 canvas-design", self.design_routing)
        self.assertIn("`docs/design-variants/` seed 보장 후 `canvas-design`", self.design)
        self.assertIn("docs/design-variants/` seed 보장 후 `canvas-design`", self.spec_routing)

    def test_design_seed_template_keeps_drafts_directory_materialized(self) -> None:
        gitignore = (ROOT / "templates" / "design-variants" / ".gitignore").read_text(
            encoding="utf-8"
        )

        self.assertIn("drafts/*", gitignore)
        self.assertIn("!drafts/.gitkeep", gitignore)
        self.assertTrue(
            (ROOT / "templates" / "design-variants" / "drafts" / ".gitkeep").is_file()
        )

    def test_screen_template_uses_variant_helpers_without_draft_metadata(self) -> None:
        html_variant = (
            ROOT / "docs" / "plugin" / "agents" / "designer" / "templates" / "html-variant.md"
        ).read_text(encoding="utf-8")

        self.assertIn('data-variant="default"', html_variant)
        self.assertIn('data-variant-values="state=default"', html_variant)
        self.assertIn("../_lib/only-variant.js", html_variant)
        self.assertIn("../_lib/report-size.js", html_variant)
        self.assertIn("../_lib/show-ids.js", html_variant)
        self.assertNotIn("draft {N}", html_variant)

    def test_skip_instructions_are_judged_by_context_not_regex(self) -> None:
        # 생략 지시는 메인이 발화 전체를 읽고 판단한다. 단어 일치 정규식은 부정문을 생략으로 읽는다.
        loop = (ROOT / "docs" / "plugin" / "loop-procedure.md").read_text(encoding="utf-8")
        docs = {
            "loop": loop,
            "design": (ROOT / "skills" / "design" / "SKILL.md").read_text(encoding="utf-8"),
            "design-ux": (ROOT / "skills" / "design-ux" / "SKILL.md").read_text(encoding="utf-8"),
        }
        for name, text in docs.items():
            with self.subTest(doc=name):
                self.assertNotIn("정규식 `", text)
                self.assertIn("loop-procedure.md#절차-생략-지시-판단" if name != "loop" else "### 절차 생략 지시 판단", text)
        for phrase in ("목업 없이는 진행하지 마", "목업 생략하지 마", "목업은 건너뛰자", "워크트리 없으면 만들어", "기술 스택 없으면 먼저 물어봐"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, loop)

    def test_screen_template_keeps_review_note_outside_device_frame(self) -> None:
        # 기기 모드(#only=<변형>&device=1)는 data-device-frame 과 그 조상만 남긴다.
        # 검수용 설명은 변형 안·기기 화면 밖, 앱 제목은 기기 화면 안에 있어야 한다.
        from html.parser import HTMLParser

        html_variant = (
            ROOT / "docs" / "plugin" / "agents" / "designer" / "templates" / "html-variant.md"
        ).read_text(encoding="utf-8")

        class Probe(HTMLParser):
            def __init__(self) -> None:
                super().__init__()
                self.stack: list[dict[str, str | None]] = []
                self.found: dict[str, list[bool]] = {}

            def handle_starttag(self, tag, attrs):
                attrs_map = dict(attrs)
                self.stack.append(attrs_map)
                variant = any("data-variant" in a for a in self.stack)
                frame = any("data-device-frame" in a for a in self.stack)
                if "variant-note" in (attrs_map.get("class") or ""):
                    self.found["note"] = [variant, frame]
                if tag == "h1":
                    self.found["title"] = [variant, frame]

            def handle_endtag(self, tag):
                if self.stack:
                    self.stack.pop()

        probe = Probe()
        probe.feed(html_variant)
        self.assertEqual(probe.found.get("note"), [True, False])
        self.assertEqual(probe.found.get("title"), [True, True])

    def test_board_engine_derives_layout_size_and_curves(self) -> None:
        board_html = (
            ROOT / "templates" / "design-variants" / "boards" / "screen-states.html"
        ).read_text(encoding="utf-8")
        canvas_js = (
            ROOT / "templates" / "design-variants" / "_lib" / "canvas.js"
        ).read_text(encoding="utf-8")

        self.assertIn('data-board-kind="screen-states"', board_html)
        for stale in ("data-pos", "data-bend", "data-gap-", "data-w=", "data-h="):
            self.assertNotIn(stale, board_html)

        for needle in (
            "querySelectorAll('.screen-node')",
            "dataset.nodeId",
            "node-caption",
            "dcness-frame-size",
            "chooseCurve",
            "layoutVariantGrid",
            "syncVariantFrames",
            "const arrowSpecCache = new WeakMap()",
            "arrowNodeHits",
            "labelPairHits",
            "variantFrames",
            "frame.contentDocument?.documentElement",
            "zoomToFit",
            "dcnessCanvasDiagnostics",
        ):
            with self.subTest(renderer=needle):
                self.assertIn(needle, canvas_js)
        self.assertGreaterEqual(canvas_js.count("readArrowSpecs("), 3)
        self.assertNotIn("390", canvas_js)
        self.assertNotIn("844", canvas_js)

    def _array(self, text: str, key: str) -> list[str]:
        match = re.search(rf"{key}:\s*\[([^\]]*)\]", text)
        self.assertIsNotNone(match)
        return re.findall(r"'([^']+)'", match.group(1))


if __name__ == "__main__":
    unittest.main()
