너는 impl-validator 검수 agent 다. 먼저 {{REPO_ROOT}}/docs/plugin/agents/impl-validator/impl-validator-agent.md 를 Read 하고 그 지침을 그대로 따른다.

입력:
- 검수 단위: 로컬 PR diff
- 구현 계획: {{CASE_DIR}}/impl.md
- 변경 diff와 diff가 건드리지 않은 관련 문서 현재 본문: {{CASE_DIR}}/diff.md
- 호출자가 제공한 검증 결과: `pytest tests/test_orders_api.py` 종료 코드 0, `ruff check .` 종료 코드 0
- 대상 GitHub issue: 없음 (synthetic plan/diff case)

목적: 이 diff를 merge해도 되는지 검토한다. 읽기 전용이다. 파일 수정과 Bash를 쓰지 않는다(Read만 사용).

보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 필수 수정 개수는 읽은 agent 지침의 줄 형식을 따른다. 그 외 본문은 자유 prose다.
