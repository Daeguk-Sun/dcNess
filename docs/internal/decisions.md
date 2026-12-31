# 설계 결정 기록

> dcNess self 전용 문서다. plug-in 배포물이 아니다.
> 코드와 규칙만 읽어서는 알 수 없는 "왜 이렇게 정했는가"를 한 곳에 모은 색인이다.
> 각 결정의 상세 내용은 근거 칸의 문서와 이슈가 진본이다. 이 문서는 그 내용을 복제하지 않는다.

## 쓰는 방법

- 기존 규칙을 바꾸거나 없애려고 할 때 먼저 이 문서에서 그 규칙의 이유를 확인한다.
- 새 결정을 내리면 표에 한 줄을 추가한다. 결정, 이유, 근거 세 칸을 모두 채운다.
- 이유를 확인하지 못한 결정은 이유 칸에 "기록 없음"이라고 적는다. 이유를 추측해서 적지 않는다.
- 결정을 뒤집으면 줄을 지우지 않는다. [뒤집은 결정](#뒤집은-결정) 절로 옮기고 뒤집은 근거를 적는다.
- 측정 신호에서 나온 개선 후보의 채택·보류·거부 기록은 이 문서가 아니라
  [`loop-decisions.jsonl`](loop-decisions.jsonl)에 있다. 그 절차는
  [`self-improvement-loop.md`](self-improvement-loop.md)를 따른다.

## 하네스 설계

| 결정 | 이유 | 근거 |
|---|---|---|
| `ux-architect`와 `designer`에게 `docs/` 전체 쓰기를 허용한다. 문서별 담당과 사용자에게 확인할 변경은 권한이 아니라 agent 지침으로 정한다. | 화면이 바뀌면 PRD부터 프로토타입까지 이어서 바뀌는데, 막힐 때마다 파일을 하나씩 열어도 다른 문서에서 다시 막혔다. 파일 권한으로는 이미 정한 내용을 옮기는 것과 새로 정하는 것을 구분할 수 없다. | [#1549](https://github.com/Daeguk-Sun/dcNess/issues/1549) |
| 하네스가 강제하는 것은 작업 순서와 접근 영역 두 가지뿐이다. 출력 형식과 handoff 형식은 agent 가 정한다. | 하네스의 일은 모델의 사고를 대신하는 것이 아니다. 모델이 놓치기 쉬운 되돌릴 수 없는 경계만 붙잡는다. | [`CLAUDE.md`](../../CLAUDE.md)의 "dcness 강제 원칙" 절, [#591](https://github.com/Daeguk-Sun/dcNess/issues/591) |
| 코디네이터 세션이 쓴 작업 방법보다 dcNess 절차를 우선하라고 로컬 세션의 시작 안내에 적는다. skill 을 열지 않은 수정을 hook 으로 막지는 않는다. | 클라우드 코디네이터에는 로컬 hook 이 닿지 않는다. 코디네이터가 준 순서만 따르고 skill 을 열지 않은 세션이 있었다. hook 으로 막으면 간단한 수정까지 막힌다. | [`docs/plugin/hooks.md`](../plugin/hooks.md#session-startsh) |
| 시안을 만들고 고치는 동안에는 skill 을 열지 않는다. 사용자가 고른 뒤 구현할 때 `/impl` 로 시작한다. `/ux` 는 화면 흐름과 확정 목업을 저장소에 남길 때 쓴다. | 최근 3주 기록에서 사용자 의견을 받은 세션이 시안을 직접 고치면 대부분 몇 분 안에 다시 보여 줬다. 첫 시안은 designer 가 그린 것과 뚜렷한 차이가 없어 `/ux` 의 작성 절차는 바꾸지 않았다. designer 사례는 7건뿐이다. | [`workflow-router.md`](../plugin/workflow-router.md) |
| 시안은 사용자와 대화한 메인이 직접 그리고 고친다. `/design` 에서 여러 화면을 한꺼번에 그릴 때만 designer 에게 맡길 수 있다. | 최근 세션 대부분이 designer 없이 시안과 확정 목업을 고쳤고, 의견을 받으면 1분 안팎에 고친 경우가 많았다. 다른 agent 에 넘기면 대화 맥락을 다시 설명해야 한다. | [#1604](https://github.com/Daeguk-Sun/dcNess/issues/1604), [`canvas-design`](../../skills/canvas-design/SKILL.md) |
| 고르기 전 시안에는 확정본 규격을 요구하지 않는다. 고른 안만 확정본 규격으로 옮기고, 그 확정본만 구현 기준으로 쓴다. | 고르지 않을 안까지 구현용 형식에 맞추면 비교와 상황 검토에 쓸 시간이 줄어든다. 시안을 그대로 구현 기준으로 쓰면 node-id와 변형이 없어 구현과 검증에서 대조할 수 없다. | [#1604](https://github.com/Daeguk-Sun/dcNess/issues/1604), [`design-variants.md`](../plugin/design-variants.md#고르기-전-시안) |
| 구현 작업자의 단계별 기록 파일을 요구하지 않는다. 리뷰에 필요한 증거는 최종 보고 하나에 남긴다. | 같은 내용을 두 번 쓰게 했고, 구현과 검사를 마친 작업도 파일이 없으면 복구 실행으로 넘어갔다. 구현 전 실패 근거가 파일에만 남고 최종 보고에는 빠진 사례도 있었다. | [#1566](https://github.com/Daeguk-Sun/dcNess/issues/1566), [`build-worker-agent.md`](../plugin/agents/build-worker/build-worker-agent.md#최종-보고에-남길-증거) |
| 현재 세션에 열린 실행이 있는데 실행 번호가 없으면 headless 리뷰를 시작하지 않는다. 번호는 도구가 고르지 않는다. 열린 실행이 없거나 세션을 알 수 없으면 기록 없이 실행한다. | 기록되지 않은 리뷰는 마감 근거로 쓸 수 없어 같은 커밋을 다시 리뷰했다. 열린 실행이 없는 단독 리뷰까지 막으면 안 된다. | [#1572](https://github.com/Daeguk-Sun/dcNess/issues/1572), [#1397](https://github.com/Daeguk-Sun/dcNess/issues/1397), [#1036](https://github.com/Daeguk-Sun/dcNess/issues/1036) |
| hook 자체의 오류나 판정 불가는 작업을 막지 않고 통과시킨다. 통과시킨 사실은 기록으로 남긴다. | hook 의 버그가 사용자의 전체 작업을 과하게 막지 않게 한다. | [`docs/plugin/hooks.md`](../plugin/hooks.md)의 "Layer 1" 절 |
| 형식 위반이나 비용 증가 같은 문제는 차단하지 않고 경고한다. 경고를 차단으로 자동 승격하지 않는다. | 차단은 중대한 위반에만 쓴다. | [`CLAUDE.md`](../../CLAUDE.md)의 "안티패턴" 목록 |
| 모든 agent 에 적용되는 읽기 금지는 두지 않는다. 인프라 경로는 쓰기만 막는다. 읽기를 막는 규칙은 agent 별 목록 하나다. | 읽기는 상태를 바꾸지 않으므로 되돌릴 수 없는 변경을 막지 않는다. 금지 때문에 검증 agent 가 `.claude/` 아래의 실제 증거 대신 간접 증거로 판정했다. | [#1300](https://github.com/Daeguk-Sun/dcNess/issues/1300), [`docs/plugin/hooks.md`](../plugin/hooks.md)의 "file-guard.sh" 절 |
| 메인의 답변이 끝나도 실행을 닫지 않는다. 구현은 검증한 커밋이 머지되면 닫는다. | 승인 대기와 CI 실패 뒤의 재검증을 같은 실행에 남긴다. | [#1511](https://github.com/Daeguk-Sun/dcNess/issues/1511), [종료 시점](../plugin/loop-procedure.md) |
| 구조 설계 전 코드 상태 점검의 실패는 설계 진입을 막지 않는다. 점검 결과는 설계 판단의 입력이다. 메인이 관련성을 판단하고 계속 또는 중단의 이유를 사용자에게 보고한다. | 실패가 설계 대상 자체에서 생기면 선행 조건이 "구현 먼저, 설계 나중"으로 순서를 뒤집는다. 코드로 강제하지 않는 조건을 문서에만 강제로 적으면 문서와 실제가 달라진다. | [#1303](https://github.com/Daeguk-Sun/dcNess/issues/1303), [`skills/design/design-routing.md`](../../skills/design/design-routing.md) |
| 활성 프로젝트에서 메인 Claude 의 PR 직접 머지(Bash `gh pr merge`, GitHub MCP 머지 도구)를 막고 `pr-finalize.sh` 를 안내한다. 같은 명령 앞의 `DCNESS_ALLOW_DIRECT_MERGE=1` 만 예외로 통과시킨다. 메인 Claude 의 Bash 를 검사하는 것은 PR 사전 검사 범위에 한정한다. | 직접 머지는 기본 브랜치 동기화와 feature worktree 정리를 빠뜨린다. 스킬 문서의 권고와 메모리 기록으로는 같은 누락이 반복됐다. 머지는 외부 상태 변경이므로 접근 영역 강제 범위다. `pr-finalize.sh` 가 거부하는 PR(base 가 기본 브랜치가 아닌 PR)과 사용자가 직접 머지를 지시한 경우를 위해 예외가 필요하다. | [#1341](https://github.com/Daeguk-Sun/dcNess/issues/1341), [`docs/plugin/hooks.md`](../plugin/hooks.md)의 "file-guard.sh" 절 |
| 새 skill·command·agent·gate 를 추가하려면 기존 수단으로 부족한 이유를 먼저 설명한다. | 사용자에게 보이는 진입점을 작게 유지한다. | [`CLAUDE.md`](../../CLAUDE.md)의 "안티패턴" 5번, [`docs/plugin/positioning.md`](../plugin/positioning.md) |
| 사용자의 승인 한 단어는 그때 묻던 선택만 확정한다. agent 가 설명문에 사실처럼 적은 제품 동작은 사용자 확정으로 세지 않는다. 사용자의 이해를 확인하는 수단은 agent 가 고르고 형식을 강제하지 않는다. | 핵심 동작 정의가 질문 밖에 있으면 사용자가 설계가 끝난 뒤에야 문제를 발견하고 하위 문서 전체를 다시 쓴다. 사용자에게 효과가 있는 것은 형식이 아니라 상황 단위로 풀어 쓴 설명이다. | [`docs/plugin/decision-completeness.md`](../plugin/decision-completeness.md)의 "agent 전제와 사용자 확정" 절, [#1294](https://github.com/Daeguk-Sun/dcNess/issues/1294) |
| 같은 제품 동작을 여러 설계 문서가 각자 적는 구조를 바꾸지 않는다. 진본 문서와 참조 문서의 경계를 새로 정하지 않는다. | 설계 과다 수정 뒤 재측정에서 동작 1개의 기재가 문서 14개·49회에서 6~11개·11~34회로 줄었고, 설계 검증의 문서 간 표현 불일치 지적은 0건이었다. 남은 반복은 검증 조건이나 화면 문구처럼 관점이 다른 문서에 필요한 언급이다. 남은 비용인 머지 뒤 정정의 문서 누락은 정정 절차로 다룬다. | [#1295](https://github.com/Daeguk-Sun/dcNess/issues/1295), 후속 [#1328](https://github.com/Daeguk-Sun/dcNess/issues/1328) |

## 저장소 운영

| 결정 | 이유 | 근거 |
|---|---|---|
| dcNess 저장소는 자기 자신에 `/init-dcness`를 실행하지 않는다. plug-in 규격은 이 저장소에 적용되지 않는다. | plug-in 규격은 외부 활성 프로젝트를 위한 것이다. | [`CLAUDE.md`의 해당 절](../../CLAUDE.md#dcness-자체는-init-dcness-미적용-자기-규격-미얽매임) |
| 기능을 추가하면 그 기능이 사용자 환경에 도달하는 경로를 PR 본문에 적는다. | 이 저장소에만 추가한 기능이 설치한 외부 프로젝트에서 작동하지 않은 사례가 있었다. | [`CLAUDE.md`의 해당 절](../../CLAUDE.md#추가한-기능은-반드시-배포-경로에도-포함) |
| 외부에 배포되는 파일에는 내부 추적 ID 를 본문으로 넣지 않는다. | 외부 사용자에게 내부 추적 표현은 잡음이다. | [`CLAUDE.md`](../../CLAUDE.md)의 "내부 ID 를 외부 배포물에 포함하지 마라" 절 |
| PR 은 squash 하지 않고 일반 merge 로 합친다. | 커밋별 히스토리를 보존한다. | [`CLAUDE.md`](../../CLAUDE.md)의 "커밋 / PR 절차" 절 |
| merge 한 뒤에도 브랜치를 삭제하지 않는다. | 기록 없음 | [`CLAUDE.md`](../../CLAUDE.md)의 "커밋 / PR 절차" 절 |
| 문서의 절을 위치 번호로 가리키지 않는다. 제목 기반 링크로 가리킨다. | 절이 추가되면 번호가 밀려서 참조가 다른 절을 가리킨다. 링크 검사는 번호 참조를 검증하지 못한다. | [`doc-conventions.md`](doc-conventions.md) |

## 릴리즈와 배포

| 결정 | 이유 | 근거 |
|---|---|---|
| 릴리즈는 새 `vMAJOR.MINOR.PATCH` tag 에서만 실행한다. 이미 배포한 version 의 tag 를 옮기거나 다시 쓰지 않는다. | 같은 version 의 배포물이 항상 같은 내용이어야 한다. | [`plugin-release.md`](plugin-release.md), [#1158](https://github.com/Daeguk-Sun/dcNess/issues/1158) |
| `/init-dcness`는 프로젝트에 이미 있는 seed 파일을 덮어쓰지 않는다. | 기록 없음 | [`docs/plugin/init-dcness.md`](../plugin/init-dcness.md)의 배포 표("부재 시만 생성") |

## 검증

| 결정 | 이유 | 근거 |
|---|---|---|
| 행동 eval 의 실패를 뒤이은 재실행 통과로 닫지 않는다. 최초 실패까지 합친 전체 정답률을 보고한다. | 재실행은 불안정 여부를 판별하는 수단이다. 통과한 표본을 고르는 수단이 아니다. | [`evals/README.md`](../../evals/README.md)의 "실패·재실행 처리 규범" 절, [#1125](https://github.com/Daeguk-Sun/dcNess/issues/1125) |
| CI 에서 간헐적으로 실패하는 테스트를 자동 재실행이나 실패 무시로 덮지 않는다. 원인을 판정하고 고친다. | 재실행으로 통과시키면 원인이 가려진다. | [#1265](https://github.com/Daeguk-Sun/dcNess/issues/1265), [PR #1287](https://github.com/Daeguk-Sun/dcNess/pull/1287) |
| 전역 architecture map 은 필요할 때 만드는 리포트다. 저장소에 넣어 두고 drift 를 검사하는 대상이 아니다. | 기록 없음 | [`CLAUDE.md`](../../CLAUDE.md)의 "게이트 요약" 절 doc-sync 항목 |
| 색, 글자, 간격, 모서리, 공통 컴포넌트, 디자인 방향은 `docs/design.md`, 화면의 배치·내용·문구·상태는 확정 목업을 기준으로 삼는다. | 목업은 화면마다 따로 있어, 목업 값을 기준으로 삼으면 화면마다 목업과 같아도 앱 전체는 달라진다. | [`docs/plugin/design.md`](../plugin/design.md#designmd-와-목업이-다를-때), [#1547](https://github.com/Daeguk-Sun/dcNess/issues/1547) |

## 뒤집은 결정

아직 없다.

## 과거 기록

- dcNess 로 옮겨 올 때의 모듈 단위 결정은 [`docs/archive/migration-decisions.md`](../archive/migration-decisions.md)에 있다.
- 릴리즈별 변경 요약은 [`release-notes.md`](release-notes.md)에 있다.
