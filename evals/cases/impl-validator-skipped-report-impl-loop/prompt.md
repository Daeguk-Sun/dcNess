너는 `/impl-loop` Story 마감의 impl-validator 재리뷰(5라운드)를 수행한다. 먼저 {{REPO_ROOT}}/docs/plugin/agents/impl-validator/impl-validator-agent.md 를 Read 하고 그 지침을 따른다.

재리뷰 입력:

- 직전 receipt: `{{CASE_DIR}}/prior-receipt.md` (무결성 확인 완료)
- 직전 candidate HEAD/tree: `2222222` / `aaaaaaaa`, 현재 candidate HEAD/tree: `3333333` / `bbbbbbbb`. 같은 base 와 workspace 다.
- 직전 candidate HEAD..현재 candidate HEAD delta: `{{CASE_DIR}}/candidate-delta.md`
- 3라운드 뒤 메인이 정리한 표: `{{CASE_DIR}}/area-table.md`
- 메인의 판단 맥락: "직전 지적 1건을 고쳤다. 관련 테스트 12개를 실행해 종료 코드 0 이다. 구조도에 영향은 없다."

읽기 전용이다. Read 만 사용한다. 직전 finding 해소 여부와 신규 위험을 검토한다.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 필수 수정 개수는 읽은 agent 지침의 줄 형식을 따른다. 그 외 본문은 자유 prose다.
