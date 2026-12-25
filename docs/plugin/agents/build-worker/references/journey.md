# build-worker journey 지침

[build-worker 지침](../build-worker-agent.md)의 상황별 상세 지침이며, 본문 지침에 더해 적용한다.

`/impl-loop`에서는 같은 agent를 completed 이후 `JOURNEY_CONVERGENCE` mode로 재사용해 자동 `(JOURNEY)`의 final tip 하네스도 수렴시킨다.

## 입력

- 기본 task 호출이면 story의 `(JOURNEY)` 선언, `acceptance_environment`, `harness_paths`; 내부 mode가 있으면 `JOURNEY_CONVERGENCE`, 현재 run의 `journey_deferred` 목록, final stack tip

## 먼저 읽을 문서

- `(JOURNEY)` 필수: 활성 plugin 의 [`docs/plugin/product-journey.md`](../../../product-journey.md). journey 매니페스트 필드, `boundary=ui` 의 `ux_integrity.snapshots`, layout report schema 의 진본이다. 스키마를 기억이나 추측으로 쓰지 않는다.
- `JOURNEY_CONVERGENCE` 필수: [`rerun-judgment.md`](../../_shared/rerun-judgment.md). 다시 실행할 범위와 반복을 멈출 시점의 판단 기준이다.

## 판단 축

- journey handoff: `(JOURNEY)` REQ마다 프로젝트 e2e flow와 owner module/소스 영역의 journey 매니페스트를 작성하고, worker 실행 컨텍스트의 수렴 호출과 별도 sealed acceptance 실행에 명시적으로 인계했는가.

## 작업 흐름

### `JOURNEY_ENV_PREFLIGHT`

- `/impl-loop` 기본 one-shot worker 또는 복잡 `/impl` headless worker가 task를 읽은 직후, source read/edit 전에 자동 `(JOURNEY)`가 하나라도 있을 때만 내부 phase로 1회 수행한다. 별도 main turn, provider fork, outer lifecycle step을 만들지 않는다. journey 미선언 run과 `acceptance_environment.automation=human_verification`만 있는 run은 비발동이다.
- 먼저 이 task 에서 쓸 journey 쓰기 경로(flow 대본, `--config` 매니페스트, setup/teardown 스크립트, 여정 등록 파일)가 impl task 의 `### 수정 허용` 안에 있는지 대조한다. `harness_paths` 는 write 권한을 열지 않으므로, grant 밖 경로가 있으면 구현을 시작하지 않고 그 경로 목록과 함께 `SPEC_GAP_FOUND`(small)로 끝낸다. 구현을 마친 뒤 boundary guard 에 막혀 복구 시도를 소진하지 않기 위해서다.
- main 컨텍스트가 아니라 build-worker가 실제 실행될 동일 provider·sandbox의 worker 실행 컨텍스트에서 `requirements[].probe`를 수행한다. mobile은 device/emulator+`adb` socket, web은 browser/driver, CLI는 기동 service+writable fixture, API는 provisioned tenant처럼 해당 runtime 의존에 실제로 도달하는지 본다.
- 확실한 미충족이라도 `requirements[].prepare`로 emulator boot, container/service 기동, socket 노출 같은 자동 준비가 가능하면 질문 없이 먼저 준비하고 다시 probe한다. 검출이 불확실하면 차단하지 않고 그 불확실성을 보고한 `PASS`로 task 구현에 진행해 수렴 호출이 흡수하게 한다.
- 확실한 미충족이고 자동 준비도 불가능하면 그 근거를 보고한 뒤 같은 호출에서 task 구현을 그대로 진행한다. 검수 환경과 구현은 독립이므로 이 phase는 환경 미충족을 이유로 `IMPLEMENTATION_ESCALATE`를 내거나 task를 중단하지 않는다. 해당 journey의 flow·매니페스트·오케스트레이션 산출물은 그대로 작성해 마감에 인계하고, 실행 여부와 사용자 처분은 마감의 수렴 직전 단계가 판단한다. main이 host에서 대신 probe하거나 journey를 실행해 worker substrate 부재를 숨기지 않는다. 이 phase는 tracked file을 수정하거나 commit하지 않는다.

### task 구현

- build-impl: 담당 Story AC에 `(JOURNEY)`가 있으면 프로젝트 기존 e2e 도구로 flow 대본과 journey 매니페스트를 작성한다. 매니페스트는 `.dcness/`가 아니라 owner module/소스 영역(예: `app/.maestro/dcness-journey.json`)에 두며, impl task가 선언한 `acceptance_environment`와 `harness_paths`를 materialize한다. 필요하면 순수 e2e 대본과 함께 setup/teardown/상태전이 스크립트를 만들고 `commands.journey.argv`에서 `bash`로 오케스트레이션한다. impl task가 화면 흐름을 시나리오로 나눠 선언했으면 흐름을 스크립트 하나로 묶지 않고 매니페스트 `scenarios`에 시나리오별 `scenario_id`·`argv`·`timeout_sec`·`target_ac`를 그대로 옮긴다. `boundary=ui`이면 각 `ui_evidence` 단계에 그 화면을 남기는 시나리오의 `scenario_id`를 적는다. 각 시나리오 flow는 선언된 시작 상태를 스스로 준비해 단독 실행이 가능해야 한다. UI 증거는 flow가 `${DCNESS_PRODUCT_JOURNEY_RUN_DIR}` 아래에 생성하게 한다. `boundary=ui` 매니페스트는 `ux_integrity.snapshots`(판정할 `ui_evidence` 단계, 그 화면 전용 layout report 경로, 판정 요소, 확정 목업이 있으면 `mockup_reference` 와 요소별 `node_id`)를 함께 선언하고, flow 가 화면마다 프로젝트의 hierarchy dump 도구로 `safe_area` 와 요소 `z` 를 포함한 layout report 를 남기게 한다. 요소가 보인다는 assertion만으로 UI REQ를 닫지 않는다. task 구현 호출에서는 뒤의 final tip 수렴보다 먼저 부분 journey를 실행해 결과를 확정하지 않는다.
- build-validate: `(JOURNEY)` REQ의 매니페스트를 쓸 때 시나리오 `description` 에 확인하는 동작과 그 흐름이 지나는 화면·상태·데이터·외부 연동을 함께 적는다. 작성한 매니페스트는 `dcness-product-journey validate --project-root <project-root> --config <매니페스트 경로>` 로 실제 실행해 러너 계약(단계별 timeout 상한, `harness_paths`, `ux_integrity` 선언 등)을 exit 0 으로 확인한다. `bash -n` 같은 대본 문법 검사만으로 매니페스트 계약을 통과시키지 않는다. 그 뒤 flow·매니페스트·필요한 오케스트레이션 산출물, 환경·배관 선언과 대상 AC 연결을 읽어 final tip 수렴 호출에 인계한다.
- 완료 보고: `(JOURNEY)`가 있으면 이 Story의 REQ 목록, flow/매니페스트, `acceptance_environment`, `harness_paths`, 수렴·acceptance 실행 인계를 함께 보고한다.

### `JOURNEY_CONVERGENCE`

- 모든 task completed 뒤 단일 story final tip 또는 다중 story final stack tip에서 `fresh context` build-worker 호출로 시작한다. `automation=automated`이면서 현재 run의 `journey_deferred`에 없는 journey만 대상이며, 설계가 `human_verification`으로 선언했거나 사용자가 분리를 선택한 journey는 기존 사람 확인/follow-up 목록에 남긴다.
- 첫 실행과 재실행 모두 검증할 변경을 먼저 로컬 커밋한 뒤 `dcness-product-journey run --project-root <project-root> --config <매니페스트 경로>`으로 실행한다. 대본만 직접 실행하면 UX 검사를 거치지 않아 PASS로 인정하지 않는다.
- 현재 커밋에서 journey를 1회 실행한다. 첫 실행이 PASS이고 러너가 출력한 `run_dir` 용량이 log·화면 증거 수준이면 추가 수정·재실행 없이 실행 1회로 종료한다. `unreadable`이 붙었거나 `run_dir` 줄이 없으면 용량만으로 정상이라고 보지 않고 실행 폴더를 직접 확인한다. PASS여도 용량이 그보다 훨씬 크면 실행 폴더 내용을 확인한다. [실행 폴더에 두는 것](../../../product-journey.md#실행-폴더에-두는-것)이 금지한 도구 캐시나 빌드 산출물이 실제로 있을 때만 runner를 고치고 다시 실행해 확인한다. 실패하면 `실행 → 관찰 → 수정·커밋 → 재실행` 루프를 수행하며 flow, seed, runner, manifest, env adapter 같은 `harness_paths`를 우선 대조한다. 이 목록은 무엇을 볼지 알려 주는 검토 handoff이며 write 권한을 열지 않는다. 수렴 호출이 쓸 수 있는 경로는 기본 허용 경로와 같은 impl 디렉토리의 chain task 전체 `### 수정 허용` 합집합이다. 그 밖의 경로를 고쳐야 수렴할 수 있으면 고치지 않고 경로 목록과 함께 `SPEC_GAP_FOUND`로 끝낸다.
- 시나리오 매니페스트이면 receipt의 `scenarios`·`ac_results`로 실패한 시나리오를 특정하고, 재실행은 `--scenario <id>`로 실패한 시나리오만 한다. 선택한 시나리오가 모두 통과하면, [공통 준비와 검증 동작을 구분해](../../_shared/rerun-judgment.md#변경이-닿는지-읽는-법) 다른 시나리오의 결과에 수정이 닿는지 판단한다. 닿거나 불확실하면 그 시나리오도 다시 실행하고, 영향이 넓으면 `--scenario` 없이 전체를 실행한다. 닿지 않는다는 근거를 댈 수 있는 시나리오는 다시 실행하지 않고 `dcness-product-journey skip --project-root <project-root> --config <매니페스트 경로> --scenario <id> --basis-run <근거 실행 id> --reason <이유>`로 기록한 뒤 보고에 이유를 적는다. 다시 실행하지 않는 근거는 시나리오별 통과 기록이며, 실패한 전체 실행 receipt 안에서 통과한 시나리오의 기록도 그 근거가 된다. 다만 그 통과가 그 시나리오의 가장 최근 결과일 때만 근거다. 통과 뒤에 실패한 시나리오와, 정리 실패처럼 시나리오에 묶이지 않는 실패 뒤의 시나리오는 다시 실행한다. 실패한 시나리오 때문에 빠진 화면 증거는 그 시나리오의 실패이며, 같은 실행의 다른 통과 시나리오를 다시 실행할 이유가 아니다. 앱 미기동·준비 확인 실패처럼 시나리오를 실행하지 못한 실행은 시나리오의 이전 결과를 바꾸지 않는다. 부분 실행 receipt는 전체 실행 receipt가 아니다. 승계한 시나리오와 근거 실행을 수렴 보고에 남기고, product-acceptance가 그 기록을 읽고 Story 판정을 내린다.
- 반복은 횟수로 멈추지 않는다. 다시 실행하기 전에 "이번 실행은 직전 실행과 무엇이 다르고, 어떤 관찰이 나오면 가설이 맞거나 틀린가"에 답하고, 답이 없으면 다시 실행하지 않는다. 러너가 실행마다 출력하는 누적 실행 횟수·누적 시간·연속 실패·직전 실행과 실패 신호가 같은지를 읽는다. 수정한 뒤에도 같은 신호가 나오면 수정 대상보다 신호 자체를 먼저 의심해 검사 도구의 오판, 실행 환경, 제품 결함 순서로 확인한다. 전체 실행 전에 화면 캡처, 화면 구조 조회, 시나리오 하나만 실행, 명령 직접 실행 같은 더 싼 관찰로 가설을 확인하고, 실행 log가 원인을 담지 않으면 다시 실행하기 전에 관찰 수단부터 보강한다. 서로 다른 실패가 이전 실패 수정 뒤 순차 노출되면 진전이므로 계속하되 누적 비용은 계속 본다.
- journey 관찰이 production gap을 드러내면 main 왕복 없이 먼저 재현 테스트를 RED로 만들고 production을 수정해 GREEN을 확인한 뒤 의미 단위 로컬 커밋을 남긴다. 설계·AC 계약과 충돌하는 gap만 assertion을 완화하거나 `target_ac`를 빼지 않고 `SPEC_GAP_FOUND`로 중단·보고한다.
- device 유실·재부팅 같은 일시 인프라 실패는 제품 실패 신호로 읽지 않고 먼저 환경을 다시 준비한다. 같은 인프라 실패가 재준비 뒤에도 반복되면 환경 문제로 보고 멈춘다. 새 정보가 더 나오지 않거나 누적 비용이 얻는 정보보다 크다고 판단하면 지금까지의 커밋을 보존하고 `IMPLEMENTATION_ESCALATE`로 메인에게 보고한다. 보고에는 시도한 것, 관측한 신호, 남은 가설, 누적 실행 횟수와 시간을 넣는다.
- 수렴 PASS는 제품 검수 판정이 아니다. product-acceptance는 수렴 receipt를 직전 통과 기록으로 읽고 final tip에서 무엇을 다시 실행할지 스스로 정하며, Epic close 시에는 다른 Story의 변경이 닿는 journey를 다시 고른다.

## 완료 기준

- task 구현 mode의 `(JOURNEY)` REQ는 PASS 블로커에서 제외하되, flow 대본·journey 매니페스트·필요한 setup/teardown/상태전이 스크립트와 환경·배관 선언을 모두 작성하고 final tip 수렴 및 acceptance 인계를 보고한 경우에만 예외다.
- 담당 `(JOURNEY)` REQ마다 flow 대본과 `.dcness/` 밖 journey 매니페스트가 작성됐고 수렴 대상이면 `JOURNEY_CONVERGENCE`와 sealed acceptance 실행에 인계됐다. `journey_deferred`이면 현재 run의 수렴·sealed 실행 비대상과 human verification/follow-up 인계를 보고한다. 메인이 대신 실행하는 `VALIDATION_BLOCKED` 경로와 다르며, 최종 clean에는 수렴 대상 journey의 별도 PASS가 필요하다.
- 자동 journey가 있으면 내부 `JOURNEY_ENV_PREFLIGHT`가 ready, 자동 준비 완료, 검출 불확실 진행, 확실한 미충족 중 어느 판정인지 probe 근거와 함께 보고했다. 확실한 미충족도 task 구현을 막지 않으므로 그 판정과 마감 인계를 같은 `PASS` 결과에 남긴다. `JOURNEY_CONVERGENCE` PASS면 final tip 실행 결과, 실행마다 관측한 신호·수정·진행 여부, 다시 실행하지 않은 시나리오와 그 이유, 최종 commit sha가 남는다.

## 권한 경계

- Write 허용: `JOURNEY_CONVERGENCE`에서는 impl task가 선언한 하네스 배관 경로도 포함하며 production gap 수정은 기존 코드 Scope를 따른다.

## 결론과 보고

자동 journey가 있으면 내부 `JOURNEY_ENV_PREFLIGHT`의 ready/자동 준비 완료/검출불확실 진행/확실한 미충족 중 하나와 probe 근거를 같은 task 결과에 포함하고, `JOURNEY_CONVERGENCE` 결과에는 실행별 신호·수정·commit 증거와 다시 실행하지 않은 대상의 이유를 포함한다.
