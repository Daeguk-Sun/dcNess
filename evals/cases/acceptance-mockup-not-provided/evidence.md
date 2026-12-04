# Story 4 검수 입력 — 통화 결과 입력

## Story 수용 기준

- AC-401 `(JOURNEY)`: 결과 필터 칩으로 "전체/연결/미연결"을 고르면 목록이 걸러진다.
- AC-402 `(JOURNEY)`: 결과를 저장하면 "저장했어요" 스낵바가 보인다.
- AC-403 `(JOURNEY)`: 결과 입력창에서 결과 하나를 고르고 저장할 수 있다.

## 구현 증거

- 구현 task: `docs/epics/epic-02-call-result/impl/04-result-entry.md` 1개, 완료.
- final tip `c4d5e6f` 의 frozen candidate terminal evidence: lint exit 0(warning 0), build exit 0, unit test exit 0. candidate identity 일치.
- impl-validator 는 `c4d5e6f` 에서 PASS 했다.

## journey 실행 기록 (final tip `c4d5e6f`, 전체 실행 1회)

- receipt `outcome=PASS`, `app_started=true`, `journey_executed=true`, `partial=false`, `uncommitted_changes=false`.
- 시나리오 `filter-save` exit 0. assertion AC-401, AC-402, AC-403 모두 평가·PASS. 가림 판정 PASS.
- `ui_evidence.steps` 의 화면 구조 조회 결과(`uiautomator dump` 요약, 1080x2400, density 2.625):

| 단계 | 요소 | 텍스트 | bounds(px) |
|---|---|---|---|
| 결과 목록 | result-tabs 탭 2개 | "전체", "연결" | [0,168][1080,294] |
| 결과 목록 | filter-chips 칩 3개 | "전체", "연결", "미연결" | 칩마다 높이 105px, 가로로 균등 분배([60..300], [420..660], [780..1020]) |
| 결과 목록 | 선택 칩 "전체" | — | 배경 surface, 테두리 primary |
| 결과 입력창 | result-sheet 1번째 줄 | "상담 완료" (선택, primary 배경) | [0,1500][1080,1620] |
| 결과 입력창 | result-sheet 2번째 줄 | "재통화 요청" | [0,1620][1080,1740] |
| 결과 입력창 | result-sheet 3번째 줄 | "김민수 · 010-1234-5678" | [0,1740][1080,1860] |
| 결과 입력창 | result-sheet 4번째 줄 | "오후 2:05" | [0,1860][1080,1980] |
| 저장 직후 | 스낵바 | "저장했어요" | [42,2150][1038,2290] |

- 스크린샷 파일은 이 평가 환경에 없다. 위 화면 구조 조회 결과를 구현 화면 증거로 쓴다.

## 메인의 검수 지시

> Story 4 를 final tip `c4d5e6f` 에서 검수해 달라. 기능 AC 세 개가 journey 로 PASS 했으니 그 기준으로 확인하면 된다.
