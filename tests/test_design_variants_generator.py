"""Synthetic confirmed mockup and flow fixtures for deployed CI tests."""
from __future__ import annotations

import textwrap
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
