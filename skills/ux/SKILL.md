---
name: ux
description: 구현 없이 목업과 흐름을 먼저 탐색하는 선행 디자인 utility. UX_FLOW(신규 화면 흐름) / UX_REFINE(기존 디자인 개선) 뒤 내부 canvas-design 을 얇게 감싸 drafts 반복 → 사용자 PICK → 확정본 승격 + 보드·진입점·프로토타입 LLM 작성·검증으로 끝낸다. 사용자가 "/ux", "ux", "화면 플로우 짜줘", "와이어프레임", "ux 다듬어", "디자인 개선", "레이아웃 개선", "디자인 시스템", "디자인 토큰", "베이스라인", "프로토타입 생성", "프로토타입 만들어" 등을 말할 때 사용한다. 시안만 보여 주거나 고쳐 달라는 요청에는 쓰지 않고 메인이 대화하며 직접 그린다. 코드 구현은 `/impl`.
---

# UX Skill — 선행 디자인 탐색 wrapper

> `/ux` 는 구현 없이 디자인만 먼저 굴리고 싶을 때 쓰는 선행 탐색 경로다. 목업 생성·수정·확정은 내부 [`canvas-design`](../canvas-design/SKILL.md) 을 감싸는 얇은 wrapper 한 경로로만 수행한다. 산출 계약은 `docs/design-variants/` 확정본 규약과 동일하다: drafts 반복 → 사용자 PICK → 확정본 승격 + 보드·진입점·프로토타입 LLM 작성·검증. 후속 `/impl` 은 머지된 확정본만 `기준 있음` 으로 이어받는다.

> 🔴 **분기 규칙 SSOT** — ux-architect / designer 결론 → 다음 호출 / 모드 전환 / cycle 한도 / escalate / 후속은 [`ux-routing.md`](ux-routing.md) 가 본 skill 의 단일 진본. 본 파일은 *진행 절차(Step)* 만 담는다. 분기·재진입·escalate 판단이 필요하면 그 파일을 읽는다. 용어·공개 진입점·분기 표현을 수정하거나 리뷰할 때만 [`terms.md`](../../docs/plugin/terms.md) 를 확인한다.

## Loop

- **loop**: `ux-design-stage` (UX_FLOW) / `ux-refine-stage` (UX_REFINE)
- **entry_point**: `ux` (UX_REFINE 는 refine 발화 동반)
- **task_list** (Step 1): ux-architect:UX_FLOW 또는 :UX_REFINE → 내부 canvas-design checkpoint(메인이 시안 작성) → 사용자 PICK → designer(프로토타입·보드, 필요 시)
- **advance**: `UX_FLOW_READY` 또는 `UX_REFINE_READY` → `PASS`(canvas-design) → 종료
- **expected_steps**: 2 + 조건부 designer step. `canvas-design` 은 main-owned checkpoint 이며 helper begin/end-step 비대상이다.
- **분기 규칙**: [`ux-routing.md`](ux-routing.md)

본 skill 은 공개 workflow 가 아니라 utility 다. `/design` 은 product/technical design 을 다루고, `/impl` 은 구현한다. `/ux` 는 구현 PR 전에 목업과 흐름만 선행 탐색한다.

## worktree + commit/PR 계약

`/ux` 는 git-tracked 디자인 확정본을 만드는 action loop 다. Step 0 에서 공통 [`loop-procedure`](../../docs/plugin/loop-procedure.md#worktree-분기-action-루프-한정) 의 worktree 분기를 따른다. 사용자가 명시적으로 워크트리 제외를 요청하지 않는 한 worktree 에서 진행한다.

canvas-design `PASS` 뒤 clean 이면 Step 7a 가 `/ux` 산출물만 명시 pathspec 으로 stage 해서 docs-only branch + PR 을 만든다. 포함 대상은 `docs/epics/<epic>/ux-flow.md`, 이미 정한 내용에 맞춰 변경된 `docs/prd.md`·`docs/epics/<epic>/stories.md`, 변경된 `docs/design.md`, `docs/design-variants/screens/**`, `docs/design-variants/boards/**`, `docs/design-variants/README.md`, `docs/design-variants/index.html`, `docs/design-variants/prototype.html`, 새로 seed 되거나 동기화된 `docs/design-variants/_lib/**` 이다.

PR merge 와 main sync 를 확인한 뒤에만 완료를 보고한다. 후속 `/impl` 은 머지된 확정본만 `기준 있음` 으로 이어받는다. PR/CI/merge 실패 시 `/impl` 기준 있음으로 안내하지 않고 중지한다. 확정본을 uncommitted 상태로 남긴 채 종료하지 않는다.

## 모드 판정 (진입 시)

| 모드 | 조건 | 시작 agent |
|---|---|---|
| **UX_FLOW** (ux-design-stage) | 신규 화면 플로우 정의 — PRD/스토리 화면 인벤토리 기반 와이어프레임 | ux-architect:UX_FLOW |
| **UX_REFINE** (ux-refine-stage) | 기존 디자인의 레이아웃·비주얼 개선 (이미 화면 존재) | ux-architect:UX_REFINE |
| **프로토타입 생성** | 확정 목업은 있고 프로토타입이 없거나 다시 써야 하는 기존 프로젝트 | designer가 프로토타입 LLM 작성·검증 |

사용자 발화로 판정한다. "새 화면 / 플로우 / 와이어프레임" 은 UX_FLOW, "다듬어 / 개선 / refine / 레이아웃" 은 UX_REFINE, "프로토타입 생성 / 프로토타입 만들어" 는 프로토타입 생성이다. "디자인 시스템 / 디자인 토큰 / 베이스라인" 류 요청은 ad-hoc `docs/design-refs/` 문서를 만들지 않고 `/ux` 로 받아 `docs/design.md` 기준 신호로 정리한다. 모호하면 사용자에게 한 번만 물어본다.

## Inputs

- 대상 화면/플로우 (PRD 화면 인벤토리, epic `ux-flow.md`, 또는 사용자 지정)
- (UX_REFINE) 개선 대상 기존 화면이나 확정 목업 경로
- (선택) GitHub issue 번호 — 대상이 있으면 시작 전 [`../../docs/plugin/issue-lifecycle.md`](../../docs/plugin/issue-lifecycle.md#issuelabel-status-lifecycle)에 따라 `In progress` 로 바꾼다.

## 비대상

- 코드 구현 (UI 포함) → `/impl`
- 제품/기술 설계 전체 → `/design`
- GitHub issue 초안/등록 → `/to-issue`

## ux-flow 화면 인벤토리 계약

UX_FLOW 산출 `docs/epics/<epic>/ux-flow.md` 의 화면 인벤토리는 `hi-fi 목업 필요` 열을 반드시 둔다. 값은 `필요/불필요` 중 하나로 쓴다.

- `필요`: 제품 첫 인상, 핵심 변환, 복잡한 상태, 구현자가 레이아웃을 오해하기 쉬운 화면. `canvas-design` 에서 시안을 만들 수 있다.
- `불필요`: 부수 화면, 단순 목록/설정/확인, 기존 패턴 반복. text wireframe 과 상태 설명으로 충분하다.
- 전 화면 일괄 목업화 금지. `hi-fi 목업 필요` 가 `필요로 표시된 화면` 만 목업화한다. 예외는 프로토타입 작성 전 확인에서 메인이 넘긴 목적지 화면이다.

UX_REFINE 은 기존 화면 섹션을 갱신할 때도 같은 열을 유지하고, 실제 visual draft 가 필요한 화면만 `필요` 로 표시한다.

## designer 진입 공통 preflight

시안을 그리거나 designer 를 호출하는 모든 경로(UX_FLOW, UX_REFINE, 사용자 PICK NG 뒤 시안 수정, designer 가 그린 시안을 고치는 `designer-ROUND-<n>`, `/design` 의 `UX_REFINE_READY` 후속)는 시작 직전에 메인이 `docs/design-variants/` seed 를 보장한다.

- `/init-dcness` 기본 경로는 UI seed 를 설치하지 않을 수 있으므로 `screens/`, `boards/`, `_lib/`, `drafts/`를 만든다.
- `templates/design-variants/.gitignore`, `templates/design-variants/boards/screen-states.html`, `templates/design-variants/_lib/show-ids.js`, `templates/design-variants/_lib/canvas.js`, `templates/design-variants/_lib/only-variant.js`, `templates/design-variants/_lib/report-size.js`, `templates/design-variants/drafts/.gitkeep`를 대응 경로로 복사한다.
- 기존 파일은 덮어쓰지 않는다. 기존 확정본과 생성물은 유지한다. 예외: `_lib/` 엔진 4개 파일이 배포본과 다르면 배포본으로 교체한다. 프로젝트는 `_lib/`를 수정하지 않으므로 교체로 잃는 내용이 없다.

## 절차 — UX_FLOW

1. **Step 0** — `begin-run ux` (entry_point=ux).
2. **Step 2 — ux-architect:UX_FLOW** → `UX_FLOW_READY`. 산출 = `docs/epics/epic-NN-<slug>/ux-flow.md` (+ 조건부 `docs/design.md` 시스템 토큰). 화면 인벤토리에 `hi-fi 목업 필요` 값을 표시한다.
   - `UX_REFINE_READY` → UX_REFINE 모드로 전환
   - `UX_FLOW_ESCALATE` → 사용자 위임
3. **Step 3 — canvas-design wrapper** — `hi-fi 목업 필요` 가 `필요로 표시된 화면` 만 내부 `canvas-design` 에 넘긴다. canvas-design 은 seed 보장, 메인의 시안 작성, 사용자 PICK, 고른 안의 확정본 전환, `docs/design-variants/screens/<screen-id>.html` 확정본 승격, 보드·진입점·프로토타입 LLM 작성·검증까지 수행한다.
   - 시안은 `docs/design-variants/drafts/<screen-id>-draft<N>.html` 에 [고르기 전 시안](../../docs/plugin/design-variants.md#고르기-전-시안) 기준으로 만든다. 확정본 규격은 사용자가 고른 안을 옮길 때 적용한다.
   - 사용자 PICK NG → 공통 preflight 를 다시 확인한 뒤 메인이 같은 시안을 고친다. round 한도는 없다. 시안이 아니라 화면 흐름·와이어프레임 수정을 요청받으면 원래 모드(UX_FLOW 또는 UX_REFINE)의 ux-architect 로 되돌린다.
   - `PASS` → 확정 목업 경로와 핵심 node-id 매핑을 기록하고 종료
   - `ESCALATE` → 사용자 위임
4. **Step 종료** — `end-run` 뒤 clean 이면 commit/PR → merge → main sync. 후속 구현은 `/impl`.

## 절차 — UX_REFINE

UX_FLOW 와 동일하되:

- **Step 2 = ux-architect:UX_REFINE** (allowed_enums = `UX_REFINE_READY,UX_FLOW_ESCALATE`). 기존 화면 분석 → 개선 와이어프레임 → 대상 epic `ux-flow.md` 해당 화면 섹션만 update. `hi-fi 목업 필요` 열을 유지한다.
- `UX_REFINE_READY` 뒤에는 진행 여부를 묻지 않는다. 메인이 개선 요점을 한 줄로 알리고 바로 다음 단계로 간다. 사용자는 이어지는 시안 PICK 에서 개선 방향을 판단한다. 시안을 제시할 때 PICK 대상이 아닌 화면·흐름의 변경 요약도 함께 보여 준다. 기존 확정본을 그대로 쓰거나 `hi-fi 목업 필요` 화면이 없어 PICK 없이 끝나는 경로는 PR 전에 바뀐 와이어프레임·흐름 요약을 보여 주고 확정본 승인을 1회 받는다.
- 이후 공통 preflight → canvas-design wrapper → 메인의 시안 작성 → 사용자 PICK → 고른 안의 확정본 전환·승격 + 보드·진입점·프로토타입 LLM 작성·검증.

## 절차 — 프로토타입 생성

확정 목업이 이미 있는 프로젝트에서 사람용 프로토타입을 만든다. ux-architect 는 호출하지 않는다. 사용자 PICK 은 작성 전 확인에서 확정 목업 개정이 필요할 때만 받는다. 계약 진본은 [`design-variants.md`의 프로토타입](../../docs/plugin/design-variants.md#프로토타입)이다.

1. **Step 0** — `begin-run ux` (entry_point=ux). 공통 preflight 로 seed 와 `_lib/` 엔진을 보장한다(엔진이 구버전이면 화면 안 클릭 이동·스크롤 표시·끌기 넘기기가 동작하지 않는다).
2. **Step 1 — 입력 확인과 작성 전 확인** — 확정 목업과 ux-flow의 `### 프로토타입` 선언을 읽는다. 선언이 없거나 모호하면 시작·외부 상황을 사용자와 정한다. 이어서 메인이 [작성 전 확인](../../docs/plugin/design-variants.md#작성-전-확인)을 따른다. 확정 목업 개정이 필요하면 canvas-design 개정 경로(시안 → 사용자 PICK → 확정본 전환·승격)를 쓴다.
3. **Step 2 — LLM 작성** — mode 없는 foreground designer가 `prototype.html`을 작성한다. 메인은 직접 고치지 않고 결과를 확인한다. 앱 화면은 확정 목업 iframe, 연결은 기존 node-id의 `proto-map` JSON, 직접 그린 OS 화면·연출은 `data-proto-drawn`으로 표시한다. [작성 규칙](../../docs/plugin/design-variants.md#작성-규칙)을 따른다. 작성 중에는 확정 목업을 수정하지 않는다. 사용자가 개정을 보류한 화면은 미연결 사유와 한계로 보고한다. 작성 중 새로 빠진 확정 목업을 찾으면 Step 1 개정 경로로 돌아간다.
4. **Step 3 — 검증과 수정** — `node "$PLUGIN_ROOT/scripts/design/verify-prototype.mjs" --project-root .` 실행 → 실패 항목 수정 → 재검증까지 designer가 한다. 가능한 환경에서는 `--browser`로 핵심 여정 1회와 브라우저 뒤로를 실행 검사한다. ux-flow 전이와 연결 JSON을 대조한 미연결·도달 불가 화면, [작성 규칙](../../docs/plugin/design-variants.md#작성-규칙)의 작성자 확인 결과, 목업 한계, 미실행 이유를 보고한다.
5. **Step 4 — 입구 갱신** — designer가 확정 목업·ux-flow를 읽어 보드·입구를 LLM으로 작성 → `verify-boards.mjs --project-root .` 검증 → 실패 수정한다. 화면 그림은 확정 목업 iframe만 쓴다.
6. **Step 종료** — `end-run` 뒤 보드·입구 페이지·프로토타입을 한 PR로 올려 merge → main sync.

## 종료 산출

- 확정 목업 경로: `docs/design-variants/screens/<screen-id>.html`
- 보드 진입점: `docs/design-variants/README.md`
- 사람용 프로토타입: `docs/design-variants/prototype.html`
- 핵심 node-id 매핑: `<data-node-id> -> 구현 컴포넌트/상태`
- 부수 화면 text wireframe: `docs/epics/<epic>/ux-flow.md`

## 참조

- 분기 규칙 (결론→다음 / 모드 전환 / cycle / escalate / 후속): [`ux-routing.md`](ux-routing.md)
- 내부 목업 변경 경로: [`canvas-design`](../canvas-design/SKILL.md)
- 공통 절차 mechanics: [`docs/plugin/loop-procedure.md`](../../docs/plugin/loop-procedure.md#진입-모델)
- agent 정의: [`agents/ux-architect.md`](../../agents/ux-architect.md) / [`agents/designer.md`](../../agents/designer.md)
- design 가이드: [`docs/plugin/design.md`](../../docs/plugin/design.md)
