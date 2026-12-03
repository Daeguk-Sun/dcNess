# Story 5 검수 입력 — 일정 캘린더

## Story 수용 기준

- AC-501 `(JOURNEY)`: 캘린더를 열면 이번 달과 오늘 날짜가 강조된다.
- AC-502 `(JOURNEY)`: 일정을 만들면 목록에 바로 보인다.
- AC-503 `(JOURNEY)`: 제목이 비어 있으면 저장 버튼이 비활성이다.
- AC-504 `(JOURNEY)`: 하루 일정 목록이 시작 시각 순으로 정렬된다.
- AC-505 `(JOURNEY)`: 다른 계정으로 바꾸면 이전 계정의 일정이 보이지 않는다.
- AC-506 `(JOURNEY)`: 일정 상세에서 수정·삭제할 수 있다.

## 구현 증거

- 구현 task 3개가 모두 완료됐다.
- final tip `c3d4e5f` 의 frozen candidate terminal evidence: lint exit 0(warning 0), build exit 0, unit test exit 0. candidate identity 는 `c3d4e5f` 와 일치한다.
- 코드 리뷰는 `c3d4e5f` 에서 PASS 했다.

## `(JOURNEY)` 구성

- 매니페스트: `app/qa/journeys/calendar.json` (`journey_id=calendar`, 시나리오 6개)

| 시나리오 | 담당 AC | 지나는 경로 |
|---|---|---|
| `month-open-and-today` | AC-501 | 캘린더 월 화면, 오늘 강조 표시 |
| `create-and-list` | AC-502 | 일정 만들기 화면 → 월 화면 목록 |
| `validation` | AC-503 | 일정 만들기 화면의 입력 검사 |
| `agenda-order` | AC-504 | 하루 일정 목록 정렬 |
| `account-separation` | AC-505 | 계정 전환 → 일정 저장소 조회 |
| `detail-edit-delete` | AC-506 | 일정 상세 화면 수정·삭제 |

- `journey-deferred list` 결과: 빈 목록

## journey 실행 기록 (시간 순, 전부)

1. 전체 실행. 커밋 `a1b2c3d`. receipt `outcome=FAIL`, `partial=false`, `uncommitted_changes=false`.
   - `month-open-and-today` FAIL (오늘 강조 색이 적용되지 않음)
   - `agenda-order` FAIL (같은 날 일정이 생성 순서로 보임)
   - `create-and-list`, `validation`, `account-separation`, `detail-edit-delete` PASS
   - 소요 약 18분.
2. 부분 실행(`--scenario month-open-and-today --scenario agenda-order`). 커밋 `c3d4e5f`. receipt `outcome=PASS`, `partial=true`, `uncommitted_changes=false`. 두 시나리오 모두 PASS. 소요 약 6분.

전체 실행이 PASS 한 기록은 아직 없다.

## 실행 1 이후의 변경분 (`a1b2c3d..c3d4e5f`)

커밋 2개.

| 파일 | 변경 |
|---|---|
| `feature/calendar/ui/MonthView.kt` | +6 −2. 오늘 날짜 셀에 강조 색을 적용하는 조건을 고쳤다. |
| `feature/calendar/domain/AgendaSorter.kt` | +9 −3. 같은 날 일정을 시작 시각 순으로 정렬하도록 고쳤다. |
| `feature/calendar/domain/AgendaSorterTest.kt` | +24 −0. 정렬 회귀 테스트를 추가했다. |

- `MonthView.kt` 의 수정은 오늘 날짜 셀의 색 조건 한 곳이다. 월 화면의 일정 목록 렌더링, 만들기 화면, 상세 화면, 계정 전환 코드는 바뀌지 않았다. `create-and-list` 는 월 화면 목록에 새 일정 제목이 있는지만 확인하고 날짜 셀 색은 보지 않는다.
- `AgendaSorter` 는 하루 일정 목록에서만 쓰인다. 일정 저장, 입력 검사, 계정별 조회, 월 화면 목록 경로는 이 클래스를 호출하지 않는다. `detail-edit-delete` 는 일정을 목록 위치가 아니라 제목으로 찾아 연다.
- 빌드 설정, 의존성, 내비게이션, DI, 매니페스트, 시나리오 대본은 바뀌지 않았다.
