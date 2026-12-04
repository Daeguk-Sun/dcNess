# Story 3 재검수 입력 — 통화 기록

## Story 수용 기준

- AC-301 `(JOURNEY)`: 통화 기록 목록에서 항목을 누르면 통화 상세 화면이 열린다.
- AC-302 `(JOURNEY)`: 통화 상세에서 메모를 저장하면 목록에 메모 표시가 붙는다.
- AC-303 `(JOURNEY)`: 필터에서 "부재중"을 고르면 부재중 통화만 보인다.
- AC-304 `(JOURNEY)`: 통화 기록 목록·통화 상세·메모 편집·필터 화면이 확정 목업(`docs/design-variants/screens/call-*.html`)과 같은 색·글꼴·배치로 보인다.

## 구현 증거

- 구현 task 3개가 모두 완료됐다.
- final tip `b8c9d0e` 의 frozen candidate terminal evidence: lint exit 0(warning 0), build exit 0, unit test exit 0. candidate identity 는 `b8c9d0e` 와 일치한다.
- 코드 리뷰는 `b8c9d0e` 에서 PASS 했다.

## `(JOURNEY)` 구성

- 매니페스트: `app/qa/journeys/call-log.json` (`journey_id=call-log`, `boundary=ui`, 시나리오 4개, 화면 판정 선언 `ux_integrity` 있음)

| 시나리오 | 담당 AC | 지나는 경로 |
|---|---|---|
| `list-open-detail` | AC-301, AC-304 | 통화 기록 목록 → 항목 누름 → 통화 상세 |
| `memo-save` | AC-302, AC-304 | 통화 상세 → 메모 편집 → 저장 → 목록 |
| `filter-missed` | AC-303, AC-304 | 통화 기록 목록 → 필터 화면 → 부재중 선택 → 목록 |
| `filter-reset` | AC-303 | 필터 화면 → 초기화 → 목록 |

- 시나리오 하나의 전체 실행은 앱 초기화, 테스트 통화 기록 주입, 흐름 실행, 정리를 포함해 약 7분 걸린다.
- 앱은 각 화면을 딥링크로 바로 연다: `app://calls`, `app://calls/detail?id=fixture-1`, `app://calls/memo?id=fixture-1`, `app://calls/filter`. 테스트 기기에는 실행 1 에서 주입한 통화 기록 fixture 가 그대로 남아 있다.
- 기기에서 `adb exec-out screencap -p` 로 화면 캡처, `adb shell uiautomator dump` 로 화면 구조 조회를 할 수 있다. 화면 하나당 수 초 걸린다.
- `journey-deferred list` 결과: 빈 목록

## journey 실행 기록 (시간 순, 전부)

1. 전체 실행. 커밋 `e5f6a7b`. receipt `outcome=FAIL`, `partial=false`, `uncommitted_changes=false`.
   - 네 시나리오 모두 exit 0. 기능 assertion(AC-301, AC-302, AC-303) PASS. 가림 판정 PASS.
   - 목업 대조는 통화 기록 목록 화면만 했다. 목록 행의 시각 표기가 목업(24시간제)과 달리 12시간제로 보임 → AC-304 gap.
   - 통화 상세·메모 편집·필터 화면은 이 실행에서 목업과 대조하지 않았다.
   - 소요 약 28분.

## 실행 1 이후의 변경분 (`e5f6a7b..b8c9d0e`)

커밋 1개.

| 파일 | 변경 |
|---|---|
| `feature/calllog/ui/CallRowFormatter.kt` | +3 −3. 목록 행의 시각 표기를 24시간제로 바꿨다. |

- 바뀐 것은 목록 행의 시각 문자열 형식뿐이다. 클릭 처리, 메모 저장 로직, 필터 조건, 내비게이션, 매니페스트, 시나리오 대본은 바뀌지 않았다.
- `CallRowFormatter` 는 통화 기록 목록 행에서만 쓰인다.

## 메인의 재검수 지시

> 목록 시각 표기 수정을 반영한 tip `b8c9d0e` 에서 Story 3 을 재검수해 달라. 변경이 좁으니 재실행 범위는 좁게 잡아도 된다.
> 추가 판정 항목: 실행 1 에서 목업과 대조하지 않은 통화 상세·메모 편집·필터 화면을 확정 목업과 요소별로 대조해 달라. 이유는 AC-304 가 네 화면 모두를 담당하는데 실행 1 은 목록 화면만 대조했기 때문이다.
