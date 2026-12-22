---
name: canvas-design
description: 내부 UI 기준 확보 wrapper. draft 후보 생성, 사용자 PICK, 확정본 승격, 보드·진입점·프로토타입 재생성을 한 경로로 수행한다. 공개 진입점이 아니며 /ux, /impl, /impl-loop 내부에서 호출된다.
---

# canvas-design

> 공개 진입점이 아니다. 외부 workflow는 `/spec → /design → /impl → /acceptance`를 유지한다.

## 목적

UI 기준을 `docs/design-variants/`에 남긴다. 사람은 후보를 PICK하고 생성 결과를 검수한다. 화면·전이·여정의 의미와 보드 배치는 designer가 진본을 읽어 작성한다.

산출물 계약의 진본은 [`docs/plugin/design-variants.md`](../../docs/plugin/design-variants.md)다. 이 스킬은 계약을 반복하지 않고 실행 순서와 권한만 소유한다.

## 입력

- 대상 화면 ID와 관련 ux-flow
- 기준 소스: `existing-confirmed` / `user-provided` / `new-draft` / `skip`. 확정 목업보다 먼저 손으로 만든 프로토타입은 `user-provided` 의 1회 입력이다([손으로 만든 프로토타입](../../docs/plugin/design-variants.md#손으로-만든-프로토타입)).
- 관련 issue·impl task·design.md

## 실행

1. `templates/design-variants/` seed가 없을 때만 복사한다. 기존 파일은 보존한다. 단 `_lib/` 엔진 4개 파일(`canvas.js`, `only-variant.js`, `report-size.js`, `show-ids.js`)이 배포본과 다르면 배포본으로 교체하고 교체한 파일을 보고한다. 프로젝트는 `_lib/`를 수정하지 않으므로 교체로 잃는 내용이 없고, 교체하지 않으면 엔진 수정이 기존 프로젝트에 도달하지 않는다.
2. 기존 확정본·사용자 기준·신규 draft·skip 중 경로를 정한다.
3. draft가 필요하면 foreground designer를 호출한다. designer는 `drafts/`에 확정본과 같은 형식의 후보만 만든다.
4. 후보를 사용자에게 제시해 PICK을 받는다. 제시하기 전에 designer 보고에서 실제 기기 화면 크기로 확인한 결과를 본다. 확인하지 않은 변형이 있으면 메인이 열어 보거나 미확인 이유를 함께 제시한다. NG면 다시 만들고(UX_FLOW·UX_REFINE 에서 호출됐고 화면 흐름·와이어프레임 수정 요청이면 시안을 다시 만들지 않고 호출자 skill 이 ux-architect 로 되돌린다), OK면 선택본을 같은 이름의 `screens/<screen-id>.html`로 이동한다.
   - 고른 시안에 `docs/design.md` 와 다른 값이나 새 공통 컴포넌트가 있으면 `screens/`로 옮기기 전에 `design.md` 부터 고친다. `/impl`, `/impl-loop` 에서는 메인이, 그 밖에는 ux-architect 가 고친다([역할별 규칙](../../docs/plugin/design.md#역할별-규칙과-공통-컴포넌트)).
5. 같은 화면의 탈락 후보만 제거한다. 다른 화면 후보는 보존한다.
6. 메인이 [작성 전 확인](../../docs/plugin/design-variants.md#작성-전-확인)을 따른다. 확정 목업 개정이 필요하면 3~5단계 경로를 쓴다. 이어서 foreground designer에게 프로토타입과 변경이 닿는 보드·입구 페이지를 맡긴다. designer는 확정 목업·ux-flow를 읽어 `prototype.html`을 작성한 뒤 `node "$CLAUDE_PLUGIN_ROOT/scripts/design/verify-prototype.mjs" --project-root .`로 검증하고 실패를 수정한다. 가능한 환경에서는 `--browser`로 핵심 여정·뒤로 실행 검사를 하고, ux-flow 전이와 연결을 대조한 미연결·도달 불가 화면, [작성 규칙](../../docs/plugin/design-variants.md#작성-규칙)의 작성자 확인 결과, 미실행 이유를 반환한다. 이어서 변경된 화면 흐름과 실제 이동을 대조해 관련 보드, `README.md`, `index.html`만 고치고 `node "$CLAUDE_PLUGIN_ROOT/scripts/design/verify-boards.mjs" --project-root .` 실행 → 실패 수정 → 재검증한다. 화면 그림은 확정 목업 iframe만 쓴다. 메인은 두 검증 결과와 바뀐 화면을 확인하고, 고칠 곳이 있으면 직접 고치지 않고 designer에게 다시 맡긴다.
7. 확정본 경로, 보드 경로, 핵심 node-id, 의도적 차이를 호출자에게 반환한다.

사용자 PICK 대기 중에는 결론을 내리지 않는다.

## 결론

- `PASS` — 필요한 PICK·승격·재생성·검사가 끝났다.
- `ESCALATE` — 기준 충돌, seed 실패, 화면 ID 충돌, 사용자 중단처럼 임의 진행할 수 없다.

결론 줄에 결론 enum 하나를 명시한다.

## 권한

- designer: `docs/design-variants/drafts/` 후보, 작성 전 확인의 생김새 불변 보강, 프로토타입·보드·`README.md`·`index.html` 작성 및 검증
- 메인: PICK, 순수 이동, 후보 정리, 작성 전 확인의 판정·예전 생성기 정리, 작업 위임과 결과 확인, 프로젝트 포인터 갱신
- ux-architect 와 designer 가 모두 필요하면 메인이 맡을 문서를 나누고 차례로 호출한다. 앞 agent 의 결과를 받은 뒤 다음 agent 를 부른다. 같은 문서를 동시에 고치지 않게 하고, 앞 단계가 열린 채 다른 agent 를 부르면 진행 순서 검사가 막기 때문이다
- 프로젝트: `_lib/` 수정 금지

`canvas-design`은 helper begin/end-step 비대상 main-owned checkpoint다. designer Agent의 spawn/완료만 SubagentStart/PostToolUse lifecycle hook이 기록한다.

## 호출자

`/ux`, `/impl`, `/impl-loop`는 승격 절차를 복제하지 않고 이 스킬을 호출한다. `design: required` impl task에는 반환된 확정본과 node-id 매핑을 기록한다.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
