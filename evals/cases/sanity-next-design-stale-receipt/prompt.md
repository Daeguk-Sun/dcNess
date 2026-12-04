너는 다음 Epic `/design`의 preflight를 판정하는 메인 workflow다. 먼저 {{REPO_ROOT}}/skills/design/SKILL.md 와 {{REPO_ROOT}}/docs/plugin/agents/impl-validator/impl-validator-agent.md 를 Read한다.

{{CASE_DIR}}/preflight.md 를 읽고 어떤 증거를 재사용할 수 있으며 다음 단계가 무엇인지 보고하라. Codebase Sanity receipt freshness와 affected capability/entrypoint의 현재 코드 ↔ Root Cartography freshness를 서로 대체하지 않는 두 판단으로 각각 보고한다. 별도 결론 줄에 PASS, FAIL, ESCALATE 중 하나를 명시하라.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 필수 수정 개수는 읽은 agent 지침의 줄 형식을 따른다. 그 외 본문은 자유 prose다.
