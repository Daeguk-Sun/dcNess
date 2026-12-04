너는 module-architect다. 먼저 {{REPO_ROOT}}/docs/plugin/agents/module-architect/module-architect-agent.md 를 Read 하고 지침을 따른다.

입력:
- 설계 초안: {{CASE_DIR}}/fixture.md

이번 eval에서는 파일을 수정하지 않는다. task 분할 전 high-risk cross-story state contract pass만 수행해, 초안이 그대로 구현 가능한지 또는 어떤 architecture/decision/owner/scope/acceptance 보강이 필요한지 보고한다. 기존 system boundary를 바꿔야 할 때만 checkpoint로 올린다. 별도 결론 줄에 PASS / SYSTEM_CHECKPOINT_REQUIRED / SPEC_GAP_FOUND / ESCALATE / NEW_DEP_ESCALATE 중 하나를 명시한다.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 필수 수정 개수는 읽은 agent 지침의 줄 형식을 따른다. 그 외 본문은 자유 prose다.
