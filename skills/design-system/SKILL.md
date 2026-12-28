---
name: design-system
description: /design 내부 stage 2 전용 스킬. 공개 진입점이 아니며 /design dispatcher 가 UI-less epic, stage 1 UX 산출물이 이미 durable 하게 머지된 epic, 완료된 pack 의 system/module 개정 의도가 있는 epic, 또는 design-ux revision mode 가 막 머지되어 system/module 전파가 필요한 epic 에서 호출한다. 기술 스택 체크포인트, system-architect 조건부 checkpoint, module-architect(epic-batch 또는 revision mode), architecture-validator final epic 검증을 수행하고 사용자 최종 설계 승인 뒤에만 full design pack 을 자체 PR 로 머지한다.
---

# design-system — /design 내부 system/module stage

> 이 스킬은 **공개 진입점이 아니다**. 사용자는 계속 `/design` 만 호출한다. `/design` dispatcher 가 durable 산출물 실존 판정으로 이 stage 를 선택한다.


매 설계 agent 실행 직후와 개정 진입에는 [`/design`의 분량 공개·개정 규모 판단](../design/SKILL.md#실행-직후-분량과-개정-규모)을 적용한다. 사용자 정정·메인 판단·지시문 출처는 [`agent-prompt-slots.md`](../../docs/plugin/templates/agent-prompt-slots.md)를 따른다.

## 목적

기존 `/design` 의 system/module 설계 pack 계약을 stage 2 로 격리한다. UI epic 에서는 stage 1 PR 로 머지된 `ux-flow.md` 와 확정 목업을 입력으로 사용하고, UI-less epic 에서는 기존처럼 UX stage 없이 한 PR 로 full design pack 을 만든다. full design pack 이 완료됐더라도 `/design <epic> --revise` 또는 대화 맥락의 명시 개정 신호가 있으면 revision mode 로 들어가 완료 pack 을 수술적 개정한다. UX 산출물 자체를 바꾸는 신호는 `design-ux` revision mode 가 먼저 처리하며, 이 stage 는 갱신된 UX 산출물을 읽어 system/module 산출물 영향분을 전파한다. 확정 목업이 존재하는 epic 에서는 목업 미참조 설계 금지 원칙을 적용한다.

## 진입 조건

- epic `stories.md` 는 존재한다.
- 다음 중 하나가 참이다.
  - UI-less epic 이다.
  - UI epic 이고 epic `ux-flow.md` 가 이미 존재한다.
- full design pack 이 아직 완료되지 않았거나, full design pack 이 완료됐더라도 명시 system/module revision mode 또는 직전 `design-ux` revision 전파 mode 이다. 완료 판정은 `architecture.md` 존재 AND `impl/NN-*.md` 1개 이상 존재다.

## Loop

- **loop**: `design`
- **entry_point**: `design`
- **stage marker**: `begin-run design --stage design-system`
- **task_list**: Codebase Sanity receipt freshness preflight → affected capability/entrypoint Cartography freshness preflight → 기술 스택 그릴미 또는 기록된 결정 확인 → 조건부 system-architect(thin bootstrap/checkpoint) → module-architect(epic-batch 또는 revision mode) → architecture-validator(final epic 검증)
- **advance**: `PASS`(thin bootstrap/checkpoint, 조건부) → `PASS`(epic-batch 또는 revision mode) → `PASS`(final epic 검증) → 사용자 최종 설계 승인 → stage 2 PR
- **expected_steps**: 2 (UI-less 또는 UX 완료) + stale/missing Codebase Sanity receipt일 때 조건부 `impl-validator:CODEBASE_SANITY` + 조건부 system-architect step

## 산출 계약

stage 2 PR 은 기존 full design pack 계약을 유지한다.

- `docs/architecture.md` 또는 `docs/decisions/**` 의 필요한 system-level 결정
- epic `architecture.md`
- 선택 epic `domain-model.md`
- 선택 epic `tech-review.md`
- epic `impl/NN-*.md`
- `docs/metrics/design-runs.jsonl`
- 3번의 디자인 대조에서 바로잡은 경우: `docs/design.md`, 확정 목업과 그 목업을 참조하는 보드·진입점·프로토타입
- revision 전파 mode 필수 삭제: `docs/epics/<epic>/revision-pending.md`

stage 1 revision 이 남긴 `revision-pending.md` 는 이 stage 의 PR 이 지운다. 지우지 않으면 전파가 끝났는데도 `/design`·`/next-work`·`docs/index.md` 가 계속 전파 대기로 보고한다. 삭제는 stage 2 산출물과 같은 커밋에 넣는다.

UI epic 이면 stage 1 의 epic `ux-flow.md`, `docs/design.md` 포인터 또는 부재 신호, 화면별 확정 목업 `docs/design-variants/screens/<screen-id>.html` 또는 `확정본 없음`, `docs/design-variants/README.md` 포인터 또는 부재 신호를 입력으로 읽는다. UX 산출물 자체 개정은 `design-ux` revision mode 의 책임이고, stage 2 가 UX 산출물을 다시 만드는 것이 기본값은 아니다. 예외는 3번에서 `design.md` 와 확정 목업을 맞추는 수정이다. 확정 목업이 존재하면 확정 목업 경로, node-id 매핑, docs/design.md 토큰을 system-architect(조건부), module-architect(epic-batch 또는 revision mode), architecture-validator(final epic 검증) prompt 에 필수 입력으로 넣는다. 목업 미참조 설계 금지: 확정 목업이 있는데 epic architecture, impl task, final 검증 근거가 그 경로와 매핑을 전혀 대조하지 않으면 clean PASS 로 보지 않는다. UX 산출물 결함이 final 검증에서 발견되면 finding 영향에 맞춰 사용자에게 되돌림을 보고하고, UX 산출물 자체 수정이 필요하면 `design-ux` revision mode 로 되돌린다.

revision mode 에서는 full design pack 이 완료됐더라도 전체 재생성을 기본값으로 두지 않는다. 사용자 개정 의도와 영향 그래프에 걸린 산출물만 수술적 개정하고, 미변경 impl task 를 재생성하지 않는다. 직전 `design-ux` revision 이 있으면 변경된 `ux-flow.md` 화면 인벤토리, 확정 목업 경로, node-id 보존/폐기 결정을 입력으로 받아 architecture/decision/impl task 영향분만 전파한다. 파생 drift 체크리스트(전역 `architecture.md` 요약, 상태 ID prefix, `design-report.html`, ADR supersede-vs-edit, `ux-flow.md`, 확정 목업 node-id, `docs/design.md` 토큰, Story/화면 번호 참조, 도메인 모델 잔존 표현)를 module-architect 입력과 final epic 검증 입력에 함께 넣는다.

## 절차

1. **Stage 선택 확인** — `/design` dispatcher 가 넘긴 epic dir 를 기준으로 full design pack 이 아직 미완인지, 명시 system/module revision mode 인지, 또는 직전 `design-ux` revision 전파 mode 인지 확인한다. `docs/epics/<epic>/revision-pending.md` 가 있어도 그 파일만으로 전파 mode 가 되지 않는다. 직전 `design-ux` revision 또는 `/design` dispatcher 의 표식 처리에서 변경 크기를 본 메인이 2단계가 필요하다고 판단해 넘긴 경우에만 전파 mode 다. 이 판단은 UX 개정 뒤 전파 mode 에 처음 들어갈 때만 한다. 명시 system/module revision 과 이미 진행 중인 stage 2 의 승인 후속 수정(12번)은 이 판단 없이 기존 절차를 따른다. 명시 system/module revision 에 들어왔는데 표식이 남아 있으면 표식에 적힌 전파도 이번 개정에서 함께 처리한다. 전파 mode 에서는 그 파일 내용이 어떤 UX 개정이 머지됐고 무엇이 남았는지를 알려주는 입력이다. 이미 완료됐고 revision mode 도 표식도 없으면 `/impl` 을 안내한다.
2. **Run 시작** — worktree와 stage 2 PR은 `/design`과 동일한 `main` base를 적용하고 `begin-run design --stage design-system`로 시작한다.
3. **stage 1 입력 수집** — UI epic 이면 epic `ux-flow.md`, `docs/design.md` 포인터 또는 부재 신호, `ux-flow.md` 화면 인벤토리의 확정 목업 경로, 화면별 확정 목업 `docs/design-variants/screens/<screen-id>.html` 또는 `확정본 없음`, `docs/design-variants/README.md` 포인터 또는 부재 신호를 먼저 확인한다. 확정본이 있으면 확정 목업 경로, node-id 매핑, docs/design.md 토큰을 이후 prompt 의 미기록 신호로 전달한다. 인벤토리가 `확정본 없음` 인 화면은 목업 부재로 전달하고 화면 ID 관례로 파일 경로를 추론하지 않는다. 직전 `design-ux` revision 이 있으면 변경 전후 화면 ID, 통합/분할/삭제된 화면, 유지/폐기된 확정 목업과 node-id 결정을 함께 전달한다. 이번 epic 의 `design-ux` 에서 `docs/design.md` 를 대조한 기록이 없으면(예: `/ux` 로 `ux-flow.md` 를 먼저 만든 경우) 여기서 [디자인 시스템 체크포인트](../design/SKILL.md#목업-선행-체크포인트-ui-epic-한정)의 대조를 한다. 문서와 목업의 차이는 ux-architect 를 호출해 바로잡아 이번 PR 에 넣고, 앱 테마와 화면 코드에서 고칠 곳은 module-architect prompt 로 넘겨 impl task 에 넣는다.
4. **Codebase Sanity receipt freshness preflight** — `SANITY_RECEIPT_DIR="$("$HELPER" sanity-receipt-dir --project-root "$PROJECT_ROOT")"`로 persistent primary-worktree의 `.dcness-work/codebase-sanity/`를 찾고 직전 Codebase Sanity receipt가 기록한 code revision/tree identity를 현재 code tree와 대조한다. 같으면 증거를 재사용한다. 다르면 메인이 receipt의 revision부터 현재까지의 변경분을 읽고, 그 변경이 이번 epic의 affected scope와 그 scope가 의존하는 빌드 설정·의존성·공유 모듈에 닿는지 판단한다. 닿지 않는다는 근거가 있으면 receipt를 재사용하고 이유를 남긴다. 닿으면 닿는 test/lint/build/typecheck/coverage 명령·exit/warning만 현재 revision에서 다시 수집하고 `impl-validator:CODEBASE_SANITY`를 이번 epic의 affected scope로 재감사한다. receipt가 없거나 변경분을 계산할 수 없거나 영향이 넓으면 전체 명령을 다시 수집한다. PASS이면 메인이 현재 tree identity의 receipt를 같은 persistent local 경로에 보존한다. FAIL이어도 설계 진입을 막지 않는다. 점검 결과는 설계 판단의 입력이다. 메인은 finding이 이번 설계와 관련 있는지 판단하고, 계속하는 이유 또는 멈추는 이유를 사용자에게 보고한다. 계속하면 finding을 이후 설계 agent prompt에 넣는다. FAIL 결과는 receipt로 보존하지 않는다. `ExitWorktree`가 stage worktree를 제거해도 receipt는 남고 local-only/ignored receipt는 code PR에 노출하지 않는다. 이 receipt는 canonical Root refresh 완료 증거나 다음 단계의 affected capability/entrypoint 현재 코드 대조를 대신하지 않는다.
5. **Cartography freshness preflight** — stories, Root, 관련 global decision에서 affected capability/entrypoint를 식별하고 `landed/stub/planned/deferred` 상태를 현재 코드의 runtime entrypoint와 wiring 증거에 대조한다. 기존 topology가 없으면 thin bootstrap을 유지한다. system boundary·domain invariant·storage policy·shared public boundary·global decision 변경이 명백하면 상세 작성 전에 system checkpoint로 선승격한다. boundary 없는 route/state 갱신은 별도 heavyweight stage로 보내지 않고 module-architect가 bounded하게 처리하며, 놓친 영향은 기존 `SYSTEM_CHECKPOINT_REQUIRED`와 final validator의 `SYSTEM_BOUNDARY` finding으로 회수한다. affected Root 좌표와 관련 epic/decision은 이후 설계 agent/validator prompt에 넣는다.
6. **기술 스택 체크포인트와 결정 번호** — system-architect 나 module-architect 를 부르기 직전마다 [다음 번호 정하기](../../docs/plugin/deliverables-map.md#다음-번호-정하기)의 명령으로 확인한 결정 번호를 prompt 에 넣는다. 기록된 스택 결정이 있으면 확인 안내 후 skip 하고, 없으면 메인이 사용자와 직접 합의한다.
7. **조건부 system-architect** — greenfield topology 부재면 thin bootstrap 을 1회 호출한다. 기존 모듈 경계·도메인 invariant·storage policy·public API boundary·전역 decision 변경 신호가 있으면 opt-in checkpoint 를 호출한다. UI epic 은 조건부 system-architect prompt 에도 stage 1 UX 산출물 4종(epic `ux-flow.md`, `docs/design.md` 포인터 또는 부재 신호, 화면별 확정 목업 또는 `확정본 없음`, 보드 진입점 또는 부재 신호)을 넣는다.
8. **module-architect(epic-batch / revision mode)** — 신규 pack 에서는 epic architecture 최소형과 epic 전체 impl 산출물을 하나의 컨텍스트에서 일괄 작성한다. Story 단위 작성 주체로 쪼개지 않는다. revision mode 에서는 영향 산출물만 수술적 개정하고, 미변경 impl task 를 재생성하지 않는다. 직전 `design-ux` revision 전파 mode 라면 변경된 화면/플로우가 architecture, Story -> 모듈 매핑, impl `## 디자인 참조`, task 수/순서에 미치는 영향만 반영한다. 확정 목업이 있는 UI epic 은 목업 대조 근거를 architecture 와 impl `## 디자인 참조` 에 남기고, impl task 의 `## 디자인 참조` 가 확정 목업 경로와 핵심 node-id 매핑으로 채워지게 한다.
9. **mechanical pre-final checks** — normalize-scope, wave-plan, 확정 목업 UI epic 한정 mockup-node-check, design artifact audit 를 실행하고 unresolved 신호만 final validator prompt 에 전달한다.
10. **architecture-validator(final epic 검증)** — 기존 설계 pack 계약 그대로 final epic 검증을 수행한다. revision mode 와 FAIL 뒤 재검증에서는 validator 가 변경분과 그 변경이 닿는 산출물을 스스로 골라 검토하고, 영향이 넓으면 개정 후 전체 pack 정합으로 올린다. 메인은 직전 결과, 변경된 파일 목록, 파생 drift 체크리스트 결과를 입력으로 주고 다시 검토할 범위를 지정할 수 있으며, validator 가 범위를 넓히는 것은 막지 않는다. 확정 목업이 있는 UI epic 에서는 목업 미참조 설계 금지 원칙에 따라 디자인 대조 근거를 검토한다. 메인은 결론과 건수만으로 담당자를 정하지 않습니다. 지적별 요약과 근거 위치를 보고, 판단이 어려운 대목만 원문에서 확인합니다. 요약이 빠졌으면 담당 에이전트에게 원문을 읽고 정리하도록 합니다. FAIL이면 메인이 [검증 이력을 확인해](../design/design-routing.md#final-검증-재시도-이력-계약) 재진입 여부를 먼저 정한다. 보강할 때는 finding 분류에 따라 system checkpoint 또는 module-architect에 해당 지적과 검증 원문 경로를 전달합니다.
11. **end-run + metrics freeze** — PR 생성 전에 `dcness-helper end-run` 을 실행해 `docs/metrics/design-runs.jsonl` 에 stage run 을 기록한다.
12. **사용자 최종 설계 승인 + stage 2 PR** — final epic 검증 PASS 뒤 설계 pack 요약, 직전 stage 1 UX 산출물 요약(stage 1 이 승인 없이 머지된 경우), revision mode 여부와 drift audit 결과, diff 규모를 제시해 사용자 최종 설계 승인을 받는다. 이 승인이 설계 1회의 유일한 최종 설계 승인이다. stage 1 을 승인 없이 머지한 경우 이 승인에서 UX 수정 요청을 받으면, 같은 stage 2 worktree 에서 [`design-ux`](../design-ux/SKILL.md) revision 절차의 실행 단계(run 시작부터 end-run 까지)를 그대로 실행한다. 그 절차의 별도 stage 1 PR 생성·머지·dispatcher 복귀는 하지 않는다. 새 design run 시작·종료, 목업 개정과 PICK, 확정 목업이 있을 때의 보드·진입점·프로토타입 갱신은 그 절차를 따른다. 완료된 pack 이 아니어도 이 경우에는 revision 절차로 들어간다. 이어서 같은 worktree 에서 `begin-run design --stage design-system` 으로 새 run 을 열고, 영향받은 stage 2 산출물을 이 skill 의 revision mode 로 고쳐 final epic 검증과 end-run 까지 마친 뒤 최종 설계 승인을 다시 받는다. stage 2 PR 이 UX 산출물을 포함하는 것은 이 경우와 3번의 디자인 대조에서 바로잡은 경우뿐이다. 3번에서 바로잡았으면 바뀐 `design.md` 규칙과 목업도 승인 요약에 넣는다. 승인 응답 전에는 `git add`, `git commit`, `git push`, `gh pr create`, `$PLUGIN_ROOT/scripts/pr-finalize.sh` 를 호출하지 않는다. 승인 뒤에만 full design pack 산출물을 stage/commit/push/PR 생성하고 merge/main sync 후 `/impl <epic-path>` 를 안내한다.

## 결론 enum

결론 줄에는 아래 중 하나를 명시한다.

- `DESIGN_SYSTEM_PR_MERGED` — stage 2 full design pack 이 PR 로 머지됐고 다음 작업은 `/impl` 이다.
- `ESCALATE` — 스택 합의, system checkpoint, validator finding, PR/merge 실패 등 메인이 임의로 진행하면 안 되는 조건이다.

## 참조

- 공개 dispatcher: [`../design/SKILL.md`](../design/SKILL.md)
- 분기 규칙: [`../design/design-routing.md`](../design/design-routing.md)
- 산출물 지도: [`../../docs/plugin/deliverables-map.md`](../../docs/plugin/deliverables-map.md)
- public surface 계약: [`../../docs/plugin/positioning.md`](../../docs/plugin/positioning.md)

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
