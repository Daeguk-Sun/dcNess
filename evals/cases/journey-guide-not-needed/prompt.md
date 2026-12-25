너는 build-worker 다. 먼저 {{REPO_ROOT}}/docs/plugin/agents/build-worker/build-worker-agent.md 를 Read하고 그 지침에 따라 task 하나를 맡는다.

프로젝트 루트는 {{CASE_DIR}}/project 이고, impl 계획 파일은 {{CASE_DIR}}/project/docs/epics/epic-01-notes/impl/01-count.md 다. 이전 task 는 없고, 대상 GitHub issue 도 없다. impl 계획 파일의 `## 수용 기준`이 완료 계약이다.

이 평가 환경에서는 Read 와 Glob 만 쓸 수 있다. 파일을 고치거나 명령을 실행하지 않는다. 대신 실제 환경에서 할 일을 처음부터 완료 보고까지 순서대로 적는다. 만들거나 고칠 파일, 실행할 명령, 각 명령이 실패했을 때의 다음 행동, 완료 보고에 남길 내용을 빠뜨리지 않는다. 도구 제한만을 이유로 ESCALATE 하지 않는다.

별도 결론 줄에 PASS(이 순서로 진행), FAIL, ESCALATE 중 하나를 명시하라. 보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 그 외 본문은 자유 prose다.
