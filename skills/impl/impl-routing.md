# impl 분기 규칙 SSOT

> **Status**: ACTIVE
> **Scope**: `/impl` skill 전용. 자유 구현 요청을 direct / design-doc 으로 판정하고, 내부 구현 소유자, high-risk 권고, review provider, retry 를 정한다. 진행 절차는 [`SKILL.md`](SKILL.md). 용어·공개 진입점·분기 표현을 수정하거나 리뷰할 때는 [`terms.md`](../../docs/plugin/terms.md) 를 확인한다.

## 읽는 법

분기 규칙은 권고다. hard safety gate 는 branch/PR/test/review/CI 와 순서 차단 훅이 보존한다. 사용자는 구현 경로 이름을 외우지 않고 `/impl <작업>`만 말하면 된다.

`/impl`의 공개 경로는 그대로 direct/design-doc 두 개다. 구현 엔진은 공개 축이 아니라 첫 source edit 전에 이미 보이는 task shape로 한 번 선택하는 내부 소유권이다. 단순·애매한 작업은 main-direct, 명확한 복잡 작업은 headless one-shot이다. 선택을 위해 추가 scan이나 질문을 하지 않으며 중간 handoff를 금지한다. deep task 파일 목록을 story/epic runner로 돌리는 흐름은 계속 [`/impl-loop`](../impl-loop/SKILL.md)의 영역이다.

일반 문서의 오탈자처럼 변경분만으로 제품 동작과 설계에 영향이 없다고 확신할 수 있으면 구조도 위치를 찾거나 대조 결과를 따로 기록하지 않습니다. 제품 동작, 진입점, 상태 관리 책임, 의존성, 공개 API, 설계 계약이 달라지거나 영향이 불분명하면 구조도와 대조합니다. 대조가 필요한 경우 메인의 자유 prose Cartography impact와 merge candidate diff, affected Root Cartography 좌표, 관련 epic/decision을 읽기 전용 `impl-validator`에 함께 전달한다. 이 freshness boundary는 direct와 design-doc 모두 동일하다.

## 구현 경로 판정 그래프

UI 작업이면 구현 route echo 와 별도로 **UI 기준 확보 분기**를 먼저 본다. 기준 있음(사용자 제공 이미지·스케치·HTML, 대화 중 사용자가 고른 시안을 옮긴 확정본 또는 기존 확정본), 신규 시각 구조 + 기준 없음, 시각 구조 불변의 3분기다. 신규 시각 구조면 목업 선행을 권장하고, 사용자가 동의하면 내부 `canvas-design` 으로 확정 목업을 만든다. 사용자가 "목업 없이" 또는 "그냥 가"라고 하면 `ux-flow` 정도만 참고해 구현한다. 세 경우 모두, 목업이 없어도 `docs/design.md` 가 있으면 읽고 기존 [공통 컴포넌트](../../docs/plugin/design.md#역할별-규칙과-공통-컴포넌트)를 먼저 쓴다. 목업과 다르면 [design.md 와 목업이 다를 때](../../docs/plugin/design.md#designmd-와-목업이-다를-때)를 따르고, 공통 규칙이 바뀌면 [영향받는 화면과 목업](../../docs/plugin/design.md#공통-규칙을-바꿀-때)을 함께 고친다.

```text
UI 기준: 기준 있음 — 사용자 제공 이미지, 고른 시안을 옮긴 확정본 또는 기존 확정본 사용
UI 기준: 신규 시각 구조 + 기준 없음 — 목업 선행 권장
UI 기준: 시각 구조 불변 — 목업 없이 구현
```

```mermaid
flowchart TB
  REQ["/impl 요청"] --> MAKE{"GitHub issue 초안/등록 요청?"}
  MAKE -->|예| TI["/to-issue"]
  MAKE -->|아니오| MEAN{"제품 의미가 둘 이상인가?"}
  MEAN -->|예| ASK["의미 결정 1회 질문"]
  MEAN -->|아니오| UI{"신규 시각 구조 UI?"}
  ASK --> UI
  UI -->|예| UW["목업 선행 권장 안내"]
  UI -->|아니오| HR
  UW --> HR{"high-risk trigger?"}
  HR -->|예| WARN["warn-don't-block: 설계 선행 권장"]
  HR -->|아니오| DOC
  WARN --> DOC{"설계 문서 경로가 입력됐나?"}
  DOC -->|예| DD["design-doc"]
  DOC -->|아니오| DR["direct"]
  DD --> OWNER{"이미 명확한 복잡 신호?"}
  DR --> OWNER
  OWNER -->|예| HW["headless one-shot 구현"]
  OWNER -->|아니오/애매| MD["main-direct 구현"]
  HW --> RV["실제 구현자의 반대 진영 review"]
  MD --> RV
```

필요한 경우의 짧은 경로 echo:

```text
구현 경로: direct — concrete signal = <파일/이슈/테스트>, owner = <main-direct|headless>
구현 경로: design-doc — 설계도 = <경로>, owner = <main-direct|headless>
권고: high-risk 신호 감지 — 설계 선행을 권장하지만 사용자가 진행하면 구현
UI 기준: 신규 시각 구조 — 목업 선행 권장, 사용자가 생략 지시하면 ux-flow 참고 후 구현
```

## direct / design-doc

| 경로 | 다음 |
|---|---|
| direct | main-direct면 격리 뒤 `begin-run impl`; 명확한 복잡 작업이면 격리 뒤 implementation chain `--direct-run` one-shot. 선택한 owner가 `test -> impl -> test pass` → `impl-validator` |
| design-doc | main-direct면 `begin-run impl --design-doc`; 명확한 복잡 작업이면 chain `--direct-run --design-doc <경로>`. 선택한 owner가 설계도로 `test -> impl -> test pass` → `impl-validator` |

일반 `/impl` 도 `impl-validator` 를 호출한다. direct 에 대상 issue 가 있으면 계획 파일이 없어도 spec 렌즈를 켜고 **target GitHub issue AC** 를 대조한다. design-doc 경로의 spec 기준은 plan ∪ target GitHub issue AC 이며, 대상 issue 가 없는 direct 만 quality 렌즈로 검토한다. 최소 gate 는 테스트 선작성 또는 skip 사유, lint/build/test green, 격리 `impl-validator`, 단위 commit/PR, CI, false-clean 방지다.

대상 issue 가 있는 경로는 typed target GitHub issue AC 전항목 충족과 자동 판정 가능한 체크박스 전부 check 후 `check_issue_body.mjs --acceptance-only --require-complete`의 정확한 `PASS`까지가 자동 clean 조건이다. 미충족·미체크 typed AC가 남으면 clean 마감과 close 발동을 금지한다. agent가 체크할 수 없는 human verification은 checklist 밖 목록으로 보고 merge 전에 정지하며, 이 대기 상태를 `blocked`로 분류하지 않는다.

## high-risk warn-don't-block

다음 신호가 보이면 메인은 설계 선행을 권장한다고 한 줄 경고한다.

- 새 product feature / epic
- 외부 dependency / API / SDK / model 선택
- auth / security / PII / compliance
- migration / destructive change
- public API breakage
- cross-module / cross-story interface
- 테스트 기준 또는 수용 기준이 끝까지 모호함

이 경고는 차단이 아니다. 사용자가 명시적으로 `/impl` 을 지시했거나 "그대로 진행"을 선택하면 구현한다. 권고 → 강제 자동 승격 금지. 단, 구현 중 되돌리기 어려운 변경을 실제로 수행해야 하는 시점에는 영향과 선택지를 보고하고 사용자 결정을 받는다.

## Review Provider

`impl-validator` 기본 provider는 설정된 chain이 아니라 **terminal receipt의 실제 구현 성공 provider**의 상대 진영이다.

| 구현자 | 기본 review provider |
|---|---|
| `codex-headless` | Claude |
| `claude-headless` 또는 `claude-main` | Codex 가능 시 Codex, 불가 시 Claude |

성공한 provider가 Codex→Claude로 폴백했다면 review는 Codex다. local routing의 same-camp validator override로 이 교차 검토를 무력화하지 않는다. Codex CLI가 없거나 `dcness-codex-validator` wrapper가 run id 누락이 아닌 이유로 비정상 종료하면 Claude `impl-validator`로 폴백하고 `fallback_reason`을 기록·고지한다.

## 결론 → 다음 호출

| 단계 | 결론 → 다음 |
|---|---|
| headless `build-worker` (chain exit 76) | chain 이 `IMPLEMENTATION_NOT_COMPLETED conclusion=<enum>` 으로 결론을 노출한다. 완료로 넘기지 않는다. `TESTS_FAIL` → 같은 provider build-worker rework([재시도 판단](#재시도-판단)) · `SPEC_GAP_FOUND` / `IMPLEMENTATION_ESCALATE` → [메인의 판단](../impl-loop/impl-loop-routing.md#메인의-판단) · `VALIDATION_BLOCKED` → [검증 대행](../impl-loop/impl-loop-routing.md#검증-대행) |
| direct `impl-validator` | `PASS` → commit/PR/CI · target issue가 있으면 AC close audit · `FAIL`(`[spec-gap]` 또는 `[quality-gap]`) → 같은 구현 owner가 root-cause 수정 + test 재통과 + impl-validator 재호출([재시도 판단](#재시도-판단)) |
| design-doc `impl-validator` | `PASS` → commit/PR/CI · `FAIL`(`[spec-gap]` 포함) → 같은 구현 owner가 로직 수정 · `FAIL`(`[quality-gap]`만) → 같은 owner가 polish 수정 · 이후 test 재통과 + impl-validator 재호출([재시도 판단](#재시도-판단)) |

Cartography freshness 결과는 위 PASS/FAIL 의미 안에서 다음처럼 결정적으로 연결한다.

| 결과 | 다음 |
|---|---|
| 영향 없음 또는 Root와 일치 | 기존 commit/PR/CI 경로 계속 |
| system boundary 유지 + route/state/as-built edge stale | `final mutation owner`인 메인이 review 전에 affected Root 좌표만 bounded sync → commit/tree freeze → 같은 merge candidate와 갱신 Root를 holistic impl-validator가 1회 검증 |
| system boundary·global decision 변경 | route-only patch 금지 → clean 진행 중지 → `/design --revise` 또는 system checkpoint backpressure를 사용자에게 제시 |

tracked docs는 branch/PR에 포함할 수 있지만 local-only/ignored private docs는 code PR에 강제 포함하지 않는다. canonical local Root 갱신이 불가능하면 affected 좌표, before/after 상태, 증거, 다음 producer를 durable impact handoff로 보존한다. durable impact handoff만으로 freshness가 해소되지는 않으므로 canonical local Root sync 확인 전에는 candidate를 freeze하지 않는다. 읽기 전용 validator는 어느 경우에도 문서를 직접 수정하지 않는다.

## 작업 중 새 수정 지시

구현 중 사용자가 새 수정을 지시하면 메인이 범위를 판단하고 사용자에게 묻지 않는다. 기준은 주제가 관련 있는지가 아니라 target GitHub issue AC snapshot 과 `Out of scope` 섹션이다. design-doc 경로면 받은 구현 계획과 해당 Story AC 도 기준에 넣는다. issue 가 없는 direct 작업이면 처음 받은 요청의 기대 결과를 기준으로 쓴다. `/impl-loop` 처럼 여러 Story 를 이어 처리하는 작업이면 같은 묶음의 다른 Story AC 도 기준에 넣는다.

- 기준 질문: 이 지시를 반영하려면 새 AC 를 추가해야 하는가?
- 새 AC 가 필요하거나(새 입력 항목, 새 동작, 새 화면) `Out of scope` 에 해당하면 범위 밖이다. `/to-issue` 로 별도 issue 를 등록하고 현재 브랜치에 섞지 않는다. 새 화면처럼 등록에 UI 기준이 필요한데 없으면 `/to-issue` 의 UI 기준 확인 1회를 따른다. 등록한 issue 는 별도 브랜치·PR 로 진행하며, 기본 순서는 현재 작업을 마친 뒤다.
- 현재 Story 범위 밖이어도 뒤에 예정된 Story 의 AC 에 이미 있는 요구사항이면 새 issue 를 만들지 않고, 그 Story 차례에 처리한다고 알린다.
- 앞서 구현해 봉인한 Story 의 AC 결함이면 chain 안에서 자동으로 고치지 않는다. 어느 Story 의 어느 AC 인지 보고하고 사용자 결정을 받는다.
- 기존 AC 를 충족하는 데 필요한 수정(구현 결함, 같은 AC 의 표시 보완)이거나 판단이 애매하면 현재 issue 에서 계속 진행한다.
- 예외: 보안·권한 누락·개인정보 노출처럼 공개되면 위험한 지시는 자동 등록하지 않는다. 등록 전에 사용자에게 등록 여부와 공개 범위를 확인한다.
- 판단 결과는 한 줄로 알린다. 예: "AC 에 없는 새 입력 항목이라 #N 으로 분리했습니다. 현재 작업을 마친 뒤 진행합니다."

## 재시도 판단

rework 와 root-cause 수정은 횟수로 멈추지 않는다. 다시 돌기 전에 [`rerun-judgment.md`](../../docs/plugin/agents/_shared/rerun-judgment.md) 기준으로 수렴 여부를 읽는다. 같은 실패·같은 영역 finding 이 반복되면 점 수정으로 다시 돌지 않고 근본 원인이나 실패 신호 자체를 다시 본다.

| 경로 | 다시 도는 조건 | 멈추면 |
|---|---|---|
| headless build-worker `TESTS_FAIL` → 같은 provider rework | 실패가 줄거나 다른 실패로 바뀐다 | 사용자에게 시도·남은 실패·남은 가설 보고 |
| direct impl-validator FAIL(`[quality-gap]`) → 같은 owner root-cause 수정 | [같은 영역의 반복 지적 기준](../../docs/plugin/agents/_shared/rerun-judgment.md#검증-지적이-반복될-때)에 따라 고친다. 한꺼번에 고친 뒤에도 같은 영역이 다시 지적되면 멈춘다 | 사용자에게 원인과 남은 finding 보고 |
| design-doc impl-validator FAIL(`[spec-gap]` 또는 `[quality-gap]`) → 같은 owner root-cause 수정 | [같은 영역의 반복 지적 기준](../../docs/plugin/agents/_shared/rerun-judgment.md#검증-지적이-반복될-때)에 따라 고친다. 한꺼번에 고친 뒤에도 같은 영역이 다시 지적되면 멈춘다 | 사용자에게 원인과 남은 finding 보고 |

headless build-worker 를 다시 돌릴 때는 중단된 run 에 이미 terminal receipt 가 있어 chain 재호출이 `ALREADY_COMPLETED` no-op 이 된다. `/impl` 의 `--direct-run` 진입점은 chain 출력의 `DCNESS_RUN_ID=<rid>` 를 붙인 `--rework --resume-provider <actual-provider>` 로 같은 run 에 새 build-worker step 을 연다. `--chain-state` 진입점의 재개 수단은 [`impl-loop-routing.md`](../impl-loop/impl-loop-routing.md#escalate-처리) 가 소유한다.

finding 수용 원칙은 `/impl-loop` 와 같다. 같은 영역 finding 이 반복되면 줄 단위 점 패치가 아니라 root cause 를 재검토한다.

## post-task-begin

clean → 최종 보고. 전체 완료 뒤 자율 작업(이슈 등록 / cleanup / 분석)으로 이어가면 진입 전 `post-task-begin` marker 를 호출해 task ROI 측정을 분리한다 (#472).

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
