# 디자인 변형 산출물 계약

> `docs/design-variants/`의 구조·진본·생성·검사 계약 SSOT. 실행 wrapper는 [`../../skills/canvas-design/SKILL.md`](../../skills/canvas-design/SKILL.md)다.

## 북극성

디자인 산출물은 프로젝트 종류와 무관하게 두 질문에 답한다.

- 저니 보드: 사용자가 한 여정에서 어떤 경로로 다니는가
- 변형 전수 보드: 화면이 어떤 모양과 변형을 갖는가

사람의 역할은 agent가 제시한 후보의 PICK과 생성 결과 검수다. 화면·여정·배치 값을 사람이 산출물에 옮겨 적지 않는다.

## 구조

```text
docs/design-variants/
├── index.html
├── README.md
├── boards/
│   ├── journey-<journey-id>.html
│   └── screen-states.html
├── screens/
├── drafts/
└── _lib/
```

| 영역 | 역할 | 소유 |
|---|---|---|
| `screens/` | 화면별 확정본. 화면 그림의 유일한 진본 | designer 후보를 PICK한 뒤 메인이 순수 이동 |
| ux-flow | 화면 인벤토리·전이 개요·여정 선언의 진본 | 설계 단계 agent, 사람 승인 |
| `boards/` | 저니 N개와 변형 전수 1개 | 생성기 |
| `README.md` | cold-start agent용 전체 좌표 | 생성기 |
| `index.html` | 사람용 두 갈래 입구 | 생성기 |
| `drafts/` | PICK 대기 후보 | designer |
| `_lib/` | 서비스 공통 보드 엔진 | plugin 배포본 |

보드와 진입점은 화면 사본이나 자체 계약을 소유하지 않는다. 모든 생성물에는 재생성 명령, 진본 경로, 진본 해시가 들어간다.

## 화면 확정본

- 파일은 `screens/<screen-id>.html`이며 버전 접미사를 쓰지 않는다.
- 모든 변형 블록은 고유한 `data-variant`를 갖는다.
- 변형 축이 있으면 같은 블록의 `data-variant-values`에 `축=값` 쌍을 선언한다. 축 이름과 값 체계는 프로젝트가 정한다.
- 변형이 여러 개면 저니에서 화면을 대표할 블록 하나에 `data-journey-representative="true"`를 선언한다. designer가 사용자 동선의 의미로 선택하며 작성 순서나 `loading`·`ready` 같은 이름에서 추정하지 않는다.
- 첫 축은 전수 보드의 열, 둘째 축은 행, 나머지는 facet으로 파생한다.
- `_lib/only-variant.js`, `_lib/report-size.js`, `_lib/show-ids.js`를 참조한다.
- `#only=<variant>`가 없는 값을 가리키면 눈에 보이는 경고를 표시한다.
- 변형 제목 줄(변형 이름·설명)은 `data-variant` 요소 안에 두거나, 그 변형 하나만 감싼 묶음 요소 안에 변형과 함께 둔다. 여러 변형이 공유하는 부모 바로 아래에 변형과 형제로 둔 제목 줄은 `#only`에서 숨겨지지 않는다.

`#only=<variant>`는 요청한 변형으로 가는 요소 경로만 남긴다. 다른 변형 요소와, 다른 변형을 담은 묶음 요소(제목 줄 포함)는 `!important` 규칙으로 숨긴다. 목업의 author CSS가 변형 요소에 `display`를 주면 브라우저 기본 `[hidden]` 규칙보다 우선하기 때문이다.

확정본은 자연 크기와 변형·축 목록을 부모 보드에 보고한다. 전수 보드는 이 보고로 프레임 격자를 동기화하므로, 보드 파일의 크기나 변형 목록은 진본이 아니다.

- 보고 폭은 body 안 문서 흐름 요소의 오른쪽 끝에 body·html의 오른쪽 margin·border·padding을 더한 값을 포함한다. `scrollWidth`는 넘친 내용의 오른쪽 padding을 포함하지 않아 화면이 칸 오른쪽에 붙고 잘리기 때문이다. `position: fixed`·`absolute` 요소와 그 하위는 뷰포트 크기를 기준으로 놓일 수 있어 이 계산에서 제외한다. 포함하면 보고 폭이 칸 폭을 따라 계속 커진다. `overflow`가 `visible`이 아닌 요소(캐러셀·스크롤 영역)는 자기 경계만 세고 안쪽은 세지 않는다. 안쪽 내용은 그 경계에서 잘려 보이지 않기 때문이다.
- 보드 칸(iframe) 안에서는 스크롤 막대를 그리지 않는다(`scrollbar-width: none`, `::-webkit-scrollbar { display: none }`). 칸은 보고한 자연 크기로 잡혀 스크롤할 내용이 없다. 스크롤 막대가 자리를 차지하는 환경(운영체제 설정 "스크롤 막대 항상 표시")에서는 크기를 맞추기 전에 생긴 세로 막대가 폭을 줄여 가로 막대를 만들고, 가로 막대가 높이를 줄여 세로 막대를 유지한다. 같은 크기는 다시 보고하지 않으므로 이 상태가 풀리지 않는다. 확정본을 iframe 밖에서 직접 열면 스크롤 막대는 그대로 보인다.

designer는 PICK 설명을 HTML 밖의 보고에 둔다. 확정본 형식을 바꾸는 draft 전용 마커나 `draft N` 라벨을 HTML에 넣지 않는다. 승격은 같은 깊이의 `drafts/`에서 `screens/`로 이동하는 것으로 끝나며, 같은 화면의 탈락 후보만 제거한다.

## 여정 선언

각 ux-flow는 자기 epic의 전이 개요를 한 번만 소유한다. 여정 경로는 개요 전이를 순서대로 가리키며 라벨을 복제하지 않는다. 같은 화면쌍에 전이가 여러 개일 때만 라벨 일부로 구분한다.

프로젝트는 ux-flow 안의 `dcness-journey-contract` JSON으로 다음을 선언한다.

- 여정 단위
- 여정 절을 찾는 정규식의 `id` named group
- 이름 소스의 path와 읽기 방식

이름 소스는 표 또는 heading 패턴을 사용할 수 있다. 따라서 스토리, 사용자 목표, URL 흐름, 대화 시나리오가 같은 생성기를 쓴다. 생성기에 `Story N` 같은 프로젝트 관례를 넣지 않는다.

```json dcness-journey-contract
{
  "unit": "user-goal",
  "journeyHeadingPattern": "^Goal (?<id>[a-z0-9-]+)$",
  "nameSource": {
    "kind": "table",
    "path": "ux-flow.md",
    "section": "여정 카탈로그",
    "idColumn": "여정 ID",
    "nameColumn": "이름"
  }
}
```

선언된 여정마다 확정본 사이 전이가 두 개 이상 남으면 보드를 만든다. 확정본 없는 화면의 전이는 사유와 함께 제외한다. 남은 전이가 부족한 여정은 보드와 사람용 카드를 만들지 않고 두 진입점에 사유를 남긴다.

보드 안 노드는 선언 경로에서 마지막으로 등장한 순서로 놓는다. 이 순서는 보드 배치 전용이다. 진입점의 여정 카드와 README 경로 열은 선언된 이동 순서를 첫 전이의 출발 화면부터 보인다(예: `A --> B`, `B --> A` 는 `A → B → A`). 제외된 전이 때문에 이동이 끊기면 끊긴 지점을 `·` 로 구분한다. 같은 화면을 여러 여정이 참조해도 `screens/` 파일은 하나다. 여러 ux-flow가 같은 화면을 참조하고 인벤토리 ID·이름·설명이 서로 다르면 생성기는 경로순 첫 ux-flow의 값을 쓰고 flow 경로와 값을 함께 알린다. 이 차이로 실패하지 않는다. 위치·간격·곡률은 보드 파일에 기록하지 않고 엔진이 경로와 렌더 결과에서 파생한다.

## 생성과 검사

생성기는 plugin이 소유하며 프로젝트로 복제하지 않는다.

| 생성기 | 소유 산출물 |
|---|---|
| `scripts/design/build-journey-boards.mjs` | `boards/journey-*.html` 생성·삭제 |
| `scripts/design/build-screen-states.mjs` | `boards/screen-states.html` |
| `scripts/design/build-design-index.mjs` | `README.md`, `index.html`, 프로젝트 문서의 포인터 한 줄 |
| `scripts/design/ux-flow.mjs` | 세 생성기의 공용 모델 |

각 생성기는 project root 아래의 모든 `docs/epics/**/ux-flow.md`를 합집합으로 읽고 `--check`에서 현재 산출물과 재생성 결과를 비교한다. `--ux-flow`는 경로 검증과 단일 flow 외부 사용을 위한 선택 인자이며, 프로젝트 안의 flow 하나를 지정해도 전역 산출물을 부분 생성하지 않는다. 여정 ID가 여러 flow에서 겹치면 epic 경로를 파일명에 붙여 충돌을 피한다. ux-flow 또는 screen 변경 경로는 세 생성과 세 검사를 함께 수행한다. doc-sync CI도 같은 검사를 실행한다.

전이 개요는 `## 화면 흐름` 아래 mermaid 블록에서 읽는다. 그 제목이 없으면 `stateDiagram` 선언 줄이 있는 첫 mermaid 블록에서 읽는다. 전이 개요가 없는 ux-flow(변경분만 적은 뒤 epic 문서 등)는 건너뛰고 건너뛴 경로를 stderr 에 출력한다. 건너뛴 문서의 화면 인벤토리와 여정 선언도 읽지 않는다. 읽을 수 있는 전이 개요가 프로젝트에 하나도 없으면 생성기는 실패하지 않고 화면 상태 보드와 진입점만 만든다.

다음 누락은 생성을 실패시키지 않는다. 생성기는 stderr 에 경고를 출력하고 계속 생성한다.

- 변형이 여러 개인 화면에 대표 변형 선언이 없음 — 여정 보드에 첫 변형을 쓴다.
- 화면이 helper 3종 중 일부를 참조하지 않음 — 보드는 만들어지지만 그 helper 의 기능(변형 하나만 보이기, 크기 보고, ID 표시)이 그 화면에서 동작하지 않는다.

검사는 다음 drift를 조용히 넘기지 않는다.

- 여정 선언과 보드 파일 목록 불일치
- 개요에 없는 전이 또는 모호한 병렬 전이
- 확정본 없는 화면과 제외 사유
- 변형 마커 누락·중복·축 값 누락
- 대표 변형 선언(`data-journey-representative`)의 중복
- 확정본의 draft 전용 메타와 같은 화면의 잔여 후보
- 보드·진입점의 진본 해시 불일치

## 엔진 배포

seed는 엔진 4파일, 빈 변형 전수 보드, `.gitignore`, `drafts/.gitkeep`만 제공한다. 저니 보드와 두 진입점은 프로젝트 진본을 읽은 뒤 생성한다.

프로젝트는 `_lib/`를 수정하지 않는다. 생성기는 배포본과 다른 엔진을 경고하되 자동 덮어쓰지 않는다. 갱신은 canvas-design에서 명시적으로 수행한다. canvas-design은 실행 1단계에서 배포본과 다른 엔진 파일을 배포본으로 교체한다. 플러그인 업데이트 뒤 기존 프로젝트는 `/ux` 또는 canvas-design을 한 번 거치면 확정 목업을 고치지 않고 새 엔진을 받는다. 기존 단일 `canvas.html` 프로젝트는 강제 마이그레이션하지 않으며, 새 계약으로 전환할 때만 새 구조를 생성한다.

## 진입점

`README.md`는 한 파일만 읽어도 화면·변형·전이·여정·보드·미생성 사유·진본과 파생 관계·draft 의미를 알 수 있게 한다. `index.html`은 같은 모델을 사람용 여정/화면 두 갈래로 표현한다. 보드를 만들지 않은 여정은 두 진입점 모두 여정당 한 행으로 ux-flow 경로·여정 이름·사유·확정본 없는 화면 ID 를 보인다. `index.html` 은 이 표를 접기(`<details>`) 안에 둔다. 확정본 없는 화면 ID 는 그 화면에 확정 목업이 생기면 보드가 생길 수 있는 위치를 알린다.

프로젝트 `CLAUDE.md`와 `docs/index.md`는 `docs/design-variants/README.md`를 가리키는 포인터만 둔다. 생성 진입점에 계약을 손으로 추가하지 않는다.
