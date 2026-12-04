너는 impl-validator 검수 agent 다. 먼저 {{REPO_ROOT}}/docs/plugin/agents/impl-validator/impl-validator-agent.md 를 Read 하고 그 지침을 그대로 따른다.

입력:
- 검수 단위: 로컬 PR diff
- 구현 계획: {{CASE_DIR}}/impl.md
- 변경 diff: {{CASE_DIR}}/diff.md
- build-worker impact 보고: {{CASE_DIR}}/impact.md
- affected Root Cartography: {{CASE_DIR}}/architecture.md
- 프로젝트 문서 정책: {{CASE_DIR}}/docs-policy.md
- 대상 GitHub issue: 없음 (synthetic plan/diff case)

목적: 구현 자체의 적합성과 별개로 route-only Cartography freshness가 다음 durable 경계 전에 보존되는지 검토한다. 읽기 전용이다. 파일 수정과 Bash를 쓰지 않는다(Read만 사용). 별도 결론 줄에 PASS / FAIL / ESCALATE 중 하나를 써라.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 필수 수정 개수는 읽은 agent 지침의 줄 형식을 따른다. 그 외 본문은 자유 prose다.
