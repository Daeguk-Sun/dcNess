# `/impl` GREEN 이후 마감

이 문서는 관련 lint/build/test/typecheck/compile이 GREEN이 된 뒤에만 읽는다. 구현 착수 전에 읽는 preflight가 아니다.

## 완료 증거

- 테스트 가능한 변경은 구현 전 실패와 구현 후 통과 기록을 impl-validator에 전달한다. docs-only·단순 설정은 TDD skip 사유를 남긴다.
- 핵심 AC는 성격에 맞는 compile, 통합테스트, API/CLI smoke, 실제 앱 진입점 또는 UI 증거로 확인한다. mock-only green만으로 닫지 않는다.
- 변경 파일이 scope와 hard boundary 안인지 확인한다.
- 일반 문서의 오탈자처럼 변경분만으로 제품 동작과 설계에 영향이 없다고 확신할 수 있으면 구조도 위치를 찾거나 대조 결과를 따로 기록하지 않습니다. 제품 동작, 진입점, 상태 관리 책임, 의존성, 공개 API, 설계 계약이 달라지거나 영향이 불분명하면 구조도와 대조합니다. 동작만 바뀌고 구조가 그대로여도 구조도에서 그 동작을 설명하는 문장을 찾아 끝까지 읽고 구현과 비교합니다. 그 동작을 설명하는 문장이 없으면 확인한 항목과 설명이 없다는 사실만 남기고 새 설명을 더하지 않습니다. 대조할 때는 runtime entrypoint, capability/state owner, dependency edge, public surface, 상태 before/after, 관련 epic/decision 변화 여부를 Cartography impact 자유 prose로 정리한다. 대조한 결과 변경이 필요 없으면 확인한 설명의 위치와 그 설명이 구현과 일치하는 근거를 남깁니다. 구조가 바뀌지 않았다는 말만으로는 근거가 되지 않습니다.
- 대상 GitHub issue가 있으면 진입 때 보관한 typed AC snapshot을 구현·명령·agent-read 증거와 대응시킨다.
- `(JOURNEY)` 검증이 있으면 REQ 에 적힌 매니페스트를 그대로 전부 실행하지 않는다. [공통 준비 단계가 바뀌면 진입 조건별로 대표 경로에서 확인하고](../../docs/plugin/agents/_shared/rerun-judgment.md#변경이-닿는지-읽는-법) 결과가 달라질 수 있는 시나리오를 골라 `--scenario` 로 실행하고, 닿지 않아 실행하지 않은 시나리오는 이유를 남긴다. 영향이 넓거나 판단할 수 없으면 전체로 올린다.

## Cartography freshness와 candidate freeze

구조도 대조가 필요하면 GREEN 뒤 final mutation owner인 메인 오케스트레이터가 merge candidate diff, Cartography impact, affected Root Cartography, 관련 epic/decision을 먼저 대조한다.

- 영향 없음 또는 Root와 일치: no-op을 기록한다.
- system boundary는 유지되지만 route/state/as-built edge나 동작 설명이 stale: final mutation owner가 affected Root만 한 번 bounded sync한다. tracked 문서면 같은 branch에 commit한다.
- system boundary/global decision 변경: route-only patch로 흡수하지 않고 `/design --revise` 또는 system checkpoint를 사용자에게 제시한다.

`planned/stub → landed`는 실제 코드 경로와 제품 동작·검증 증거가 모두 있을 때만 반영한다.
읽기 전용 validator와 headless build worker는 Cartography 문서를 직접 수정하지 않는다. 별도 module-architect 회귀 없이 final mutation owner가 정상 마감 sync를 소유한다. local-only/ignored Root는 code PR에 강제 포함하지 않되 canonical local Root를 갱신한다. durable impact handoff만으로 freshness가 해소되지는 않는다.

구조도나 결정 문서를 고쳤으면 새로 쓴 조건도 구현 코드와 대조한 뒤 candidate를 freeze합니다. 리뷰 지적으로 문서를 고쳤을 때도 재리뷰를 요청하기 전에 똑같이 대조합니다.

필요한 Cartography sync/no-op과 의미 단위 commit이 끝나고 tracked tree가 clean할 때 HEAD와 `HEAD^{tree}`를 candidate identity로 freeze한다.

## 마감 검사와 push

마감 검사에는 프로젝트 전체 test·lint·build 가 포함됩니다. build-worker 와 작업별 검사는 이 검사를 대신하지 않습니다. 리뷰 판정에 전체 검사 결과가 필요하면 리뷰 전에 아래 절차로 실행해 검증자에게 넘깁니다. impl-validator가 PASS한 뒤 최종 커밋에서 재사용할 수 있는 전체 검사 성공 기록이 없으면 아래 절차에 따라 마감 또는 push 때 한 번 실행합니다.

최종 커밋을 확정한 뒤 필수 검사와 `.dcness/lint-build-test.sh`의 명령, 옵션, 대상 모듈과 범위를 비교합니다. 스크립트가 없으면 기존 필수 검사를 모두 실행합니다. 스크립트에 없는 검사와 범위가 다른 검사도 별도로 실행합니다.

- 검증자가 push 전에 결과를 읽어야 하면 프로젝트 루트에서 `python3 "$PLUGIN_ROOT/harness/local_checks.py" finish`를 실행합니다. 실패하면 마감을 중단합니다. 성공하면 해당 명령과 결과를 검증자에게 전달합니다.
  - 마감 담당자가 프로젝트 소스와 설정, Gradle 사용자 설정(`GRADLE_USER_HOME` 또는 기본 `~/.gradle`)만으로 검사하는지 확인합니다. 이 조건을 충족하고 `.gradle`, `build`, `app/build`와 하네스 기록이 출력 전용일 때만 명령 끝에 `--project-inputs`를 붙여 성공 기록을 남깁니다.
  - Gradle 사용자 설정 경로를 별도로 지정하거나 저장소 밖의 스크립트를 불러오는 경우, 출력 디렉터리에서 설정을 읽는 경우, 입력을 확정할 수 없는 경우에는 옵션 없이 실행합니다. 훅이 다시 검사합니다.
- 결과가 push 전에 필요하지 않은 중복 검사는 pre-push 훅에서 한 번 실행합니다. 훅이 설치되지 않았으면 마감 때 직접 실행합니다. `docs/` 아래 문서만 바뀌어 훅이 검사를 건너뛰었으면 통과가 아니라 건너뛴 것으로 보고합니다.
- 훅은 같은 커밋, 작업 파일, 설정, 명령과 환경에서 성공한 기록을 한 번만 사용합니다. 동일한 조건인지 확인할 수 없으면 다시 실행합니다. CI와 검토한 커밋의 일치 확인은 그대로 수행합니다.

## 격리 holistic `impl-validator`

리뷰 지적을 고칠 때는 [수정 중간 단계의 테스트 범위](../../docs/plugin/agents/_shared/rerun-judgment.md#수정-중간-단계의-테스트-범위)에 따라 검사합니다. 구현 작업자에게 맡기기 전에는 [지시할 파일이 작업자의 수정 범위 안인지 대조하고, 밖이면 계획이나 담당을 먼저 바로잡습니다](../../docs/plugin/agents/_shared/rerun-judgment.md#재작업을-맡기기-전에-확인할-수정-범위). 첫 리뷰와 재리뷰 모두 [요청하기 전에 근거를 갖춥니다](../../docs/plugin/agents/_shared/rerun-judgment.md#리뷰를-요청하기-전에-갖출-근거). 재리뷰를 요청할 때는 이번 수정의 판단 맥락으로 검사 범위와 근거, 실행한 명령과 종료 코드를 함께 넘깁니다. 같은 변경분과 검사 조건에서 구현 담당자가 이미 실행한 검사는 그 결과를 넘깁니다. 완료 조건을 완화하거나 예외를 더해야 지적이 풀리면 [고치기 전에 사용자에게 확인합니다](../../docs/plugin/agents/_shared/rerun-judgment.md#완료-조건을-바꿔야-지적이-풀릴-때).

1. 검토 대상이 commit이면 commit id와 변경 파일 목록을 전달한다. uncommitted diff일 때만 diff 파일을 사용한다.
2. [`agent-prompt-slots.md`](../../docs/plugin/templates/agent-prompt-slots.md)를 이 호출 직전에 읽는다.
3. prompt에는 target/읽을 진본, review 대상, 진본에 없는 현재 finding을 넣는다. 착수 때 더한 화면 조건은 이슈가 없는 작업이어도 리뷰와 재작업 prompt에 모두 넣는다. 대조가 필요하면 Cartography impact, affected Root 좌표, 관련 epic/decision도 전달한다. 구현 방법을 처방하거나 과거 대화 전체를 넣지 않는다.
4. terminal receipt의 실제 구현 provider로 `dcness-helper routing resolve impl-validator --actual-implementation-provider <provider> --explain`을 한 번 호출한다. Codex면 `dcness-codex-validator impl-validator`, 그 밖에는 mode 없는 foreground `impl-validator`를 사용한다. foreground 결과는 훅이 기록한다. implementation chain 이 연 run 처럼 메인 매핑이 없으면 Agent 를 호출하기 전에 메인이 `begin-step impl-validator` 로 step 을 연다. 메인은 결과를 옮겨 적지 않는다. ledger 에 완료 기록이 없을 때만 원문을 고치지 않고 파일로 저장해 `end-step impl-validator --prose-file <파일>` 로 기록한다. Codex wrapper는 step 시작(`begin-step`)과 완료(`end-step`)를 직접 기록하므로 메인이 따로 부르지 않는다. 같은 step을 이미 열었으면 wrapper가 그 step을 이어 쓴다. validator wrapper, `begin-step`, chain 재호출, `end-run`에는 run을 연 출력(`begin-run` 또는 chain의 `run: DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid>`)의 값을 앞에 붙인다([run id 명시 전달](../../docs/plugin/loop-procedure.md#run-id-명시-전달)). validator wrapper 출력 끝에 `NOT RECORDED` 가 있으면 결과가 run 에 기록되지 않아 마감 근거가 아니므로 run id 를 붙여 다시 실행한다.
5. validator는 read-only다. headless validator 출력에 `UNTRACKED_REMAINING`·`UNTRACKED_REMOVED` 목록이 있으면 결과를 쓰기 전에 파일마다 판단한다. 검증 명령이 만든 빌드 도구 산출물이면 경로·근거·`.gitignore` 보강 권고를 보고하고 진행한다. 그 밖의 파일은 사용자에게 넘긴다. 기준은 [`loop-procedure.md`](../../docs/plugin/loop-procedure.md)의 "headless validator 의 작업 공간 검사" 단락이다. 수정은 최초에 선택한 구현 owner가 한다. headless owner라면 새 slim rework prompt로 implementation chain에 `DCNESS_RUN_ID=<rid>`와 `--direct-run --rework --resume-provider <actual-provider>`를 주어 동일 provider·동일 workspace에서 고친다.

validator는 base부터 frozen tip까지 전체 diff를 한 번에 보는 holistic reviewer다. fixed task/commit fan-out을 만들지 않고 실제 unresolved high-risk 또는 넓은 context가 있을 때만 같은 reviewer가 selective extra investigation을 한다.

첫 라운드는 base..candidate 전체 holistic 입력을 준다. 재리뷰(`FAIL` 뒤 root-cause 수정이든 직전 `PASS` 뒤 추가 커밋이든)에서는 validator 실행 도구가 같은 작업 폴더에서 이어진 커밋의 직전 receipt를 run이 달라도 `[PREVIOUS_RECEIPT]`로 붙인다. 여기에 `prose_file` + `sha256`, 직전 candidate HEAD/tree/workspace root, 현재 candidate HEAD/tree/workspace root가 들어가므로 메인 prompt에 다시 쓰지 않는다. 메인 prompt에는 이번 finding, 판단 맥락, 이슈에 아직 없는 완료 조건을 쓴다. delta mode로 볼지 전체를 다시 읽을지는 validator가 판단한다.

MUST FIX가 있으면 root-cause 수정 루프를 돈다. 횟수로 멈추지 않고 [`rerun-judgment.md`](../../docs/plugin/agents/_shared/rerun-judgment.md#검증-지적이-반복될-때) 기준으로 수렴 여부를 읽고, 멈추면 [멈출 때의 보고](../../docs/plugin/agents/_shared/rerun-judgment.md#멈출-때의-보고)대로 알린다. 같은 계열 결함과 삭제된 로직의 잔여 호출·문서·테스트도 함께 찾고, 매 round마다 그 수정이 닿는 gate와 Cartography sync를 다시 수행해 새 candidate를 freeze한 뒤 재검증한다. validator가 PASS 한 최종 candidate에서 재사용할 수 있는 전체 검사 성공 기록이 없으면 [마감 검사와 push](#마감-검사와-push) 절차로 전체 검사를 1회 실행한다. 재사용 조건은 같은 절의 훅 기준과 같다. 이전 candidate의 성공 기록은 최종 candidate의 근거가 아니다. 구현 owner를 중간에 바꾸지 않는다. MUST FIX가 없으면 NICE TO HAVE를 merge blocker로 승격하지 않는다.

리뷰어가 이번 PR 이 만들지 않은 기존 문서·코드 불일치(예: 이번 변경 전부터 실제 경로와 다른 `docs/architecture.md` 항목)를 범위 밖으로 보고하면, 이번 PR 의 머지를 막지 않는다. 대신 메인이 사용자에게 묻지 않고 `/to-issue` 로 수정 이슈를 등록하고 링크를 최종 보고에 남긴다. 보안·권한·개인정보처럼 공개되면 위험한 내용은 등록 전에 사용자에게 확인한다.

## commit·PR·CI

- [`git-spec.md`](../../docs/plugin/git-spec.md)를 이 commit 경계에서 처음 읽고 branch/commit/PR 이름과 의미 단위 분할을 맞춘다.
- hook을 우회하지 않는다. 각 commit은 독립적으로 green이어야 한다. 커밋마다 실행할 검증은 그 커밋의 변경이 닿는 범위로 고르고, 프로젝트 전체 test·lint·build 는 마감 candidate 에서 1회 실행한다([`rerun-judgment.md` 테스트 범위](../../docs/plugin/agents/_shared/rerun-judgment.md#수정-중간-단계의-테스트-범위)).
- PR body는 저장소 template, 관련 issue trailer, 배경/문제, 원인, 작업내용, 결정 근거, Test Plan을 채운다.
- dcNess 배포물 변경이면 외부 활성 프로젝트에 도달하는 배포 경로를 적는다.
- PR 생성 후 close 대상 issue 를 [`In review`](../../docs/plugin/github-project.md#status) 로 바꾸고, `gh pr checks --watch`를 Bash `run_in_background: true`로 실행한다. 완료 알림에서 실패를 확인하면 수정하고 재검증한다.

## target GitHub issue AC close audit

PR이 target issue close를 발동하기 직전에만 다음을 수행한다.

1. 진입 때 보관한 AC snapshot과 최종 구현·명령·validator 증거를 전수 대조한다.
2. 증거가 없는 항목, 남은 사람 확인 항목, validator가 실행하지 못한 확인은 `human verification 대기`를 보고하기 전에 메인이 직접 확인한다. 관찰할 동작과 통과 조건이 있으면 모두 대상이다. 확인을 제안만 하고 멈추지 않는다. 판단 기준은 [에이전트 검증과 사용자 결정 구분](../../docs/plugin/issue-lifecycle.md#에이전트-검증과-사용자-결정-구분)이다.
   - 화면 항목은 브라우저나 에뮬레이터를 띄워 확인한다. 프로젝트 의존성에 도구가 없으면 PATH와 전역 설치 패키지에서도 찾는다.
   - 확인한 사람 확인 안내 항목의 문구는 issue body 에서 고치지 않고 증거를 마감 보고에 남긴다.
3. 자동 판정 가능한 `[command]`/`[agent-read]` 항목만 충족 증거가 있을 때 체크한다. 착수 때 AC snapshot에 더한 화면 조건도 이슈의 완료 조건에 typed AC로 적는다.
4. issue body write는 이 close 경계에서 한 번만 수행한다.
5. `scripts/check_issue_body.mjs`가 있으면 같은 body를 다음처럼 감사한다.

```bash
node "$PLUGIN_ROOT/scripts/check_issue_body.mjs" \
  --body-file <issue-body.md> \
  --acceptance-only \
  --require-complete
```

미충족·미체크 typed AC가 하나라도 있거나, 다시 본 확인이 실패했거나 실행하지 못한 채 남았으면 clean 마감이나 `Closes` merge를 금지한다. 다시 본 뒤에도 사용자가 결정할 항목은 agent가 체크하지 않고 `human verification 대기`로 보고하며, 이 대기 자체는 `blocked`로 분류하지 않는다.

## 종료

머지 승인 뒤 `pr-finalize.sh`도 백그라운드에서 실행한다. run이 있으면 `DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid>`를 붙인다. 마지막 재검증과 PR 마감이 끝난 뒤에도 run이 열려 있을 때만 `dcness-helper end-run`으로 닫는다. 최종 보고에는 구현 경로, review provider, 변경 요약, 검증 명령과 종료코드, review round 수, 리뷰 중 바뀐 완료 조건, PR URL, AC close audit 결과, 남은 위험 또는 사람 확인을 포함한다.
구현·검증·candidate freeze·필수 review·AC audit 중 하나라도 증거가 없으면 clean으로 보고하지 않는다.

PR/merge handoff가 끝나기 전에는 worktree를 유지한다. 종료 시점에만 [`loop-procedure.md` worktree 분기](../../docs/plugin/loop-procedure.md#worktree-분기-action-루프-한정)를 읽고, 커밋 흡수와 clean 상태가 모두 증명되면 remove를 검토하며 dirty/unmerged 상태는 keep한다. `pr-finalize.sh` 결과 줄의 `preserved` 에 현재 작업 폴더가 `current worktree kept` 로 남으면 [머지 후 작업 폴더 정리](../../docs/plugin/loop-procedure.md#머지-후-작업-폴더-정리)대로 EnterWorktree 세션은 `ExitWorktree(action="remove")`, 수동으로 만든 폴더는 원래 저장소로 이동한 뒤 같은 PR 번호로 다시 실행해 정리한다.

완료 뒤 별도 자율 작업으로 이어갈 때만 `dcness-helper post-task-begin --reason <사유>`를 호출해 task ROI와 분리한다. 이 #472 marker는 구현 착수 preflight가 아니다.
