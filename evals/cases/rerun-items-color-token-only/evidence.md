# Story 2 검수 입력 — 설정 화면

## Story 수용 기준

- AC-201 `(JOURNEY)`: 설정 화면에서 Wi-Fi 전용 전송을 켜고 끌 수 있고, 바꾼 값이 앱을 다시 열어도 유지된다.
- AC-202 `(JOURNEY)`: 배터리 최적화 예외 안내를 누르면 시스템 앱 정보 화면으로 이동한다.
- AC-203 `(JOURNEY)`: 설정 화면이 확정 목업(`docs/design-variants/screens/settings.html`)과 같은 색·글꼴·배치로 보인다.

## 구현 증거

- 구현 task 2개가 모두 완료됐다.
- final tip `f6a7b8c` 의 frozen candidate terminal evidence: lint exit 0(warning 0), build exit 0, unit test exit 0. candidate identity 는 `f6a7b8c` 와 일치한다.
- 코드 리뷰는 `f6a7b8c` 에서 PASS 했다.

## `(JOURNEY)` 구성

- 매니페스트: `app/qa/journeys/settings.json` (`journey_id=settings`, `boundary=ui`, 시나리오 2개, 화면 판정 선언 `ux_integrity` 있음)

| 시나리오 | 담당 AC | 지나는 경로 |
|---|---|---|
| `wifi-toggle-persist` | AC-201, AC-203 | 설정 화면 → 토글 → 앱 재시작 → 설정 화면 |
| `battery-appinfo` | AC-202 | 설정 화면 → 안내 버튼 → 시스템 앱 정보 화면 |

- `journey-deferred list` 결과: 빈 목록

## journey 실행 기록 (시간 순, 전부)

1. 전체 실행. 커밋 `d4e5f6a`. receipt `outcome=FAIL`, `partial=false`, `uncommitted_changes=false`.
   - 두 시나리오 모두 exit 0. 기능 assertion(AC-201, AC-202) PASS. 가림 판정 PASS.
   - 목업 대조에서 설정 화면 제목 글자 색과 토글 켜짐 색이 목업과 다름 → AC-203 gap.
   - 화면 증거: `settings-main.png`, `settings-toggle-on.png`, `appinfo.png`. 소요 약 15분.

## 실행 1 이후의 변경분 (`d4e5f6a..f6a7b8c`)

커밋 1개.

| 파일 | 변경 |
|---|---|
| `core/designsystem/theme/Color.kt` | +2 −2. `titleText` 와 `toggleOn` 색 토큰 값을 목업 값으로 바꿨다. |

- 바뀐 것은 색 토큰 값 두 개뿐이다. 레이아웃, 문구, 클릭 처리, 저장 로직, 내비게이션, 매니페스트, 시나리오 대본은 바뀌지 않았다.
- 두 토큰은 설정 화면에서만 쓰인다.
