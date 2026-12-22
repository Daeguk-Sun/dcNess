# design.md 규격

> **Status**: ACTIVE
> **Scope**: dcness 디자인 시스템 토큰과 `design.md` 파일 규격의 SSOT. 본 문서는 `/design` workflow skill 이 아니라 프로젝트 디자인 토큰 문서의 작성·검증 기준이다. 설계 루프 절차는 [`../../skills/design/SKILL.md`](../../skills/design/SKILL.md)가 소유한다.
> Google `design.md` 공식 spec 채택 + dcness 적용 룰 추가.
> 원본: https://github.com/google-labs-code/design.md `docs/spec.md`

---

## 파일 구조

`design.md` 파일은 두 부분으로 구성된다:

- **YAML 프론트매터**: 머신이 읽는 디자인 토큰
- **마크다운 본문**: 사람이 읽는 설명과 가이드

---

## 프론트매터 스키마 (Google spec `## Schema`)

```yaml
version: <string>          # 선택. 알파 채널용.
name: <string>             # 필수.
description: <string>      # 선택.
colors:
  <token-name>: <Color>
typography:
  <token-name>: <Typography>
rounded:
  <scale-level>: <Dimension>
spacing:
  <scale-level>: <Dimension | number>
components:
  <component-name>:
    <token-name>: <string | token-reference>
```

**타입 정의**

| 타입 | 형식 |
|---|---|
| `Color` | `#` 로 시작하는 16진수 색상 코드 |
| `Typography` | `fontFamily` / `fontSize` / `fontWeight` / `lineHeight` / `letterSpacing` / `fontFeature` / `fontVariation` |
| `Dimension` | `px` / `em` / `rem` 단위 포함 문자열 |
| `token-reference` | `{path.to.token}` 형식 (아래 [토큰 참조 문법](#토큰-참조-문법-google-spec-design-tokens) 참조) |

---

## 토큰 참조 문법 (Google spec `# Design Tokens`)

```
{path.to.token}
```

- 프론트매터 안에서 다른 토큰을 가리킬 때 사용.
- `components` 섹션에서는 복합 토큰도 참조 가능. 예: `{typography.label-md}`
- 참조 대상이 프론트매터에 실재해야 함 — 유효하지 않은 참조는 impl-validator 가 오류로 처리 ([토큰 참조 무결성 검증](#토큰-참조-무결성-검증)).

---

## 본문 섹션 순서 (Google spec `# Sections` → `### Section Order`)

| 순서 | 영문 헤더 | 한글 표기 |
|---|---|---|
| 1 | Overview | 개요 (브랜드 & 스타일) |
| 2 | Colors | 색상 |
| 3 | Typography | 타이포그래피 |
| 4 | Layout | 레이아웃 & 간격 |
| 5 | Elevation & Depth | 고도 & 깊이 |
| 6 | Shapes | 도형 |
| 7 | Components | 컴포넌트 |
| 8 | Do's and Don'ts | 권장 사항 및 금지 사항 |

헤더는 영문을 기준으로 하며 한글 병기는 선택.

---

## dcness 적용 룰

### 조건부 read

UI 없는 프로젝트 (dcness self 포함) 에서 `design.md` 미존재 시 silent skip.
agent 는 파일 부재를 오류로 처리하지 않는다.

### design.md 와 목업이 다를 때

| 대상 | 기준 |
|---|---|
| 색, 글자, 간격, 모서리, 공통 컴포넌트, 디자인 방향 | `docs/design.md` |
| 화면의 배치, 내용, 문구, 상태 | 확정 목업 |

- `design.md` 에 해당 규칙이 없으면 목업 값을 따른다.
- 구현과 검수는 항목마다 위 표로 기준값을 먼저 정하고, 구현을 그 값과 비교한다. 아래에서 "기준값"은 이 값을 뜻한다.
- 구현이 `design.md` 를 따랐다면 목업과 달라도 구현 오류가 아니다. 목업을 고칠 곳으로 보고한다. 구현이 `design.md` 와 다른 목업 값을 따랐다면 구현을 고친다.
- 사용자가 목업에서 새 값을 골랐으면 `design.md` 를 먼저 고친 뒤 구현한다.

### 역할별 규칙과 공통 컴포넌트

- 목록 행, 카드, 버튼, 선택 표시, 확인 창, 빈 화면처럼 여러 화면에 나오는 요소는 화면 이름이 아니라 역할로 규칙을 한 번만 정한다. "메시지 목록 이름 14px, 연락처 목록 이름 18px"처럼 화면마다 값을 적으면 같은 역할의 화면이 서로 달라진다.
- 한 화면만 다르게 해야 하면 이유와 사용자 결정을 함께 적는다.
- 앱에 구현한 공통 컴포넌트가 있으면 코드 이름을 역할 옆에 적는다. 구현할 때는 이 컴포넌트를 먼저 쓴다. 맞는 것이 없고 여러 화면에 쓸 요소면 공통 컴포넌트로 만들고 이름을 적는다.
- `design.md` 전체는 ux-architect 가 쓰고 고친다. `/impl` 에서 사용자가 공통 규칙 변경을 지시했거나 공통 컴포넌트를 새로 만들었으면 메인이 같은 PR 에서 `design.md` 에 반영한다. 다른 agent 는 필요한 변경을 보고한다.

### 앱 테마의 모든 색 연결

UI 라이브러리는 앱 테마에서 지정하지 않은 색을 자기 기본값으로 채운다. 예를 들어 Material 3 의 확인 창, 메뉴, 시계판, 스위치는 연보라색으로 나온다. 코드에는 그 색이 적혀 있지 않아 색 이름을 검색해도 찾을 수 없다.

- 앱 테마를 처음 만들거나 고칠 때 라이브러리가 제공하는 모든 색을 `design.md` 의 색에 연결한다. 라이트와 다크를 모두 지원하면 둘 다 연결한다.
- 기본 색이 화면에 나오면 그 화면의 색만 덮어쓰지 않고 앱 테마에서 고친다.

### 공통 규칙을 바꿀 때

그 규칙을 쓰는 화면과 확정 목업을 찾아 같은 작업에서 모두 고친다. 이미 정한 `design.md` 값에 목업을 맞추는 수정은 사용자 PICK 을 다시 받지 않는다. 한 번에 고치기 어려우면 남은 화면을 사용자에게 알리고 어떻게 나눌지 정한다.

### Static HTML 시안 / design-variants 규약

확정본·저니·화면 변형·draft·엔진의 구조와 생성 계약은
[`design-variants.md`](design-variants.md)가 소유한다. 본 문서는 디자인 토큰 규격만
소유하며 산출물 폴더 계약을 반복하지 않는다.

designer 산출물은 `docs/design-variants/drafts/<screen-id>-draft<N>.html` 형태의 static
HTML 단일 파일이다. 별도 build, dev server, 프레임워크 런타임을 요구하지 않는다.
사용자 PICK 뒤 내부 `canvas-design` 절차가 확정본 이동과 파생 산출물 재생성을 수행한다.

`/ux` 는 구현 없이 목업과 흐름을 먼저 탐색하는 utility 이며, 같은 `canvas-design` 절차를 따른다. `ux-flow.md` 화면 인벤토리는 `hi-fi 목업 필요` 열에 `필요/불필요` 를 표시하고, designer 는 `필요` 화면만 draft 로 만든다. 부수 화면은 text wireframe 으로 충분하며 전 화면 일괄 목업화하지 않는다.

HTML 시안은 다음을 포함한다:

- `:root` CSS custom property 토큰
- 주요 화면/컴포넌트의 `data-node-id`
- 기본/hover/focus/disabled/empty/error 등 필요한 상태 표현

build-worker 는 제품 코드를 구현할 때 `docs/design.md`, 확정 목업 경로, `data-node-id` 를 디자인 정합 기준으로 삼고, 기준값과 다르게 만든 곳은 이유와 함께 보고한다.

### 토큰 참조 무결성 검증

`{colors.X}` 등 참조가 프론트매터에 실재해야 함.
**검증 담당**: `agents/impl-validator.md` (코드 검증 단계의 체크 항목).
`architecture-validator` 는 본 검증 비대상.

### 외부 import 1회 변환

VoltAgent ecosystem (getdesign.md) 등 외부 `design.md` 가져올 때 LLM 1회 변환으로 dcness 룰 정합.
호환 변환 레이어 별도 신설 없음.

### 권장 토큰 이름 (Google spec `# Recommended Token Names (Non-Normative)`)

표준 권장 이름을 따르면 외부 ecosystem import / export 호환성이 높아진다. 다른 이름도 spec 상 허용.

**colors**: `primary` / `secondary` / `tertiary` / `neutral` / `surface` / `on-surface` / `error`

**typography**: `headline-display` / `headline-lg` / `headline-md` / `body-lg` / `body-md` / `body-sm` / `label-lg` / `label-md` / `label-sm`

**rounded**: `none` / `sm` / `md` / `lg` / `xl` / `full`

---

## 알 수 없는 내용 처리 (Google spec `# Consumer Behavior for Unknown Content`)

| 시나리오 | 처리 방식 |
|---|---|
| 알 수 없는 섹션 헤딩 | 보존 (무시하지 않음) |
| 알 수 없는 토큰 이름 | 값이 유효하면 허용 |
| 알 수 없는 컴포넌트 속성 | 경고와 함께 허용 |
| 중복 섹션 헤딩 | 오류 — 거부 |

---

## 사용 예시

아래는 새 프로젝트에서 처음 만들 때 쓰는 최소 구성이다. `<...>` 는 앱에 이미 있는 테마나 사용자가 정한 값으로 채운다. 정한 값이 없으면 그대로 두고 사용자에게 알린다.

```markdown
---
name: MyApp
colors:
  primary: "<#RRGGBB>"
  on-surface: "<#RRGGBB>"
  surface: "<#RRGGBB>"
typography:
  body-md:
    fontFamily: "<서체>"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.43
components:
  list-row:
    title: "{typography.body-md}"
---

## Overview

<누가 어떤 상황에서 쓰는 앱인지, 그래서 화면이 어떤 느낌이어야 하는지 두세 문장>

## Colors

- `primary`: 주요 액션, 버튼 배경
- `on-surface`: 본문 텍스트
- `surface`: 배경 기본값

## Components

- 목록 행 (`list-row`, 코드 이름 `<컴포넌트 이름>`): 모든 목록 화면이 같은 규칙을 쓴다.
```

> `init-dcness` 실행 시 본 예시를 프로젝트에 inline 으로 embed 한다.

---

## AI 슬롭 안티패턴 (Don'ts)

[본문 섹션 순서](#본문-섹션-순서-google-spec-sections-section-order) 표의 8번 "Do's and Don'ts" 위치에서 **Don'ts** 카탈로그. designer / build-worker 가 UI 작업 시 본 항목 회피 의무 — 위반 시 impl-validator 가 grep 으로 검출 후 보고 (강제 X, 경고).

| 금지 사항 | 이유 |
|-----------|------|
| `backdrop-filter: blur()` (glass morphism) | AI 템플릿의 가장 흔한 징후. 도구 UI 라면 불필요한 장식 |
| 배경 그라데이션 텍스트 (`gradient-text`) | AI 가 만든 SaaS 랜딩의 1번 특징. 가독성 저하 |
| "Powered by AI" 배지 / "AI-driven" 카피 | 기능이 아니라 장식. 사용자 가치 0 |
| `box-shadow` 글로우 애니메이션 (네온 글로우) | AI 슬롭의 강한 신호. 도구 답지 않음 |
| 보라·인디고 브랜드 색상 ("AI = 보라색" 클리셰) | 프로젝트 정체성 부재 시 default 로 흘러가는 함정 |
| 모든 카드에 동일한 `rounded-2xl` (균일 둥근 모서리) | 균일성은 템플릿 느낌. 위계 없음 |
| 배경 gradient orb (`blur-3xl` 원형 / blob) | 모든 AI 랜딩 페이지에 있는 장식. 의미 0 |

### 적용 원칙

- **도구처럼 보여야 한다** — 마케팅 페이지가 아니라 매일 쓰는 대시보드. 화면 = 기능 전달, 장식 = 최소.
- **위계 = 사이즈 + 굵기 + 간격** — 그라데이션 / 글로우 / blur 로 만들어진 위계 X. 본문 가독성이 우선.
- **클리셰 회피** — 위 7 항목은 *AI가 만든 모든 SaaS* 의 공통 신호. 회피만 해도 80% 슬롭 회피.

> 출처: jha0313/harness_framework `docs/UI_GUIDE.md` 의 안티패턴 표 dcness 정합 흡수 (이슈 #309).
