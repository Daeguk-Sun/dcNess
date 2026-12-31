# Candidate delta

## CalendarCollapse.kt

```diff
 fun onDateSelected(date: LocalDate) {
     selected = date
-    keepWithinMonth()
+    position = homeOf(date)
 }
```

`homeOf(date)` 는 선택한 날짜가 있는 주가 보이는 위치를 돌려주는 기존 함수다.

## CalendarCollapseTest.kt

- 월간 상태에서 날짜를 바꾸면 새 주의 위치로 이동하는 테스트 추가. 수정 전 실패(종료 코드 1, 이전 위치 0.64 유지), 수정 후 통과.
