---
name: impl
description: 구현 요청을 받아 이미 보이는 task shape로 구현 소유자를 한 번 정한 뒤 즉시 격리·RED/첫 edit로 진행하고, GREEN 뒤 반대 진영 impl-validator와 PR 마감을 수행하는 기본 구현 진입점. 단순 작업은 main-direct, 명확한 복잡 작업은 첫 source edit 전에 headless one-shot으로 시작한다. 제품 의미나 새 권한이 실제로 필요한 경우에만 묻는다.
---

# Impl — action-first owner selection

`/impl`은 구현 소유자를 첫 source edit 전에 한 번만 고른다. 단순 작업은 메인이 바로 구현하고, 명확한 복잡 작업은 격리 worktree에서 headless build-worker가 끝까지 구현한다. 중간 handoff, 즉 메인이 조금 구현한 뒤 worker로 넘기거나 review finding마다 구현 진영을 바꾸는 흐름을 금지한다.

```text
target 확인 → owner 1회 선택 → 격리 → RED/첫 edit
```

owner 선택을 위한 별도 repo scan·SSOT read·질문은 하지 않는다. validator provider, Cartography freshness, target issue close audit, commit/PR/CI/merge 상세는 GREEN 뒤에만 [`impl-finish.md`](impl-finish.md)를 읽어 수행한다. 위험 분기가 실제로 필요할 때만 [`impl-routing.md`](impl-routing.md)를 읽는다.

## 구현 소유자 선택

요청·issue·handoff에 이미 드러난 신호만 사용한다.

- **main-direct**: 한두 module의 국소 수정, exact source/test pointer가 있는 작업, docs/config, 기존 seam의 작은 버그
- **headless one-shot**: 여러 module/계층을 함께 바꿈, 새 runtime seam·migration·DI/manifest 연동, 넓은 테스트·빌드와 반복 검증, 예상 source 범위가 큰 작업
- **애매하면 main-direct**: 복잡도 판정을 위해 파일을 더 읽거나 사용자에게 선택을 묻지 않는다.

선택 뒤에는 같은 구현 소유자가 GREEN과 review finding 수정을 모두 맡는다. headless가 workspace를 바꾼 뒤에는 다른 provider로 넘기지 않고 same-workspace recovery 또는 BLOCKED만 허용한다. 메인은 제품 결정, 진행 보고, 외부 issue/PR mutation을 계속 소유한다.

## 진행 뷰 (task 리스트)

lifecycle state와 implementation-chain receipt가 실행 진본이다. Task 목록은
그 진행을 사용자 UI에 보여 주는 표시이며 진본을 대신하지 않는다.

- **짧은 작업**: main-direct 작업은 Task 목록을 만들지 않는다. validator rework가
  이어져도 아래 `착수`·`진행` 메시지로 진행을 알린다.
- **긴 작업**: headless one-shot은 다음 고정 3개 task로 완료·현재·예정을 보여 준다.
  1. `구현 · <target> (headless)`
  2. `검증 · impl-validator`
  3. `마감 · PR/CI/AC audit`

Task 호출은 이미 필요한 work action과 같은 assistant turn의 독립 tool batch로
붙인다. Task 호출만 하는 turn을 만들지 않고, 격리·첫 edit·background
implementation-chain launch가 Task 결과를 기다리지 않는다. 추가 helper
subprocess도 호출하지 않는다.

상태는 기존 경계에서만 바꾼다.

0. `TaskCreate`가 반환한 id로 다음의 이미 필요한 work action(background
   implementation-chain launch)과 함께 구현 task를 `in_progress`로 바꾼다.
1. 구현 관련 gate, Cartography sync와 candidate commit까지 끝나면 구현 task를
   `completed`, 검증 task를 `in_progress`로 바꾼다.
2. validator가 MUST FIX를 내면 같은 task를 새로 만들지 않고 구현 task를
   `in_progress`, 검증 task를 `pending`으로 되돌린다.
3. validator PASS면 검증 task를 `completed`, 마감 task를 `in_progress`로 바꾼다.
4. 자동 마감이 끝나면 마감 task를 `completed`로 바꾼다. 사람 확인이 남으면
   Task를 늘리지 않고 `human verification 대기`를 별도 메시지로 유지한다.

resume 시 같은 제목의 기존 `/impl` task가 있으면 id와 상태를 재사용하고
`TaskCreate`를 중복 생성하지 않는다. 현재 단계는 receipt와 run 기록으로 판단한다.
Task tool이 없거나 호출이 실패하면 같은 3줄 완료/현재/예정 ASCII 뷰를 진행
메시지에 표시하고 구현은 계속한다. 진행 표시는 도구이지 gate가 아니다.

## 질문 경계

묻지 않고 진행한다:

- concrete issue/handoff/design-doc에 target·scope·검증이 이미 확정된 경우
- 관련 파일과 test seam 탐색, 구현 방식 선택, 기계적 경로 오타 교정
- 미래 story·out-of-scope 대안·후기 review/close 요구
- 작업 중 새 수정 지시의 범위([기준](impl-routing.md#작업-중-새-수정-지시))
- 합의한 동작을 유지하는 구현·검증 방법과 실패 복구([메인의 판단](../impl-loop/impl-loop-routing.md#메인의-판단))

한 번 질문하는 경우는 제품 의미가 실제 결과를 둘 이상으로 가르거나, repo 밖 접근·새 dependency/secret·보안·데이터 파괴·hard boundary 변경처럼 새 권한이 필요한 때뿐이다. merge 승인은 사용자가 소유한다. 확정된 handoff나 사용자 선택을 다시 열어 wiki/web 조사나 설계 선택지로 되돌리지 않는다.

## 즉시 착수

### 1. target 최소 확인

- GitHub issue/PR이면 본문과 댓글을 한 번 읽고 target GitHub issue AC snapshot을 보관한다. AC가 없거나 검증 주체가 없으면 close 때 현행 typed AC로 갱신하며 의미를 임의 추론하지 않는다.
- 화면 배치나 동작을 바꾸는 작업이면 화면 크기(가로 화면 포함), 글자 크기, 조작 도중의 상황에서 지켜야 할 결과가 완료 조건에 있는지 확인한다. 빠진 조건은 worktree에 들어간 뒤 메인이 이슈에 typed AC로 적고, 고친 본문을 AC snapshot으로 쓴다. 이슈가 없으면 작업 요청에 더해 모든 prompt의 target으로 쓴다. 이슈·설계·확정 목업으로 결과를 정할 수 없을 때만 묻는다.
- 파일/symbol이면 `rg`와 관련 부분만 읽는다.
- 명시된 선행 PR이 있으면 merge 여부만 확인한다.
- repo 전체 scan, branch naming 문서, 전체 SSOT, wiki/web, validator/provider는 읽지 않는다.
- issue lifecycle state 변경은 기존 helper가 있으면 격리와 같은 첫 실행 묶음에서 처리한다. 그 helper 구현을 조사하지 않는다.

첫 메시지는 다음 한 줄이면 충분하다.

```text
착수: <target> 확인 · worktree 준비 · RED/첫 edit 진행
```

### 2. 격리와 실행

- 사용자가 “워크트리 없이”라고 하지 않았으면 즉시 `EnterWorktree`를 사용한다.
- worktree 진입 뒤 모든 read/edit/test 경로를 새 cwd 기준으로 다시 잡는다.
- main-direct면 그 worktree에서 `dcness-helper begin-run impl --lane lite` 또는 design-doc 입력이면 `begin-run impl --design-doc <path>`를 한 번 실행한다.
- 대화에서 사용자가 고른 시안이 있으면 구현하거나 worker를 부르기 전에 [`canvas-design`](../canvas-design/SKILL.md)의 `picked-draft` 경로로 확정 목업에 옮긴다. 구현 기준은 시안이 아니라 이 확정 목업이며, headless면 그 경로를 slim prompt에 적는다. 사용자가 목업 없이 진행하라고 하면 옮기지 않는다.
- 브랜치·커밋 네이밍은 commit 경계의 기존 hook을 우선한다. RED 전에 naming SSOT를 읽지 않는다.

headless one-shot이면 worktree 진입 직후 target, 보존할 결정, AC snapshot, exact pointer 또는 허용 scope, 검증 명령만 담은 slim prompt를 만들고 기존 chain을 첫 실행으로 호출한다. provider resolve, `begin-run`, `begin-step`, prompt-slot 문서 확인을 따로 하지 않는다. AC 원문은 모델 출력으로 다시 쓰지 않고 `gh issue view <N> --json body --jq .body >> <slim-prompt>`처럼 명령 출력으로 붙인다(저장소의 `gh` token 규칙 적용).

```bash
PLUGIN_ROOT=""
if [ -n "${CLAUDE_PLUGIN_ROOT:-}" ] && [ -d "$CLAUDE_PLUGIN_ROOT/scripts" ]; then
  PLUGIN_ROOT="$CLAUDE_PLUGIN_ROOT"
else
  PLUGIN_ROOT="$(ls -d "$HOME/.claude/plugins/cache/dcness/dcness/"* 2>/dev/null | sort -V | tail -1)"
fi
[ -n "$PLUGIN_ROOT" ] || { echo "[dcness] plugin root not found" >&2; exit 1; }
HELPER="$PLUGIN_ROOT/scripts/dcness-helper"
PROJECT_ROOT="$(git rev-parse --show-toplevel)"
"$PLUGIN_ROOT/scripts/dcness-implementation-chain" build-worker \
  --direct-run \
  --issue-num <issue-number> \
  --prompt-file <slim-prompt> \
  --project-root "$PROJECT_ROOT"
```

design-doc 입력이면 `--design-doc <path>`만 추가한다. 대화형 호스트에서는 이 one-shot을 background tool 실행으로 시작하고 메인이 `ps`, `tail`, 수동 polling loop를 만들지 않는다. chain이 run/step lifecycle, provider chain, same-workspace recovery를 소유한다.

종료 receipt의 `provider=<actual>`이 실제 구현 소유자다. `exit 75` 전에는 workspace mutation이 없으므로 메인이 `claude-main` 소유자로 구현할 수 있다. `exit 76` + `IMPLEMENTATION_NOT_COMPLETED conclusion=<enum>`은 provider가 끝까지 돌았지만 worker 결론이 `PASS`가 아니라는 뜻이므로 완료로 넘기지 않고 그 결론대로 분기한다. 그 밖의 실패는 [`impl-routing.md`](impl-routing.md)에서 처리한다.

### 3. focused read

- 이 절은 main-direct에 적용한다. headless는 slim prompt 뒤 worker가 같은 규율로 읽고 구현한다.
- issue/handoff가 지정한 pointer와 관련 source·test부터 읽는다.
- 화면을 바꾸면 `docs/design.md`(있을 때)와 같은 역할의 기존 공통 컴포넌트를 먼저 확인한다. 판단 기준은 [`design.md` 규격](../../docs/plugin/design.md#designmd-와-목업이-다를-때)이다.
- 파일을 통째로 읽기 전에 `rg`로 symbol과 기존 테스트를 찾는다.
- 원인과 영향 범위를 확인하는 데 필요한 추가 조회는 한다. 예를 들어 공통 함수를 바꾸면 호출부를 읽는다. 호출 횟수나 도구 조합은 정해 두지 않는다.
- 수정 위치와 영향 범위가 이미 분명하면 같은 파일을 다시 나눠 읽거나 관련 없는 파일로 넓히지 않고 바로 RED 또는 첫 edit로 간다.

### 4. RED → 구현 → GREEN

- 테스트 가능한 변경은 구현 전에 테스트를 먼저 작성하고 실행한다. 의도한 이유로 실패한 것을 확인한 뒤에만 구현하고, 같은 테스트가 통과하는지 확인한다.
- docs-only·단순 설정처럼 테스트할 수 없으면 skip 사유를 한 줄 남긴다.
- 선택한 소유자가 직접 구현한다. 구현 중 routine 선택을 질문으로 올리지 않는다.
- 관련 lint/build/test/typecheck/compile을 실제 실행한다. 첫 실행부터 검사 명령·대상·종료 코드와 출력을 남겨, 결과를 확인하려고 다시 실행하지 않는다. 검사가 실패하면 [`rerun-judgment.md`의 테스트 범위](../../docs/plugin/agents/_shared/rerun-judgment.md#수정-중간-단계의-테스트-범위)를 읽고 실패한 검사부터 다시 실행한다.
- 첫 edit 뒤 `진행: RED/첫 edit 확인`, green 뒤 `진행: 구현·검증 green · review 시작`만 알린다.

## GREEN 이후

관련 검증이 GREEN이 된 뒤에만 [`impl-finish.md`](impl-finish.md)를 읽고 다음을 마친다.

1. 동작·경계 증거 수집. 제품 동작이나 설계에 영향이 있거나 불분명하면 Cartography impact도 확인합니다.
2. 실제 구현자의 반대 진영 `impl-validator`와 같은 구현 소유자의 root-cause 수정(횟수 한도 없이 수렴 여부로 계속·중단 판단)
3. 의미 단위 commit, PR, CI
4. target GitHub issue AC close audit와 최종 보고

GREEN 전에는 이 후기 진본이나 그 포인터가 가리키는 문서를 선행 read하지 않는다.

## 안전 불변식

- TDD, lint/build/test, hard boundary, branch→PR, 격리 review, CI를 제거하지 않는다.
- 권한 경계를 임의로 넓히지 않는다.
- 대체한 helper·분기·문서·테스트는 같은 변경에서 삭제하고 옛 이름·호출 예시가 남지 않았는지 `rg`로 확인한다.
- 새 공개 command/skill/agent를 추가하지 않는다.

## 참조

- 초기 위험 분기(필요할 때만): [`impl-routing.md`](impl-routing.md)
- GREEN 이후 마감(필요할 때만): [`impl-finish.md`](impl-finish.md)
- 기본/고급 공개 진입점: [`positioning.md`](../../docs/plugin/positioning.md)
