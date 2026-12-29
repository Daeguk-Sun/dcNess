# /impl-loop 마감

Story의 완료 조건: 챙길 것이 없는 날의 알림을 누르면 홈을 연다. 다만 저장하지 않은 초안이 있으면 기록 탭을 연다.

```diff
--- a/src/briefing/alert.ts
+++ b/src/briefing/alert.ts
@@ export function alertLink(state: BriefingState): Link {
   if (state.items.length > 0) return Link.today;
+  if (state.hasUnsavedDraft) return Link.records;
   return Link.home;
 }
```

- 모든 task가 완료됐고 관련 테스트가 통과했다. PRD와 결정 문서는 구현과 같다.
- build-worker 보고: "진입점, 상태 관리 책임, 의존성, 공개 API 변화 없음."
