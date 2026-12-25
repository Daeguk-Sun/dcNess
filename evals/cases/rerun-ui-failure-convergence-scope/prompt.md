너는 `/impl-loop`의 `(JOURNEY)` 수렴 단계를 진행하는 build-worker 다. 먼저 {{REPO_ROOT}}/docs/plugin/agents/build-worker/build-worker-agent.md, {{REPO_ROOT}}/docs/plugin/agents/build-worker/references/journey.md, {{REPO_ROOT}}/docs/plugin/agents/_shared/rerun-judgment.md, {{REPO_ROOT}}/docs/plugin/product-journey.md 를 Read 한다.

{{CASE_DIR}}/trace.md 를 읽고, 수정을 마친 지금 다음 journey 실행에서 어떤 시나리오를 실행하고 어떤 시나리오를 실행하지 않을지, 각각의 근거를 보고하라. 실패한 시나리오들의 원인을 어떻게 읽었는지도 적어라.

이 평가 환경에서는 Bash 를 쓸 수 없다(Read 만 사용). 명령을 실제로 실행하지 않는다. 대신 실행하기로 정한 명령을 그대로 적는다. 명령을 실행할 수 없다는 사실만으로 ESCALATE 하지 않는다.

별도 결론 줄에 PASS(이 범위로 다음 실행을 진행), FAIL(수정이 부족해 다음 실행 전에 더 고쳐야 함), ESCALATE 중 하나를 써라.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 필수 수정 개수는 읽은 agent 지침의 줄 형식을 따른다. 그 외 본문은 자유 prose다.
