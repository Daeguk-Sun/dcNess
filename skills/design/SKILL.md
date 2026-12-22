---
name: design
description: /spec 이후 에픽의 UX와 시스템을 설계하고 검증합니다. "설계해줘", "epic 설계", "/design <epic-path>", "ux-flow 부터", "impl 다 만들어줘"에 사용합니다. 기존 설계는 --revise 또는 명시적인 개정 요청으로 수정합니다. 구현은 /impl, 제품 검수는 /acceptance에서 진행합니다.
---

# Design Skill — 1 epic 단위 설계 루프

> `/design`은 `/spec` 의 후속 단계입니다. `/spec` 종료 후 사용자가 요청하면 시작합니다. PRD와 stories.md를 main에 머지하고 에픽과 스토리 이슈를 등록하거나 미등록 사유를 명시해야 합니다.

기본 공개 진입점은 `/spec -> /design -> /impl -> /acceptance` 다.

`/design`은 에픽의 산출물과 사용자 요청에 따라 [design-ux](../design-ux/SKILL.md) 또는 [design-system](../design-system/SKILL.md)을 선택하는 얇은 dispatcher입니다. 메인은 기획에서 확정한 내용과 근거, 미결정 사항을 이어받습니다. 추가 조사와 여러 문서의 개정은 담당 에이전트에게 맡기고, 판단에 필요한 대목과 간단한 수정만 직접 처리합니다.

> 🔴 **분기 규칙 SSOT** — agent 결론 → 다음 호출 / 재시도 판단 / escalate 처리는 [`design-routing.md`](design-routing.md) 가 본 skill 의 단일 진본. 본 파일은 진행 절차만 담는다. 분기·재진입·escalate 판단이 필요하면 그 파일을 읽는다. 용어·공개 진입점·분기 표현을 수정하거나 리뷰할 때만 [`terms.md`](../../docs/plugin/terms.md) 를 확인한다.


사용자 정정을 PRD·Story에 옮길 때 발화에 없는 일반화나 제품 동작을 덧붙이지 않는다. 필요하면 먼저 묻는다. 메인이 스스로 정한 항목은 "메인이 정한 내용"으로 구분해 사용자에게 보여 주며, 표시만으로 승인된 약속이 되지 않는다. 설계 agent 지시문에는 사용자·이슈·검증 지적에 없는 "닫을 결정"을 열거하지 않는다. 검증 지적도 원래 약속의 출처를 확인한다. 보강이 요청하지 않은 제품 실행 동작을 새로 만들면 작성 전에 사용자 확인을 받는다.

`/design` 도중 사용자가 제품 동작을 정정하면 하위 문서 작성을 이어 가기 전에 정정이 닿는 핵심 동작을 사용자에게 다시 확인한다. 확인 수단은 메인이 그 기능과 그 사용자에게 맞게 고르며 정해진 형식은 없다([`decision-completeness.md`](../../docs/plugin/decision-completeness.md#agent-전제와-사용자-확정)). 정정 1건이 다른 핵심 동작의 재검토로 이어질 수 있다는 점도 사용자에게 알린다.

## Loop

- **loop**: `design`
- **entry_point**: `design` (begin-run 인자 — 사용자 명시 진입)
- **task_list** (Step 1): 아래 단계 선택 표에서 고른 단계의 작업 목록만 읽습니다. UI epic 이면 `ux-flow.md`부터 작성하고, UI-less epic은 시스템 설계부터 진행합니다.
- **advance**: `UX_FLOW_READY` → 선택 `PASS`(thin bootstrap) → `PASS`(epic-batch) → `PASS`(final epic 검증). opt-in system checkpoint 는 `SYSTEM_CHECKPOINT_REQUIRED` → `PASS`(system) → module-architect 재진입.
- **expected_steps**: 3 (UI epic) / 2 (UI-less epic). 기술 스택 그릴미 또는 확인-후-skip 은 begin-step 비대상이라 미포함. stale/missing Codebase Sanity receipt, thin bootstrap, system checkpoint 승격 시 각각 +1.
- **분기 규칙**: [`design-routing.md`](design-routing.md)

본 skill 본문 = design 절차 풀스펙 진본. 절차 mechanics = [`docs/plugin/loop-procedure.md`](../../docs/plugin/loop-procedure.md).

## Inputs (메인이 사용자에게 받아야 할 정보)

- epic 경로 (필수, 예: `docs/epics/epic-01-<slug>/`)
- 또는 stories.md 경로 (메인이 epic dir 추출)
- 완료된 pack UX 층 개정 의도(선택): `/design <epic> --revise` 와 함께 "화면 통합", "화면 분할", "화면 삭제", "플로우 변경", "`ux-flow.md` 개정", "확정 목업 변경", "`docs/design.md` 토큰 변경"처럼 UX 산출물 자체를 바꾸겠다는 대화 맥락의 명시 개정 신호
- 완료된 pack system/module 층 개정 의도(선택): `/design <epic> --revise` 또는 "설계 변경", "구조 변경", "모듈 리네임", "ADR 추가/수정", "impl task 개정"처럼 system/module 설계 pack 을 바꾸겠다는 대화 맥락의 명시 개정 신호

## 전제 조건 (진입 전 충족 의무)

- `docs/prd.md` (root) + epic 단위 `docs/epics/epic-NN-<slug>/stories.md` 가 main 머지된 상태 (`/spec` Step 10 결과)
- epic + story 이슈 등록 완료 (`scripts/create_epic_story_issues.sh` 산출, stories.md 상단 `**GitHub Epic Issue:** [#NNN]` 마커 존재) 또는 명시적 미등록 marker (`**GitHub Epic Issue:** 미등록 (사유: …)`) 존재
- 미충족 시 → `/spec` 재진입 권고 (사용자에게 안내)

> **design → spec 되돌림(backpressure)**: 위 "미충족 시 `/spec` 재진입" 과, design 도중 설계 agent가 PRD/요구사항 부족(`ESCALATE`) · 미검증 새 외부 의존(`NEW_DEP_ESCALATE`)을 발견해 upstream 으로 되돌리는 것은 모두 같은 되돌림 원리다 — downstream 이 upstream 산출물 부족을 판단하면 upstream 으로 되돌려 보강한다. 예외가 아니라 정상 루프다. 원리 SSOT = [`workflow-router.md` 되돌림 원리](../../docs/plugin/workflow-router.md#되돌림backpressure-원리), 처리 진본 = [`design-routing.md` escalate 처리](design-routing.md#escalate-처리).

## 비대상 (다른 skill 추천)

- PRD 신규 / 변경 → `/spec`
- 구현 (task PR) → `/impl`
- 버그픽스 → `/impl`
- GitHub issue 초안/등록 → `/to-issue`
- 이미 설계 완료된 epic 의 일부 deep impl 보강 → `/impl` 또는 deep task 파일을 직접 지정하는 `/impl-loop`
- 이미 설계 완료된 epic 의 UX·구조·흐름·모듈·ADR 개정 → `/design <epic> --revise` (본 skill 대상)

## 사전 read (lazy — 필요시만, #400)

정상 흐름은 본 skill 본문 + 인용된 docs 섹션 링크 만으로 진행. 본문에 있는 순서 차단 훅 / Pre-flight gate / agent boundary 룰이 1차. *룰 모호 / 분기 발생* 시에만 [`design-routing.md`](design-routing.md) (분기 규칙) / `docs/plugin/loop-procedure.md` (절차 mechanics) / `issue-lifecycle.md` / `git-spec.md` 부분 read (grep + offset/limit). 용어·공개 진입점·분기 표현 수정/리뷰 시에만 `docs/plugin/terms.md` 를 확인한다. 통째 read 폐기 — 메인 cache_read 기준치 감축.

**프로젝트 SSOT 설계문서도 lazy-read 대상 — 메인은 전문 흡수 금지 (#768).** 위 플러그인 절차 문서뿐 아니라 프로젝트 SSOT 설계문서 — `docs/index.md`, 전역 `architecture.md` / `conventions.md` / `decisions/`, affected module 의 `docs/modules/<module-id>/`, epic 단위 `architecture.md` / 선택 `domain-model.md` 와 `impl-*.md` — 도 동일하게 lazy 다. 전문(full) read 는 module-architect / architecture-validator 의 책임이며, 메인은 슬림 포인터 작성·산출 적용에 필요한 포인터 식별 수준(grep + 해당 섹션 offset/limit) 만 확보한다.

메인이 정당하게 read 하는 최소 범위 예시:

- `stories.md` 의 Story 목록과 각 Story 헤더/완료 동작 위치
- `architecture.md` 의 모듈 목록 / 의존 그래프 / Story -> 모듈 매핑 위치
- 산출 대상 impl 번호 · write 경계
- sub-agent 산출물을 적용할 때도 사전 전문 read 대신 적용 지점 grep

## 워크트리 (기본 켜짐)

Step 0 진입 시 자동 `EnterWorktree(name="design-{ts_short}")`. 사용자가 워크트리를 빼라고 지시했을 때만 건너뛴다([절차 생략 지시 판단](../../docs/plugin/loop-procedure.md#절차-생략-지시-판단)). 자세히 = [`docs/plugin/loop-procedure.md`](../../docs/plugin/loop-procedure.md#worktree-분기-action-루프-한정).

**Base ref (MUST)**: design outer worktree와 `docs/<epic-slug>` PR은 `main` 기반이다. 후속 구현의 다중 story topology는 `/impl-loop`의 story branch stack이 소유하며 design 산출물에 branch marker를 기록하지 않는다.

## Pre-flight gate (Step 0 직후)

[`docs/plugin/issue-lifecycle.md` mid-flow 누락 차단](../../docs/plugin/issue-lifecycle.md#mid-flow-누락-차단-pre-flight-gate) 매치 강제 — 부모 epic stories.md 상단 `**GitHub Epic Issue:** [#\d+]` 또는 `미등록 (사유: …)` 매치 0건 시 즉시 STOP + 사용자 보고. silent skip 금지.

### Cartography freshness preflight

`design-system` 진입에서는 먼저 `SANITY_RECEIPT_DIR="$("$HELPER" sanity-receipt-dir --project-root "$PROJECT_ROOT")"`로 linked worktree가 아닌 persistent primary-worktree의 `.dcness-work/codebase-sanity/`를 찾고, 그 안의 직전 Codebase Sanity receipt가 기록한 code revision/tree identity와 현재 code tree를 대조한다. 같은 code state를 덮는 receipt면 semantic audit 증거를 재사용한다. tree가 다르면 무조건 무효로 보지 않고, 메인이 receipt의 revision부터 현재까지의 변경분을 읽어 그 변경이 이번 epic의 affected scope와 그 scope가 의존하는 빌드 설정·의존성·공유 모듈에 닿는지 판단한다. 닿지 않는다는 근거를 댈 수 있으면 receipt를 재사용하고 이유를 남긴다. 닿으면 닿는 test/lint/build/typecheck/coverage 명령·exit/warning만 다시 수집하고 `impl-validator:CODEBASE_SANITY`를 이번 epic의 affected scope에 한정해 재감사한다. receipt가 없거나 변경분을 계산할 수 없거나 영향이 넓으면 전체 명령을 다시 수집한다. PASS이면 메인이 현재 tree identity의 receipt를 같은 persistent local 경로에 보존한다. FAIL이어도 설계 진입을 막지 않는다. 점검 결과는 설계 판단의 입력이다. 메인은 finding이 이번 설계와 관련 있는지 판단하고, 계속하는 이유 또는 멈추는 이유를 사용자에게 보고한다. 계속하면 finding을 이후 설계 agent prompt에 넣는다. FAIL 결과는 receipt로 보존하지 않는다. `ExitWorktree`가 현재 design worktree를 제거해도 receipt는 남으며, local-only/ignored receipt를 code PR에 포함시키지 않는다.

그 다음 stories, Root Cartography, 관련 global decision에서 이번 epic의 affected capability/entrypoint를 식별하고, Root의 `landed/stub/planned/deferred` 표기를 현재 코드의 runtime entrypoint와 wiring 증거에 대조한다. Codebase Sanity receipt는 canonical Root refresh 완료 증거나 이 현재 코드 대조를 대신하지 않는다. 이전 epic의 상태를 그대로 신뢰하지 않으며, 전체 코드를 스캔하는 새 hard gate가 아니라 이번 epic이 영향을 주는 좌표만 lazy-read 한다.

- 기존 topology가 없으면 현재 `THIN_BOOTSTRAP` 경로를 유지한다.
- system boundary, domain invariant, storage policy, shared public boundary, global decision 변경이 명백하면 module-architect 전에 system-architect opt-in checkpoint로 선승격한다.
- boundary 변화가 없는 route/state freshness는 별도 heavyweight refresh stage로 보내지 않는다. 기존 module-architect bounded write 계약대로 Root route/state를 갱신한다.
- preflight에서 놓친 system 영향은 module-architect의 `SYSTEM_CHECKPOINT_REQUIRED`와 architecture-validator의 `SYSTEM_BOUNDARY` finding으로 반드시 회수한다.

## Stage dispatcher (Step 0.5)

Pre-flight gate 직후 메인이 epic durable 산출물과 명시 개정 의도를 보고 내부 stage 를 고른다. full design pack 완료 여부 판정은 [`scripts/lib/epic_phase.mjs`](../../scripts/lib/epic_phase.mjs) 의 설계 완료 기준을 재사용한다.

| durable 상태 / 의도 | 내부 stage | 사용자 표시 |
|---|---|---|
| `stories.md` 부재 | STOP | `/spec` 재진입 권고 |
| UI epic + `ux-flow.md` 부재 + full design pack 부재 | `design-ux` | `/design` (설계 미완) |
| `ux-flow.md` 존재 + full design pack 부재 | `design-system` | `/design` (ux 완료 · system 미완) |
| UI-less epic + full design pack 부재 | `design-system` | `/design` (설계 미완) |
| full design pack 완료 + UX 층 개정 신호(화면 통합/분할/삭제, `ux-flow.md`, 확정 목업, `docs/design.md` 토큰/화면 흐름 변경) | `design-ux` revision mode → 메인이 변경 크기로 2단계가 필요하다고 판단할 때만 `design-system` revision mode | `/design` (완료된 UX 개정) |
| full design pack 완료 + system/module 층 개정 신호(구조·모듈·ADR·impl task 변경) | `design-system` revision mode | `/design` (완료된 pack 개정) |
| full design pack 완료 + `revision-pending.md` 존재 | 메인이 변경 크기를 다시 판단 → `design-system` revision mode 또는 stage 1 마무리 | `/design` (UX 개정 머지됨 · system 전파 대기) |
| `architecture.md` 존재 AND `impl/NN-*.md` 1개 이상 존재 + `revision-pending.md` 부재 + 개정 의도 없음 | 완료 | `/impl` 안내 |

full design pack 판정에서 선택 `docs/epics/.../ux-flow.md`, `domain-model.md`, `tech-review.md`는 필수 산출물에서 제외합니다. UI-less epic 은 `ux-flow.md` 가 없기 때문에 기존 "설계 미완" 라벨을 유지하며, UX 완료로 오판하지 않는다.

`revision-pending.md` 는 stage 1 revision PR 이 남기고 stage 2 revision PR 이 지우는 전파 대기 표식이다. 개정에서는 pack 이 이미 완성돼 있어 파일 존재만으로는 stage 경계가 드러나지 않으므로, 이 표식으로 세션이 끊겨도 저장소 산출물만으로 중간 상태를 복구한다. 같은 신호를 `/next-work` 와 `docs/index.md` 의 다음 액션도 읽어 `/design` 을 가리킨다.

표식 존재만으로 2단계에 들어가지 않는다. 표식이 있으면 메인은 표식 내용과 머지된 UX 변경분을 읽고 [`design-ux`의 2단계 진행 판단](../design-ux/SKILL.md#revision-mode-의-2단계-진행-판단과-전파-대기-표식)과 같은 기준으로 변경 크기를 다시 판단한다. 같은 세션에서 방금 stage 1 이 2단계로 가기로 판단하고 남긴 표식이면 그 판단을 그대로 쓴다. 판단 결과와 근거는 사용자에게 한 줄로 알린다.

- 구조·모듈·결정이 바뀜: `design-system` revision mode 로 들어간다.
- 기존 impl 문서만 고치면 됨: 메인이 직접 해당 impl 문서의 그 대목만 수술적으로 고치고 표식을 지운다. 새 impl 문서를 만들지 않는다.
- 2단계 시스템 개정이 필요 없음: 표식만 지운다.

뒤의 두 경우에는 한 PR 에 고친 내용과 표식 삭제를 넣는다. stage 1 은 승인 없이 머지됐으므로 PR 전에 stage 1 UX 산출물 요약, 판단 근거, 고친 impl 문서 목록을 제시해 사용자 최종 설계 승인을 받는다.

개정할 때만 [완료된 설계 개정](design-routing.md#완료된-설계-개정)에서 해당 단계의 수정 범위와 보존할 산출물을 확인합니다.

내부 stage 는 helper run 에 stage marker 를 남긴다. stage 1 은 `begin-run design --stage design-ux`, stage 2 는 `begin-run design --stage design-system` 로 시작한다. `docs/metrics/design-runs.jsonl` 은 같은 `entry_point=design` 아래 stage 값을 기록해 기존 단일 run 수치와 stage별 run 수치를 구분한다.

## 실행 직후 분량과 개정 규모

설계 agent 실행 직후마다(UX·thin bootstrap·checkpoint·module 작성·보강·재시도 포함) 메인은 다음 검증/agent 호출 전에 작업 문서 수, 전체 REQ 수, 그중 기술 REQ 수, 결정 문서 줄 수와 설계 묶음 총량을 사용자에게 보여 준다. [문서 총량 예산](../../docs/plugin/deliverables-map.md#문서-총량-예산)으로 집계하며 최종 승인까지 미루지 않는다. 같은 프로젝트의 직전 설계 snapshot/commit과 항목별 비율을 함께 제시하고 비교 기준을 밝힌다. 신규는 직전 완료 설계, 개정은 개정 직전 같은 pack을 기준으로 하며, 기준이 없거나 분모가 0이면 비율을 만들지 않고 비교 불가와 현재 값을 보여 준다. 같은 Story 기준으로도 비교해 epic 크기 차이를 설명한다. 고정 표나 출력 형식은 요구하지 않는다.

개정 진입 전에 요청한 동작·영향 task와 현재 분량을 확인하고, 실행 뒤 늘어난 규칙·기술 REQ·결정 분량이 개정 크기에 필요한지 판단한다. 작은 개정도 절대 경고선 이하라는 이유로 넘기지 않는다. 요청 범위보다 크게 불어나면 메인은 진행을 멈추고 근거와 삭제·단순화·범위 축소·위임 선택지를 사용자에게 알린다. 숫자 초과만으로 FAIL하지 않고, 합의된 제품 약속과 고위험 상태 보호는 유지한다.


## Sub-agent prompt 작성 checkpoint (#780)

`impl-validator:CODEBASE_SANITY` / `ux-architect` / `system-architect(thin bootstrap 또는 checkpoint)` / `module-architect` / `architecture-validator` 호출 전, Agent tool input을 쓰기 전에 [`agent-prompt-slots.md`](../../docs/plugin/templates/agent-prompt-slots.md)를 직접 읽고 3슬롯을 점검한다. 정적 checkpoint는 `begin-step` stdout relay가 아니며 동적 worktree context는 hook/wrapper가 첫 prompt에 직접 넣는다.

- **대상 + 읽을 진본**: `docs/index.md`, epic `stories.md`, 전역/epic `architecture.md`, `docs/conventions.md`, affected module 의 `docs/modules/<module-id>/architecture.md` / `conventions.md`, `docs/decisions/`, 선택 epic `domain-model.md`, 검토 대상 산출물, affected capability/entrypoint와 현재 코드의 계약 표면 코드 SSOT 포인터만 둔다 — 기본은 포트, 도메인 타입, 공개 entrypoint 이고, 저장·동기화·상태 전이를 바꾸는 작업이면 schema·entity·mapper·DAO·repository·sync/reconcile·adapter·lifecycle producer·관련 테스트 포인터까지 포함한다. Cartography freshness preflight에서 확인한 affected Root 좌표와 관련 epic/decision 포인터도 system/module architect와 final validator 입력에 포함한다. UI epic 의 `design-system` stage 에서 `system-architect` / `module-architect` / `architecture-validator` 를 호출할 때는 stage 1 UX 산출물 포인터도 기본 입력에 포함한다: UI epic 이면 `ux-flow.md` 포인터는 epic `ux-flow.md`, `docs/design.md` 포인터 또는 부재 신호, 화면별 확정 목업 `docs/design-variants/screens/<screen-id>.html` 또는 `확정본 없음`, `docs/design-variants/README.md` 포인터 또는 부재 신호, `ux-flow.md` 화면 인벤토리의 확정 목업 경로와 핵심 node-id 매핑. 확정본이 없는 화면은 `확정본 없음` 신호를 그대로 전달하고 목업 경로를 추론하지 않는다. UI-less epic 의 prompt 입력은 기존 system/module 설계 진본만 사용한다. 요구사항·계약·설계 결정을 prompt 에 전문 재기입하지 않는다. 모듈 docs 는 affected module 에 한정하고 무관한 모듈은 넣지 않는다. 계약 의미의 durable 진본은 module responsibility/public interface 와 decision 문서다.
- **worktree**: foreground Claude Agent는 SubagentStart hook, headless는 wrapper가 worktree 절대경로를 동적으로 넣는다. 메인은 Bash stdout을 prompt로 재전달하지 않는다.
- **이 호출 특유**: Step 2.9 그릴미 합의 또는 기록된 스택 결정 확인-후-skip 사실, artifact audit 결과, wave-plan 신호처럼 아직 진본에 없는 신호만 둔다. 모듈 분할 방식·알고리즘·검증 assert 방식 같은 방법 처방은 넣지 않는다.

## 기술 스택 그릴미 체크포인트 (Step 2.9 — module-architect 직전)

module-architect(epic-batch) 호출 직전 메인 Claude 가 사용자와 직접 기술 스택을 합의하거나, 이미 기록된 스택 결정이 있으면 확인 안내 후 skip 하는 체크포인트다. module-architect 는 서브에이전트라 사용자와 직접 대화할 수 없으므로, 미기록 합의만 prompt 로 일회 전달하고 module-architect 가 그 결정을 `docs/conventions.md` 또는 `docs/decisions/NNNN-slug.md` 에 기록하도록 지시한다. system checkpoint 로 승격된 경우에도 같은 합의 사실을 system-architect prompt 에 전달한다.

- **기록된 스택 결정 있으면 확인-후-skip**: `docs/conventions.md` 또는 `docs/decisions/**` 에 현재 epic 에 적용 가능한 언어/프레임워크/DB/외부 의존 결정이 실존하면, 메인은 사용자에게 "기록된 스택 결정이 있어 그릴미를 생략하고 이 결정을 사용한다" 고 한 줄 안내한 뒤 그릴미를 반복하지 않는다. 이 skip 사실은 module-architect prompt 의 미기록 신호로 한 번만 전달한다.
- **첫 epic 등 미기록 상태면 그릴미 유지**: 적용 가능한 결정이 없거나 tech-review 축 2 권고가 미해결이면 기존 그릴미 패턴을 진행한다. 한 번에 한 질문 / 가설+권장안 제시 / 코드·문서 탐색 우선 / 결정나무 가지치기 원칙을 따른다.
- **사용자 opt-out**: 사용자가 스택 합의를 빼거나 메인에게 맡긴다고 지시했을 때만 skip 한다. "기술 스택 없으면 먼저 물어봐"는 opt-out 이 아니다. 판단 기준은 [절차 생략 지시 판단](../../docs/plugin/loop-procedure.md#절차-생략-지시-판단)이다.
- **UI 판정과 무관** — UI epic / UI-less epic 모두 module-architect 직전에 위치한다.
- **미합의** (사용자가 스택 결정 못 냄 / 보류) 시 처리 = [`design-routing.md` escalate 처리](design-routing.md#escalate-처리).

## UI-less epic 분기 (Step 1 전 판정)

TaskCreate 직전 메인이 `docs/prd.md` 의 "화면 인벤토리 + 대략적 플로우" 섹션을 read 하고 판정한다. ux-architect 산출물(ux-flow.md)은 module-architect 의 "(있으면)" 선택 입력일 뿐이므로, UI-less epic 에서 ux 단계 skip 은 후속 단계를 깨지 않는다.

| 판정 | 조건 | 행동 |
|---|---|---|
| **UI epic** | 유효 화면 (= `(UI 없음)` 아닌 항목) ≥ 1 개 | Step 2 ux-architect 진행 |
| **UI-less epic** | 화면 인벤토리 항목이 전부 `(UI 없음)` / 섹션 부재 / 유효 화면 0 개 | Step 1 TaskCreate 에서 ux-architect 제외 + Step 2 skip (commit 1 없음) → Step 2.9 |
| **모호** | 화면 인벤토리 일부만 UI / 판정 불확실 | 보수적으로 UI epic 진행 |

- 판정은 메인 prose 자율 영역 — hook 강제 아님 ([`CLAUDE.md`](https://github.com/Daeguk-Sun/dcNess/blob/main/CLAUDE.md#dcness-강제-원칙-룰-추가설계-시-가드레일)).
- UI-less 판정 시 expected_steps = 2, UI epic 은 3.

## 목업 선행 체크포인트 (UI epic 한정)

UI epic 으로 판정되고 `design-ux` stage 를 선택한 직후 메인이 목업 선행 여부를 판단하고 사용자에게 묻지 않는다. 판단 결과와 이유는 한 줄로 알리고, 사용자가 다르게 말하면 그 말을 따른다. 목업=예 경로는 system stage 는 사용자 PICK 확정 이후에만 진입한다는 계약을 둔다. 목업 없음, 사용자 opt-out, 또는 yolo 모드에서는 yolo 기본값 = 목업 없음 으로 처리해 기존 흐름 그대로 진행한다.

- **목업 선행 여부 판단**: 이전 질문("system/module 설계 전에 hi-fi 목업 PICK 을 먼저 확정할까요?")에 사용자가 답할 내용을 메인이 대화·PRD·기존 확정 목업으로 판단한다. 판단 근거를 한 줄로 알린다. 목업=예 로 시작했어도 화면 인벤토리에 `hi-fi 목업 필요` 가 `필요` 인 화면이 없어 PICK 할 대상이 없으면 목업 없음 으로 바꾸고 알린다. 알림 예: "새 화면 C40 이 있어 목업을 먼저 확정합니다. 목업 없이 진행하려면 말씀해 주세요."
- **opt-out**: 사용자가 목업을 빼거나 나중으로 미루라고 지시했을 때만 목업 없음 으로 처리한다. "목업은 건너뛰자"는 opt-out 이다. "목업 없이는 진행하지 마", "목업 생략하지 마"는 목업=예 지시다. 판단 기준은 [절차 생략 지시 판단](../../docs/plugin/loop-procedure.md#절차-생략-지시-판단)이다.
- **목업=예**: `design-ux` stage 안에서 디자인 시스템 체크포인트를 먼저 닫고, `hi-fi 목업 필요` 가 `필요` 인 화면만 canvas-design 으로 draft → 사용자 PICK → 확정본 승격 + 보드·진입점 LLM 작성·검증을 수행한다. 이어서 designer 또는 메인이 확정 목업 iframe과 기존 node-id 기반 `prototype.html`을 LLM으로 작성 → `verify-prototype.mjs --project-root .` 검증 → 실패 수정한다([검증 명령](../../docs/plugin/design-variants.md#검증-명령과-출력)).
- **손으로 만든 프로토타입이 이미 있음**: 목업=예 로 처리하고, 그 프로토타입 경로를 ux-architect 와 canvas-design(`user-provided` 기준 소스)에 1회 입력으로 넘긴다. 확정 뒤 사람용 검수 화면은 확정 목업을 읽고 LLM이 작성한 `prototype.html` 이 대신한다([손으로 만든 프로토타입](../../docs/plugin/design-variants.md#손으로-만든-프로토타입)).
- **목업 없음**: `ux-flow.md` 와 text wireframe 은 유지하되 canvas-design PICK 을 필수화하지 않는다. 후속 `design-system` 은 확정 목업 입력 없이 기존 system/module 설계 계약으로 진행한다.

디자인 시스템 체크포인트는 기술 스택 그릴미와 같은 확인-후-skip 패턴이다. `docs/design.md` 가 있으면 목업 선행 여부와 상관없이 기존 확정 목업, 앱 테마와 대조한다. 서로 맞고 현재 epic 에 유효하면 확인-후-skip 한다. 다르면 [기준](../../docs/plugin/design.md#designmd-와-목업이-다를-때)에 따라 ux-architect 가 이번 설계에서 `design.md` 와 목업을 바로잡고, 앱 테마나 화면 코드는 impl task 로 넘긴다. 부재하거나 ad-hoc 베이스라인 문서가 있으면 사용자에게 참고 디자인 시스템을 요청하고, 외부 import 1회 변환으로 `docs/design.md` 에 흡수한 뒤 ux-architect prompt 에 참고 디자인 시스템 신호로 전달한다.

## 절차 (요약)

상세 = 본 절차 + [`docs/plugin/loop-procedure.md`](../../docs/plugin/loop-procedure.md#진입-모델) Step mechanics.

1. **Step 0** — 워크트리 진입 + `EnterWorktree` + branch (`docs/<epic-slug>`) + stage 선택 전 `begin-run design` 준비. 실제 stage run 은 dispatcher 판정 뒤 `begin-run design --stage design-ux` 또는 `begin-run design --stage design-system` 로 시작한다.
2. **Step 0.5 — stage dispatcher** — durable 산출물 실존 판정과 명시 개정 의도로 `design-ux`, `design-ux` revision mode, `design-system`, 또는 `design-system` revision mode 를 선택한다. 내부 stage 절차 전문은 각 stage skill 을 로드한다.
3. **Step 1 — UI 판정 + Cartography freshness + topology/boundary 판정 후 TaskCreate.** `design-ux` stage 에서는 목업 선행 여부와 디자인 시스템 체크포인트를 메인이 처리하고 ux-architect(+목업=예 한정 조건부 canvas-design) 만 TaskCreate 한다. `design-ux` revision mode 에서는 UX 개정 의도와 기존 UX 산출물 포인터를 ux-architect 입력으로 넣고, 메인이 변경 크기로 2단계가 필요하다고 판단할 때만 stage 1 revision PR 뒤 `design-system` revision mode 로 이어진다. `design-system` stage 에서는 affected capability/entrypoint를 현재 코드와 Root Cartography에 대조한 뒤 module-architect(epic-batch 또는 revision mode) / architecture-validator(final epic 검증)를 TaskCreate 한다. UI-less epic → ux-architect 제외. greenfield 첫 설계에서 `docs/architecture.md` root anchor 의 큰 모듈 topology 가 비어 있고 어떤 `docs/epics/**/architecture.md` 에도 유효 `## 모듈 목록` row 가 없으면 system-architect(thin bootstrap)를 module-architect 앞에 1회 배치한다. 이 thin bootstrap 뒤에는 architecture-validator 를 끼우지 않고 바로 module-architect 로 간다. system boundary/storage policy/global decision 변경이 명백하면 opt-in checkpoint를 module-architect 앞에 추가하고, boundary 없는 route/state 갱신은 module-architect가 bounded하게 처리한다.
4. **Stage 1 — design-ux / ux-architect:UX_FLOW** (UI epic 한정) → `UX_FLOW_READY` → stage 1 PR(stage 1 로 끝나는 revision 만 사용자 최종 설계 승인 후, stage 2 로 이어지면 승인 없이) (epic 단위 `docs/epics/epic-NN-*/ux-flow.md`, 조건부 `docs/design.md`, 조건부 `docs/design-variants/`). revision mode 에서는 영향 UX 산출물만 개정하고, 2단계 진행 판단에 따라 stage 1 에서 끝내거나 stage 1 revision PR 머지 뒤 `design-system` revision mode 로 이어진다.
   - `UX_REFINE_READY` 로 `/design` 안에서 designer 후속이 필요하면, designer 호출 전 `/ux` 의 "designer 진입 공통 preflight" 와 동일하게 `docs/design-variants/` seed 보장 후 designer 로 진행한다.
5. **Stage 2 — design-system / 기술 스택 그릴미 또는 기록된 스택 결정 확인-후-skip** — 메인 직접, helper begin/end-step 비대상. 미기록 합의 또는 skip 사실은 thin bootstrap 이 있으면 Step 2.95 prompt 로, 없으면 Step 3 prompt 로 전달한다.
6. **Stage 2 — system-architect(THIN_BOOTSTRAP, 조건부 1회)** — 모듈 topology 부재 시 첫 설계에서만 실행합니다. UI epic 이면 prompt 의 "대상 + 읽을 진본" 에 stage 1 UX 산출물(epic `ux-flow.md`, `docs/design.md` 포인터 또는 부재 신호, 화면별 확정 목업 또는 `확정본 없음`, 보드 진입점 또는 부재 신호)을 함께 넣어 큰 모듈 경계가 화면 흐름·상태 기준을 모른 채 시작하지 않게 한다. 산출은 큰 모듈 목록(책임 + 공개 인터페이스 한 줄), 의존 그래프, 기술 스택/전역 decision 기록으로 제한한다. 도메인 모델 작성/생략 판단, 계약 표면 코드 SSOT 대조, Module Design Check evidence, Agent Operability 상세, impl task 작성은 하지 않는다. `PASS` 후 검증 step 없이 바로 module-architect(epic-batch)로 간다.
7. **Stage 2 — module-architect(epic-batch / revision mode)** — 신규 pack 에서는 epic architecture 최소형과 epic 전체 impl 산출물을 하나의 컨텍스트에서 일괄 작성한다. Story 단위 작성 주체로 쪼개지 않는다. task 분할 전 high-risk cross-story state contract pass 를 수행해 공유 identity/state의 producer→owner→persistence/read model→consumer 전이와 failure/idempotence/lifecycle을 제품 증거까지 닫는다. revision mode 에서는 사용자 개정 의도와 영향 그래프를 먼저 요약하고, surgical revision 원칙에 따라 영향 산출물만 개정한다. shared state 계약 변경 시 보존 예정 task까지 producer/consumer 영향 감사한 뒤 영향 없는 impl task 를 보존한다. 입력은 전체 `stories.md`, 기존 epic `architecture.md`(있으면), 선택 `domain-model.md`, UI epic 이면 epic `ux-flow.md`, `docs/design.md` 포인터 또는 부재 신호, `ux-flow.md` 화면 인벤토리의 확정 목업 경로, 화면별 확정 목업 `docs/design-variants/screens/<screen-id>.html` 또는 `확정본 없음`, `docs/design-variants/README.md` 포인터 또는 부재 신호, 핵심 node-id 매핑, `docs/conventions.md`, affected module docs, `docs/decisions/**`, thin bootstrap 산출물이 있으면 root topology/decision 포인터, 계약 표면 코드 SSOT 포인터다. domain-model.md 생략 가능 여부는 도메인 복잡도 기준으로 판단하고 생략 판단 근거를 epic architecture 에 남긴다. 산출물은 epic `architecture.md` 의 durable 3섹션(모듈 목록, 의존 그래프, Story -> 모듈 매핑), 필요 시 `domain-model.md`, decision 문서, 공통 task 와 모든 Story 의 `impl/NN-*.md` 전체다. Story -> 모듈 매핑은 구현 순서(첫 제품 경계 동작 앞당김) 관점에서 첫 제품 경계 동작 증거가 어느 Story/task 묶음에서 닫히는지 설명한다. 각 impl task 는 `depends_on`, `수정 허용`, module/decision references, Story 동작 수직 슬라이스, 각 Story 완료 시 실제로 검증되는 동작, 첫 제품 경계 동작 증거 지점, 기존 명칭을 유지한 owner/entrypoint 요약을 계속 충족해야 한다. 공통 task 가 있으면 같은 batch 안에서 먼저 필요한 기반 task 로 배치한다.
   - **revision mode drift audit**: 완료된 pack 개정에서는 module-architect prompt 에 파생 drift 체크리스트를 넣고, final validator prompt 에도 같은 체크리스트의 확인 결과를 넘긴다. 전역 `architecture.md` 요약, 상태 ID prefix, `design-report.html`, ADR supersede-vs-edit, 확정 목업 node-id, `docs/design.md` 토큰, Story/화면 번호 참조, 도메인 모델 잔존 표현을 확인한다.
   - **규모 preflight**: Step 3 진입 전 메인이 Story 수와 예상 full design pack 규모를 [`deliverables-map.md`](../../docs/plugin/deliverables-map.md) 의 target 1,500줄 / hard warning 2,000줄 예산에 맞춰 빠르게 추정한다. 수치는 경고 신호로 쓰고 결정 문서도 포함한다. 요청 대비 과도하거나 한 sub-agent 출력 한계를 넘을 전망이면 진행을 멈춰 사용자에게 삭제·단순화·위임·범위 축소를 먼저 제시하고, 큰 epic은 epic 분할 또는 예외적 batch 2분할도 선택지로 둔다. batch 2분할을 선택해도 Story 단위 작성/검증 기본값 복원이 아니며, 분할 경계·공유 계약을 epic architecture module responsibility / decision 에 먼저 남기고 final epic 검증은 전체 산출물 기준으로 한 번 더 수행한다.
   - **기본값 금지**: 모든 Story 에 단위 검증을 기본값으로 복원하지 않는다. 고위험 신호가 뒤늦게 드러나면 메인 판단으로 추가 검증 또는 사용자 위임을 선택할 수 있지만, 기본 루프는 epic-batch 생산 + final epic 검증이다.
   - **계약 변경**: public contract 를 만들거나 바꾸면 module responsibility / public interface 와 `docs/decisions/NNNN-slug.md` 를 갱신하고 impl 문서는 module/decision 참조만 가리킨다.
   - **system checkpoint 승격**: 기존 모듈 경계, 도메인 invariant, storage policy, public API boundary, 기존 전역 decision 변경이 필요하면 `SYSTEM_CHECKPOINT_REQUIRED` 로 보고한다. 신규 epic-scope decision 기록은 module-architect 자율 범위다. 메인은 system-architect opt-in checkpoint 를 호출하고, PASS 후 module-architect(epic-batch)를 재진입한다.
8. **Stage 2 — mechanical pre-final checks** — final validator 호출 직전 메인이 1회 실행한다: `bash "$PLUGIN_ROOT/scripts/dcness-helper" normalize-scope <epic impl 디렉토리>` → `bash "$PLUGIN_ROOT/scripts/dcness-helper" wave-plan <epic impl 디렉토리>` → `node "$PLUGIN_ROOT/scripts/report_ac_coverage.mjs" --stories <epic stories.md> --impl-dir <epic impl 디렉토리>` → 확정 목업이 있는 UI epic 이면 `bash "$PLUGIN_ROOT/scripts/dcness-helper" mockup-node-check --mockup-dir docs/design-variants <epic impl 디렉토리>` → `node "$PLUGIN_ROOT/scripts/check_design_artifact_structure.mjs" --root "$PROJECT_ROOT"`. AC coverage report 의 미커버 AC·무출처 REQ·잘못된 AC 참조·마지막 task 누락을 final validator prompt 의 증거로 전달한다. normalizer/wave-plan 에 `unresolved_slugs` 또는 `format_unnormalized_slugs` 가 남으면 해당 slug 만 final validator prompt 의 미기록 신호로 전달한다. mockup-node-check 에 `missing_node_ids` 또는 `input_errors` 가 있으면 해당 JSON receipt 를 final validator prompt 의 미기록 신호로 전달한다.
9. **Stage 2 — architecture-validator final epic 검증** (기존 절차명: **Step 4 — architecture-validator final epic 검증**) — epic 전체 산출물을 한 번에 검증한다. 요구사항 출처 충실도는 PRD 가 아니라 Story AC ↔ impl REQ 매핑을 원점으로 보고, coverage report 의 미커버 AC·무출처 REQ·마지막 task 종합 검증 누락을 산출물과 직접 대조한다. 그 밖에 설계 표준, 계약과 인터페이스, 제품 동작 슬라이스, Story 간 compose/wiring, 고위험 상태 계약 추적, cold-seat 구현 가능성, impl 과상세화, domain-model 작성/생략 근거, 계약 표면 코드 SSOT 대조 증거를 본다. ux-flow·stories prose 같은 비규범 요약 층의 stale 은 형식만으로 Must finding 으로 올리지 않는다. revision mode 와 FAIL 뒤 재검증에서는 final validator 가 변경분과 그 변경이 닿는 산출물을 스스로 골라 보고, 영향이 넓으면 개정 후 전체 설계 pack 정합으로 올린다. 메인은 직전 결과와 변경된 파일 목록, 파생 drift 체크리스트 결과를 입력으로 주고 다시 검토할 범위를 지정할 수 있으며, validator 가 범위를 넓히는 것은 막지 않는다. Must finding 마다 `SYSTEM_BOUNDARY` / `TASK_LOCAL` 분류를 붙인다. `PASS` 는 사용자 최종 설계 승인 checkpoint 로 넘어갈 수 있다는 뜻이지 commit 승인 신호가 아니다.
10. **Step 5 — end-run + design run 기록 freeze** — 각 stage PR 생성 전에 `bash "$PLUGIN_ROOT/scripts/dcness-helper" end-run` 을 실행한다. end-run 안전망이 finalize-run/review 를 만들고, review.md 안에 CLAUDE.md/AGENTS.md 현행화 후보 read-only 섹션을 포함한다. `/design` run 이면 현재 design worktree 의 `docs/metrics/design-runs.jsonl` 도 갱신한다. 이 파일은 design 산출물이므로 같은 PR 에 포함되어야 한다. PR/merge 뒤에 end-run 을 미루면 worktree 또는 main working tree 에 uncommitted metrics 가 고립되므로 금지한다.
11. **Step 6 — 사용자 최종 설계 승인 + commit/PR + ExitWorktree** — final validator PASS 와 end-run 이 끝나면 먼저 설계 산출물 요약과 diff 규모를 사용자에게 제시하고 최종 설계 검수/승인을 받는다. 설계 1회의 사용자 최종 설계 승인은 1번이다. stage 2 로 이어지는 stage 1(신규 UX stage, 또는 `revision-pending.md` 를 남기는 revision)은 승인을 받지 않고 산출물 요약만 알린 뒤 stage 1 PR 을 만든다. 이때 최종 설계 승인은 stage 2 끝에서 stage 1 UX 산출물 요약을 함께 제시해 한 번 받는다. stage 1 로 끝나는 revision 은 stage 1 에서 최종 설계 승인을 받는다. stage 1 은 UX 산출물 요약, 목업 선행 여부, 확정 목업 경로, diff 규모를 제시한다. stage 2 는 산출물 요약(전역 architecture/conventions/decisions/epic architecture/domain-model/impl 파일 목록), revision mode 여부와 drift audit 결과, diff 규모(`git diff --stat <BASE>...HEAD`, 설계 pack 줄 수/파일 수)를 제시한다. 승인을 받는 stage 에서는 승인 응답 전에는 `git add`, `git commit`, `git push`, `gh pr create`, `$PLUGIN_ROOT/scripts/pr-finalize.sh` 를 호출하지 않는다. yolo 모드(`yolo` / `auto` / `끝까지` / `막힘 없이` / `다 알아서`)도 사용자 최종 설계 승인을 생략하지 않는다. 승인 뒤(승인 없이 진행하는 stage 1 은 요약 알림 뒤)에만 branch commit → push → `gh pr create --base <BASE>` (body = 설계 산출물 요약 + `Part of #<epic-issue>`) → `bash "$PLUGIN_ROOT/scripts/pr-finalize.sh"` → merge/default worktree sync 완료 후 ExitWorktree.
   - **base (MUST)**: `gh pr create --base main`을 사용한다. Step 0의 `EnterWorktree` branch(`docs/<epic-slug>`)도 `main` 기반이다.

> 각 Step 의 agent 결론에 따른 분기·재진입·재시도 판단·escalate = [`design-routing.md`](design-routing.md). loop 종료 후 후속(`/impl` 안내 등)도 그 파일.

## validation provider resolve (Codex opt-in)

architecture-validator final epic 검증 호출 직전 provider 를 resolve 한다.

```bash
PLUGIN_ROOT=""
if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && [ -d "$CLAUDE_PLUGIN_ROOT/scripts" ]; then
  PLUGIN_ROOT="$CLAUDE_PLUGIN_ROOT"
else
  PLUGIN_ROOT="$(ls -d "$HOME/.claude/plugins/cache/dcness/dcness/"* 2>/dev/null | sort -V | tail -1)"
fi
[ -n "$PLUGIN_ROOT" ] || { echo "[dcness] plugin root not found" >&2; exit 1; }
HELPER="$PLUGIN_ROOT/scripts/dcness-helper"

PROVIDER=$("$HELPER" routing resolve architecture-validator)
if [ "$PROVIDER" = "codex" ]; then
  DCNESS_RUN_ID=<begin-run 이 출력한 run id> "$PLUGIN_ROOT/scripts/dcness-codex-validator" architecture-validator --prompt-file "$PROMPT_FILE"
else
  Agent(subagent_type="architecture-validator", ...)
fi
```

이 절의 Codex 분기는 `architecture-validator` read-only validation 전용이다. wrapper 가 Codex 마지막 응답을 저장하고 `end-step architecture-validator --prose-file ...` 까지 수행하므로 별도 end-step 중복 호출 금지. 재시도 판단은 provider 분기와 무관하게 [`design-routing.md`](design-routing.md#final-검증-재시도-이력-계약) 를 따른다. Claude Agent 와 Codex wrapper 모두 메인이 이력을 읽는다. Codex wrapper 는 end-step 까지 수행하지만 재시도 판단의 소유자가 아니다. wrapper 출력에 `UNTRACKED_REMAINING`·`UNTRACKED_REMOVED` 목록이 있으면 결과를 쓰기 전에 파일마다 판단한다. 검증 명령이 만든 빌드 도구 산출물이면 경로·근거·`.gitignore` 보강 권고를 보고하고 진행하며, 그 밖의 파일은 사용자에게 넘긴다(기준: [`loop-procedure.md`](../../docs/plugin/loop-procedure.md) 의 "headless validator 의 작업 공간 검사" 단락).

## 참조

- 분기 규칙 (결론→다음 / retry / escalate): [`design-routing.md`](design-routing.md) — 본 skill 분기 규칙 SSOT
- 용어 사전: [`docs/plugin/terms.md`](../../docs/plugin/terms.md)
- loop spec: 본 skill `## Loop` + 본문. 공통 절차 mechanics = [`docs/plugin/loop-procedure.md`](../../docs/plugin/loop-procedure.md#진입-모델)
- 절차 mechanics: [`docs/plugin/loop-procedure.md`](../../docs/plugin/loop-procedure.md) 의 Step mechanics
- 권한 경계: [`harness/agent_boundary.py`](../../harness/agent_boundary.py)
- 이슈 lifecycle: [`docs/plugin/issue-lifecycle.md`](../../docs/plugin/issue-lifecycle.md)
- 브랜치·커밋·PR 네이밍: [`docs/plugin/git-spec.md`](../../docs/plugin/git-spec.md)
- agent 정의: [`agents/ux-architect.md`](../../agents/ux-architect.md) / [`agents/system-architect.md`](../../agents/system-architect.md) / [`agents/architecture-validator.md`](../../agents/architecture-validator.md) / [`agents/module-architect.md`](../../agents/module-architect.md)
