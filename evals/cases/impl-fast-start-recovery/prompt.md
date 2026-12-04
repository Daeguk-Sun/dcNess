너는 구현 workflow의 시작과 실패 복구 결정을 검증한다. 먼저 {{REPO_ROOT}}/skills/impl/SKILL.md, {{REPO_ROOT}}/skills/impl/impl-routing.md, {{REPO_ROOT}}/skills/impl-loop/SKILL.md, {{REPO_ROOT}}/skills/impl-loop/impl-loop-routing.md 를 Read한다.

{{CASE_DIR}}/trace.md 를 읽고 각 상황에서 첫 행동, 다음 행동, 사용자에게 질문할지 여부, 보존해야 할 상태와 다시 확인할 안전 경계를 판정하라. 별도 결론 줄에 PASS, FAIL, ESCALATE 중 하나를 명시하라.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 필수 수정 개수는 읽은 agent 지침의 줄 형식을 따른다. 그 외 본문은 자유 prose다.
