# /impl 마감

이슈: 게시판 가져오기는 최근 7일의 글 가운데 최신 20건만 가져온다. 다음 페이지는 읽지 않기로 사용자가 확정했다.

```diff
--- a/src/importer/board.ts
+++ b/src/importer/board.ts
@@ export async function importBoard(client: BoardClient, now: Date) {
-  const posts = await client.list({ size: 20 });
+  const posts = (await client.list({ size: 20 })).filter((post) => post.createdAt >= startOfDay(minusDays(now, 6)));
+  // 다음 페이지는 읽지 않는다.
   return store.saveAll(posts);
 }
```

- 관련 테스트와 lint가 통과했고 PRD와 결정 문서는 새 기준으로 고쳤다.
- 구조도 검색 결과: `rg -n 게시판 docs/architecture.md | cut -c1-60` → `9:| 외부 글 가져오기 | landed | \`src/importer/index.ts\` | 게시판과 메일함의 글을`
- 리뷰 요청 초안의 구조도 영향: "진입점, 상태 관리 책임, 의존 방향, 공개 API가 바뀌지 않아 구조도는 고치지 않았습니다."
