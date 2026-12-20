# Project-local 제품 journey 실행 계약

> **Status**: ACTIVE
> **Scope**: 외부 활성 프로젝트의 핵심 journey 한 건을 실제 제품 경계에서 실행하고 product-acceptance가 읽을 receipt를 생성한다. UI journey는 같은 실행 계약에 단계별 화면 증거와 요소 bounds 기반 UX 정합성 판정을 더한다.

## 책임 경계

프로젝트가 실행 방법을 선언하고 dcNess plugin helper가 순서대로 실행한다. 특정 언어, 프레임워크, 테스트 도구를 요구하지 않는다.

1. `start`: 앱·서비스·CLI 진입점을 시작한다.
2. `health`: 다음 journey를 실행할 준비가 됐는지 확인한다.
3. `journey`: API·CLI·UI·실데이터 통합 경계에서 대상 AC assertion을 평가한다.
4. `cleanup`: 성공·실패와 무관하게 종료·정리한다.
5. `evidence_dir`: command exit와 log, 대상 AC, 실행 시각을 연결하는 receipt 위치다.

module-architect가 실앱 실행이 필요한 AC를 `(JOURNEY)` REQ로 지정하고 인수 환경과 하네스 배관 경로를 impl task에 선언한다. build-worker는 project-local e2e flow와 journey 매니페스트를 작성한 뒤, 모든 task가 끝난 final tip에서 별도 수렴 호출로 실제 실행·관찰·수정을 끝낸다. `product-acceptance`는 이 수렴 receipt를 직전 통과 기록으로 읽고, 그 이후의 변경분이 journey에 닿는지 판단해 final tip에서 다시 실행할 범위를 정한 뒤 판정한다. 고치기 위한 실행은 build-worker, 판정하기 위한 write-zero 실행은 product-acceptance 소유다. UI 경계도 네 command와 같은 assertion 판정을 재사용하며, helper가 브라우저를 직접 자동화하지 않는다. 프로젝트가 소유한 journey command가 화면을 조작하고 screenshot·상태 파일을 남긴다.

## 프로젝트 계약

build-worker가 만드는 매니페스트는 `.dcness/` 밖 owner module/소스 영역(예: `app/.maestro/dcness-journey.json`)에 둔다. `.dcness/`는 sub-agent write 보호 영역이므로 carve-out을 만들지 않는다. helper 실행 시 `--config`로 매니페스트 경로를 반드시 명시한다.

```json
{
  "version": 1,
  "journey_id": "account-export-cli",
  "target_ac": ["AC-EXPORT-1"],
  "boundary": "cli",
  "assertion": {
    "description": "export 명령이 실제 저장소에서 대상 파일을 생성하고 내용을 검증한다",
    "source": "journey_exit"
  },
  "human_intervention_count": 0,
  "acceptance_environment": {
    "automation": "automated",
    "requirements": [
      {
        "id": "project-cli-ready",
        "description": "worker 실행 컨텍스트에서 실제 CLI와 fixture 저장소에 도달한다",
        "probe": {
          "argv": ["./bin/app", "doctor"],
          "timeout_sec": 30
        },
        "prepare": {
          "argv": ["./scripts/prepare-acceptance.sh"],
          "timeout_sec": 300
        }
      }
    ]
  },
  "harness_paths": [
    "scripts/assert-export-journey.sh",
    "scripts/cleanup-export-journey.sh"
  ],
  "env": {
    "APP_ENV": "acceptance"
  },
  "commands": {
    "start": {
      "argv": ["./bin/app", "--version"],
      "mode": "command",
      "timeout_sec": 30
    },
    "health": {
      "argv": ["./bin/app", "doctor"],
      "timeout_sec": 30
    },
    "journey": {
      "argv": ["./scripts/assert-export-journey.sh"],
      "timeout_sec": 120
    },
    "cleanup": {
      "argv": ["./scripts/cleanup-export-journey.sh"],
      "timeout_sec": 30
    }
  },
  "evidence_dir": ".dcness-work/product-journey"
}
```

### 필드 의미

| 필드 | 계약 |
|---|---|
| `journey_id` | 소문자·숫자·`.`·`_`·`-`로 된 안정 식별자 |
| `target_ac` | journey assertion이 대조할 Story AC 식별자. 한 개 이상 필수 |
| `boundary` | `api`, `cli`, `integration`, `ui`, `mock`. `mock`은 fixture용이며 outcome PASS 불가 |
| `assertion.description` | command가 무엇을 판정하는지 제품 언어로 설명 |
| `assertion.source` | `journey_exit`이면 journey exit 0을 assertion PASS로 사용. `none`은 미평가 fixture이며 PASS 불가 |
| `human_intervention_count` | 실행 중 사람이 개입한 횟수. 없으면 0 |
| `epic_scope` | Epic 종료 확인용 선택 블록. 선언하면 [Epic 결과 요약](#epic-결과-요약)의 집계 단위가 된다 |
| `acceptance_environment.automation` | `automated` 또는 `human_verification`. 후자는 `자동 인수 불가, 사람 확인 필요`를 명시하는 값이며 env 선검증·수렴 호출 비발동 |
| `acceptance_environment.requirements` | worker 실행 컨텍스트가 실제로 도달해야 하는 device/emulator+socket, browser/driver, service+writable fixture, provisioned tenant, 특수 seed 권한 같은 요건 목록 |
| `acceptance_environment.requirements[].probe` | worker 실행 컨텍스트에서 요건 충족 여부를 확인하는 argv와 timeout. 판정 주체를 main 환경으로 바꾸지 않는다 |
| `acceptance_environment.requirements[].prepare` | emulator boot, container/service 기동, socket 노출처럼 기계적으로 준비할 수 있을 때 쓰는 선택 argv와 timeout |
| `harness_paths` | flow, seed, runner, manifest, env adapter처럼 수렴 호출이 대조·수정할 project-relative 하네스 배관 경로. write 권한을 여는 목록이 아니라 설계·리뷰 handoff 계약이며, 쓰기 경로는 impl task `### 수정 허용`에 둔다 |
| `env` | 네 단계에 공통으로 추가할 문자열 환경 변수 |
| `commands.*.argv` | shell 문자열이 아닌 argv 배열. setup/teardown/상태전이 오케스트레이션이 필요하면 `commands.journey.argv`에서 `bash`와 프로젝트 스크립트 경로를 명시적으로 선택 |
| `commands.*.timeout_sec` | 단계별 timeout. `journey` 는 1800초 이하(실기기·에뮬레이터 UI 여정은 화면 흐름이 누적돼 10분을 넘기 쉽다), `start`·`health`·`cleanup` 은 600초 이하 |
| `scenarios` | 선택. 화면 흐름 여러 개를 시나리오로 나눠 `commands.journey` 대신 선언한다. 자세한 규칙은 [시나리오 단위 실행](#시나리오-단위-실행) |
| `commands.start.mode` | 장기 실행 앱은 `service`, 종료되는 CLI 진입점은 `command` |
| `commands.start.startup_grace_sec` | service가 조기 종료하지 않았는지 확인할 유예 시간 |
| `evidence_dir` | `.dcness-work/product-journey/` 아래의 project-relative 위치 |

새 `(JOURNEY)`는 design/impl-task가 `acceptance_environment`와 `harness_paths`를 먼저 소유하고, build-worker가 같은 값을 project-local 매니페스트에 materialize한다. `automation=automated`이면 `/impl-loop`가 run 진입 직후 worker 실행 컨텍스트에서 probe와 가능한 prepare를 수행하고, 모든 task 완료 뒤 같은 실행 substrate의 fresh build-worker 수렴 호출을 연다. journey 미선언 story와 `automation=human_verification` journey에는 env 선검증·수렴 호출이 비발동이며 기존 `사람 확인 안내`로 남는다.

probe가 확실한 미충족을 보고하고 `prepare`가 없거나 실패 사유상 자동 준비가 불가능해도 구현은 그대로 진행한다. 검수 환경과 구현은 독립이므로 env 선검증은 구현의 blocker가 아니다. 모든 task 완료 뒤에도 환경을 준비할 수 없는 경우에만 [마감 절차](../../skills/impl-loop/impl-loop-finish.md#journey)에 따라 사용자에게 묻는다. 도구 부재처럼 검출 자체가 불확실하면 마찬가지로 차단하지 않고 구현·수렴으로 진행한다. main에서 보이는 device나 service는 worker 실행 컨텍스트의 도달성 증거를 대신하지 않는다.

사용자가 journey 검수 분리를 선택하면 메인은 해당 `journey_id`를 `dcness-helper journey-deferred record`로 현재 run의 `journey_deferred` 목록에 기록하고, 이후 판정은 `journey-deferred list`가 돌려주는 저장된 목록을 읽는다. 이는 설계가 소유한 `acceptance_environment.automation`을 바꾸거나 매니페스트를 다시 쓰지 않는다. 현재 run에서만 해당 journey를 `human_verification`/follow-up 처분으로 취급하며, 다른 자동 journey의 env 선검증·수렴·sealed 판정은 계속 수행한다.

start가 실패하거나 service가 유예 시간 안에 종료되면 `app_not_started`다. health가 실패하면 journey를 실행하지 않고 `journey_not_executed`로 남긴다. journey가 실행되지 않았거나 `assertion.source=none`이면 `assertion_not_evaluated`다. `mock` boundary는 모든 command가 exit 0이어도 `mock_only_boundary`이므로 PASS가 아니다. cleanup은 항상 실행하며 실패하면 전체 outcome도 FAIL이다.

### 시나리오 단위 실행

한 story의 AC를 화면 흐름 여러 개로 확인해야 하면 매니페스트 하나에 `scenarios`를 선언한다. 흐름마다 매니페스트를 나누면 매니페스트마다 `start`(빌드·설치·실행)와 `cleanup`이 다시 실행되어 전체 시간이 늘어난다. 흐름을 스크립트 하나로 묶으면 흐름 하나의 실패가 모든 AC의 실패로 기록되고, 고칠 때마다 전체 흐름을 다시 실행해야 한다.

```json
{
  "target_ac": ["AC-LOGIN-1", "AC-HOME-1"],
  "commands": {
    "start": { "argv": ["./scripts/install-and-launch.sh"], "mode": "command", "timeout_sec": 300 },
    "health": { "argv": ["./scripts/app-ready.sh"], "timeout_sec": 30 },
    "cleanup": { "argv": ["./scripts/cleanup.sh"], "timeout_sec": 60 }
  },
  "scenarios": [
    {
      "scenario_id": "login-flow",
      "description": "새 계정으로 로그인하면 홈으로 진입한다. 지나는 경로: 로그인 화면, 인증 API, 세션 저장, 홈 화면 진입",
      "argv": ["maestro", "test", "app/.maestro/login.yaml"],
      "timeout_sec": 300,
      "target_ac": ["AC-LOGIN-1"]
    },
    {
      "scenario_id": "home-flow",
      "description": "홈에서 최근 항목 목록이 보인다. 지나는 경로: 홈 화면, 최근 항목 저장소 조회, 목록 표시",
      "argv": ["maestro", "test", "app/.maestro/home.yaml"],
      "timeout_sec": 300,
      "target_ac": ["AC-HOME-1"]
    }
  ]
}
```

| 규칙 | 계약 |
|---|---|
| 선언 | `scenarios`와 `commands.journey`는 함께 쓸 수 없다. 시나리오를 선언하면 `commands`에는 `start`·`health`·`cleanup`만 둔다 |
| 시나리오 항목 | `scenario_id`(journey_id와 같은 문자 규칙, 매니페스트 안에서 유일), `description`, `argv`, `timeout_sec`(1800초 이하), `target_ac` |
| `description` | 시나리오가 확인하는 동작과 함께, 그 흐름이 지나는 화면·상태·데이터·외부 연동을 제품 언어로 적는다. 다시 실행할지 판단할 때 변경이 이 시나리오에 닿는지 읽는 재료다. helper는 이 내용을 해석하지 않으며, 경로 목록과 변경 파일을 기계적으로 대조하는 데 쓰지 않는다 |
| AC 담당 | 각 시나리오의 `target_ac`는 top-level `target_ac` 안의 값이다. top-level AC는 모두 시나리오 하나 이상이 담당해야 하고, top-level `target_ac`에 같은 AC를 두 번 쓰지 않는다 |
| UI 화면 단계 | `boundary=ui`이면 각 `ui_evidence.steps[]`에 그 화면을 남기는 시나리오의 `scenario_id`를 적는다. 단계의 `target_ac`는 그 시나리오가 담당하는 AC여야 한다. 시나리오가 없는 매니페스트의 단계에는 `scenario_id`를 쓰지 않는다 |
| 실행 순서 | `start` → `health` → 시나리오를 선언 순서대로 → `cleanup`. `start`와 `cleanup`은 한 번씩만 실행한다. 시나리오 하나가 실패해도 다음 시나리오를 계속 실행한다 |
| 독립 실행 | helper는 시나리오 사이에서 앱 상태를 정리하지 않는다. 각 시나리오는 시작할 때 자기 상태(로그인 여부, seed 데이터, 첫 화면)를 스스로 준비해야 한다. 그래야 실패한 시나리오만 다시 실행할 수 있다 |
| AC 판정 | AC는 담당 시나리오가 모두 exit 0이고, UI 경계라면 그 AC를 선언한 `ui_evidence` 단계의 증거가 모두 있고 그 AC를 선언한 `ux_integrity` 요소가 모두 가려지지 않았을 때만 `PASS`다. `start`·`health`·`cleanup` 실패, `mock` boundary, `assertion.source=none`이면 모든 AC가 `FAIL`이다 |
| outcome | 모든 AC가 `PASS`이고 failure reason이 없을 때만 `PASS`다. `product_ac.passed`는 `PASS`인 AC 수이므로 일부 AC만 통과한 실패 receipt도 통과한 AC 수를 보존한다 |

수정 과정에서는 실패한 시나리오만 골라 다시 실행할 수 있다.

```sh
"$PLUGIN_ROOT/scripts/dcness-product-journey" run \
  --project-root "$PROJECT_ROOT" \
  --config app/.maestro/dcness-journey.json \
  --scenario home-flow
```

- `--scenario`는 여러 번 쓸 수 있다. 선언되지 않은 id나 시나리오가 없는 매니페스트에 쓰면 계약 오류(exit 2)다.
- 이때도 `start`·`health`·`cleanup`은 한 번씩 실행한다. UI 경계이면 선택한 시나리오의 화면 단계만 판정한다.
- 담당 시나리오 중 실행하지 않은 것이 있는 AC는 `NOT_RUN`이다. 다만 실행한 시나리오가 실패했거나 그 시나리오의 화면 증거·UX 정합성 판정이 실패하면 그 AC는 `FAIL`이다.
- 선택한 시나리오의 AC에 `FAIL`이 없으면 exit 0이다.
- 이 receipt는 `partial=true`로 남는다. 부분 실행 receipt는 Epic 결과 요약과 outcome scorecard가 읽지 않는다. 수렴과 acceptance에서 나머지 시나리오를 다시 실행할지는 agent가 변경분을 읽고 정한다([다시 실행할지 판단하는 재료](#다시-실행할지-판단하는-재료)). 전체 통과 receipt가 한 번도 없는 journey는 Epic 결과 요약·scorecard 집계에서 통과로 세지 않는다. Story 검수 판정은 이 집계와 별개로 시나리오별 통과 기록을 근거로 할 수 있다.

`scenarios`가 없는 기존 매니페스트는 `commands.journey` 하나로 지금과 같이 실행·판정한다. 이런 매니페스트는 일부만 다시 실행할 수 없다. 다시 실행해야 하는데 변경이 그 안의 일부 흐름에만 닿으면, agent는 전체를 그대로 실행하기 전에 그 매니페스트를 시나리오로 나눌지 판단한다. 나누는 비용(대본을 흐름별로 쪼개고 담당 AC와 시작 상태를 적는 작업)과 앞으로 반복될 전체 실행 비용을 비교해 정한다. 한 번만 실행하고 다시 쓰지 않을 매니페스트라면 나누지 않아도 된다. 여러 매니페스트를 일괄 변환하는 도구는 두지 않는다. 대본의 어느 구간이 어느 AC를 확인하는지는 읽고 판단해야 하기 때문이다.

### `(JOURNEY)` flow 설계 경계

- flow 산출물은 단일 UI yaml에 한정되지 않는다. 시드, 역할 교체, 네트워크 상태 토글처럼 전후 상태를 엮어야 하면 build-worker가 setup/teardown/상태전이 스크립트를 함께 작성하고 journey argv에서 오케스트레이션한다.
- negative 동작 계약은 부재만 기다리지 않고 대응하는 양성 프록시 event를 REQ와 assertion에 명시한다. 양성 프록시가 없으면 자동 PASS를 만들지 않고 `사람 확인 안내`로 분리한다.
- 관찰 창이 sub-second인 상태나 순수 위치·픽셀 판정은 flaky한 `(JOURNEY)`로 강제하지 않고 `사람 확인 안내`로 분리한다. 관찰할 화면·동작과 통과 조건은 함께 적고, 마감 때 메인이 그 조건으로 직접 확인한다.

## UI 증거 확장

`boundary=ui`는 위 project-local 계약에 `ui_evidence.steps`와 아래 [UX 정합성 렌즈](#ux-정합성-렌즈)의 `ux_integrity`를 함께 추가한다. 이 절의 예시는 `ui_evidence` 부분만 떼어 보인 조각이며, `ux_integrity` 없이 실행하면 계약 오류(exit 2)다. 최소 두 단계가 필요하며 `final=true`인 단계들이 `target_ac` 전부를 덮어야 한다. 각 evidence path는 해당 run directory 내부의 상대 경로이고 type은 `screenshot`, `state`, `log` 중 하나다.

```json
{
  "boundary": "ui",
  "target_ac": ["AC-ONBOARD-1"],
  "ui_evidence": {
    "steps": [
      {
        "step_id": "onboarding",
        "description": "생년월일과 동의를 입력한 화면",
        "target_ac": ["AC-ONBOARD-1"],
        "final": false,
        "evidence": [
          {"path": "onboarding.png", "type": "screenshot"}
        ]
      },
      {
        "step_id": "result",
        "description": "제출 뒤 제품 AC를 판정하는 최종 화면",
        "target_ac": ["AC-ONBOARD-1"],
        "final": true,
        "evidence": [
          {"path": "result.png", "type": "screenshot"},
          {"path": "browser-assertions.log", "type": "log"}
        ]
      }
    ]
  }
}
```

helper는 command 환경에 `DCNESS_PRODUCT_JOURNEY_RUN_DIR` 절대경로를 주입한다. 프로젝트 journey command는 이 위치에 선언한 파일을 생성한다. receipt에는 project-relative path, 존재 여부, SHA-256을 단계별로 기록한다. 파일이 없거나 비어 있거나 run directory 밖 symlink면 `ui_evidence_missing`으로 FAIL한다. screenshot 파일 자체가 assertion을 대신하지 않으며, `journey_exit=0`이 단계별 화면 assertion 평가를 증명해야 한다.

이는 UI 전용 실행기나 범용 E2E 플랫폼이 아니다. 기존 Playwright, AppTest, XCUITest 같은 project-local 도구 또는 수동으로 보존된 자동화 driver를 journey command가 선택하고, dcNess helper는 실행 순서·receipt·무결성만 맡는다.

## UX 정합성 렌즈

요소가 화면에 존재한다는 가시성 assertion만으로는 `boundary=ui`의 REQ를 닫을 수 없다. 요소가 시스템 chrome이나 다른 레이어에 가려 실제로 조작·판독이 불가능해도 "보인다"는 assertion은 그대로 통과하므로, 기능 assertion이 exit 0이어도 사람이 보면 깨진 화면이 제품 outcome PASS가 되는 false-green이 구조적으로 가능하다. 그래서 `boundary=ui` 매니페스트는 `ux_integrity`를 반드시 선언하고, helper가 요소의 실제 bounds를 근거로 겹침·가림을 판정한다. 선언이 없으면 `ui_evidence`와 같은 계약 오류(exit 2)이며, product-acceptance는 이를 실행 불가 gap으로 분리한다.

책임 경계는 기존과 같다. 플랫폼별 화면 hierarchy를 어떤 도구로 dump하는지는 프로젝트 harness가 소유하고, dcNess는 그 결과를 읽어 판정하는 계약과 계약 부재의 gap 판정만 소유한다.

요소 bounds는 한 화면 상태 안에서만 의미가 있으므로 판정 단위는 화면 snapshot이다. 각 snapshot은 `ui_evidence.steps`의 한 단계에 묶이고 자기 layout report를 가진다. 서로 다른 화면의 요소를 한 report에 합치면 남의 화면 요소끼리 가림 판정이 나므로, snapshot끼리 같은 layout report 경로를 공유할 수 없다. 요소가 닫는 AC도 그 단계가 evidence로 내세운 AC 안에서만 고를 수 있고, AC를 실제로 닫는 `final=true` 단계는 자기 snapshot으로 자기 AC를 전부 판정해야 한다. 그렇지 않으면 앞 화면 요소가 뒤 화면의 AC를 대신 닫아, 정작 가려진 최종 화면 판정을 통째로 생략할 수 있다.

```json
{
  "boundary": "ui",
  "target_ac": ["AC-ONBOARD-1", "AC-ONBOARD-2"],
  "ux_integrity": {
    "snapshots": [
      {
        "step_id": "onboarding",
        "layout_report": "onboarding-layout.json",
        "mockup_reference": "docs/design-variants/onboarding.html",
        "elements": [
          {
            "element_id": "permission-banner-cta",
            "target_ac": ["AC-ONBOARD-1"],
            "node_id": "onboarding.permission-cta"
          }
        ]
      },
      {
        "step_id": "result",
        "layout_report": "result-layout.json",
        "elements": [
          {"element_id": "result-confirm-cta", "target_ac": ["AC-ONBOARD-2"]}
        ]
      }
    ]
  }
}
```

| 필드 | 계약 |
|---|---|
| `ux_integrity.snapshots` | 화면 단위 판정 목록. 한 개 이상 필수이며 `final=true`인 각 `ui_evidence` 단계마다 그 단계 자신의 snapshot이 해당 단계의 AC를 전부 판정해야 한다 |
| `ux_integrity.snapshots[].step_id` | 이 snapshot이 판정하는 화면. `ui_evidence.steps`에 선언한 `step_id` 중 하나여야 하고 snapshot 사이에서 유일하다. 그 단계가 evidence로 내세운 AC만 이 snapshot에서 닫을 수 있다 |
| `ux_integrity.snapshots[].layout_report` | journey command가 run directory 안에 생성하는 그 화면의 layout report 상대 경로. snapshot끼리 공유할 수 없다 |
| `ux_integrity.snapshots[].elements` | 그 화면에서 REQ를 닫는 근거가 되는 요소 목록. 한 개 이상 필수 |
| `ux_integrity.snapshots[].elements[].element_id` | layout report의 같은 식별자와 대응하는 요소 id |
| `ux_integrity.snapshots[].elements[].node_id` | 확정 목업의 `data-node-id`. 그 snapshot이 `mockup_reference`를 선언하면 요소마다 필수 |
| `ux_integrity.snapshots[].mockup_reference` | 그 화면의 확정 목업 경로(`docs/design-variants/screens/<screen-id>.html`). 선언하면 receipt에 보존돼 목업 기준 배치 판정의 입력이 된다 |

### layout report 계약

프로젝트 journey command는 `DCNESS_PRODUCT_JOURNEY_RUN_DIR` 아래에 화면마다 다음 형태의 layout report를 생성한다. 좌표계는 viewport 기준 픽셀이며 `safe_area`는 시스템 chrome(status bar, navigation bar, notch 등)이 점유한 inset이다.

```json
{
  "version": 1,
  "viewport": {"width": 1080, "height": 2400},
  "safe_area": {"top": 96, "right": 0, "bottom": 48, "left": 0},
  "elements": [
    {
      "element_id": "permission-banner-cta",
      "bounds": {"x": 40, "y": 400, "width": 1000, "height": 120},
      "z": 0
    },
    {
      "element_id": "modal-scrim",
      "bounds": {"x": 0, "y": 96, "width": 1080, "height": 2256},
      "z": 5
    }
  ]
}
```

`safe_area`의 네 inset과 요소별 `z`는 생략할 수 없고 모든 수치는 유한한 값이어야 한다. 둘 다 판정의 입력 자체이므로, 없는 값을 0으로 가정하거나 `NaN`을 그대로 받아들이면 chrome 침범과 가림이 검출 불가능한 상태가 조용히 PASS로 바뀐다. chrome이 없는 화면은 0을 명시하고, hierarchy dump가 draw order를 제공하지 못하면 그 report로는 판정하지 않는다. 선언하지 않은 요소도 report에 담아야 가림 판정의 상위 레이어로 쓰인다. 같은 `element_id`가 두 번 나오면 어느 요소를 판정할지 모호하므로 report 전체를 무효로 본다.

### 판정 규칙

helper는 snapshot마다 자기 layout report만 읽고, 선언한 요소마다 두 가지를 bounds에서 계산한다.

- **`ux_integrity_chrome_overlap`** — 요소 bounds가 viewport ∩ safe area 안에 완전히 들어가지 않는다. 시스템 chrome 침범과 viewport 밖 잘림을 함께 잡는다.
- **`ux_integrity_occluded`** — 요소 중심점을 같은 화면에서 `z`가 더 큰 요소가 덮는다. 조작·판독의 대표 지점이 상위 레이어에 막힌 상태다. 단, 대상 요소 bounds 안에 완전히 들어가는 요소는 그 요소의 구성 부분(버튼 안의 label·icon 등)으로 보고 가림 후보에서 제외한다. 이 제외가 없으면 자식 노드를 별도로 dump하는 흔한 hierarchy에서 정상 버튼이 전부 실패한다.

layout report가 없거나 비었거나 run directory 밖 symlink면 `ux_integrity_report_missing`, 위 schema로 읽히지 않으면 `ux_integrity_report_invalid`, 선언한 요소가 그 화면 report에 없으면 `ux_integrity_element_missing`이다. 어느 하나라도 발생하면 journey exit이 0이어도 outcome은 FAIL이며, receipt에는 snapshot별로 요소 bounds, `within_safe_area`, `occluded_by`, layout report의 SHA-256이 남는다. 사람 확인으로 미루지 않고 journey 실행 경로에서 판정한다.

receipt에 적힌 판정값은 근거를 대신하지 않는다. scorecard가 receipt를 읽을 때 무엇을 판정해야 했는지는 receipt가 아니라 tracked 매니페스트에서 다시 읽고(`declaration_sha256`로 대조), 그 선언과 해시가 일치하는 layout report로 판정을 다시 계산해 기록값과 대조한다. 그래서 `occluded_by`만 고쳐 쓴 receipt, 뒤 화면 snapshot을 지우고 그 AC를 앞 요소로 옮긴 receipt, 가려진 요소를 같은 report 안의 멀쩡한 다른 요소로 바꿔치기한 receipt가 모두 구조 무효로 버려진다. 매니페스트의 UX 선언을 바꾸면 그 이전 receipt는 다른 계약의 산물이므로 더 이상 집계되지 않는다.

관찰 창이 sub-second인 상태나 픽셀 단위 시각 회귀는 여전히 이 렌즈의 대상이 아니다. 이 렌즈는 스크린샷 diff가 아니라 요소 bounds의 겹침·가림만 판정한다.

### 확정 목업과의 연결

확정 목업이 있는 화면은 impl task의 `디자인 참조` 절이 진본이다. 그 절의 확정 목업 경로와 핵심 `data-node-id` 매핑을 build-worker가 해당 화면 snapshot의 `mockup_reference`와 요소별 `node_id`로 materialize하고, helper가 그대로 receipt에 보존한다. product-acceptance는 이 링크로 목업 기준 배치와 실제 bounds를 같은 요소 단위에서 대조하며, 목업 없이 진행하기로 한 화면은 `mockup_reference`를 생략해 그 사실이 receipt에 드러나게 한다.

## 실행과 receipt

```sh
"$PLUGIN_ROOT/scripts/dcness-product-journey" run \
  --project-root "$PROJECT_ROOT" \
  --config app/.maestro/dcness-journey.json
```

성공은 exit 0, 실행된 제품 gap은 exit 1, 잘못된 계약은 exit 2다. 표준 출력의 첫 줄은 receipt 경로이고, 그 뒤 `[product-journey]`로 시작하는 줄은 [다시 실행할지 판단하는 재료](#다시-실행할지-판단하는-재료)다. 여정을 실행하지 않고 매니페스트 계약만 확인하려면 같은 인자로 `validate` 를 쓴다(통과 exit 0, 계약 위반 exit 2, 명령 실행·evidence 기록 없음). 각 run은 `evidence_dir/<run-id>/`에 단계별 log와 `receipt.json`을 남긴다. receipt는 다음 의미를 포함한다.

- 실제 시작 여부 `app_started`, journey 실행 여부 `journey_executed`.
- assertion의 설명·근거·평가 여부·결과.
- 단계별 argv, exit code, timeout 여부와 선언 `timeout_sec`, wall-clock과 log 위치.
- `timeout_warnings`: 통과했지만 선언 timeout 의 80% 이상을 쓴 단계의 소요·상한·비율. 같은 여정이 다음 실행에서 상한에 걸릴 수 있다는 신호다. 시나리오는 `scenario:<scenario_id>` 단계로 기록한다.
- 시나리오 매니페스트이면 `scenarios`(시나리오별 담당 AC, 실행 여부, exit code, timeout 여부, 소요 시간, log 위치와 SHA-256), `ac_results`(AC별 `PASS`/`FAIL`/`NOT_RUN`), `partial`, `selected_scenarios`. 소비자는 시나리오와 AC 대응을 tracked 매니페스트와 대조하고 `ac_results`를 receipt 안의 결과로 다시 계산한다. 대응이나 판정이 다르면 그 receipt를 버린다.
- UI journey이면 핵심 단계 설명·대상 AC·최종 단계 여부·screenshot/state/log path와 SHA-256.
- UI journey이면 UX 정합성 렌즈의 화면 snapshot별 layout report path·존재 여부·SHA-256, 확정 목업 링크, 요소별 bounds·`within_safe_area`·`occluded_by`.
- 대상 AC의 passed/total denominator, 사람 개입, 실행 증거 종류.
- log별 sha256과 failure reason.
- `code_revision`: 실행을 시작할 때의 tracked HEAD 커밋 식별자. git 저장소가 아니거나 읽지 못하면 `unknown`이다. `uncommitted_changes`는 그 시점에 커밋되지 않은 변경이 있었는지(`true`/`false`, 알 수 없으면 `null`)다. 이 두 필드가 없는 과거 receipt도 그대로 읽힌다.
- `completed`: 실행이 끝까지 진행돼 마지막으로 쓴 receipt이면 `true`, 실행 도중에 쓴 receipt이면 `false`다. 이 필드가 없는 과거 receipt는 끝까지 진행된 것으로 읽는다.

### 도중에 중단된 실행

시나리오 매니페스트이면 helper는 시나리오가 하나 끝날 때마다 `receipt.json`을 다시 쓴다. 실행이 도중에 중단되면 마지막으로 끝난 시나리오까지의 receipt가 남는다.

- 이 receipt는 `completed=false`, `partial=true`다. 끝난 시나리오는 `executed=true`이고, 중단된 시나리오와 시작하지 못한 시나리오는 `executed=false`다. 중단된 시나리오의 log 파일은 run directory에 남지만 receipt에는 연결하지 않는다.
- AC 판정은 끝난 시나리오만으로 계산한다. 정리 명령은 아직 실행되지 않았으므로 정리 실패로 세지 않는다. UI 경계이면 끝난 시나리오의 화면 단계만 판정한다.
- 실행 도중 receipt를 만들거나 쓰지 못해도(디스크 부족, 읽을 수 없는 증거 등) 실행은 멈추지 않는다. stderr에 경고를 남기고 남은 시나리오와 정리 명령을 그대로 진행한다.
- 그래서 남은 receipt는 마지막으로 저장에 성공한 시점까지의 관찰이다. 그 뒤에 끝난 시나리오는 `executed=false`로 남을 수 있고, 첫 저장부터 실패했으면 receipt가 없다. 시나리오 log와 stderr 경고로 실제 실행 여부를 확인할 수 있다.
- `completed=false` receipt는 실행이 아직 진행 중일 때도 보인다. `finished_at`은 그 receipt를 마지막으로 쓴 시각이다.
- 중단되면 helper는 정리 명령과 서비스 종료를 실행하지 않는다. 실행 도중 receipt는 정리 명령 전에 쓰이므로 `commands`에 `cleanup`이 없다. 정리 명령 도중이나 직후에 중단돼도 같으므로, `cleanup`이 없다는 사실은 정리 명령이 실행되지 않았다는 증거가 아니다.
- 이 receipt는 부분 실행 receipt와 같이 Epic 결과 요약과 outcome scorecard가 읽지 않는다. `completed`가 `true`가 아닌 receipt는 `partial` 값과 무관하게 집계에서 버린다.
- 이 receipt는 실행 이력에 들어가므로 누적 실행 횟수·시간에 포함되고, `skip --basis-run`으로 지목할 수 있다. 이어서 무엇을 실행할지는 agent가 [재실행 판단 기준](agents/_shared/rerun-judgment.md)으로 정한다.
- 시작 명령이나 준비 확인 도중에 중단되면 끝난 시나리오가 없으므로 receipt가 남지 않는다. 시나리오가 없는 매니페스트도 실행이 끝나야 receipt가 남는다.

### 다시 실행할지 판단하는 재료

helper는 무엇을 다시 실행할지 정하지 않는다. 그 판단은 실행을 요청하는 agent가 하고, helper는 판단에 필요한 사실만 남긴다.

**직전 통과 이후의 변경분.** 통과한 receipt의 `code_revision`과 현재 HEAD 사이의 diff가 "직전 통과 이후 바뀐 것"이다. `uncommitted_changes=true`인 receipt는 그 커밋만으로 실행 대상을 설명하지 못하므로, 커밋 diff를 변경분 전체로 읽지 않는다. `code_revision`이 `unknown`이거나 필드가 없으면 변경분을 계산할 수 없다.

**누적 비용과 실패 신호.** `run`은 receipt 경로를 첫 줄에 출력한 뒤 같은 `journey_id`의 지난 실행을 모두 읽어 다음을 출력한다. 부분 실행도 실행 횟수와 시간에 포함한다.

```text
.dcness-work/product-journey/run-1791253823/receipt.json
[product-journey] journey=account-export-cli outcome=FAIL code_revision=9b6fb557… uncommitted_changes=yes
[product-journey] cumulative runs=17 failed=16 partial=3 duration=3h52m
[product-journey] consecutive failures=13 duration=2h10m
[product-journey] failure signal: same as the previous run, 13 runs in a row (…)
[product-journey] run_dir=.dcness-work/product-journey/run-1791253823 size=4.2MB
```

- `cumulative`: 이 journey의 전체 실행 횟수, 실패 횟수, 부분 실행 횟수, 명령 실행 시간 합계.
- `consecutive failures`: 마지막 통과 이후 연속으로 실패한 실행 횟수와 그 시간. 실패한 실행에만 출력한다.
- `failure signal`: 직전 실행과 실패 신호가 같은지(`same as the previous run, N runs in a row`), 다른지(`differs from the previous run`), 직전 실행이 통과였는지(`previous run passed`), 첫 실행인지(`no previous run`).
- `run_dir`: 이번 실행 폴더의 경로와 용량. 읽지 못한 항목이 있으면 `unreadable=<개수>`를 붙이며, 이때 용량은 실제보다 작다. 실행 폴더는 실행마다 새로 생기고 지워지지 않으므로 이 용량이 실행 횟수만큼 쌓인다. log·화면 증거보다 훨씬 크면 실행 폴더 내용을 열어 [실행 폴더에 두는 것](#실행-폴더에-두는-것)을 어긴 항목이 있는지 확인한다.

실패 신호는 failure reason, 실패한 단계와 시나리오의 exit code, 빠진 화면 증거, 판정에 실패한 layout 요소를 비교한다. log 본문은 비교하지 않는다. 그래서 같은 exit code 뒤에 서로 다른 결함이 있어도 같은 신호로 나온다. 신호가 같다는 출력은 "원인이 같다"가 아니라 "관찰이 구분되지 않는다"는 뜻이다.

**다시 실행하지 않은 대상의 기록.** 변경분이 닿지 않는다고 판단해 journey나 시나리오를 다시 실행하지 않았으면 그 판단을 기록으로 남긴다.

```sh
"$PLUGIN_ROOT/scripts/dcness-product-journey" skip \
  --project-root "$PROJECT_ROOT" \
  --config app/.maestro/dcness-journey.json \
  --reason "문서만 바뀌어 이 흐름이 지나는 화면 코드에 닿지 않는다" \
  --scenario login-flow \
  --basis-run run-1700000000
```

- `--reason`은 필수다. `--scenario`를 생략하면 journey 전체를 다시 실행하지 않았다는 기록이다.
- `--basis-run`은 agent가 근거로 삼은 실행 id다. 전체·부분 실행, PASS·FAIL 실행 모두 지목할 수 있다(FAIL 실행 안에서 통과한 시나리오를 근거로 쓸 때). 같은 journey에 없는 실행 id이거나, 메인·linked worktree 기록에 같은 실행 id가 둘 이상 있어 하나로 정할 수 없으면 계약 오류(exit 2)다. 생략하면 `basis`는 `null`로 남는다.
- 기록은 `evidence_dir/<run-id>/skip.json`에 남고, 기록 시점의 `code_revision`·`uncommitted_changes`, 이유, 대상 시나리오, 지목한 근거 실행(`basis`: run id·커밋·outcome·부분 실행 여부·실행 단위 실패 여부), 대상별 가장 최근 실행 결과(`latest_results`)를 담는다. 근거 실행 뒤에 대상이 실패하고 다시 통과하지 않은 실행이 있으면 `later_failure`로 함께 기록한다. 실패는 다음처럼 시나리오에 귀속한다.
  - 시나리오 exit code 실패와, 빠진 화면 증거·layout 판정 실패는 그 화면 단계를 선언한 시나리오(`ui_evidence.steps[].scenario_id`)의 실패다. receipt 의 화면 단계는 `scenario_id` 를 함께 남기고, 이 필드가 없는 과거 receipt 는 tracked 매니페스트의 화면 단계로 대응시킨다.
  - 정리 실패, `mock` boundary, 시나리오에 대응하지 않는 화면 단계의 실패는 실행 단위 실패다. 시나리오가 exit 0이어도 그 실행이 실행한 모든 시나리오를 `FAIL`로 표시한다.
  - 앱 미기동·준비 확인 실패처럼 시나리오를 실행하지 못한 실행은 실행하지 않은 시나리오의 가장 최근 결과를 바꾸지 않는다. 누적 실행 횟수·시간과 실패 신호에는 그대로 포함한다.
- linked worktree 에서 실행하면 실행 이력과 `--basis-run` 조회는 그 worktree 와 메인 worktree 의 기록을 함께 읽는다. 메인 worktree 는 linked worktree 의 기록을 읽지 않는다.
- 도구는 근거를 고르거나 비우지 않는다. 실행 뒤 매니페스트가 바뀌어 receipt가 집계에서 빠져도 지목한 근거는 그대로 기록한다. `latest_results`와 `later_failure`는 판단 재료이며, 생략할지는 agent가 [재실행 판단 기준](agents/_shared/rerun-judgment.md)으로 정한다.
- 이 기록은 receipt가 아니다. Epic 결과 요약과 outcome scorecard는 읽지 않으며, 통과 수에도 실행 수에도 들어가지 않는다. 다시 실행하지 않은 대상이 이후 실패했는지는 같은 `journey_id`의 뒤따르는 receipt와 이 기록을 시간 순으로 맞춰 확인한다.

repository operations의 `harness/outcome_scorecard.py`는 helper receipt 중 구조가 유효하고 snapshot cutoff 안에 있는 것만 읽는다. scorecard 구현은 release artifact에 포함되지 않으며 plug-in runtime이 이를 import하지 않는다. journey PASS/전체 실행 수와 제품 AC passed/total을 각각 보존하며 guard·validator·PR 지표를 제품 outcome 분자에 넣지 않는다.

## Epic 결과 요약

모든 Story가 통합된 Epic 종료 시점에는 그 Epic을 대표하는 사용자 흐름을 실행해 Epic 종료 가능 여부를 판정한다. 대표 흐름 선정과 실행 전 안내와 승인 조건은 [`/impl-loop` 마감](../../skills/impl-loop/impl-loop-finish.md#대표-사용자-흐름과-epic-결과-요약)과 [`/acceptance`](../../skills/acceptance/SKILL.md)가 소유하고, 본 계약은 승인된 흐름을 Epic 단위로 보존·집계하는 부분만 소유한다.

### `epic_scope`

대표 흐름으로 정한 매니페스트는 `epic_scope`를 선언한다. 선언하지 않은 journey는 Story 단위 검수에는 그대로 쓰이지만 어떤 Epic에도 귀속되지 않는다.

```json
{
  "epic_scope": {
    "epic": "epic-01-messaging",
    "representative_story": "story-04-compose-and-send",
    "selection_rationale": "새 메시지 작성과 발신이 앱 진입·대화 목록·대화 화면·발신 상태를 한 흐름으로 통과한다",
    "execution_environment": "android-emulator-api34"
  }
}
```

| 필드 | 계약 |
|---|---|
| `epic_scope.epic` | 이 흐름이 대표하는 Epic 식별자. `journey_id`와 같은 문자 규칙 |
| `epic_scope.representative_story` | 대표로 고른 Story 식별자. 같은 문자 규칙 |
| `epic_scope.selection_rationale` | 그 Story를 대표로 고른 이유를 제품 언어로 쓴 문장 |
| `epic_scope.execution_environment` | 실제 앱 경계를 어디서 실행했는지 (에뮬레이터·기기·서비스 등) |

네 필드는 선언하면 모두 필수이며 하나라도 비면 계약 오류(exit 2)다. helper는 실행 시점의 tracked HEAD를 `epic_scope.code_revision`으로 receipt에 덧붙인다. git 저장소가 아니거나 revision을 읽지 못하면 `unknown`을 기록한다. receipt의 `epic_scope`가 위 다섯 필드 정확히 그대로가 아니거나 `code_revision`이 revision 형태도 `unknown`도 아니면 그 receipt는 구조 무효로 버려진다. 그래서 다른 Epic의 결과를 자기 Epic으로 옮겨 적은 receipt, 대표 Story만 바꿔 쓴 receipt, 실행 버전을 지운 receipt가 집계에 들어오지 못한다.

### 집계와 종료 판정

```sh
"$PLUGIN_ROOT/scripts/dcness-product-journey" epic-summary   --project-root "$PROJECT_ROOT"   --epic epic-01-messaging
```

Epic 종료 가능이면 exit 0, 아직 아니면 exit 1, 잘못된 Epic 식별자는 exit 2다. 집계 규칙은 다음과 같다.

- 요약은 자기 `epic`을 선언한 receipt만 읽는다. 다른 Epic의 흐름과 `epic_scope` 없는 journey는 분자에도 분모에도 들어가지 않는다.
- 같은 `journey_id`가 여러 번 실행됐으면 가장 최근 실행만 센다. 배관을 고쳐 다시 통과한 흐름은 이전 실패를 덮고, 통과 뒤 다시 실패한 흐름은 이전 통과를 덮는다. `--scenario`로 일부 시나리오만 실행한 부분 실행은 세지 않는다.
- Epic 종료 가능은 그 Epic의 대표 흐름이 하나 이상 있고 그 전부가 통과했을 때만 참이다. 실행 기록이 아예 없으면 종료 가능이 아니다.
- `mock` boundary, 앱 미기동, 흐름 미실행, 성공 조건 미평가, 화면 증거 누락, UX 정합성 위반은 모두 실패이므로 제품 확인 통과로도 Epic 종료 가능으로도 집계되지 않는다.

출력은 사용자가 그대로 읽는 제품 언어 문장이다. 대표 흐름이 무엇이고 왜 대표인지, 어떤 완료 기준을 어떤 환경과 구현 버전에서 확인했는지, 막혔다면 무엇이 막았고 어느 Story의 어느 기준을 다시 봐야 하는지를 적는다. 매니페스트 형태, 내부 지표 이름, 원시 집계 수치는 이 출력에 넣지 않는다.

## 실행 폴더에 두는 것

helper는 실행할 때마다 `evidence_dir/<run-id>/` 실행 폴더를 새로 만들어 `DCNESS_PRODUCT_JOURNEY_RUN_DIR`로 넘긴다. 지난 실행 폴더는 지우지 않는다. 누적 실행 횟수, 실패 신호, `skip --basis-run`, Epic 결과 요약이 지난 receipt를 읽기 때문이다. 그래서 실행 폴더에 둔 것은 실행 횟수만큼 디스크에 쌓인다. worktree마다 evidence root가 따로 있으면 worktree마다 따로 쌓인다.

- 실행 폴더에는 단계 log, receipt, 선언한 화면 증거와 layout report, 실패를 관찰하는 데 쓰는 log·스크린샷만 둔다.
- Gradle·npm·pip 캐시, 도구 홈(`GRADLE_USER_HOME`, `ANDROID_USER_HOME` 등), 빌드 산출물처럼 다시 만들 수 있는 큰 디렉터리는 실행 폴더에 두지 않는다. 도구 기본 위치를 쓰거나, 실행 사이에 재사용하는 evidence root 밖 위치를 쓰거나, 임시 위치에 만들고 cleanup 단계에서 지운다.
- sandbox가 도구 기본 위치 쓰기를 거부해도 그 위치를 실행 폴더나 작업 디렉터리로 옮겨 피하지 않는다. 거부 메시지를 남기고 실행 불가로 보고해 권한 승인 경로로 넘긴다.

## 배포와 보존

helper와 runtime은 plugin 본체의 `scripts/dcness-product-journey`, `harness/product_journey.py`로 배포된다. 사용자 repo에 helper 사본을 복사하지 않는다. 프로젝트 계약은 opt-in이며 `/init-dcness`가 자동 생성하거나 덮어쓰지 않는다.

계약을 팀과 공유해야 하면 owner module/소스 영역의 매니페스트와 e2e flow를 프로젝트가 명시적으로 관리한다. plugin에 포함된 build-worker가 활성 프로젝트의 해당 영역에 산출물을 만들기 때문에 신규 `/init-dcness` deploy 스텝은 필요 없다. 실행 log와 receipt는 재생성 가능한 실측 evidence이므로 gitignore 대상 `.dcness-work/product-journey/`에 둔다.
