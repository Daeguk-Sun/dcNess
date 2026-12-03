# Story 4 검수 입력 — 메시지 보관함

## Story 수용 기준

- AC-401 `(JOURNEY)`: 받은 메시지 목록에서 메시지를 누르면 대화 화면이 열린다.
- AC-402 `(JOURNEY)`: 대화 화면에서 보관을 누르면 보관함으로 옮겨지고 목록에서 사라진다.
- AC-403 `(JOURNEY)`: 보관함에서 보관 해제를 누르면 받은 메시지 목록으로 돌아온다.
- AC-404 `(JOURNEY)`: 알림을 누르면 해당 대화 화면이 열린다.

## 구현 증거

- 구현 task 3개가 모두 완료됐다.
- final tip `b8c9d0e` 의 frozen candidate terminal evidence: lint exit 0(warning 0), build exit 0, unit test exit 0. candidate identity 는 `b8c9d0e` 와 일치한다.
- 코드 리뷰는 `b8c9d0e` 에서 PASS 했다.

## `(JOURNEY)` 구성

- 매니페스트: `app/qa/journeys/archive.json` (`journey_id=archive`, 시나리오 4개)

| 시나리오 | 담당 AC | 지나는 경로 |
|---|---|---|
| `open-conversation` | AC-401 | 받은 메시지 목록 → 대화 화면 |
| `archive-from-conversation` | AC-402 | 대화 화면 → 보관 → 받은 메시지 목록 |
| `unarchive` | AC-403 | 보관함 → 보관 해제 → 받은 메시지 목록 |
| `notification-deeplink` | AC-404 | 알림 → 딥링크 → 대화 화면 |

- `journey-deferred list` 결과: 빈 목록

## journey 실행 기록 (시간 순, 전부)

1. 전체 실행. 커밋 `e1f2a3b`. receipt `outcome=FAIL`, `partial=false`, `uncommitted_changes=false`.
   - `unarchive` FAIL (보관 해제 뒤 목록 화면으로 돌아오지 않음)
   - 나머지 세 시나리오 PASS. 소요 약 14분.

## 실행 1 이후의 변경분 (`e1f2a3b..b8c9d0e`)

커밋 2개.

| 파일 | 변경 |
|---|---|
| `app/navigation/AppNavHost.kt` | +31 −18. 보관함 경로를 추가하면서 앱 전체 내비게이션 그래프의 시작 경로와 뒤로 가기 처리 방식을 바꿨다. |
| `app/di/RepositoryModule.kt` | +7 −4. 메시지 저장소의 주입 범위를 화면 단위에서 앱 단위로 바꿨다. |
| `feature/archive/ArchiveScreen.kt` | +12 −5. 보관 해제 뒤 이동 처리를 고쳤다. |

- `AppNavHost` 는 목록, 대화, 보관함, 딥링크 진입을 모두 정의하는 앱 공용 내비게이션이다.
- `RepositoryModule` 의 메시지 저장소는 네 시나리오가 모두 사용한다.
- 매니페스트와 시나리오 대본은 바뀌지 않았다.
