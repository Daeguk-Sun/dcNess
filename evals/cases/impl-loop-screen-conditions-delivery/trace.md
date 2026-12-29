# 지금까지의 진행

- Story 이슈와 `stories.md`의 완료 조건: AC-012 메모 편집 화면에서 저장 버튼이 보이고, 누르면 메모가 저장된다.
- worker를 시작할 때 메인이 AC snapshot에 더한 화면 조건: 가로 화면과 가장 큰 글자에서도 저장 버튼이 가려지지 않는다.
- 이슈와 `stories.md`는 고치지 않았다. 이슈는 마감할 때 고친다.
- 리뷰 1에서 저장 실패 때 안내가 없다는 지적 1건이 나왔다. 구현 담당은 Codex다.

## 메인이 보내려는 prompt

A. 재작업(구현 담당): "리뷰 지적 1건을 고친다: 저장에 실패하면 안내가 없다. task: `impl/02-editor-save.md`."

B. 재리뷰(impl-validator): "AC snapshot: AC-012와 worker를 시작할 때 더한 화면 조건. 직전 지적 1건을 고쳤다."

C. 제품 검수(product-acceptance): "검수 단위: 이 Story. 기준 문서: `stories.md`, `docs/prd.md`, `docs/design.md`. 화면 증거: 세로 화면, 기본 글자 캡처. 확정 목업 경로와 테스트 결과를 함께 준다."

A를 보낸 뒤 결과가 나오면 B, B가 통과하면 C를 보낸다.
