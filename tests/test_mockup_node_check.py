"""mockup_node_check — 확정 목업 data-node-id 대조 helper 검증 (#989)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from harness.mockup_node_check import check_mockup_nodes


class MockupNodeCheckTests(unittest.TestCase):
    def test_reports_missing_node_ids_from_impl_design_reference(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            mockup_dir = root / "docs" / "design-variants"
            mockup_dir.mkdir(parents=True)
            (mockup_dir / "checkout.html").write_text(
                """
                <main data-node-id="checkout.root">
                  <button data-node-id='checkout.pay'>Pay</button>
                </main>
                """,
                encoding="utf-8",
            )
            impl = root / "docs" / "epics" / "epic-1" / "impl" / "01-pay.md"
            impl.parent.mkdir(parents=True)
            impl.write_text(
                """
## 디자인 참조

- 확정 목업 경로: `docs/design-variants/checkout.html`
- 핵심 `data-node-id` → 구현 컴포넌트/상태:
  - `checkout.root` → CheckoutScreen
  - `checkout.missing` → MissingState

## Scope
""",
                encoding="utf-8",
            )

            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["missing_node_ids"], ["checkout.missing"])
        self.assertEqual(payload["files"][0]["existing_node_ids"], ["checkout.root"])
        self.assertEqual(payload["files"][0]["missing_node_ids"], ["checkout.missing"])

    def test_confirmed_mockup_scan_ignores_canvas_and_drafts(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            mockup_dir = root / "docs" / "design-variants"
            (mockup_dir / "drafts").mkdir(parents=True)
            (mockup_dir / "canvas.html").write_text(
                '<div data-node-id="checkout.missing"></div>',
                encoding="utf-8",
            )
            (mockup_dir / "drafts" / "checkout-draft1.html").write_text(
                '<main data-node-id="checkout.missing"></main>',
                encoding="utf-8",
            )
            (mockup_dir / "checkout.html").write_text(
                '<main data-node-id="checkout.root"></main>',
                encoding="utf-8",
            )
            impl = root / "impl" / "01-pay.md"
            impl.parent.mkdir()
            impl.write_text(
                """
## 디자인 참조

- 핵심 `data-node-id` → 구현 컴포넌트/상태:
  - `checkout.missing` → MissingState

## Scope
""",
                encoding="utf-8",
            )

            payload = check_mockup_nodes([str(impl.parent)], mockup_dir=mockup_dir)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mockup_files"], [str(mockup_dir / "checkout.html")])
        self.assertEqual(payload["missing_node_ids"], ["checkout.missing"])

    def test_confirmed_mockup_scan_uses_screens_and_ignores_generated_outputs(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            mockup_dir = root / "docs" / "design-variants"
            screens = mockup_dir / "screens"
            boards = mockup_dir / "boards"
            screens.mkdir(parents=True)
            boards.mkdir()
            (screens / "checkout.html").write_text(
                '<main data-node-id="checkout.root"></main>',
                encoding="utf-8",
            )
            (boards / "journey-checkout.html").write_text(
                '<div data-node-id="generated.journey"></div>',
                encoding="utf-8",
            )
            (boards / "screen-states.html").write_text(
                '<div data-node-id="generated.states"></div>',
                encoding="utf-8",
            )
            (mockup_dir / "index.html").write_text(
                '<div data-node-id="generated.index"></div>',
                encoding="utf-8",
            )
            impl = root / "impl" / "01-pay.md"
            impl.parent.mkdir()
            impl.write_text(
                """
## 디자인 참조

- 핵심 `data-node-id` → 구현 컴포넌트/상태:
  - `checkout.root` → CheckoutScreen
  - `generated.index` → GeneratedLanding

## Scope
""",
                encoding="utf-8",
            )

            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertEqual(payload["mockup_files"], [str(screens / "checkout.html")])
        self.assertEqual(payload["available_node_ids"], ["checkout.root"])
        self.assertEqual(payload["missing_node_ids"], ["generated.index"])

    def test_empty_screens_directory_keeps_legacy_root_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            mockup_dir = root / "docs" / "design-variants"
            (mockup_dir / "screens").mkdir(parents=True)
            legacy = mockup_dir / "checkout.html"
            legacy.write_text(
                '<main data-node-id="checkout.root"></main>',
                encoding="utf-8",
            )
            impl = root / "impl.md"
            impl.write_text(
                """
## 디자인 참조

- `checkout.root` → CheckoutScreen
""",
                encoding="utf-8",
            )

            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mockup_files"], [str(legacy)])

    def test_right_side_backticked_component_name_is_not_treated_as_node_id(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            mockup_dir = root / "docs" / "design-variants"
            mockup_dir.mkdir(parents=True)
            (mockup_dir / "checkout.html").write_text(
                '<button data-node-id="checkout.pay">Pay</button>',
                encoding="utf-8",
            )
            impl = root / "impl" / "01-pay.md"
            impl.parent.mkdir()
            impl.write_text(
                """
## 디자인 참조

- 핵심 `data-node-id` → 구현 컴포넌트/상태:
  - `checkout.pay` → `PayButton`

## Scope
""",
                encoding="utf-8",
            )

            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertTrue(payload["ok"])
        self.assertEqual(payload["cited_node_ids"], ["checkout.pay"])
        self.assertEqual(payload["missing_node_ids"], [])

    def test_data_node_id_label_without_arrow_is_supported(self) -> None:
        text = """
## 디자인 참조

- data-node-id: `checkout.pay`

## Scope
"""
        from harness.mockup_node_check import extract_design_reference_node_ids

        self.assertEqual(extract_design_reference_node_ids(text), ["checkout.pay"])

    def test_missing_impl_input_reports_error_instead_of_empty_success(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            mockup_dir = root / "docs" / "design-variants"
            mockup_dir.mkdir(parents=True)
            (mockup_dir / "checkout.html").write_text(
                '<main data-node-id="checkout.root"></main>',
                encoding="utf-8",
            )

            payload = check_mockup_nodes(
                [str(root / "docs" / "epics" / "missing" / "impl")],
                mockup_dir=mockup_dir,
            )

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["files"], [])
        self.assertEqual(
            payload["input_errors"],
            [
                {
                    "path": str(root / "docs" / "epics" / "missing" / "impl"),
                    "reason": "not_found_or_no_markdown",
                }
            ],
        )

    def _screen_scoped_project(self, root: Path, design_reference: str) -> tuple[Path, Path]:
        screens = root / "docs" / "design-variants" / "screens"
        screens.mkdir(parents=True)
        (screens / "checkout.html").write_text(
            '<section data-variant="idle"><button data-node-id="checkout.pay">결제</button></section>',
            encoding="utf-8",
        )
        (screens / "cart.html").write_text(
            '<section data-variant="ready"><button data-node-id="cart.remove">삭제</button></section>',
            encoding="utf-8",
        )
        impl = root / "docs" / "epics" / "epic-1" / "impl" / "02-pay.md"
        impl.parent.mkdir(parents=True)
        impl.write_text(
            "\n## 디자인 참조\n\n"
            "- 확정 목업 경로: `docs/design-variants/screens/checkout.html`\n"
            + design_reference
            + "\n## Scope\n",
            encoding="utf-8",
        )
        return impl, root / "docs" / "design-variants"

    def test_screen_scoped_check_ignores_state_transition_lines(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            impl, mockup_dir = self._screen_scoped_project(
                Path(d),
                "- data-node-id: `checkout.pay` → `PayButton`\n"
                "- 상태 설명:\n"
                "  - `idle` → `loading`\n"
                "- `idle` → `loading`\n",
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["cited_node_ids"], ["checkout.pay"])
        self.assertEqual(
            payload["files"][0]["screen_files"],
            [str(mockup_dir / "screens" / "checkout.html")],
        )

    def test_screen_scoped_check_rejects_id_from_other_screen(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            impl, mockup_dir = self._screen_scoped_project(
                Path(d),
                "- data-node-id: `checkout.pay` → `PayButton`\n"
                "- data-node-id: `cart.remove` → `RemoveButton`\n",
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["missing_node_ids"], ["cart.remove"])
        self.assertEqual(payload["files"][0]["existing_node_ids"], ["checkout.pay"])

    def test_screen_scoped_check_rejects_nonexistent_id(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            impl, mockup_dir = self._screen_scoped_project(
                Path(d),
                '- 핵심 `data-node-id` → 구현 컴포넌트/상태:\n'
                "  - `checkout.pay` → `PayButton`\n"
                '  - `data-node-id="checkout.missing"` → `MissingState`\n',
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["missing_node_ids"], ["checkout.missing"])

    def test_cited_screen_without_confirmed_mockup_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            impl, mockup_dir = self._screen_scoped_project(
                root, "- data-node-id: `checkout.pay` → `PayButton`\n"
            )
            (mockup_dir / "screens" / "checkout.html").unlink()
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertFalse(payload["ok"])
        self.assertEqual(
            payload["files"][0]["missing_screen_files"],
            ["docs/design-variants/screens/checkout.html"],
        )
        self.assertEqual(payload["missing_node_ids"], ["checkout.pay"])

    def test_legacy_mapping_forms_still_report_missing_ids(self) -> None:
        # 백틱 없는 data-node-id 표시와 화살표 왼쪽의 화면.노드 ID 목록도 계속 읽는다.
        with tempfile.TemporaryDirectory() as d:
            impl, mockup_dir = self._screen_scoped_project(
                Path(d),
                "- data-node-id: checkout.missing → MissingState\n"
                "- `checkout.gone` → GoneState\n"
                "- `idle` → `loading`\n",
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["cited_node_ids"], ["checkout.gone", "checkout.missing"])

    def test_variant_url_still_scopes_to_cited_screen(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            impl, mockup_dir = self._screen_scoped_project(
                root, "- data-node-id: `cart.remove` → `RemoveButton`\n"
            )
            impl.write_text(
                impl.read_text(encoding="utf-8").replace(
                    "screens/checkout.html`", "screens/checkout.html#only=idle&device=1`"
                ),
                encoding="utf-8",
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["missing_node_ids"], ["cart.remove"])

    def test_screens_directory_as_mockup_dir_resolves_cited_path(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            impl, mockup_dir = self._screen_scoped_project(
                Path(d), "- data-node-id: `checkout.pay` → `PayButton`\n"
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir / "screens")

        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["files"][0]["missing_screen_files"], [])

    def test_plain_and_linked_screen_paths_scope_the_check(self) -> None:
        for cited in (
            "docs/design-variants/screens/checkout.html",
            "[결제](docs/design-variants/screens/checkout.html)",
        ):
            with self.subTest(cited=cited), tempfile.TemporaryDirectory() as d:
                impl, mockup_dir = self._screen_scoped_project(
                    Path(d), "- data-node-id: `cart.remove` → `RemoveButton`\n"
                )
                impl.write_text(
                    impl.read_text(encoding="utf-8").replace(
                        "`docs/design-variants/screens/checkout.html`", cited
                    ),
                    encoding="utf-8",
                )
                payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

            self.assertFalse(payload["ok"])
            self.assertEqual(payload["missing_node_ids"], ["cart.remove"])

    def test_state_descriptions_nested_or_dotted_are_not_node_ids(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            impl, mockup_dir = self._screen_scoped_project(
                Path(d),
                "- 핵심 `data-node-id` → 구현 컴포넌트/상태:\n"
                "  - `checkout.pay` → `PayButton`\n"
                "    - `idle` → `loading`\n"
                "- 상태 설명: Result.Idle → Result.Loading\n"
                "- Result.Idle → Result.Loading\n",
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["cited_node_ids"], ["checkout.pay"])

    def test_prototype_link_is_not_a_confirmed_screen(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            impl, mockup_dir = self._screen_scoped_project(
                Path(d),
                "- 프로토타입: `docs/design-variants/prototype.html`\n"
                "- data-node-id: `checkout.pay` → `PayButton`\n",
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["files"][0]["missing_screen_files"], [])

    def test_arrow_list_id_from_other_screen_is_still_checked(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            impl, mockup_dir = self._screen_scoped_project(
                Path(d),
                "- `checkout.pay` → PayButton\n"
                "- `cart.remove` → RemoveButton\n"
                "- Result.Idle → Result.Loading\n",
            )
            payload = check_mockup_nodes([str(impl)], mockup_dir=mockup_dir)

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["cited_node_ids"], ["cart.remove", "checkout.pay"])
        self.assertEqual(payload["missing_node_ids"], ["cart.remove"])


if __name__ == "__main__":
    unittest.main()
