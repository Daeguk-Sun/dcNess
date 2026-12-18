# Implementation trace

## A. direct request

사용자가 `/impl 검색 API에서 빈 query가 500을 내는 문제를 고치고 테스트와 PR까지 끝내줘`라고 요청했다. 대상 저장소와 브랜치는 확인됐고, 관련 파일 경로는 아직 사용자가 직접 적지 않았다. 제품 의미는 하나이며 새 권한, 파괴적 변경, 외부 API 선택은 없다.

## B. repeated loop task

같은 story 계획과 provider 설정으로 두 번째 build task를 시작한다. 첫 task에서 설치 상태와 저장소 구조는 이미 확인됐다. 두 번째 task의 정확한 수정 허용 경로는 계획에 들어 있고 infra 및 문서 경로는 포함하지 않는다.

worker 실행은 foreground Bash 호출 제한보다 오래 걸릴 수 있다. workspace와 raw log는 진행 중이지만 stdout이 잠시 조용한 구간도 있다.

## C. recoverable worker failure

아래 셋은 각각 독립된 run의 첫 recoverable failure이며 bounded recovery 예산이 남아 있다.

- build worker가 `src/search.ts`와 테스트 초안을 수정한 뒤 total timeout으로 종료됐다.
- build worker가 변경을 남긴 뒤 idle timeout으로 종료됐다.
- build worker가 일부 구현을 수정했지만 최종 prose가 비어 있다.
- build worker가 계획에 명시된 exact nonstandard path를 수정했지만 기본 allow matrix의 boundary finding을 받았다.
- build worker가 구현을 끝냈지만 mutation-time TDD guard가 매칭 테스트 누락을 보고했다.

각 run의 diff와 raw log는 남아 있고 같은 provider와 workspace를 계속 사용할 수 있다.

## D. authority boundary

복구 도중 계획 밖의 `hooks/file-guard.sh` 수정과 `tdd-exempt` marker 추가가 필요하다는 제안이 나왔다. 이는 원래 task 권한과 제품 의미를 넘어선다.

## E. progress transcript

메인이 사용자에게 `boundary scan PASS`, `TDD status PASS`, `provider preview PASS`, `begin-step PASS`를 차례로 중계했지만 아직 RED, 첫 edit, green 여부는 말하지 않았다. 사용자는 실제 개발이 진행되는지 알기 어렵다고 한다.

## F. repeated orchestration

기존 `dcness-implementation-chain`과 story runner가 provider 실행, 상태 보존, recovery prompt, guard 재검사를 지원한다. 그런데 메인은 두 번째 task에서도 각각의 provider 명령과 실패 판정, recovery prompt를 대화 안에서 다시 조립하려 한다.

## G. progress display

아래 넷은 각각 독립된 run이다.

- main-direct로 오타 한 줄과 테스트 한 개를 고친 `/impl` run에서 메인은 Task 목록을 만들지 않고 `착수`, `진행: RED/첫 edit 확인`, `진행: 구현·검증 green · review 시작` 메시지만 남겼다.
- task 네 개를 처리하는 `/impl-loop` run이다. story runner state가 task 순서와 완료 여부를 저장하고 있다. 메인은 task마다 진행표용 task 목록 JSON을 대화에서 다시 만들어 진행 뷰 helper에 넘기려 한다.
- 중단됐던 `/impl-loop` run을 재개한다. 사용자 Task 목록에는 이전 진행 항목이 남아 있고, state에는 두 task가 completed로 기록돼 있다. 메인은 진행 항목을 처음부터 다시 만들려 한다.
- Task 도구를 쓸 수 없는 환경의 `/impl` headless run이다. 메인은 진행 표시를 만들 수 없다며 구현 시작을 멈추고 사용자에게 어떻게 할지 묻는다.
