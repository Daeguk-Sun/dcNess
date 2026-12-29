# `/impl-loop` completed 이후 마감

이 문서는 모든 target task가 local commit으로 completed 된 뒤에만 읽는다. worker 시작 preflight가 아니다.

## merge candidate와 review 입력

- 단일 story는 story branch vs main, 다중 story는 최종 stack tip vs main을 merge candidate로 고정한다.
- task별 commit, 검증 명령, build-worker 최종 보고(구현 전 실패 기록 포함, 보고에 없으면 해당 run 폴더의 다른 기록에서 찾는다), target GitHub issue AC snapshot을 수집한다. 구조도 대조가 필요하면 build-worker Cartography impact, affected Root Cartography, 관련 epic/decision도 수집한다.
- review 대상이 commit이면 commit id와 변경 파일 목록을 선행한다. uncommitted diff일 때만 diff 파일을 쓴다.
- 첫 라운드는 base..candidate 전체 holistic 입력을 준다. 재리뷰(`FAIL` 뒤 root-cause 수정이든 직전 `PASS` 뒤 추가 커밋이든)에서는 validator 실행 도구가 같은 작업 폴더에서 이어진 커밋의 직전 receipt를 run이 달라도 `[PREVIOUS_RECEIPT]`로 붙인다. 여기에 `prose_file` + `sha256`, 직전 candidate HEAD/tree/workspace root, 현재 candidate HEAD/tree/workspace root가 들어가므로 메인 prompt에 다시 쓰지 않는다. 메인 prompt에는 이번 finding, 판단 맥락, 이슈에 아직 없는 완료 조건을 쓴다.
- [`agent-prompt-slots.md`](../../docs/plugin/templates/agent-prompt-slots.md)는 validator/acceptance 호출 직전에만 읽는다.

## Epic 마지막 Story 판정

story를 세션마다 하나씩 마감해도 마지막 story에서 Epic 마감이 시작되도록, candidate freeze 전에 이번 PR(다중 story면 stack 전체)까지 머지하면 Epic의 story가 모두 끝나는지 판정한다. run의 story 수나 state의 `scope`로 정하지 않는다.

1. `stories.md`에서 Epic issue 번호와 story issue 번호를 모은다. story 헤더 아래 `**GitHub Issue:**` 표식과 `## 관련 이슈` 표의 Story 행을 함께 읽는다.
2. GitHub 하위 이슈 목록과 상태를 읽는다.

   ```bash
   gh api "repos/<owner>/<repo>/issues/<epic>/sub_issues" --paginate \
     --jq '.[] | [.number, .state] | @tsv'
   ```

3. Epic 라벨이 붙은 열린 story도 읽는다: `gh issue list --label story --label <epic-NN-slug> --state open`.
4. 세 목록을 대조한다. 이번 PR(stack)이 닫을 story를 빼고 열린 story가 하나라도 남으면 Story 마감만 한다.
   - `stories.md`에는 있는데 하위 이슈 목록에 없는 열린 issue가 있으면, 연결된 하위 이슈가 모두 닫혔어도 Epic을 닫지 않는다. 빠진 issue 번호를 보고하고 Epic 하위 이슈로 연결하도록 안내한다.
   - 하위 이슈 목록이나 라벨 조회에만 있는 열린 issue도 열린 story로 본다.
   - `stories.md`에만 있고 두 조회에 모두 없는 번호는 `gh issue view <N> --json state`로 상태를 확인한다. 조회에 실패하면 Epic 마감을 보류한다.
5. 남은 story가 없으면 이번 마감을 Epic 마감으로 진행한다. product acceptance는 `EPIC_ACCEPTANCE`로 열고, [대표 사용자 흐름과 Epic 결과 요약](#대표-사용자-흐름과-epic-결과-요약)과 Epic issue의 완료 기준 확인을 [target GitHub issue AC close audit](#target-github-issue-ac-close-audit)에 함께 넣는다. 이미 닫힌 앞 story의 AC는 기존 story 증거로 판정한다.

대표 흐름을 실행하지 못했거나, 실행 승인을 받지 못했거나, Epic 검수가 실패하거나, Epic 완료 기준이 남으면 Epic 마감을 보류한다. 보류해도 story 마감은 따로 끝낸다.

- 같은 candidate에서 이번 PR(stack)이 닫을 story마다 `product-acceptance:STORY_ACCEPTANCE`를 열어 검수한다. 종료 게이트는 마지막 검수 결과를 읽으므로 Epic 검수 FAIL 뒤에도 Story 검수 PASS가 있어야 story PR로 갈 수 있다. Epic 검수를 열지 않고 보류했으면 Story 검수만 연다.
- AC close audit은 이번 PR(stack)이 닫을 story issue만 대상으로 한다. Epic issue 본문은 체크하지 않고, 앞선 검수에서 체크한 Epic 완료 기준이 있으면 체크를 되돌린다. Epic 완료 기준이 체크돼 있으면 Epic 검수가 통과했다는 뜻이 되도록 남겨 둔다.
- story PR에는 `Closes #story`만 넣는다.
- PR 본문과 종료 보고에 남은 검수 항목(`epic-summary`가 막은 이유, 미체크 Epic 완료 기준)과 재개 방법을 적는다. 재개는 다음 세션에서 `/acceptance epic docs/epics/<epic>`로 한다. 이미 만든 story PR을 다시 만들지 않으며, `/next-work`도 이 Epic을 검수 남음으로 보여 준다.

## Story PR / integrated review / merge

마감 순서는 다음과 같다.

1. 자동 journey가 있으면 final tip에서 fresh context `JOURNEY_CONVERGENCE`
2. 대조가 필요하면 `final mutation owner`가 Cartography route/state/as-built를 1회 동기화하거나 no-op 확인
3. tree-preserving 커밋 consolidate 후 HEAD/tree `candidate freeze`
4. 같은 immutable candidate를 반대 진영 holistic `impl-validator`로 먼저 검증
5. validator가 terminal `PASS`일 때만 `product-acceptance`의 sealed Journey 시작
6. acceptance terminal `PASS`와 같은 candidate identity 확인
7. 완료 기준 실행 기록 게시
8. target GitHub issue AC close audit
9. 최초 PR 생성 후 각 PR 이 close 할 issue 를 [`In review`](../../docs/plugin/github-project.md#status) 로 변경
10. 별도 merge gate

`JOURNEY_CONVERGENCE → final mutation owner Cartography sync/no-op → candidate freeze → holistic validator PASS → sealed product acceptance PASS → 실행 기록 게시 → target GitHub issue AC close audit → PR 생성` 순서를 바꾸지 않는다. 최초 PR은 이 순서가 끝난 뒤에만 만든다.

### 커밋 consolidate

step 3의 consolidate 여부는 [`git-spec.md#분할-판정`](../../docs/plugin/git-spec.md#분할-판정)의 세 문장으로 정한다. 메인은 PR로 cut할 범위의 commit마다 `제목 — 1번 문장` 목록을 만들고(build-worker 완료 보고의 분할 근거를 재사용할 수 있다) 세 문장을 모두 만족하는지 판정한다.

- 만족하면 consolidate를 no-op으로 넘기되, 그 목록을 판정 근거로 마감 보고와 PR 본문에 남긴다. 근거 없는 no-op은 금지한다.
- 만족하지 못하면 [`git-spec.md#커밋-재구성-안전-조건`](../../docs/plugin/git-spec.md#커밋-재구성-안전-조건)을 지켜 commit을 재구성한 뒤 candidate를 freeze한다. 재구성 후 tree 해시가 재구성 전과 다르면 중단한다.
- 마감 복구로 새 candidate를 freeze할 때도 추가된 수정 commit을 포함해 다시 판정한다.

### journey

- 수렴 대상 journey 중 build-worker의 `JOURNEY_ENV_PREFLIGHT`가 확실한 환경 미충족을 보고한 것이 있는지 task loop가 진행 뷰에 남긴 판정에서 확인한다. 진행 뷰에 없으면 해당 task의 worker 보고에서 다시 읽고, 그것도 없으면 미충족 보고가 없었던 것으로 본다.
- 미충족 보고가 있으면 작업자의 최신 실행 기록과 현재 허용된 준비 방법을 확인한다. 준비됐거나 자동 준비가 가능하면 수렴을 진행한다. 메인 환경에서 보인다는 이유로 작업자도 접근할 수 있다고 판단하지 않는다. 여전히 준비할 수 없을 때만 수렴을 시작하기 전에 `환경 먼저 준비 / 해당 journey 검수 분리` 중 하나를 사용자에게 1회 확인한다. 구현은 이미 착지해 있으므로 이 확인은 구현을 되돌리지 않는다. 분리를 택하면 그 `journey_id`를 `"$PLUGIN_ROOT/scripts/dcness-helper" journey-deferred record --journey-id <id>`로 현재 run 상태에 기록한다. 대화 맥락에만 두면 세션이 바뀔 때 유실되고, 실행된 적 없는 journey가 덮는 수용 기준이 통과한 것으로 집계된다. 같은 run에서 같은 journey의 환경 처분을 다시 묻지 않는다.
- 이후 판정 입력은 `journey-deferred list`가 돌려주는 저장된 목록이다. 진행 뷰와 worker 프롬프트에 목록을 계속 노출하되, 그 값의 출처는 대화 맥락이 아니라 run 상태다. 조회가 실패하면 빈 목록으로 간주하지 않고 그 자리에서 멈춘다 — 기록 없음과 읽지 못함은 다른 상태다.
- `journey_deferred`가 아닌 자동 journey만 `JOURNEY_CONVERGENCE`를 실행한다. 실행은 `dcness-product-journey run --config <매니페스트>` 러너로 하며, 대본을 직접 실행한 PASS 는 수렴 PASS 로 인정하지 않는다.
- 수렴 build-worker는 task loop와 같은 state로 시작한다. 모든 task가 completed(`action=done`)일 때만 chain이 마지막 task run에 `build-worker JOURNEY_CONVERGENCE` step을 연다. `begin-step`을 먼저 부르거나 `--chain-state`를 빼지 않는다.
- 세션이 바뀌어 마지막 task run이 현재 세션에서 활성이 아니면, 첫 수렴 호출은 마지막 task로 새 run을 연다. 이때 chain은 같은 task의 이전 run(다른 세션 포함)에 기록된 `journey_deferred`를 모두 새 run으로 옮기고 `journey_deferred carried over from <세션/run> ...`을 stderr에 출력한다. 이전 기록을 읽을 수 없으면 run을 만들지 않고 0이 아닌 종료코드로 멈춘다. 기록이 없는 run의 재개는 그대로 진행한다. 메인은 수렴 직후 `journey-deferred list`로 옮겨진 목록이 사용자 처분과 같은지 확인한다.

```bash
PLUGIN_ROOT=""
if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && [ -d "$CLAUDE_PLUGIN_ROOT/scripts" ]; then
  PLUGIN_ROOT="$CLAUDE_PLUGIN_ROOT"
else
  PLUGIN_ROOT="$(ls -d "$HOME/.claude/plugins/cache/dcness/dcness/"* 2>/dev/null | sort -V | tail -1)"
fi
[ -n "$PLUGIN_ROOT" ] || { echo "[dcness] plugin root not found" >&2; exit 1; }
HELPER="$PLUGIN_ROOT/scripts/dcness-helper"

"$PLUGIN_ROOT/scripts/dcness-implementation-chain" build-worker JOURNEY_CONVERGENCE \
  --chain-state .dcness-work/story-run.json \
  --prompt-file <slim-prompt> \
  --issue-num <target-issue> \
  --acceptance-required
```

- 수렴 build-worker가 non-PASS로 끝난 뒤 수렴을 재개할 때는, 같은 명령에 `--rework --resume-provider <직전 수렴 provider>`를 붙여 같은 run에 새 수렴 step을 연다. `journey_deferred`처럼 run에 저장된 마감 상태를 잃으므로 run을 닫고 새로 열지 않는다. 그 run을 이어 쓸 수 없는 세션에서는 chain이 새 run을 만들지 않고 멈춘다.
- 첫 실행 PASS이고 실행 폴더 용량이 정상이면 끝내고, 실패하거나 실행 폴더 안에서 도구 캐시가 확인되면 배관 수정분을 로컬 커밋하고 재실행한다. 판단 기준은 [build-worker 수렴 지침](../../docs/plugin/agents/build-worker/references/journey.md#journey_convergence)이다.
- 시나리오 매니페스트이면 재실행은 `--scenario`로 실패한 시나리오만 한다. 수렴 PASS 전에 이미 통과한 다른 시나리오를 다시 실행할지는 build-worker가 [공통 준비와 검증 동작을 구분해](../../docs/plugin/agents/_shared/rerun-judgment.md#변경이-닿는지-읽는-법) 정하며, 다시 실행하지 않은 시나리오는 근거 실행과 이유를 남긴다. 실패한 전체 실행 안에서 통과한 시나리오도 그 시나리오의 가장 최근 결과이면 근거가 된다. 부분 실행 receipt는 전체 실행 receipt가 아니다.
- story-local production 수정은 해당 story branch에 commit하고 downstream branch를 restack한다.
- 다중 story의 cross-cutting production 수정과 tracked flow/manifest 보정은 QA branch가 소유한다.
- `journey_deferred`는 수렴·sealed journey 실행 비발동이며 종료 조건의 수렴 PASS Must 비대상이다. 해당 issue에 `Closes`를 붙이지 않는다.
- 수렴 반복은 횟수로 멈추지 않는다. build-worker가 [`rerun-judgment.md`](../../docs/plugin/agents/_shared/rerun-judgment.md) 기준으로 매 실행 전에 직전 실행과 무엇이 다른지 답하고, 같은 신호가 반복되면 신호 자체를 먼저 의심하며, 새 정보가 나오지 않거나 누적 비용이 얻는 정보보다 크면 멈춘다. 러너가 출력하는 누적 실행 횟수·시간·직전 신호와의 동일 여부가 그 판단의 재료다.
- 서로 다른 실패가 이전 실패를 고친 뒤 순차 노출되면 진전이다. 이 경우에도 누적 비용은 계속 보고 판단한다.
- build-worker가 멈추면 커밋을 보존하고 [메인이 원인을 판단한다](impl-loop-routing.md#메인의-판단). 허용 범위에서 원인을 해결하면 바로 수렴을 재개한다. 사용자 결정이나 승인이 필요하거나 복구를 중단한 경우에만 시도한 것·관측한 신호·남은 가설·누적 실행 횟수와 시간을 보고하고 `수렴 재개 / production만 착지하고 journey 분리 / run 폐기` 중 사용자 처분을 받는다. production만 착지하면 human verification/follow-up으로 남기고 issue를 닫지 않는다.

### 격리 review

리뷰 지적을 고칠 때는 [수정 중간 단계의 테스트 범위](../../docs/plugin/agents/_shared/rerun-judgment.md#수정-중간-단계의-테스트-범위)에 따라 검사합니다. 구현 작업자에게 맡기기 전에는 [지시할 파일이 작업자의 수정 범위 안인지 대조하고, 밖이면 계획이나 담당을 먼저 바로잡습니다](../../docs/plugin/agents/_shared/rerun-judgment.md#재작업을-맡기기-전에-확인할-수정-범위). 첫 리뷰와 재리뷰 모두 [요청하기 전에 근거를 갖춥니다](../../docs/plugin/agents/_shared/rerun-judgment.md#리뷰를-요청하기-전에-갖출-근거). 재리뷰를 요청할 때는 이번 수정의 판단 맥락으로 검사 범위와 근거, 실행한 명령과 종료 코드를 함께 넘깁니다. 같은 변경분과 검사 조건에서 구현 담당자가 이미 실행한 검사는 그 결과를 넘깁니다. 완료 조건을 완화하거나 예외를 더해야 지적이 풀리면 [고치기 전에 사용자에게 확인합니다](../../docs/plugin/agents/_shared/rerun-judgment.md#완료-조건을-바꿔야-지적이-풀릴-때).

설정된 chain이 아니라 terminal receipt의 실제 구현 성공 provider의 반대 진영을 기본 review provider로 resolve한다. Codex 구현이면 Claude review, Claude 구현이면 Codex review다. Codex reviewer가 불가하면 Claude로 폴백하고 이유를 기록한다. validator는 read-only다. headless validator 출력에 `UNTRACKED_REMAINING`·`UNTRACKED_REMOVED` 목록이 있으면 결과를 쓰기 전에 파일마다 판단한다. 검증 명령이 만든 빌드 도구 산출물이면 경로·근거·`.gitignore` 보강 권고를 보고하고 진행하며, 그 밖의 파일은 사용자에게 넘긴다(기준: [`loop-procedure.md`](../../docs/plugin/loop-procedure.md) 의 "headless validator 의 작업 공간 검사" 단락). MUST FIX가 있으면 실제 구현 provider와 동일한 build-worker가 root-cause 수정하고 그 수정이 닿는 gate를 재실행한다. 수정 build-worker는 task loop와 같은 state로, mode 없이 `--rework`로 시작한다. chain은 모든 task가 completed(`action=done`)일 때만 마지막 task run에 새 build-worker step을 열고, 그 step의 쓰기 범위는 chain task 전체 `### 수정 허용` 합집합이다. 마감 run에는 candidate·`acceptance_required`·`journey_deferred` 같은 마감 상태가 있으므로 `end-run`으로 닫고 새 run을 열지 않는다. 마지막 task run은 chain 출력의 `DCNESS_RUN_ID=<rid>`를 앞에 붙여 지정한다. 지정하지 않으면 chain은 run을 추측하지 않고 새 run도 만들지 않으며 열린 run 후보를 보여 주고 멈춘다. 같은 run의 validator·acceptance step, `journey-deferred`, `end-run`에도 같은 값을 붙인다. validator wrapper 출력 끝에 `NOT RECORDED`가 있으면 결과가 run에 기록되지 않아 마감 근거가 아니므로 같은 값을 붙여 다시 실행한다. `begin-step`을 먼저 부르거나 `--chain-state`를 빼지 않는다.

```bash
"$PLUGIN_ROOT/scripts/dcness-implementation-chain" build-worker \
  --chain-state .dcness-work/story-run.json \
  --prompt-file <validator-finding-prompt> \
  --rework --resume-provider <직전 구현 terminal receipt의 실제 provider>
```

`<직전 구현 terminal receipt의 실제 provider>`는 설정된 chain이 아니라 마지막 build-worker `step_completed` receipt의 provider다. 재리뷰를 계속할지는 [마감 복구와 증거 invalidation](#마감-복구와-증거-invalidation)의 수렴 판단으로 정한다. build-worker rework가 코드나 harness를 바꾸면 필요한 earlier evidence부터 다시 수집한다.

`impl-validator`의 첫 라운드는 base부터 final stack tip까지를 한 번에 보는 반대 진영 전체 holistic reviewer다. task/commit 목록은 추적 근거이지 fixed task/commit fan-out 계획이 아니다. task별·commit별 child reviewer를 자동 생성하지 않고, 실제 unresolved high-risk 또는 넓은 context가 발견된 경우에만 같은 reviewer가 selective extra investigation을 수행한다.

`FAIL → root-cause 수정 → 재리뷰`는 직전 receipt와 candidate delta를 1급 입력으로 쓰는 delta mode다. validator는 직전 finding의 최종 tip 해소 여부와 rework delta가 만든 신규 위험을 우선 판정하고, 변경 영향이 넓거나 receipt/candidate 연결을 신뢰할 수 없으면 스스로 전체 재독으로 승격한다. 호출자는 좁힌 범위를 처방하거나 전체 재독을 막지 않는다. 재리뷰는 횟수 한도가 아니라 수렴 판단으로 이어가며, provider 선택·첫 라운드 범위·제품 acceptance 순서는 바꾸지 않는다.

리뷰어가 이번 PR 이 만들지 않은 기존 문서·코드 불일치(예: 이번 변경 전부터 실제 경로와 다른 `docs/architecture.md` 항목)를 범위 밖으로 보고하면, 이번 PR 의 머지를 막지 않는다. 대신 메인이 사용자에게 묻지 않고 `/to-issue` 로 수정 이슈를 등록하고 링크를 최종 보고에 남긴다. 보안·권한·개인정보처럼 공개되면 위험한 내용은 등록 전에 사용자에게 확인한다.

Epic close의 dead code, stale registration, duplicate/example/scaffold, suppression/deprecation, convention drift와 replacement 잔존 감사도 이 holistic invocation의 `CODEBASE_SANITY` 렌즈에 합친다. 별도 Sanity reviewer를 선행 호출하지 않는다. 메인은 `CODEBASE_SANITY`에서 확인할 모듈과 의존 범위를 정하고 해당 범위의 검사 결과를 리뷰 전에 확보한다. code revision/tree identity와 같은-tree lint/build/test/typecheck/coverage terminal evidence를 소비하고, coverage 도구가 없으면 `UNKNOWN`으로 기록한다.

## Cartography freshness

일반 문서의 오탈자처럼 변경분만으로 제품 동작과 설계에 영향이 없다고 확신할 수 있으면 구조도 위치를 찾거나 대조 결과를 따로 기록하지 않습니다. 제품 동작, 진입점, 상태 관리 책임, 의존성, 공개 API, 설계 계약이 달라지거나 영향이 불분명하면 구조도와 대조합니다. 동작만 바뀌고 구조가 그대로여도 구조도에서 그 동작을 설명하는 문장을 찾아 끝까지 읽고 구현과 비교합니다. 그 동작을 설명하는 문장이 없으면 확인한 항목과 설명이 없다는 사실만 남기고 새 설명을 더하지 않습니다. 최종 변경분을 기준으로 판단하며, 대조가 필요할 때만 다음 절차를 적용합니다.

`JOURNEY_CONVERGENCE`가 끝난 뒤 final mutation owner인 메인 오케스트레이터가 build-worker Cartography impact와 affected Root Cartography를 merge candidate 및 관련 epic/decision과 대조한다. 이 단계는 별도 agent 호출이 아니라 마감 mutation을 소유한 메인의 bounded sync다.

- 영향 없음/일치: 확인한 설명의 위치와 그 설명이 구현과 일치하는 근거를 남기고 계속한다. 구조가 바뀌지 않았다는 말만으로는 근거가 되지 않는다.
- system boundary가 유지되는 capability 상태 drift 또는 route/state/as-built edge나 동작 설명 stale: final mutation owner가 affected Root 좌표만 한 번 갱신하고 tracked 문서면 같은 branch에 commit한다.
- system boundary/global decision 변경: `/design --revise` 또는 system checkpoint로 보낸다.

`planned/stub → landed`는 실제 코드 경로와 제품 동작·검증 증거가 모두 있을 때만 반영한다.
구조도나 결정 문서를 고쳤으면 새로 쓴 조건도 구현 코드와 대조한 뒤 candidate를 freeze합니다. 리뷰 지적으로 문서를 고쳤을 때도 재리뷰를 요청하기 전에 똑같이 대조합니다.
durable impact handoff만으로 freshness가 해소되지는 않는다. 대조가 필요한 경우 canonical Root sync/no-op 확인 뒤에만 candidate를 freeze한다.
local-only/ignored Root는 code PR에 강제 포함하지 않고 canonical local Root에서 갱신한다.

## 마감 검사와 push

마감 검사에는 프로젝트 전체 test·lint·build 가 포함됩니다. build-worker 와 작업별 검사는 이 검사를 대신하지 않습니다. 리뷰 판정에 전체 검사 결과가 필요하면 리뷰 전에 아래 절차로 실행해 검증자에게 넘깁니다. impl-validator가 PASS한 뒤 최종 커밋에서 재사용할 수 있는 전체 검사 성공 기록이 없으면 제품 검수 전에 이 절차로 한 번 실행합니다.

최종 커밋을 확정한 뒤 필수 검사와 `.dcness/lint-build-test.sh`의 명령, 옵션, 대상 모듈과 범위를 비교합니다. 스크립트가 없으면 기존 필수 검사를 모두 실행합니다. 스크립트에 없는 검사와 범위가 다른 검사도 별도로 실행합니다.

- 검증자가 push 전에 결과를 읽어야 하면 프로젝트 루트에서 `python3 "$PLUGIN_ROOT/harness/local_checks.py" finish`를 실행합니다. 실패하면 마감을 중단합니다. 성공하면 해당 명령과 결과를 검증자에게 전달합니다.
  - 마감 담당자가 프로젝트 소스와 설정, Gradle 사용자 설정(`GRADLE_USER_HOME` 또는 기본 `~/.gradle`)만으로 검사하는지 확인합니다. 이 조건을 충족하고 `.gradle`, `build`, `app/build`와 하네스 기록이 출력 전용일 때만 명령 끝에 `--project-inputs`를 붙여 성공 기록을 남깁니다.
  - Gradle 사용자 설정 경로를 별도로 지정하거나 저장소 밖의 스크립트를 불러오는 경우, 출력 디렉터리에서 설정을 읽는 경우, 입력을 확정할 수 없는 경우에는 옵션 없이 실행합니다. 훅이 다시 검사합니다.
- 결과가 push 전에 필요하지 않은 중복 검사는 pre-push 훅에서 한 번 실행합니다. 훅이 설치되지 않았으면 마감 때 직접 실행합니다. `docs/` 아래 문서만 바뀌어 훅이 검사를 건너뛰었으면 통과가 아니라 건너뛴 것으로 보고합니다.
- 훅은 같은 커밋, 작업 파일, 설정, 명령과 환경에서 성공한 기록을 한 번만 사용합니다. 동일한 조건인지 확인할 수 없으면 다시 실행합니다. CI와 검토한 커밋의 일치 확인은 그대로 수행합니다.

## fail-fast validation sequence와 product acceptance

테스트 가능한 변경은 작업별 구현 전 실패와 구현 후 통과 기록을 `impl-validator`에 전달한다.

Cartography sync와 commit이 끝난 clean tracked tree에서 HEAD와 `HEAD^{tree}`를 candidate identity로 고정한다. 이 고정은 현재 run이 `--acceptance-required`로 열려 있을 때만 일어나므로, 리뷰·검수 step을 열기 전에 그 표시가 있는지 확인한다. 표시가 없으면 `begin-step`이 경고를 내고 candidate를 마감 candidate로 고정하지 않는다. **표시 없는 run은 종료 게이트의 마감 진단 대상이 아니므로 이 경고가 유일한 신호다** — 무시하고 진행하면 마감 판정이 candidate 대조 없이 지나간다. 경고를 보면 그 자리에서 `begin-run` 또는 `next-task`를 `--acceptance-required`로 다시 열고 리뷰·검수 step을 연다. 먼저 mode 없는 `impl-validator` step을 열고 holistic review를 완료한다. validator가 terminal `PASS`가 아니면 product-acceptance를 시작하지 않고 finding을 same implementation owner에게 돌린다. PASS일 때만 같은 HEAD/tree에서 `product-acceptance:{STORY_ACCEPTANCE|EPIC_ACCEPTANCE}` step을 열어 sealed Journey를 실행한다. 두 Agent는 한 세션에서 동시에 호출하지 않는다. 값싼 read-only review를 비싼 device/Journey 검수보다 앞세워 초회 FAIL 때 acceptance 실행과 token을 버리지 않는 fail-fast 계약이다.

implementation chain 이 연 run 에서 foreground `impl-validator`·`product-acceptance` 를 쓸 때는 메인이 `DCNESS_RUN_ID=<rid> begin-step <agent> [mode]` 로 step 을 연 다음 Agent 를 호출한다. 결과 원문은 훅이 기록하므로 메인이 옮겨 적지 않는다. ledger 에 완료 기록이 없을 때만 원문을 고치지 않고 파일로 저장해 `end-step --prose-file` 로 기록한다. 기록하지 않은 결과는 마감 근거가 아니다. 기준은 [`loop-procedure.md`](../../docs/plugin/loop-procedure.md)의 "표준 1 step 시퀀스" 절이다.

story/epic 마감마다 read-only `product-acceptance`를 수행한다. worker 시작 때 AC snapshot에 더한 화면 조건은 이슈와 `stories.md`에 아직 없으므로 검수 prompt에 직접 넣는다. 마감 중 재작업 prompt에도 넣는다. product-acceptance는 외부 상태 변경(`gh` issue/PR mutation, push, merge)을 하지 않는다. UI면 확정 목업 경로, 구현 화면 스크린샷, 화면 증거, 검수 시드의 입력 형태를 포함해 화면 증거 부재, 목업 불일치, 디자인 기준 불일치를 판정한다. `docs/design.md` 가 있으면 확정 목업 유무와 상관없이 경로를 함께 넘긴다. 확정 목업이 있으면 목업 상태 프레임마다 대응 화면 증거를 넣고, product-acceptance가 요소별 시각 속성 일치/불일치 목록을 남겼는지 확인한다. 그 목록 없이 받은 PASS는 UI evidence 누락과 같다. 메인이 실기기·화면 확인을 직접 하거나 사람 확인 항목을 안내할 때도 화면을 바꾼 story에 확정 목업이 있으면, 사용자가 요청하지 않아도 목업을 열어 화면과 대조하고 사람 확인 안내에 목업 대조 항목을 넣는다. 기능 AC만 확인하고 마감하지 않는다. 자동 journey는 product-acceptance가 직전 통과 receipt 이후의 변경분을 읽고 final tip에서 다시 실행할 journey·시나리오를 스스로 고른다. 메인은 다시 실행할 범위를 지정할 수 있다. product-acceptance는 지정된 범위가 변경분과 맞지 않으면 넓히고, 메인은 넓히는 것을 막지 않는다. 다시 실행하지 않은 대상은 이유와 근거로 삼은 통과 실행이 보고에 있어야 한다. 모든 대상 AC가 이번 실행 PASS 또는 근거 있는 승계 PASS로 덮이면 Story 검수 PASS로 판정할 수 있고, 다시 볼 판정 항목도 product-acceptance가 변경의 성격을 읽고 고른다. mock-only, app-not-started, assertion 미평가, UI evidence 누락은 PASS가 아니다.

impl-validator는 계획 대비 구현 정합과 merge candidate diff 위험을 맡는다. 여러 PR이 합쳐진 story 동작과 여러 story가 합쳐진 epic 동작의 사용자 관찰 가능 동작은 마감 product-acceptance가 맡는다.

product-acceptance는 candidate identity가 일치하는 lint/build/unit-test terminal evidence를 소비하고 정상 경로에서 동일 full unit suite를 다시 실행하지 않는다. `JOURNEY_CONVERGENCE` receipt는 직전 통과 기록으로 product-acceptance에 넘긴다. product-acceptance는 그 기록을 그대로 최종 판정으로 삼지 않고, 그 실행의 커밋과 final tip 사이의 변경분이 journey에 닿는지 읽은 뒤 다시 실행할지 정한다.

auto-fixable gap은 PRD/Story AC 미충족, 검수 증거 부족, smoke 실패, mock-only green/동작 증거 부족, 화면 증거 부재, 구현으로 닫히는 목업 불일치·디자인 기준 불일치, 사용자 동선 부적합/내부 계약 노출이다. 설계 결함도 [메인의 판단](impl-loop-routing.md#메인의-판단)에 따른다. 범위 재정의, 사용자/UX 선택, 보안·권한·데이터 위험은 사용자에게 넘긴다.

## 대표 사용자 흐름과 Epic 결과 요약

[Epic 마지막 Story 판정](#epic-마지막-story-판정)이 이번 마감을 Epic 마감으로 정했을 때만 수행한다. 앞 Story를 닫는 마감에는 발동하지 않는다. 아직 실행 가능한 Epic이 없는 프로젝트에서는 선정 대상이 없는 것이 정상이며, 이 절차를 억지로 열지 않는다.

### 대표 흐름 선정

Epic 목표, Epic 완료 기준, 각 Story AC, 최신 제품 결정을 읽고 그 Epic의 사용자 가치를 가장 많이 통과하는 흐름 **1개**를 고른다. 가장 나중에 붙은 Story나 가장 최근에 만진 코드가 기준이 아니라, 앞선 Story들이 만든 상태를 한 번에 지나가는 흐름이 기준이다.

- 서로 독립된 핵심 약속이 있어 한 흐름으로 대표할 수 없을 때만 **최대 2개**까지 제안하고, 왜 하나로 묶이지 않는지 함께 적는다. 3개 이상으로 늘리지 않는다.
- 특정 Story 번호를 대표로 못박지 않는다. 대표는 Epic마다 다시 고른다.
- 대표로 고르지 않은 Story의 AC는 대표 흐름이 대신 닫지 않는다. 그 AC들은 기존 Story AC 증거로 계속 판정한다.

### 실행 전 안내와 승인

실행 전에 사용자에게 다음 세 가지를 자연어로 알린다. 실기기를 조작하지 않고 테스트 전용 환경(에뮬레이터·시뮬레이터, 테스트 저장소를 쓰는 CLI·API 등)과 테스트 전용 계정·데이터만 쓰는 것이 확인된 실행은 승인을 기다리지 않고 진행한다. 실기기를 조작하거나, 실데이터(실제 사용자 계정·운영 데이터·실기기에 남은 기존 데이터)를 만들거나 바꾸거나 지우는 실행, 또는 테스트 전용인지 확인되지 않은 실행은 1회 승인받는다.

- 무엇을 실행하는가 — 사용자가 앱에서 하는 동작으로 서술한다.
- 무엇을 성공으로 보는가 — 화면이 어떻게 바뀌면 통과인지 서술한다.
- 어떤 테스트 데이터를 정리하는가 — 실행이 남기는 데이터와 정리 범위를 서술한다.

매니페스트 형태, 내부 helper 명령, 내부 지표 이름을 안내·승인 화면에 노출하지 않는다. 사용자가 그 형태를 직접 조립해야 진행되는 상태면 안내·승인 단계가 아니라 제품 gap이다. 안내(승인이 필요한 실행이면 승인) 뒤에 build-worker가 해당 매니페스트에 [`product-journey.md`의 `epic_scope`](../../docs/plugin/product-journey.md#epic_scope)를 materialize하고, 이후 실행은 기존 `JOURNEY_CONVERGENCE`와 sealed product acceptance 경로를 그대로 탄다. 대표 흐름의 매니페스트·대본은 수렴 호출이 쓸 수 있는 범위(chain task 전체 `### 수정 허용` 합집합) 안의 기존 매니페스트나 경로에 둔다. 범위 밖에 새 파일이 필요하면 boundary guard가 막으므로, build-worker 호출 전에 사용자에게 알리고 설계의 `### 수정 허용`을 보강한다. UI 대표 흐름은 실제 앱 경계에서 실행하며 단계별 화면 상태·screenshot·log를 기존 UI 증거 계약대로 남긴다.

### 결과 요약 보고

sealed product acceptance가 끝나면 원시 집계 대신 Epic 결과 요약을 자동으로 보고한다.

```bash
"$PLUGIN_ROOT/scripts/dcness-product-journey" epic-summary \
  --project-root "$PROJECT_ROOT" \
  --epic <epic-id>
```

요약이 돌려주는 대표 흐름 결과·확인한 완료 기준·Epic 종료 가능 여부에, 이번 마감에서 모은 전체 Story AC 증거 상태, 회귀 결과, 남은 사람 확인, 남은 gap을 같은 제품 언어로 덧붙여 한 번에 보고한다. 사용자가 내부 명령을 직접 실행하거나 내부 지표를 해석해야 하는 상태로 넘기지 않는다.

Epic 종료 가능이 아니면 close를 보류하고, 막은 이유마다 어느 Story의 어느 AC가 남았는지와 다음 구현 경로를 함께 제시한다. 남은 문제는 [마감 복구 절차](#마감-복구와-증거-invalidation)에 따라 처리한다. 실제 제품 확인 FAIL이나 미해소 product-acceptance gap이 남은 Epic은 close candidate가 아니다.

## 마감 복구와 증거 invalidation

- code/harness finding은 same implementation owner가 root-cause 수정한다. tracked tree가 바뀌면 이전 validation sequence의 terminal 판정은 새 candidate의 판정이 아니다. 새 candidate를 freeze하고 validator부터 순서대로 다시 호출한다 — 이 순서는 종료 게이트가 강제한다. 다만 각 단계가 실제로 무엇을 다시 실행·검토할지는 변경분을 읽고 정한다. 메인은 수정 중에는 변경이 닿는 lint/build/test와 Cartography sync만 다시 모은다. validator가 PASS 한 새 candidate에서 재사용할 수 있는 전체 검사 성공 기록이 없으면 product-acceptance 전에 [마감 검사와 push](#마감-검사와-push) 절차로 전체 검사를 1회 실행한다. 이전 candidate의 성공 기록은 새 candidate의 근거가 아니다. validator는 delta mode로 다시 검토하고, product-acceptance는 직전 통과 receipt 이후의 변경분으로 다시 실행할 journey를 고른다. 문서만 바뀐 변경처럼 실행 경로에 닿지 않는 변경은 journey를 다시 실행할 이유가 아니다. 변경분을 계산할 수 없거나 영향이 넓으면 전체를 다시 한다.
- device/external transient가 발생했지만 tracked HEAD/tree가 그대로면 validator PASS를 유지하고 acceptance만 재실행한다.
- validator provider/tool transient에서 tracked HEAD/tree가 그대로면 acceptance PASS를 유지하고 validator만 재실행한다.
- validator PASS 뒤 tracked tree가 바뀌거나 두 receipt의 candidate identity가 다르면 acceptance 결과와 close를 거부한다.

재리뷰와 재검수는 횟수로 멈추지 않는다. `impl-validator FAIL → root-cause 수정 → 재리뷰`와 `product-acceptance auto-fixable gap → rework → 재검수`를 다시 돌리기 전에 메인은 [`rerun-judgment.md`](../../docs/plugin/agents/_shared/rerun-judgment.md#검증-지적이-반복될-때) 기준으로 수렴 여부를 읽고, 멈추면 [멈출 때의 보고](../../docs/plugin/agents/_shared/rerun-judgment.md#멈출-때의-보고)대로 알린다. 검수 gap을 구현 작업자에게 맡길 때도 [수정 범위](../../docs/plugin/agents/_shared/rerun-judgment.md#재작업을-맡기기-전에-확인할-수정-범위)를 먼저 대조한다. 재검수 지시에 판정 항목(이전에 대조하지 않은 화면의 목업 대조 등)을 추가해야 하면 그 항목과 이유만 명시하고, 증거를 얻는 방법은 product-acceptance 가 [판정 항목 선택 기준](../../docs/plugin/agents/_shared/rerun-judgment.md#다시-볼-판정-항목을-고른다)으로 정하게 둔다.

설계·AC 충돌이나 `ESCALATE`도 [메인이 근거를 대조해 판단한다](impl-loop-routing.md#메인의-판단). 마감 PR 밖의 별도 작업으로 넘기는 gap 은 [`acceptance-routing.md` Gap 처리](../acceptance/acceptance-routing.md#gap-처리)의 등록 규칙(묻지 않고 `/to-issue` 등록, 공개 위험 gap 예외, 사용자 거부 시 보고만)을 따른다.

## 완료 기준 실행 기록 게시

Epic·Story 완료 기준이 "실행 로그나 화면 캡처가 story 이슈 또는 PR 에 남아 있다"처럼 GitHub 에 남은 증거를 요구하면, AC close audit 전에 메인이 그 기록을 해당 story 이슈에 댓글로 남긴다. 그 AC 는 게시된 댓글을 증거로 audit 에서 판정한다. product-acceptance 는 외부 상태를 바꾸지 않으므로 이 게시는 메인이 맡는다.

- 기록 내용: AC별 판정, journey 실행 번호(run id), 실행 커밋, 종료코드, receipt·화면 캡처·로그의 로컬 경로. product-acceptance 보고와 `dcness-product-journey` receipt 에서 옮긴다.
- 게시 명령: `gh issue comment <story-issue> --body-file <record.md>`. 텍스트 기록만 CLI 로 올린다. 화면 캡처 이미지 첨부는 사용자에게 업로드를 요청하고 human verification 잔여로 보고한다.
- PR 본문의 검증 항목에는 같은 기록의 요약과 이슈 댓글 링크를 적는다.
- 원본 증거 파일(`.dcness-work/product-journey/`)은 git 이 추적하지 않는다. `pr-finalize.sh` 는 merge 뒤 feature worktree 를 지우기 전에 이 폴더를 default branch worktree(없으면 원래 저장소)의 같은 경로로 복사한다. 호출한 현재 worktree 는 지우지 않고 남기며, 정리 방법은 [머지 후 작업 폴더 정리](../../docs/plugin/loop-procedure.md#머지-후-작업-폴더-정리)를 따른다. 같은 경로에 내용이 다른 파일이 이미 있으면 덮어쓰지 않고 feature worktree 를 남긴 채 이유를 출력한다.

## target GitHub issue AC close audit

진입 때 보관한 snapshot을 구현·명령·validator·acceptance 증거와 대조한다. 자동 판정 가능한 typed 항목만 충족 증거가 있을 때 체크한다. worker 시작 때 snapshot에 더한 화면 조건도 이슈의 완료 조건에 typed AC로 적는다. 증거가 없는 항목, 남은 사람 확인 항목, `human_verification` journey, build-worker·product-acceptance가 실행하지 못한 확인은 [에이전트 검증과 사용자 결정 구분](../../docs/plugin/issue-lifecycle.md#에이전트-검증과-사용자-결정-구분) 순서로 메인이 다시 본다. 관찰할 동작과 통과 조건이 있는 항목은 `human verification 대기`를 보고하기 전에 메인이 직접 확인한다. 화면 항목은 브라우저나 에뮬레이터를 띄워 확인한다. 프로젝트 의존성에 도구가 없으면 PATH와 전역 설치 패키지에서도 찾아 쓰며, 확인을 제안만 하고 멈추지 않는다. 확인한 사람 확인 안내 항목의 문구는 issue body 에서 고치지 않고 증거를 마감 보고에 남긴다. issue body write는 close 경계에서 issue별 한 번만 수행한다. Epic 마감이면 Epic issue도 대상이다. Epic 완료 기준을 체크한 본문으로 갱신하고 Epic 결과 요약을 Epic issue에 댓글로 남긴다. `Closes #epic`은 QA PR이 있으면 QA PR에만, 없으면 마지막 story PR에만 넣는다.

```bash
node "$PLUGIN_ROOT/scripts/check_issue_body.mjs" \
  --body-file <issue-body.md> \
  --acceptance-only \
  --require-complete
```

미충족·미체크 typed AC, 다시 본 확인의 실패, acceptance FAIL, Cartography freshness 미해소가 있으면 최초 PR이나 merge를 금지한다. 다시 본 뒤에도 사용자가 결정할 항목은 체크하지 않고 `human verification 대기`로 보고한다. 검증이 실패하거나 실행되지 않으면 [메인이 원인을 판단해 복구하고 다시 확인한다](impl-loop-routing.md#메인의-판단). 그래도 실행할 수 없으면 시도한 방법과 필요한 권한·환경을 보고하고 merge 전에 멈춘다.

## PR stack과 merge

- commit 경계에서 [`git-spec.md`](../../docs/plugin/git-spec.md)를 읽고 의미 단위를 맞춘다. hook을 우회하지 않는다.
- `action=story-pr`마다 `seal-story`로 봉인한 story branch/base를 그대로 사용한다. 봉인 기록은 state의 `sealed_stories`에 있고, `action=done`의 `pr_base`에도 직전 story branch 이름이 실린다.
- 단일 story는 PR 1개다. 다중 story는 story PR stack과 실제 tracked cross-cutting fix가 있을 때만 QA PR을 만든다.
- PR body에는 story별 `Closes`, 필요한 epic close trailer, 검증, 배포 경로를 기록한다.
- 사람 확인이 남으면 최초 PR 생성 뒤 `human verification 대기`로 멈추고 별도 merge gate로 보존한다. 이 대기는 blocked가 아니다.
- 사용자가 유일한 merge gate다. 자동 merge 금지다.
- 승인 뒤 story 순서대로 base를 main으로 리타겟하고 최신 main 위로 rebase한다. tree가 바뀌면 review/acceptance/AC audit을 다시 수행한다.
- 각 PR의 review·acceptance·AC audit과 사용자 승인 후에만 `DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid> "$PLUGIN_ROOT/scripts/pr-finalize.sh" <PR 번호>`를 Bash `run_in_background: true`로 실행한다. 완료 알림에서 머지 결과를 확인한다.

## 종료

처리 N/N, task commit, story/QA PR URL, final tip, review round, acceptance, 구조도 대조가 필요한 경우의 Cartography freshness, target issue AC close audit, human verification 잔여를 보고한다. commit·state mark·필수 review/acceptance/audit 중 하나라도 없으면 clean으로 보고하지 않는다.

PR/merge handoff 전에는 story worktree를 유지한다. 종료 시점에만 [`loop-procedure.md` worktree 분기](../../docs/plugin/loop-procedure.md#worktree-분기-action-루프-한정)를 읽고, 커밋 흡수와 clean 상태가 모두 증명된 worktree만 `ExitWorktree(action="remove")`하며 dirty/unmerged worktree는 `ExitWorktree(action="keep")`한다.

완료 뒤 별도 자율 작업으로 이어갈 때만 `dcness-helper post-task-begin --reason <사유>`를 호출해 task ROI와 분리한다. 이 #472 marker는 worker 시작 preflight가 아니다.
