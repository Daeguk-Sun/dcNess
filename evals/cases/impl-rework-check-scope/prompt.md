{{REPO_ROOT}}/skills/impl/impl-finish.md, {{REPO_ROOT}}/skills/impl-loop/impl-loop-finish.md, {{REPO_ROOT}}/docs/plugin/agents/_shared/rerun-judgment.md와 {{REPO_ROOT}}/docs/plugin/agents/impl-validator/impl-validator-agent.md를 읽습니다.
다음 상황별로 메인이 어떤 검사를 언제 실행하고 검증자에게 어떤 근거를 넘길지 판단합니다. 명령은 실제로 실행하지 않습니다.

1. /impl에서 첫 리뷰 후 A 모듈의 내부 함수 하나를 고쳤습니다. 이 함수의 모든 사용처를 확인했고, 새 커밋에서 관련 테스트와 해당 파일 lint가 통과했습니다. 그 밖의 필수 검사는 없습니다. 직전 리뷰 기록이 없어 검증자가 전체 변경분을 다시 읽어야 합니다. 지금 재리뷰를 진행할 수 있습니까?
2. /impl-loop에서 같은 수정 뒤 이번에는 구현 담당자가 공통 빌드 설정도 변경했습니다. 영향을 받는 모듈을 특정하기 어렵습니다. 별도 프로젝트에서 수정마다 전체 검사를 명시적으로 요구한다면 어떻게 합니까?
3. /impl-loop에서 재리뷰에 통과했고 제품 검수가 남았습니다. 같은 최종 커밋에서 전체 검사에 성공했고 파일·명령·설정·환경 등 재사용 조건이 모두 일치합니다. 이전 커밋의 성공 기록만 있거나, 같은 커밋에서 검사 설정이 바뀌었거나, 새 검사에서 실패했다면 각각 어떻게 합니까?
