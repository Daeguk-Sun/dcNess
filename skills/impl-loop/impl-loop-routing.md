# impl-loop 분기 규칙 SSOT

> **Status**: ACTIVE
> **Scope**: `/impl-loop` worker 시작부터 모든 task completed 전까지의 실패·복구·다음 task 분기를 정한다. completed 이후 review·acceptance·PR 분기는 [`impl-loop-finish.md`](impl-loop-finish.md)가 소유한다. 진행 절차는 [`SKILL.md`](SKILL.md).

## 메인의 판단

`/impl`과 `/impl-loop`에서 합의한 결과를 달성하는 방법은 별도 위임 없이 메인이 정한다. 작업자가 멈추거나 보고가 모호하면 관련 명세·완료 기준·앞선 결정과 실패 근거를 대조한다.

- 기존 요구사항으로 답이 정해지면 메인이 빠진 지시를 보완한다. 설계 자체를 고쳐야 하면 해당 부분만 `module-architect`에 맡기고 필요한 설계 검증을 거쳐 같은 작업을 재개한다.
- 검증이 실패하면 합의한 동작과 어긋난 쪽을 찾아 담당자가 고치고 영향을 받은 범위를 다시 검증하게 한다. 통과시키려고 완료 기준을 낮추지 않는다.
- 다음 작업에는 기존 요약에 없는 결정과 제약 중 그 작업에 필요한 것만 전달한다.

명세가 비어 있어도 구현 방법만 달라지면 묻지 않는다. 근거를 확인해도 제품 동작이나 범위를 새로 정해야 할 때만 그 선택을 묻는다. 필수 승인과 [복구 중단 조건](#escalate-처리)은 그대로 지킨다.

## 분기 그래프

```mermaid
flowchart TB
  START[one-shot chain launch] --> BW[build-worker: task read → conditional JOURNEY_ENV_PREFLIGHT → TDD]
  BW -->|PASS + local commit sha| MARK[dcness-story-runner mark completed]
  BW -->|SPEC_GAP_FOUND| REWORK[메인의 판단]
  BW -->|TESTS_FAIL| RETRY[build-worker rework]
  BW -->|VALIDATION_BLOCKED + permission_required| APPROVAL[사용자 sandbox 승인 선택]
  APPROVAL -->|once 또는 project| PRETRY[Codex workspace-write 제한 재시도 1회]
  APPROVAL -.->|deny / 안전한 root 없음| USER
  PRETRY -->|PASS + local commit sha| MARK
  PRETRY -->|TESTS_FAIL| RETRY
  PRETRY -->|SPEC_GAP_FOUND 또는 IMPLEMENTATION_ESCALATE| REWORK
  PRETRY -.->|반복 거부 또는 권한 재시도 불가| USER
  BW -->|VALIDATION_BLOCKED + permission receipt 없음| GATE[메인 게이트 대행 실행]
  GATE -->|exit 0| MARK
  GATE -->|fail| RETRY
  MARK --> NEXT[next-action]
  NEXT -->|task| BW
  NEXT -->|story-pr| SPR[seal-story: story tip + stack base 봉인 · PR 없음]
  SPR --> REBRANCH[직전 story 브랜치에서 재분기]
  REBRANCH --> BW
  NEXT -->|done + final_story| FINISH[impl-loop-finish lazy-load]
  FINISH -->|기존 권한으로 여전히 준비할 수 없는 환경| ENVUSER[수렴 직전 사용자 처분 1회]
  ENVUSER -->|환경 준비| FINISH
  ENVUSER -->|journey 검수 분리| DEFER[journey_deferred 기록]
  BW -->|IMPLEMENTATION_ESCALATE| REWORK
  REWORK -->|원인 해소| BW
  ENVUSER -.->|처분 보류| USER
  REWORK -.->|결정·승인 필요 또는 복구 중단| USER((사용자))
```

`JOURNEY_ENV_PREFLIGHT`는 기본 build-worker 호출 안의 내부 phase다. 신규 agent, mode, outer lifecycle step, 공개 진입점을 만들지 않으며 journey 미선언 run에는 비발동이다. 검수 환경과 구현은 독립이므로 확실한 미충족 판정도 task 를 중단시키지 않고 마감 처분의 입력이 될 뿐이다. completed 이후 `JOURNEY_CONVERGENCE` 계약은 마감 진본에서만 읽는다.

마감의 수렴 직전 처분에서 사용자가 검수 분리를 선택하면 메인은 해당 `journey_id`를 `dcness-helper journey-deferred record`로 run 상태에 기록한다. 진행 뷰와 이후 agent prompt에도 계속 노출하지만 그 값의 출처는 저장된 run 상태이며, 세션이 바뀌어도 `journey-deferred list`로 같은 목록을 읽는다. 이는 manifest의 설계 선언을 바꾸는 값이 아니다. 해당 journey는 현재 run에서 `JOURNEY_CONVERGENCE 비발동`, `product-acceptance sealed journey 실행 비발동`, `종료 조건의 수렴 PASS Must 비대상`이며 human verification/follow-up으로 남는다. 그 target AC가 속한 story/epic은 close candidate가 아니므로 AC close audit을 발동하지 않고 PR body에 `Closes`를 붙이지 않는다. 다른 수렴 대상 journey는 그대로 진행한다.

## 결론 → 다음 호출

| step | 결론 → 다음 |
|---|---|
| **build-worker 내부 `JOURNEY_ENV_PREFLIGHT`** | 자동 `(JOURNEY)`가 있을 때 기본 worker가 task를 읽은 직후 source read/edit 전 1회, main이 아니라 실제 worker 실행 컨텍스트에서 probe · 충족 또는 자동 준비 성공 → 같은 호출의 task TDD · 검출 불확실 → 불확실 근거를 남기고 같은 호출의 task TDD · 확실한 미충족 + 자동 준비 불가 → probe 근거를 남기고 같은 호출의 task TDD. 어떤 판정도 task 를 중단시키지 않으며 preflight 는 `IMPLEMENTATION_ESCALATE` 를 내지 않는다 · 마감 직전에도 준비할 수 없을 때만 [마감 절차](impl-loop-finish.md#journey)에 따라 환경 먼저 준비 / journey 검수 분리 중 하나를 1회 확인 · 분리 선택 → 해당 journey를 run-local `journey_deferred`로 보존하고 수렴·sealed acceptance·close 경계에서 제외. journey 미선언과 설계상 `human_verification`만 있으면 phase 비발동 |
| **build-worker** | `PASS` + local commit sha + clean status(아래 task clean 기준) → `dcness-story-runner mark --status completed --commit <sha>` 후 `next-action` · `TESTS_FAIL` → build-worker rework([재시도 판단](#재시도-판단)) · `SPEC_GAP_FOUND` / `IMPLEMENTATION_ESCALATE` → [메인의 판단](#메인의-판단) · `VALIDATION_BLOCKED` + `permission_required` → outbound network 범위·제안 root·근거·`workspace-write` 유지·`danger-full-access` 미사용을 설명하고 사용자에게 이번 실행에만 허용/이 프로젝트에 저장/거부 선택 요청. 승인하면 Codex만 1회 제한 재시도하고 권한 문제가 해결되면 새 결론에 따라 처리한다. 거부·malformed settings·안전한 root 없음·반복 sandbox 거부면 권한 확대/host 직접 검증/다른 provider 우회 없이 사용자 위임 · permission receipt 없음 → 메인이 같은 worktree cwd에서 worker 검증 명령 실행, exit 0이면 PASS와 동일, 실패면 build-worker rework([재시도 판단](#재시도-판단)), 메인도 실행 불가면 [메인의 판단](#메인의-판단) |
| **headless execution recovery** | mutation 뒤 `timeout` / `idle_timeout` / `empty_output` / `boundary_violation` / `tdd_guard` / canonical phase prose `phase_evidence` → 같은 provider + 같은 workspace bounded continuation, 기존 diff 보존, mutation-time guard 재검사(실행 도구가 강제하는 기본 2회) · hard boundary 자동 확대 / `tdd-exempt` 자동 삽입 / dirty cross-provider fallback 금지 · 도구 강제 복구 소진 또는 제품 의미·새 권한 필요 → 사용자 · `boundary_violation` 소진 뒤 사용자가 보존된 변경을 받아들이면 `dcness-helper accept-boundary-block --reason "<수용 근거>"`로 결정을 기록하고 같은 run에서 다음 step을 연다. 새 run을 열면 같은 candidate의 수렴·검증·검수 기록이 나뉜다 |
| **dcness-story-runner `next-action`** | `task` → 다음 task build-worker · `story-pr` → 끝난 story 브랜치에서 `dcness-story-runner seal-story`로 응답의 `pr_base`와 직전 story tip/branch를 state에 봉인하고, PR 없이 `next_branch_base`의 직전 story 브랜치에서 재분기한 뒤 chain 재호출 · `done` → `final_story` tip과 `stack_tip`을 확정하고 [`impl-loop-finish.md`](impl-loop-finish.md)를 lazy-load · `blocked` / `error` → task note를 근거로 [재시도 판단](#재시도-판단)에 따라 재시도 또는 사용자 위임 |

task 구현 호출에서 `(JOURNEY)` REQ는 PASS 블로커가 아니다. build-worker가 flow 대본, `.dcness/` 밖 journey 매니페스트, 필요한 setup/teardown/상태전이 스크립트, `acceptance_environment`, `harness_paths`를 작성하고 마감 인계를 보고하면 task `PASS`로 진행한다. 메인 게이트 대행용 `VALIDATION_BLOCKED`와는 다른 경로다.

## 재시도 판단

rework 와 design-doc 보강은 횟수로 멈추지 않는다. 다시 돌기 전에 메인은 [`rerun-judgment.md`](../../docs/plugin/agents/_shared/rerun-judgment.md) 기준으로 "이번 시도는 직전과 무엇이 다르고, 어떤 결과가 나오면 진전인가"에 답한다.

| 재시도 경로 | 다시 도는 조건 | 멈추면 |
|---|---|---|
| build-worker `TESTS_FAIL` 또는 메인 게이트 대행 실패 | 실패가 줄거나 다른 실패로 바뀐다 | 사용자 위임 |
| `SPEC_GAP_FOUND` design-doc 보강 | 보강이 직전 gap 을 닫았다 | 사용자 위임 또는 `/design` 회수 |

같은 실패가 수정 뒤에도 그대로 나오면 수정 대상보다 실패 신호 자체(테스트 가정, 실행 환경)를 먼저 확인한다. 새 정보가 나오지 않으면 멈추고 시도한 것·남은 실패·남은 가설·누적 횟수를 사용자에게 보고한다.

다음 두 경로는 판단이 아니라 실행 도구가 강제하는 값이다. 지침으로 늘리거나 우회하지 않는다.

| 도구 강제 경로 | 값 | 소진 시 |
|---|---|---|
| headless mutation 뒤 recoverable 실행/guard 실패의 같은 workspace 자동 복구 | 기본 2 (`DCNESS_IMPLEMENTATION_RECOVERY_LIMIT`) | diff 보존 + 사용자 위임 |
| Codex `permission_required` 사용자 승인 재시도 | 1 | 추가 확대 없이 사용자 위임 |

finding 수용 원칙: 같은 파일·주제·위험 클래스 finding 이 반복되면 점 패치가 아니라 root cause 를 재검토한다. 상위 설계 변경이 필요하면 `/design`으로 회수한다.

## task clean / blocked

- task clean = build-worker PASS + phase prose 3개 + local commit sha + clean status + story-runner mark.
- clean status = 추적 중인 파일의 미커밋·staged 변경 없음. 추적 안 된 파일이 남으면(chain 의 `UNTRACKED_REMAINING` 목록 또는 메인의 `git status`) 메인이 mark 전에 파일마다 판단한다.
  - 먼저 누가 만들었는지와 이번 task 와의 관련성을 판단한다. harness 기록처럼 실행 맥락상 분명한 파일은 그 근거를 적고 넘어간다.
  - 작업 시작 전부터 있던 파일이나 출처가 불명확한 파일은 커밋 대상으로 보지 않고 보존한다. 검증 결과에 영향을 줬을 수 있으면 그 영향을 보고한다.
  - ignore 규칙·검증 도구 설정처럼 다른 파일의 판정이나 검증 결과를 바꾸는 파일은 빌드 산출물로 보지 않는다. 그 파일 때문에 숨겨진 파일이나 바뀐 검증 결과가 없는지 확인한다.
  - 빌드 도구 산출물로 판단되고, 커밋된 내용만으로 기존 빌드·검증 명령이 그 파일을 다시 만들거나 그 파일 없이 성립하면 지우지 않고 진행한다. 남은 경로와 판단 근거를 보고하고, 프로젝트 `.gitignore` 보강이 근본 해결임을 사용자에게 알린다.
  - worker 가 이번 task 에서 만든 파일(커밋에서 빠진 새 소스·테스트, 커밋에 필요한 생성 결과, 설정 포함)은 실제 경로를 수정 허용 범위와 대조한다. 범위 안이면 mark 하지 않고 build-worker rework 로 커밋하게 한 뒤 새 commit sha 로 mark 한다. 범위 밖이면 boundary 위반으로 보고 mark 하지 않고 필요한 경로와 이유를 사용자에게 넘긴다.
- story boundary clean = 해당 story의 모든 task completed + `seal-story`로 story branch tip/base 봉인 + PR 없이 다음 branch를 직전 story branch에서 재분기.
- phase prose, commit sha, clean status, state mark 중 하나라도 없으면 false-clean blocked로 판정하고 다음 task로 넘기지 않는다.
- 모든 target task가 completed 되면 이 문서를 더 읽지 않고 [`impl-loop-finish.md`](impl-loop-finish.md)로 이동한다.

## escalate 처리

새 권한이나 사용자 결정이 필요하면 해당 작업을 멈추고 묻는다. 도구의 복구 한도를 소진했거나 더 검증할 가설이 없으면 변경을 보존하고 막힌 이유를 보고한다. 같은 시도를 반복하거나 제한을 우회하지 않는다.

중단된 run에는 이미 non-PASS terminal receipt가 있으므로 단순한 chain 재호출은 `ALREADY_COMPLETED` no-op 이 된다. 진입점별 재개 수단은 다음과 같다.

| 진입점 | 재개 수단 |
|---|---|
| `--chain-state` (`/impl-loop`) | chain 출력의 `DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid>` 를 붙인 `dcness-helper end-run` 으로 현재 run 을 닫고 같은 `--chain-state` 로 chain 을 다시 호출한다. chain 이 새 run 과 `step_started` 를 만든다. `--rework` 는 task loop 중에는 사용할 수 없다. 예외: 모든 task 완료(`action=done`) 뒤 마감 단계는 `--rework --resume-provider <actual-provider>` 로 마지막 task run 에 새 build-worker step 을 연다 — `JOURNEY_CONVERGENCE` 재실행은 mode 를 붙이고, 마감 holistic review FAIL 수정은 mode 없이 부른다([`impl-loop-finish.md`](impl-loop-finish.md)). `--rework` 호출에는 마지막 task run 의 `DCNESS_RUN_ID=<rid>` 를 붙인다. 이어 쓸 run 을 명시하지 않으면 chain 은 새 run 을 만들지 않고 열린 run 후보를 보여 주며 멈춘다. |
| `--direct-run` (`/impl`) | `--rework --resume-provider <actual-provider>` 로 같은 run 에 새 build-worker step 을 연다. |

재개할 때는 무엇이 해결됐고 어떤 제약이 남았는지 다음 작업자에게 전달한다.

## 후속

task clean → mark + next-action. error/blocked → 남은 finding, 실패 명령, 다음 판단 지점을 보고한다. 전체 완료 보고와 후속 marker는 마감 진본이 소유한다.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
