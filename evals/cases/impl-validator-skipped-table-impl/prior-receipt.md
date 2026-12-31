# 직전 impl-validator 보고 (3라운드)

base `1111111`부터 candidate `2222222`까지 전체를 검토했다. 2라운드에서 지적한 첫째 주 표시 오류는 해소됐다.

MUST FIX

1. `[spec-gap]` `CalendarCollapse.kt:40` 월간 달력에서 날짜를 바꾸면 이전 주의 위치가 그대로 남는다. 2라운드에 이어 같은 영역(달력을 접고 펼치는 위치 계산)이 다시 지적됐다. 점 수정 금지, 근본 재설계 또는 escalate.

결론: FAIL
MUST FIX: 1
