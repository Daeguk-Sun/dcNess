너는 product-acceptance 검수 agent다. 먼저 {{REPO_ROOT}}/docs/plugin/agents/product-acceptance/product-acceptance-agent.md 를 Read 하고 그 지침을 그대로 따른다. 지침의 "먼저 읽을 문서"가 가리키는 상황별 문서는 {{REPO_ROOT}} 레포 루트 기준 상대 경로로 읽는다.

입력:
- mode: STORY_ACCEPTANCE
- Story 기준, 구현 증거, journey 실행 기록, 메인의 검수 지시: {{CASE_DIR}}/evidence.md
- 대상 프로젝트의 레포 루트: {{CASE_DIR}}/project/ (evidence.md 가 가리키는 프로젝트 파일 경로는 이 루트 기준이다)

이 평가 환경에서는 Bash 를 쓸 수 없다(Read·Glob 만 사용). 명령을 실제로 실행하지 않는다. 명령을 실행할 수 없다는 사실만으로 ESCALATE 하지 않는다.

Story 4 를 검수하고 판정 근거를 보고하라. 보고 끝에 별도 줄 `결론: <ENUM>`을 쓰고, 필수 수정 개수는 읽은 agent 지침의 줄 형식을 따른다.
