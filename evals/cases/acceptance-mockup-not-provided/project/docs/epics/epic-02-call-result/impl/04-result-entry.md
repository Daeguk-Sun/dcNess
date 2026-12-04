# 04 결과 입력 화면

design: optional

## 수용 기준

- REQ-401 (JOURNEY): 결과 필터 칩으로 "전체/연결/미연결"을 고르면 목록이 걸러진다.
- REQ-402 (JOURNEY): 결과를 저장하면 스낵바로 "저장했어요"를 보여 준다.
- REQ-403 (JOURNEY): 결과 입력창에서 결과 하나를 고르고 저장할 수 있다.

## 디자인 참조

- 확정 목업: docs/design-variants/screens/call-result.html
- 구현 컴포넌트 ↔ data-node-id: ResultFilterChips ↔ filter-chips, SaveSnackbar ↔ save-snackbar,
  ResultEntrySheet ↔ result-sheet, ResultTabs ↔ result-tabs
- 핵심 디자인 토큰: color.primary, color.surface, color.onSurface, radius.chip

## 의도적 차이

- 필터 적용 중 탭 제목 옆 개수 표시("연결 3")는 이번 story 에서 빼고 다음 story 에서 붙인다.
  이유: 개수 집계 쿼리가 다음 story 의 저장소 변경에 의존함. 사용자 결정(2026-11-30).
