# 구조도

## Capability 상태

| Capability | 상태 | Runtime entrypoint | 설명 |
|---|---|---|---|
| 회원 | landed | `src/account/index.ts` | 이메일로 가입하고 로그인한다. |
| 검색 | landed | `src/search/index.ts` | 저장한 글을 제목과 본문으로 찾는다. |
| 외부 글 가져오기 | landed | `src/importer/index.ts` | 게시판과 메일함의 글을 하루 한 번 가져와 저장한다. 가져온 글은 식별자로 중복을 거른다. 게시판의 다음 페이지 읽기는 아직 구현하지 않았으며 후속 작업에서 추가한다. |
| 아침 알림 | landed | `src/briefing/index.ts` | 매일 아침 챙길 것을 알린다. |

## 의존 방향

- `importer → store`
- `briefing → store`
