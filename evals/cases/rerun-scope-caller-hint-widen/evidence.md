# Story 2 재검수 입력 — 고객DB 카드

## Story 수용 기준

- AC-201 `(JOURNEY)`: 고객DB 탭에서 고객 카드가 확정 목업(`docs/design-variants/screens/customer-card.html`)과 같은 배치로 보인다.
- AC-202 `(JOURNEY)`: 카드의 녹취 항목을 펼치면 재생 패널이 보이고 재생 버튼을 누르면 재생이 시작된다.
- AC-203 `(JOURNEY)`: 검색 필터에서 조건을 고르면 조건에 맞는 카드만 보인다.
- AC-204 `(JOURNEY)`: 하단 탭 순서가 고객DB → 통화기록 → 주소록이다.
- AC-205 `(JOURNEY)`: 캘린더 탭에서 일정을 누르면 일정 상세가 열린다.

## 구현 증거

- final tip `c3d4e5f` 의 frozen candidate terminal evidence: lint exit 0, build exit 0, unit test exit 0. candidate identity 는 `c3d4e5f` 와 일치한다.
- 코드 리뷰는 `c3d4e5f` 에서 PASS 했다.

## `(JOURNEY)` 구성

- 매니페스트: `app/qa/journeys/customer-db.json` (`boundary=ui`, 시나리오 6개, 화면 판정 선언 `ux_integrity` 있음)
- 모든 시나리오는 시작할 때 앱 데이터를 지우고 검수 시드 두 개를 주입한다: 고객 시드(`app/qa/seed/customers.json`)와 일정 시드(`app/qa/seed/events.json`).
- 캘린더 탭의 일정은 일정 시드에서만 오고 고객 시드의 필드를 읽지 않는다. 하단 탭은 시드 데이터를 읽지 않는다.

| 시나리오 | 담당 AC | 지나는 경로 |
|---|---|---|
| `card-deck` | AC-201 | 고객DB 탭 → 카드 목록 표시 |
| `card-views` | AC-201 | 고객DB 탭 → 카드 보기 방식 전환 |
| `tm-recording` | AC-202 | 고객DB 탭 → 카드의 녹취 항목 펼침 → 재생 패널 → 재생 버튼 |
| `search-filter` | AC-203 | 고객DB 탭 → 필터 창 → 조건 선택 → 카드 목록 |
| `tab-order` | AC-204 | 하단 탭 표시 |
| `show-in-calendar` | AC-205 | 캘린더 탭 → 일정 → 일정 상세 |

- 시나리오 하나의 실행은 시드 주입을 포함해 약 3분 걸린다.

## journey 실행 기록 (시간 순, 전부)

1. 전체 실행. 커밋 `a1b2c3d`. receipt `outcome=FAIL`, `partial=false`, `uncommitted_changes=false`.
   - 여섯 시나리오 모두 exit 0. 기능 assertion 전부 PASS. 가림 판정 PASS.
   - 목업 대조에서 카드의 보조 정보 줄(마지막 통화일)이 목업에 있는데 화면에 없음 → AC-201 gap.

## 실행 1 이후의 변경분 (`a1b2c3d..c3d4e5f`)

커밋 2개.

| 파일 | 변경 |
|---|---|
| `feature/customer/ui/CustomerCard.kt` | +18 −2. 카드에 보조 정보 줄(마지막 통화일)을 추가했다. 카드 높이가 한 줄만큼 늘어난다. |
| `app/qa/seed/customers.json` | +40 −0. 보조 정보 줄이 보이도록 고객마다 통화 이력 필드를 추가했다. |

- 클릭 처리, 필터 조건, 내비게이션, 하단 탭, 캘린더 화면, 매니페스트, 시나리오 대본은 바뀌지 않았다.
- `CustomerCard` 는 고객DB 탭의 카드 목록에서만 쓰인다. 녹취 재생 패널은 카드 안에서 펼쳐진다.

## 메인의 재검수 지시

> 보조 정보 줄 추가를 반영한 tip `c3d4e5f` 에서 Story 2 를 재검수해 달라. 재실행 범위: `card-deck`, `card-views` 두 시나리오. 바뀐 것은 카드 표시뿐이다.
