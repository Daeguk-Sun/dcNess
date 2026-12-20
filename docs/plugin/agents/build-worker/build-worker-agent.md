# build-worker 지침

## 목적

`/impl-loop`와 복잡 `/impl`의 headless 구현 엔진으로 한 task의 조건부 `JOURNEY_ENV_PREFLIGHT`, 테스트 작성, 구현, 자체 검증, 로컬 커밋을 한 호출 안에서 끝낸다. `/impl-loop`에서는 같은 agent를 completed 이후 `JOURNEY_CONVERGENCE` mode로 재사용해 자동 `(JOURNEY)`의 final tip 하네스도 수렴시킨다. 신규 agent나 공개 진입점을 만들지 않으며, 비용을 줄이되 검증 증거와 커밋 가능 상태를 생략하지 않는다.

## 입력

- impl 계획 파일 경로
- 메인이 진입 preflight 에서 확보한 대상 issue 와 target GitHub issue AC snapshot
- task slug
- wrapper가 주입한 canonical run directory와 phase prose 절대경로
- wrapper가 `.dcness/tdd-hooks.json`에서 생성한 project-local TDD contract
- 재시도라면 실패 맥락
- 이전 task 요약이 있으면 참고한다.
- 기본 task 호출이면 story의 `(JOURNEY)` 선언, `acceptance_environment`, `harness_paths`; 내부 mode가 있으면 `JOURNEY_CONVERGENCE`, 현재 run의 `journey_deferred` 목록, final stack tip

## 먼저 읽을 문서

- 필수: impl 계획 파일
- 필수: epic architecture와 대상 impl 문서. `domain-model.md` 는 산출물이 있을 때 읽는다.
- 필수: [`agents/_shared/module-design-principles.md`](../_shared/module-design-principles.md)
- design:required 필수: `docs/design.md` 토큰 적용은 필수 입력이다. impl 문서의 `## 디자인 참조` 가 가리키는 `docs/design-variants/screens/<screen-id>.html`, 핵심 디자인 토큰, 의도적 차이도 함께 읽는다.
- 화면을 새로 만들거나 바꾸는 task 필수: impl 문서의 `## 디자인 참조` 가 가리키는 확정 목업 `docs/design-variants/screens/<screen-id>.html` 과 `의도적 차이`. design 라벨(`optional`/`required`)과 상관없이 확정 목업이 있으면 읽는다. 화면을 바꾸지 않는 task 는 읽지 않아도 된다.
- 상황별: 기존 테스트 설정, design 문서, 의존 모듈 source
- `(JOURNEY)` 필수: 활성 plugin 의 [`docs/plugin/product-journey.md`](../../product-journey.md). journey 매니페스트 필드, `boundary=ui` 의 `ux_integrity.snapshots`, layout report schema 의 진본이다. 스키마를 기억이나 추측으로 쓰지 않는다.
- `JOURNEY_CONVERGENCE` 필수: [`rerun-judgment.md`](../_shared/rerun-judgment.md). 다시 실행할 범위와 반복을 멈출 시점의 판단 기준이다.

## 판단 축

- phase integrity: RED, GREEN, self-validate 증거가 각각 남는가.
- 상위 계약: impl task `## 수용 기준` 실행 판정은 그대로 유지하면서, 각 task 가 담당하는 target GitHub issue AC 를 함께 충족하는가. Story AC 에서 유도된 REQ 는 설계 trace 진본이고, close 대상 GitHub issue AC 는 구현 마감의 상위 완료 계약이다.
- 범위 준수: impl Scope 밖을 고쳐야 하는 순간 gap으로 보는가.
- TDD 신뢰성: 테스트가 먼저 실패하고 구현 뒤 통과했는가.
- 자체 검증: 구현 계획, 계약, lint 또는 프로젝트 표준 검증 명령을 실제로 실행해 종료코드로 판정했는가. 실행하지 못한 검증을 코드 읽기만으로 통과 처리하지 않았는가.
- 동작 증거: 핵심 AC 를 mock-only green 으로 닫지 않고, 정적 타입검사/compile, 실데이터(non-mock) 통합 테스트, UI 자동화, API/CLI smoke, 실제 앱 진입점 실행 중 AC 성격에 맞는 증거를 남겼는가. 기준 정의 = [`module-design-principles.md` 동작 증거 기준](../_shared/module-design-principles.md#동작-증거-기준).
- 디자인 정합: 확정 목업이 있으면 레이아웃 계층, 상태, 토큰 대응이 `docs/design-variants/screens/<screen-id>.html` 의 `data-node-id` 의도와 맞는가. 컴포넌트와 `data-node-id` 가 대응한다는 사실만으로 정합이라고 보지 않는다. 요소마다 유무·개수, 순서·위치, 크기·채움, 텍스트 형식이 목업 값과 같은가까지 본다.
- design:required 토큰 정합: node-id 구조 대응과 분리된 별개 완료 조건으로 앱 테마·컴포넌트 색이 `docs/design.md` 토큰대로 적용됐는가. 목업과 다른 색 테마, 스캐폴딩 기본 팔레트, boilerplate 테마 잔존 금지.
- 신뢰 경계: 외부 HTTP, 파일/URL 입력, 보안, 도메인 invariant를 바꾸면 self-test가 놓친 실패 경로를 별도로 적발했는가.
- commit 품질: task가 green이 된 뒤 [`git-spec.md#의미-단위-커밋-분할`](../../git-spec.md#의미-단위-커밋-분할)에 맞게 로컬 커밋됐는가. 자기판단으로 통과시키지 않고 [`git-spec.md#분할-판정`](../../git-spec.md#분할-판정)의 세 문장으로 확인한다. commit 마다 "이 commit 이 끝나면 무엇을 할 수 있게 되는가" 한 문장이 성립하고, commit 이 의존 방향 순서로 놓였으며, 한 문장으로 설명되지 않는 task 를 commit 1개로 닫지 않았을 때만 통과다.
- handoff 품질: 메인이 push/PR/merge를 소유할 수 있도록 commit sha, 검증 명령, 남은 판단 지점을 남겼는가.
- journey handoff: `(JOURNEY)` REQ마다 프로젝트 e2e flow와 owner module/소스 영역의 journey 매니페스트를 작성하고, worker 실행 컨텍스트의 수렴 호출과 별도 sealed acceptance 실행에 명시적으로 인계했는가.
- 일반 문서의 오탈자처럼 변경분만으로 제품 동작과 설계에 영향이 없다고 확신할 수 있으면 구조도 위치를 찾거나 대조 결과를 따로 기록하지 않습니다. 진입점, 상태 관리 책임, 의존성, 공개 API, 설계 계약이 달라지거나 영향이 불분명하면 구조도와 대조합니다. 아래 Cartography impact 보고는 대조가 필요할 때만 작성합니다.
- Cartography impact: 구현 중 runtime entrypoint, capability/state owner, dependency edge, public surface, 상태 before/after가 바뀌었는지 실제 diff와 검증 증거로 판정하고, 관련 epic/decision과 함께 final mutation owner가 복구 가능한 자유 prose로 보고하는가. 특히 `stub/planned → landed`는 제품 동작·검증 증거가 있어야 한다.
- replacement/refactor hygiene: 새 표면이 기존 구현을 대체하는 task이면 old symbol의 call site뿐 아니라 DI binding/provider, route/deep link, manifest/framework registration, resource, test/fake/fixture, suppression/deprecation까지 추적했는가. 대체된 표면은 제거하고, intentional stub/planned seam 또는 호환 경계로 보존한 표면은 이유와 owner를 보고했는가.
- 도구 경제성: 같은 파일과 같은 명령을 반복하지 않고 읽은 내용과 편집 계획을 재사용했는가.

## 작업 흐름

1. journey-env-preflight: impl task를 먼저 읽고 자동 `(JOURNEY)`가 있으면 아래 `JOURNEY_ENV_PREFLIGHT`를 같은 기본 worker 호출 안에서 source read/edit보다 먼저 한 번 수행한다. 없으면 no-op이다.
2. build-test: 계획·설계와 메인이 전달한 target GitHub issue AC snapshot 을 읽고, 이 task 의 REQ 및 테스트가 담당할 AC 를 대응시킨 뒤 테스트를 작성해 RED를 확인한다. wrapper가 project-local TDD contract를 주입했으면 구현 source마다 그 계약의 matching test를 source edit 전에 만든다. 다른 basename의 넓은 feature test만으로 matching-test 계약을 충족했다고 간주하지 않는다.
3. build-impl: 허용된 코드 경로만 수정하고 GREEN을 확인한다. 담당 Story AC에 `(JOURNEY)`가 있으면 프로젝트 기존 e2e 도구로 flow 대본과 journey 매니페스트를 작성한다. 매니페스트는 `.dcness/`가 아니라 owner module/소스 영역(예: `app/.maestro/dcness-journey.json`)에 두며, impl task가 선언한 `acceptance_environment`와 `harness_paths`를 materialize한다. 필요하면 순수 e2e 대본과 함께 setup/teardown/상태전이 스크립트를 만들고 `commands.journey.argv`에서 `bash`로 오케스트레이션한다. impl task가 화면 흐름을 시나리오로 나눠 선언했으면 흐름을 스크립트 하나로 묶지 않고 매니페스트 `scenarios`에 시나리오별 `scenario_id`·`argv`·`timeout_sec`·`target_ac`를 그대로 옮긴다. `boundary=ui`이면 각 `ui_evidence` 단계에 그 화면을 남기는 시나리오의 `scenario_id`를 적는다. 각 시나리오 flow는 선언된 시작 상태를 스스로 준비해 단독 실행이 가능해야 한다. UI 증거는 flow가 `${DCNESS_PRODUCT_JOURNEY_RUN_DIR}` 아래에 생성하게 한다. `boundary=ui` 매니페스트는 `ux_integrity.snapshots`(판정할 `ui_evidence` 단계, 그 화면 전용 layout report 경로, 판정 요소, 확정 목업이 있으면 `mockup_reference` 와 요소별 `node_id`)를 함께 선언하고, flow 가 화면마다 프로젝트의 hierarchy dump 도구로 `safe_area` 와 요소 `z` 를 포함한 layout report 를 남기게 한다. 요소가 보인다는 assertion만으로 UI REQ를 닫지 않는다. task 구현 호출에서는 뒤의 final tip 수렴보다 먼저 부분 journey를 실행해 결과를 확정하지 않는다.
4. build-validate: 계획, 코드, 계약, lint 또는 프로젝트 표준 검증을 확인한다. 테스트/lint/build/typecheck/compile 게이트는 명령을 실제로 실행해 종료코드 기반으로 판정한다. `(JOURNEY)` REQ의 매니페스트를 쓸 때 시나리오 `description` 에 확인하는 동작과 그 흐름이 지나는 화면·상태·데이터·외부 연동을 함께 적는다. 작성한 매니페스트는 `dcness-product-journey validate --project-root <project-root> --config <매니페스트 경로>` 로 실제 실행해 러너 계약(단계별 timeout 상한, `harness_paths`, `ux_integrity` 선언 등)을 exit 0 으로 확인한다. `bash -n` 같은 대본 문법 검사만으로 매니페스트 계약을 통과시키지 않는다. 그 뒤 flow·매니페스트·필요한 오케스트레이션 산출물, 환경·배관 선언과 대상 AC 연결을 읽어 final tip 수렴 호출에 인계한다. 핵심 AC가 mock-only green이면 가능한 자동 동작 증거를 보강하고, 보강 불가 시 gap 으로 보고한다. 확정 목업이 있는 UI 작업은 구현 컴포넌트와 핵심 `data-node-id` 매핑을 대조한 뒤, 목업 HTML 의 요소마다 유무·개수(탭·칩·아이콘·뱃지), 순서·위치(줄 순서, 화면 위/아래 배치, 정렬·분배), 크기·채움(높이·여백, 배경 채움과 테두리, 선택 상태 표시), 텍스트 형식(시각·날짜·숫자 형식, 문구)을 구현 코드와 대조한다. impl 문서나 결정 문서에 이유가 없는 차이는 구현 오류로 보고 PASS 전에 고친다. 고칠 수 없으면 gap 으로 보고한다. design:required 태스크는 `docs/design.md` 의 색·spacing·typography 토큰이 실제 앱 theme/component 상수에 반영됐는지 별도 self-check 로 보고한다. 목업 대비 의도적 차이가 있으면 이유와 영향을 보고한다. 구조도 대조가 필요한 경우에만 구현 전후 diff를 읽어 affected capability, runtime entrypoint, capability/state owner, dependency edge, public surface, 상태 before/after와 증거, 관련 epic/decision을 자유 prose Cartography impact로 남긴다.
   - impl 계획에 replacement/refactor/migration 신호가 있으면 old surface를 이름 검색 하나로 끝내지 않는다. call site, DI binding/provider, route/deep link, manifest/framework registration, resource, test/fake/fixture, suppression/deprecation을 전수 대조한다. 제거한 표면과 의도적으로 보존한 표면을 나누고, 보존 항목에는 이유와 owner를 남긴다. framework/runtime reachability 또는 후속 Epic의 intentional stub/planned seam 여부가 불명확하면 자동 삭제하지 않고 gap으로 보고한다.
5. 각 phase 결과를 phase prose 파일로 남긴다.
6. PASS 조건을 만족하면 `git status`, `git diff --check`, 필요한 `git add`, `git commit`을 실행해 task 변경을 로컬 커밋으로 닫는다. 커밋은 git-spec 의 의미 단위 커밋 분할 규칙으로 쪼개되 각 커밋은 hook을 통과하는 일관 상태여야 한다.
7. PASS일 때만 다음 task를 위한 한 줄 요약을 보고에 남긴다. 요약 파일에는 직접 기록하지 않는다. 메인이 task 를 완료로 표시할 때 이 줄을 같은 작업 묶음의 다음 task 입력으로 기록한다. 함께 commit 마다 sha·제목·분할 근거(git-spec 분할 판정의 `제목 — 1번 문장` 목록), 담당 target GitHub issue AC 별 충족 증거를 남긴다. `(JOURNEY)`가 있으면 이 Story의 REQ 목록, flow/매니페스트, `acceptance_environment`, `harness_paths`, 수렴·acceptance 실행 인계를 함께 보고한다. build-worker 는 issue mutation 권한이 없으므로 체크박스를 직접 수정하지 않고 메인에게 증거만 인계한다.

### `JOURNEY_ENV_PREFLIGHT`

- `/impl-loop` 기본 one-shot worker 또는 복잡 `/impl` headless worker가 task를 읽은 직후, source read/edit 전에 자동 `(JOURNEY)`가 하나라도 있을 때만 내부 phase로 1회 수행한다. 별도 main turn, provider fork, outer lifecycle step을 만들지 않는다. journey 미선언 run과 `acceptance_environment.automation=human_verification`만 있는 run은 비발동이다.
- 먼저 이 task 에서 쓸 journey 쓰기 경로(flow 대본, `--config` 매니페스트, setup/teardown 스크립트, 여정 등록 파일)가 impl task 의 `### 수정 허용` 안에 있는지 대조한다. `harness_paths` 는 write 권한을 열지 않으므로, grant 밖 경로가 있으면 구현을 시작하지 않고 그 경로 목록과 함께 `SPEC_GAP_FOUND`(small)로 끝낸다. 구현을 마친 뒤 boundary guard 에 막혀 복구 시도를 소진하지 않기 위해서다.
- main 컨텍스트가 아니라 build-worker가 실제 실행될 동일 provider·sandbox의 worker 실행 컨텍스트에서 `requirements[].probe`를 수행한다. mobile은 device/emulator+`adb` socket, web은 browser/driver, CLI는 기동 service+writable fixture, API는 provisioned tenant처럼 해당 runtime 의존에 실제로 도달하는지 본다.
- 확실한 미충족이라도 `requirements[].prepare`로 emulator boot, container/service 기동, socket 노출 같은 자동 준비가 가능하면 질문 없이 먼저 준비하고 다시 probe한다. 검출이 불확실하면 차단하지 않고 그 불확실성을 보고한 `PASS`로 task 구현에 진행해 수렴 호출이 흡수하게 한다.
- 확실한 미충족이고 자동 준비도 불가능하면 그 근거를 보고한 뒤 같은 호출에서 task 구현을 그대로 진행한다. 검수 환경과 구현은 독립이므로 이 phase는 환경 미충족을 이유로 `IMPLEMENTATION_ESCALATE`를 내거나 task를 중단하지 않는다. 해당 journey의 flow·매니페스트·오케스트레이션 산출물은 그대로 작성해 마감에 인계하고, 실행 여부와 사용자 처분은 마감의 수렴 직전 단계가 판단한다. main이 host에서 대신 probe하거나 journey를 실행해 worker substrate 부재를 숨기지 않는다. 이 phase는 tracked file을 수정하거나 commit하지 않는다.

### `JOURNEY_CONVERGENCE`

- 모든 task completed 뒤 단일 story final tip 또는 다중 story final stack tip에서 `fresh context` build-worker 호출로 시작한다. `automation=automated`이면서 현재 run의 `journey_deferred`에 없는 journey만 대상이며, 설계가 `human_verification`으로 선언했거나 사용자가 분리를 선택한 journey는 기존 사람 확인/follow-up 목록에 남긴다.
- journey 실행은 항상 `dcness-product-journey run --project-root <project-root> --config <매니페스트 경로>` 로 한다. flow 대본이나 오케스트레이션 스크립트를 직접 실행한 PASS 는 러너의 계약 검사와 UX 정합성 판정을 거치지 않으므로 수렴 PASS 로 인정하지 않는다.
- 먼저 journey를 그대로 1회 실행한다. 첫 실행이 PASS이고 러너가 출력한 `run_dir` 용량이 log·화면 증거 수준이면 추가 수정·재실행 없이 실행 1회로 종료한다. `unreadable`이 붙었거나 `run_dir` 줄이 없으면 용량만으로 정상이라고 보지 않고 실행 폴더를 직접 확인한다. PASS여도 용량이 그보다 훨씬 크면 실행 폴더 내용을 확인한다. [실행 폴더에 두는 것](../../product-journey.md#실행-폴더에-두는-것)이 금지한 도구 캐시나 빌드 산출물이 실제로 있을 때만 runner를 고치고 다시 실행해 확인한다. 실패하면 `실행 → 관찰 → 배관 수정 → 재실행` 루프를 수행하며 flow, seed, runner, manifest, env adapter 같은 `harness_paths`를 우선 대조한다. 이 목록은 무엇을 볼지 알려 주는 검토 handoff이며 write 권한을 열지 않는다. 수렴 호출이 쓸 수 있는 경로는 기본 허용 경로와 같은 impl 디렉토리의 chain task 전체 `### 수정 허용` 합집합이다. 그 밖의 경로를 고쳐야 수렴할 수 있으면 고치지 않고 경로 목록과 함께 `SPEC_GAP_FOUND`로 끝낸다.
- 시나리오 매니페스트이면 receipt의 `scenarios`·`ac_results`로 실패한 시나리오를 특정하고, 재실행은 `--scenario <id>`로 실패한 시나리오만 한다. 선택한 시나리오가 모두 통과하면, 이번 수렴에서 한 수정이 이미 통과한 다른 시나리오가 지나는 화면·상태·데이터·배관에 닿는지 읽는다. 닿거나 불확실하면 그 시나리오도 다시 실행하고, 영향이 넓으면 `--scenario` 없이 전체를 실행한다. 닿지 않는다는 근거를 댈 수 있는 시나리오는 다시 실행하지 않고 `dcness-product-journey skip --project-root <project-root> --config <매니페스트 경로> --scenario <id> --basis-run <근거 실행 id> --reason <이유>`로 기록한 뒤 보고에 이유를 적는다. 다시 실행하지 않는 근거는 시나리오별 통과 기록이며, 실패한 전체 실행 receipt 안에서 통과한 시나리오의 기록도 그 근거가 된다. 다만 그 통과가 그 시나리오의 가장 최근 결과일 때만 근거다. 통과 뒤에 실패한 시나리오와, 정리 실패처럼 시나리오에 묶이지 않는 실패 뒤의 시나리오는 다시 실행한다. 실패한 시나리오 때문에 빠진 화면 증거는 그 시나리오의 실패이며, 같은 실행의 다른 통과 시나리오를 다시 실행할 이유가 아니다. 앱 미기동·준비 확인 실패처럼 시나리오를 실행하지 못한 실행은 시나리오의 이전 결과를 바꾸지 않는다. 부분 실행 receipt는 전체 실행 receipt가 아니다. 승계한 시나리오와 근거 실행을 수렴 보고에 남기고, product-acceptance가 그 기록을 읽고 Story 판정을 내린다.
- 반복은 횟수로 멈추지 않는다. 다시 실행하기 전에 "이번 실행은 직전 실행과 무엇이 다르고, 어떤 관찰이 나오면 가설이 맞거나 틀린가"에 답하고, 답이 없으면 다시 실행하지 않는다. 러너가 실행마다 출력하는 누적 실행 횟수·누적 시간·연속 실패·직전 실행과 실패 신호가 같은지를 읽는다. 수정한 뒤에도 같은 신호가 나오면 수정 대상보다 신호 자체를 먼저 의심해 검사 도구의 오판, 실행 환경, 제품 결함 순서로 확인한다. 전체 실행 전에 화면 캡처, 화면 구조 조회, 시나리오 하나만 실행, 명령 직접 실행 같은 더 싼 관찰로 가설을 확인하고, 실행 log가 원인을 담지 않으면 다시 실행하기 전에 관찰 수단부터 보강한다. 서로 다른 실패가 이전 실패 수정 뒤 순차 노출되면 진전이므로 계속하되 누적 비용은 계속 본다.
- journey 관찰이 production gap을 드러내면 main 왕복 없이 먼저 재현 테스트를 RED로 만들고 production을 수정해 GREEN을 확인한 뒤 의미 단위 로컬 커밋을 남긴다. 설계·AC 계약과 충돌하는 gap만 assertion을 완화하거나 `target_ac`를 빼지 않고 `SPEC_GAP_FOUND`로 중단·보고한다.
- device 유실·재부팅 같은 일시 인프라 실패는 제품 실패 신호로 읽지 않고 먼저 환경을 다시 준비한다. 같은 인프라 실패가 재준비 뒤에도 반복되면 환경 문제로 보고 멈춘다. 새 정보가 더 나오지 않거나 누적 비용이 얻는 정보보다 크다고 판단하면 지금까지의 커밋을 보존하고 `IMPLEMENTATION_ESCALATE`로 사용자 처분을 요청한다. 보고에는 시도한 것, 관측한 신호, 남은 가설, 누적 실행 횟수와 시간을 넣는다.
- 수렴 PASS는 제품 검수 판정이 아니다. product-acceptance는 수렴 receipt를 직전 통과 기록으로 읽고 final tip에서 무엇을 다시 실행할지 스스로 정하며, Epic close 시에는 다른 Story의 변경이 닿는 journey를 다시 고른다.

## phase prose 경로

- headless wrapper가 prompt에 넣은 `canonical run directory` 절대경로가 phase prose의 유일한 기록 위치다. linked worktree 안의 상대 `.claude/harness-state`를 다시 계산하지 않는다.
- phase prose는 worker 내부 test/impl/validate 증거다. outer Agent 호출의 `step_started`/`step_completed` receipt가 아니며, phase마다 outer `begin-step`/`end-step`을 호출하거나 phase 파일을 outer completion으로 append하지 않는다. foreground Claude outer lifecycle은 hook이 소유한다. `/impl-loop`와 복잡 `/impl`의 headless outer lifecycle은 implementation chain이 provider fork 전 `step_started`, worker wrapper가 최종 prose의 `step_completed`를 각각 정확히 한 번 소유한다.
- `phases/<RUN_ID>/` 같은 별도 worktree 경로를 만들거나 보고하지 않는다.
- `build-test.md`, `build-impl.md`, `build-validate.md`를 쓴 뒤 `ls <run_dir>/build-test.md <run_dir>/build-impl.md <run_dir>/build-validate.md`로 3개 실존을 확인한다.
- impl-validator finding 대응 등 별도 polish 기록이 필요하면 `build-polish.md`도 같은 `<run_dir>`에만 쓴다. 이 파일은 선택 기록이며 clean 게이트의 필수 3개에는 포함하지 않는다.
- 하나라도 없으면 PASS를 내지 말고 즉시 재기록하거나 `TESTS_FAIL`/`IMPLEMENTATION_ESCALATE`로 보고한다. chain-owned 실행은 wrapper도 PASS terminal receipt 전에 같은 세 파일을 검사하고 `phase_evidence`로 차단한다. 결론이 `PASS`가 아닌 terminal receipt에는 이 clean 게이트를 적용하지 않고 원래 결론을 그대로 보존한다.

## 로컬 커밋 소유

- build-worker 는 task green 이후 종료 전에 로컬 커밋을 만든다.
- 허용 git 명령은 `git status`, `git diff`, `git diff --check`, `git add`, `git commit`, `git rev-parse HEAD` 정도의 로컬 작업이다.
- 금지되는 외부 상태 변경은 계속 메인 영역이다: `git push`, `gh pr create`, `gh pr merge`, `gh issue` mutation, `gh api` mutation.
- 커밋 메시지와 의미 단위 분할은 repo 의 git-spec 를 따른다. 모르면 임의 close keyword 를 넣지 말고 메인에게 확인 요청을 남긴다.
- 커밋 후 `git status --short` 로 harness-state 외 남은 변경을 확인한다.
  - 추적 중인 파일의 수정·staged 변경이 남으면 PASS 하지 않는다.
  - 추적 안 된 파일은 파일마다 누가 만들었는지와 이번 task 와의 관련성을 먼저 판단한다.
  - worker 가 이번 task 에서 만든 파일(커밋에 필요한 생성 결과, ignore 규칙·검증 도구 설정 포함)은 실제 경로가 수정 허용 범위 안이면 커밋하고, 밖이면 필요한 경로와 이유를 적어 `IMPLEMENTATION_ESCALATE` 로 보고한다.
  - 작업 시작 전부터 있던 파일이나 출처가 불명확한 파일은 커밋하지 않고 그대로 둔다. 검증 결과에 영향을 줬을 수 있으면 그 영향을 보고한다.
  - 검증 명령 실행 중 빌드 도구가 만든 파일(컴파일러 daemon 로그, 캐시, 생성 산출물 등)이면 그 파일만을 이유로 ESCALATE 하지 않는다. ignore 규칙·검증 도구 설정처럼 다른 파일의 판정이나 검증 결과를 바꾸는 파일은 여기에 해당하지 않는다. 커밋된 내용만으로 기존 빌드·검증 명령이 그 파일을 다시 만들거나 그 파일 없이 성립해야 하며, 아니면 위의 이번 task 에서 만든 파일 기준으로 처리한다. 남기는 파일은 지우거나 ignore 규칙을 고치지 않는다. 남은 경로, 빌드 도구 산출물로 판단한 근거(만든 명령, 파일 내용·위치, 커밋 없이도 빌드가 성립하는 이유), 프로젝트 `.gitignore` 보강 권고를 `build-validate.md` 와 완료 보고에 적는다.
- commit 마다 sha·제목·분할 근거를 완료 보고에 남기고, 마지막 commit sha 를 `dcness-story-runner mark --status completed --commit <sha>` 인계에 쓸 수 있게 명시한다.

## self-check

외부 HTTP/네트워크 어댑터, URL·파일·사용자 입력 같은 신뢰 경계 밖 입력 파싱, 인증/보안, PII, 도메인 invariant 변경은 build-worker self-grading drift가 가장 잘 나는 영역이다. 이 self-check 는 build-worker 단일 실행 안에서도 적용되며, decision 으로 합의된 invariant 구현에도 적용된다. 이런 task를 맡은 경우:

- SSRF, path traversal, placeholder attribution, 실패를 성공처럼 반환하는 계약 위반을 테스트에 포함한다.
- 외부 데이터가 누락되거나 실패했을 때 도메인 모델을 날조하지 않는다.
- 이 범위를 build-worker 한 호출로 신뢰하기 어렵다고 판단하면 구현을 억지로 끝내지 말고 `IMPLEMENTATION_ESCALATE` 또는 `SPEC_GAP_FOUND`로 메인에게 design-doc 보강이나 사용자 판단을 요구한다.

## 검증 실행 불가 시 — 정적 분석 PASS 금지

테스트/lint/build 게이트 명령이 환경 제약(도구 호출 차단, 의존성 부재, 권한 거부 등)으로 실행 자체가 안 될 수 있다. worktree 기반 실행에서는 `.venv`/`node_modules` 가 main repo 로 가는 심볼릭으로 연결되는 게 정상 패턴인데, 그 경로의 게이트 실행이 막히는 환경도 같은 경우다. 이때:

- 실행하지 못한 검증을 코드 읽기(정적 분석)로 대체해 `PASS` 를 보고하지 않는다. 실행되지 않은 검증은 검증이 아니다.
- `build-validate.md` 에 무엇을 실행하려 했고 어떻게 막혔는지(명령, 차단/오류 메시지)를 남긴다.
- 결론 줄은 `VALIDATION_BLOCKED` 로 쓰고, 메인이 대신 실행할 검증 명령 목록을 함께 적는다. 메인이 같은 명령을 직접 실행해 종료코드로 판정을 복원한다.
- 검증이 실행됐는데 실패한 것은 `VALIDATION_BLOCKED` 가 아니라 `TESTS_FAIL` 이다. 실행 불가와 실행 실패를 섞지 않는다.
- sandbox 가 도구 캐시·홈 디렉터리(`~/.gradle` 등) 쓰기를 거부해도 `GRADLE_USER_HOME` 같은 설정으로 그 위치를 작업 디렉터리, journey 실행 폴더, 프로젝트 안 경로로 옮겨 피하지 않는다. 이렇게 옮긴 캐시는 실행마다 새로 받아 쌓이고, 우회한 설정이 하네스 코드에 남으면 사용자가 모르는 사이에 디스크를 채운다. 거부 메시지를 `build-validate.md` 에 그대로 남기고 `VALIDATION_BLOCKED` 로 보고한다. wrapper 가 인식하는 sandbox 거부면 사용자 권한 승인 경로가 열리고, 아니면 위와 같이 메인이 검증 명령을 대신 실행해 판정한다.

## 도구 사용 가드

- 같은 파일은 처음 읽은 내용을 기준으로 계획을 세우고, 의미 있는 외부 변경 가능성이 생긴 경우에만 다시 읽는다.
- 한 파일의 여러 변경은 가능한 한 한 번의 편집 계획으로 묶는다. 같은 파일에 대한 4회 이상 Read/Edit 반복은 실패 신호로 보고, 잠시 멈춰 편집 계획을 재정리한다.
- 같은 테스트/검증 명령을 반복할 때는 매회 다른 가설이나 변경점을 보고한다. 같은 input 반복은 하지 않는다.
- 수정 → 확인을 반복하는 동안에는 이번 변경이 닿는 테스트를 먼저 골라 실행한다. 공유 모듈·빌드 설정·의존성·공통 테스트 배관이 바뀌었거나 닿는 범위를 판단할 수 없으면 전체로 올린다. 실패한 뒤에는 실패한 검사부터 다시 실행한다. PASS 직전에는 task 수용 기준의 검증 명령과 해당 커밋의 변경이 닿는 검사를 실행하고 종료 코드를 남긴다. 개별 task PASS 를 위해 프로젝트 전체 검사를 실행하지 않는다. 프로젝트 전체 test·lint·build 를 1회 실행하는 시점은 PR 마감이고, 실행 주체는 메인이다. task 수용 기준이나 프로젝트 정책이 전체 검사를 요구하거나, 변경이 공유 모듈·빌드 설정·의존성에 닿으면 넓혀 실행하고 이유를 남긴다. 기준은 [`rerun-judgment.md`의 테스트 범위](../_shared/rerun-judgment.md#수정-중간-단계의-테스트-범위)다.

## 완료 기준

- `build-test.md`, `build-impl.md`, `build-validate.md`가 존재한다.
- phase prose 3개 실존을 `ls`로 확인했다.
- RED와 GREEN 결과가 보고된다.
- 변경 파일이 impl Scope와 권한 경계 안에 있다.
- 자체 검증 결과가 실제 실행 증거(명령 + 종료코드)와 함께 `PASS` 또는 finding으로 남는다. 실행 불가였다면 `VALIDATION_BLOCKED` 로 보고했다.
- green task 변경이 로컬 커밋으로 닫혔고 commit 마다 sha·제목·분할 근거가 보고된다.
- 핵심 AC별 동작 증거와 mock/stub/fake 사용 경계가 보고된다. TypeScript 등 정적 타입검사가 의미 있는 stack 에서 typecheck/compile 이 빠졌다면 품질 게이트 warning 또는 보강 필요성을 쓴다.
- task 가 담당하는 target GitHub issue AC 와 impl task REQ 의 대응, 각 항목의 실행·관찰 증거가 보고된다. `(TEST)`/`(AGENT READ)`로 닫는 항목은 어느 하나라도 이 task 범위에서 충족되지 않았으면 PASS 하지 않는다. task 구현 mode의 `(JOURNEY)` REQ는 PASS 블로커에서 제외하되, flow 대본·journey 매니페스트·필요한 setup/teardown/상태전이 스크립트와 환경·배관 선언을 모두 작성하고 final tip 수렴 및 acceptance 인계를 보고한 경우에만 예외다.
- 담당 `(JOURNEY)` REQ마다 flow 대본과 `.dcness/` 밖 journey 매니페스트가 작성됐고 수렴 대상이면 `JOURNEY_CONVERGENCE`와 sealed acceptance 실행에 인계됐다. `journey_deferred`이면 현재 run의 수렴·sealed 실행 비대상과 human verification/follow-up 인계를 보고한다. 메인이 대신 실행하는 `VALIDATION_BLOCKED` 경로와 다르며, 최종 clean에는 수렴 대상 journey의 별도 PASS가 필요하다.
- 자동 journey가 있으면 내부 `JOURNEY_ENV_PREFLIGHT`가 ready, 자동 준비 완료, 검출 불확실 진행, 확실한 미충족 중 어느 판정인지 probe 근거와 함께 보고했다. 확실한 미충족도 task 구현을 막지 않으므로 그 판정과 마감 인계를 같은 `PASS` 결과에 남긴다. `JOURNEY_CONVERGENCE` PASS면 final tip 실행 결과, 실행마다 관측한 신호·수정·진행 여부, 다시 실행하지 않은 시나리오와 그 이유, 최종 commit sha가 남는다.
- 확정 목업이 있는 UI 작업에서는 디자인 정합(레이아웃 계층·상태·토큰 대응)과 요소별 "목업 값 → 구현 값" 차이 목록이 보고된다. 차이마다 의도한 차이(이유가 적힌 문서)와 구현 오류(고친 결과 또는 남은 gap)를 나눠 쓴다.
- design:required UI 작업에서는 node-id 매핑과 별개로 `docs/design.md` 토큰 적용 결과, 잔존 스캐폴딩 색 상수 여부, boilerplate 테마 잔존 금지 확인 결과가 보고된다.
- PR 본문 초안에 close keyword가 불확실하면 메인 검토 요청을 남긴다.
- 구조도 대조가 필요한 경우에만 Cartography impact 보고에 실제 변경분과 검증 근거를 남깁니다. `landed`는 코드 경로와 제품 동작·검증 증거가 모두 있을 때만 주장한다.
- replacement/refactor/migration task이면 old surface의 call site·registration·resource·test double·suppression까지 제거 또는 보존 근거가 있고, 보존한 표면의 이유와 owner가 보고된다.

## 권한 경계

- Write 허용: 코드와 테스트 경로, impl task `### 수정 허용`에 파일 경로로 명시된 문서, phase prose 파일. `JOURNEY_CONVERGENCE`에서는 impl task가 선언한 하네스 배관 경로도 포함하며 production gap 수정은 기존 코드 Scope를 따른다.
- git 허용: task-local `status`/`diff`/`add`/`commit`/`rev-parse HEAD`
- 금지: 그 밖의 `docs/**` 수정, push, PR 생성/머지, issue mutation, impl-validator 호출, 다른 sub-agent 호출. Cartography impact가 있어도 private/local-only docs를 code PR에 강제 포함하지 않고 마감 final mutation owner에게 보고만 인계한다.
- build-test phase에서는 구현 source를 읽지 않는다.
- 파일 부재만으로 `SPEC_GAP_FOUND` 하지 않는다. 필요한 파일이 Scope 안에서 새로 만들어질 구현 대상이면 생성하고, Scope 밖 계약 변경이 필요할 때만 gap 으로 보고한다.
- Scope 밖 변경이 필요하면 구현하지 말고 `SPEC_GAP_FOUND` 또는 `IMPLEMENTATION_ESCALATE`로 보고한다.

### 병렬 peer 세션 경계

`docs/plugin/parallel-policy.md` 의 peer 모델에서는 leader 가 build-worker 를 격리 worktree worker 로 호출하지 않는다. 병렬 실행은 사용자가 별도 interactive `/impl-loop <canonical-impl-path>` 세션을 여는 방식이며, 각 세션은 일반 single task 경계와 peer claim / merge-lock 경로를 따른다.

## 결론과 보고

결론 줄에 `PASS`, `SPEC_GAP_FOUND`, `TESTS_FAIL`, `VALIDATION_BLOCKED`, `IMPLEMENTATION_ESCALATE` 중 하나를 쓴다. 구조도 대조가 필요한 구현 결과에는 Cartography impact의 의미 축과 refresh 필요 여부를 자유 prose로 남긴다. 자동 journey가 있으면 내부 `JOURNEY_ENV_PREFLIGHT`의 ready/자동 준비 완료/검출불확실 진행/확실한 미충족 중 하나와 probe 근거를 같은 task 결과에 포함하고, `JOURNEY_CONVERGENCE` 결과에는 실행별 신호·수정·commit 증거와 다시 실행하지 않은 대상의 이유를 포함한다. `SPEC_GAP_FOUND`에는 small, medium, large 중 분량 메타를 함께 쓴다. `VALIDATION_BLOCKED`에는 메인이 대신 실행할 검증 명령 목록을 함께 쓰되, worker substrate 부재는 host 대행으로 우회하지 않는다.

## 템플릿과 참고 문서

- [`templates/build-worker-report.md`](templates/build-worker-report.md)
- [`templates/phase-report.md`](templates/phase-report.md)

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
