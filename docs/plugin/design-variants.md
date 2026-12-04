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
├── prototype.html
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
| `prototype.html` | 사람이 눌러 보며 시나리오를 검수하는 프로토타입 | designer 또는 메인 LLM |
| `drafts/` | PICK 대기 후보 | designer |
| `_lib/` | 서비스 공통 보드 엔진 | plugin 배포본 |

보드와 진입점은 화면 사본이나 자체 계약을 소유하지 않는다. 생성기가 소유한 산출물에는 재생성 명령, 진본 경로, 진본 해시가 들어간다.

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

## 프로토타입

화면 그림의 진본은 확정 목업 하나다. designer 또는 메인 LLM이 확정 목업과 ux-flow를 읽고 `prototype.html`을 작성한다. 스크립트는 검증만 한다. UI 배치·사람용 이름·선택 창·외부 상황·시작 화면의 의미를 정규식 생성기로 추론하지 않는다.

- 앱 화면은 `screens/<screen-id>.html#only=<variant>&device=1` iframe으로만 표시한다. iframe의 `src`는 실행 코드가 연결 JSON에 따라 설정할 수 있다. 마크업을 복사하거나 다시 그리지 않는다. 확정 목업은 수정하지 않는다.
- 확정 목업에 없는 OS 화면·권한 창·알림 배너·스낵바 등은 직접 그릴 수 있다. 각 요소/컨테이너에 `data-proto-drawn="휴대폰 알림 배너"`처럼 사람이 읽는 설명 또는 `data-proto-drawn="@이름"`을 붙인다. 동적으로 채우는 컨테이너도 미리 표시한다. 앱 목업 부재는 그려서 덮지 말고 보고한다.
- 사람에게 보이는 이름·버튼·선택지에 화면 ID·`OS_` 별칭·개발용 문구를 쓰지 않는다. `names`와 선택지 문구는 LLM이 사람용으로 작성한다.
- 화면 사이 데이터 반영·입력 처리는 필수 구현 범위가 아니다. 예시 인물이 화면마다 다르거나 필요한 목업이 없으면 시연의 한계로 보고한다.

### 기기 화면 표시

확정본의 각 변형에서 기기 화면 요소에 `data-device-frame`을 둔다. `device=1`에서는 `_lib/only-variant.js`가 그 요소와 조상만 남기고 설명·Show IDs·바깥 여백을 숨긴다. `_lib/report-size.js`는 기기 화면 크기를 보고한다. 보드·직접 열기는 기존 모드를 유지한다. 표시가 없는 기존 확정본은 변형 전체가 보이므로 작성자가 한계를 보고한다.

스크롤할 영역은 실제 앱처럼 `overflow-y: auto`와 유효한 높이 제약을 선언한다. 폰 틀의 `overflow: hidden`만으로 스크롤 영역을 대신하지 않는다. 버튼·확인창의 각 선택지·탭 각각·칩 각각은 서로 다른 `data-node-id`를 갖는다. 하나의 ID로 여러 클릭 지점을 묶지 않는다.

### 연결 JSON과 클릭 메시지

`prototype.html` 안에 `<script type="application/json" id="proto-map">` 하나를 둔다. 연결의 실행 코드도 LLM이 작성하며 아래 의미를 따른다. 검증기는 연결 목록을 읽어 실존·그래프를 검사하고 실행 코드를 생성하지 않는다.

```json
{
  "start": "home#ready",
  "sources": {"screens/home.html": "확정본 원문 바이트의 SHA-256 전체 hex"},
  "names": {"home": "홈", "@permission": "권한 안내"},
  "links": [
    {"from": "home#ready", "node": "home.open*", "to": ["@permission>home#ready", "back"], "choices": ["허용", "뒤로"], "replace": false}
  ],
  "situations": [{"name": "권한 요청", "to": "@permission"}],
  "autos": [{"from": "@permission", "to": "home#ready", "after": 1500, "reset": false}],
  "resetOn": ["home#ready"]
}
```

- `start`: 실존하는 단일 화면/변형 또는 직접 그린 화면. `sources`: 모든 `screens/*.html`의 상대경로와 SHA-256. LLM이 확정본을 읽고 작성/수정한 시점의 해시를 기록한다. 검증기는 이를 자동 갱신하지 않는다.
- `from`: 화면 ID(모든 변형에 적용), `화면#변형`(해당 변형에만 적용), `@이름`(인자와 무관하게 해당 화면에 적용), `@이름:매개변수`(해당 인자에만 적용) 중 하나. `links`의 `choices`와 `autos`도 같은 `from` 범위를 따른다. `node`는 해당 범위의 기존 node-id이며 `*`만 와일드카드로 허용한다. 같은 화면의 다른 변형에만 있는 ID는 연결할 수 없다.
- `to`: 단일 문자열 또는 목적지 문자열 배열. `화면#변형`을 권장한다. 변형을 생략하면 유일한 변형 또는 `data-journey-representative="true"` 변형을 쓴다. 대표가 불명확하면 실패한다.
- `choices`: `to` 배열과 길이가 같은 사람용 문구 배열. 또는 `{label, to}` 객체 배열도 허용한다. `replace: true`는 현재 history 항목을 교체한다.
- 특수 목적지 `back`은 직전 방문으로, `undo`는 진행 중 연출을 취소하고 이전 상태로, `return`은 외부 상황 진입 전 앱 화면으로 복귀한다. 이력 처리는 작성한 실행 코드가 소유한다. 정적 검사는 이 셋의 도착 화면을 추측해 미연결 전이를 지우지 않는다.
- `@이름`은 직접 그린 화면이다. `@이름:매개변수`도 허용한다. 콜론 뒤는 실행 코드가 해석하는 불투명한 인자이며 쉼표·세로줄·공백도 허용한다(예: `@call:예시|000`, `@perm:role,calllog`, `@sys:설정`, `@toast:안내`). `data-proto-drawn="@이름"`이면 인자를 제외한 이름으로 실존·node-id 범위를 검사한다. `names`와 `resetOn`에서도 같은 이름으로 실존을 검사한다. 기본 `links`·`autos`는 인자가 있는 상태에도 적용하지만, `>`의 후속 경로는 인자를 포함한 상태별로 보존하며 다른 인자의 경로와 합치지 않는다. 설명으로 표시한 동적 컨테이너이면 목적지의 실제 렌더링은 브라우저 여정에서 확인한다. `>`는 순서대로 이동/연출할 목적지들을 연결한다. 예: `@permission:알림>home#ready`. `>`와 `#`는 구분자이므로 ID에 사용하지 않는다.
- `names`: 화면/변형/직접 그린 화면의 사람용 이름. `situations`: 항상 진입할 수 있는 외부 상황(`name` 또는 `label`, `to`; 배너 등 추가 연출 필드는 LLM이 정의). `autos`: `from` 진입 후 `after` 밀리초에 `to`로 이동하며 `reset`은 이력을 비우는 선택 boolean. `resetOn`: 진입할 때 이력을 비울 대상 목록.
- 엔진은 클릭한 요소부터 조상 순서의 중복 없는 ID 목록을 `{type: 'dcness-click', nodes: ['안쪽-id', '바깥-id']}`로 부모에 알린다. ID가 없거나 최상위 창이면 알리지 않는다. 부모는 `event.source === iframe.contentWindow`를 확인하고 현재 화면/변형과 node 패턴을 대조한다. 안쪽에서 먼저 일치한 연결을 사용한다. 목적지는 확정본 속성으로 기록하지 않는다.

### 검증 명령과 출력

```sh
node "$CLAUDE_PLUGIN_ROOT/scripts/design/verify-prototype.mjs" --project-root .
node "$CLAUDE_PLUGIN_ROOT/scripts/design/verify-prototype.mjs" --project-root . --browser
```

Node 표준 라이브러리만으로 정적 검사를 실행한다. `--ux-flow <경로>`는 공용 flow 탐색과 동일하게 동작한다. stdout은 정렬·중복 제거한 JSON 보고(`errors`, `warnings`, `unconnected`, `unreachable`, `drawn`, `browser`)다. 오류가 있으면 stderr에도 이유를 쓰고 종료코드 1, 없으면 0이다.

- 실패: 시작·연결 node-id·도착 화면/변형 실존, iframe URL/기기 모드, 확정본 마커/마크업 복사, 정적 HTML과 JSON 사람용 이름의 화면 ID·`OS_` 노출, 기록된 확정 목업 해시 변경/삭제(재작성 필요).
- 경고: 해시 미기록은 변경 여부를 확인할 수 없다는 뜻이며 변경으로 판정하지 않는다. 설명형 직접 그린 컨테이너의 목적지와 `src`를 실행 중 설정하는 iframe은 정적 검사로 동작을 증명할 수 없어 실행 확인 대상으로 보고한다. 빈 `src` 자체는 실패가 아니며, `srcdoc`과 잘못된 정적 URL은 실패한다.
- 목록: ux-flow의 연결되지 않은 화면쌍(라벨 유무와 무관), 시작에서 도달 못 하는 확정 화면, 직접 그린 요소의 설명/식별자. `OS_<이름>`은 같은 이름의 `@<이름>`과 대조한다. 다른 이름의 OS 별칭이나 실행 코드가 소유하는 history 복귀는 의미를 추측하지 않으므로 미연결 목록에 남을 수 있으며 사람의 대조가 필요하다. 직접 그린 중간 화면의 인자를 보존해 서로 다른 연출의 후속 경로가 합쳐지지 않게 한다. 시작·모든 출발·모든 도착(외부 상황 목적지와 인자 상태 포함)을 먼저 수집한 동일 상태 집합에 기본 연결·선택지·자동 이동과 외부 상황을 적용한 뒤 변형별 도달성과 미연결을 계산한다. 도착 전용 상태와 이력 복귀만 선언한 출발 상태도 외부 상황에 진입할 수 있으며 상황 선언 순서는 결과에 영향을 주지 않는다. `resetOn`은 실행 이력을 비우며 정적 이동 간선을 추가하지 않는다. 동일 화면쌍의 서로 다른 조건 완성도와 history 의존 복귀는 LLM/여정 smoke가 확인한다. 외부 별칭과 직접 그린 이름이 다르면 미연결 목록에 남으므로 작성자가 대응 이유를 설명한다.
- 선택 `--browser`: Playwright가 설치되어 있으면 로컬 HTTP로 열어 초기 로드의 `console.error`·미처리 page error·동적 표시 문구를 검사한다. 없으면 `browser`에 미실행 이유를 남긴다. 설치되어 있으나 실행 실패면 오류다. 이후 클릭·자동 이동·iframe 내부의 동적 문구는 LLM이 프로젝트 여정 smoke로 확인한다.
- 정적 마크업 복사는 확정본 식별 속성과 상당 길이의 동일 fragment를 검사한다. 스크립트로 다시 그리거나 식별자를 지운 변형 복사는 정적 검사만으로 완전히 판정할 수 없으므로 작성자/검수자가 앱 iframe 원칙을 함께 확인한다.

작성 → 검증 → 실패 수정 순서로 진행한다. 재작성 알림에는 목업의 변경 내용을 반영한 뒤 해시를 갱신한다. 미연결·도달 불가 목록을 숨기지 말고 사유와 함께 보고한다. 브라우저를 실행할 수 없는 환경에서는 미실행 이유를 남긴다. 이전 규칙 기반 프로토타입은 LLM이 이 계약으로 새로 작성하며, 확정 목업에 이동용 속성을 보강하는 절차는 사용하지 않는다.

### 프로토타입 선언

ux-flow의 `### 프로토타입` 선언은 유지한다. LLM은 시작 화면과 외부 상황의 의미를 읽어 JSON 및 실행 코드에 반영한다. 충돌이나 모호함은 사용자에게 확인한다.

```markdown
### 프로토타입

- 시작: home#ready
- 상황: 새 문자 받기 → @notification (겹쳐 띄움)
```

### 손으로 만든 프로토타입

확정 목업보다 먼저 만든 프로토타입은 확정 목업 후보를 위한 `user-provided` 입력이다. 확정 뒤에는 LLM이 확정 목업 iframe 기반 `prototype.html`을 작성해 사람용 검수 화면으로 사용한다. 이전 입력 파일은 다른 이름으로 보존한다.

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
| `scripts/design/verify-prototype.mjs` | LLM 작성 `prototype.html` 검증(파일 변경 없음) |
| `scripts/design/ux-flow.mjs` | 생성기의 공용 모델 |

프로토타입은 위 [검증 명령과 출력](#검증-명령과-출력)을 따른다.

각 생성기는 project root 아래의 모든 `docs/epics/**/ux-flow.md`를 합집합으로 읽고 `--check`에서 현재 산출물과 재생성 결과를 비교한다. `--ux-flow`는 경로 검증과 단일 flow 외부 사용을 위한 선택 인자이며, 프로젝트 안의 flow 하나를 지정해도 전역 산출물을 부분 생성하지 않는다. 여정 ID가 여러 flow에서 겹치면 epic 경로를 파일명에 붙여 충돌을 피한다. ux-flow 또는 screen 변경 경로는 보드·진입점 생성기 3종의 생성/검사와 프로토타입 LLM 작성/검증을 함께 수행한다. doc-sync CI도 같은 검사를 실행한다.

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

seed는 엔진 4파일, 빈 변형 전수 보드, `.gitignore`, `drafts/.gitkeep`만 제공한다. 저니 보드와 두 진입점은 생성기로, 프로토타입은 LLM이 프로젝트 진본을 읽은 뒤 작성한다. 엔진 `only-variant.js` 는 프로토타입 안에서 클릭한 node-id 목록을 부모에게 알리고 기기 모드를 적용하며, `report-size.js` 는 기기 화면 크기를 보고한다. 엔진을 동기화하지 않은 기존 프로젝트에서는 화면 안 클릭 이동과 기기 모드가 동작하지 않는다.

프로젝트는 `_lib/`를 수정하지 않는다. 생성기는 배포본과 다른 엔진을 경고하되 자동 덮어쓰지 않는다. 갱신은 canvas-design에서 명시적으로 수행한다. canvas-design은 실행 1단계에서 배포본과 다른 엔진 파일을 배포본으로 교체한다. 플러그인 업데이트 뒤 기존 프로젝트는 `/ux` 또는 canvas-design을 한 번 거치면 확정 목업을 고치지 않고 새 엔진을 받는다. 기존 단일 `canvas.html` 프로젝트는 강제 마이그레이션하지 않으며, 새 계약으로 전환할 때만 새 구조를 생성한다.

## 진입점

`README.md`는 한 파일만 읽어도 화면·변형·전이·여정·보드·미생성 사유·진본과 파생 관계·draft 의미를 알 수 있게 한다. `index.html`은 같은 모델을 사람용 여정/화면 두 갈래로 표현하고, 사람의 첫 입구로 `prototype.html` 링크를 맨 위에 둔다. 보드를 만들지 않은 여정은 두 진입점 모두 여정당 한 행으로 ux-flow 경로·여정 이름·사유·확정본 없는 화면 ID 를 보인다. `index.html` 은 이 표를 접기(`<details>`) 안에 둔다. 확정본 없는 화면 ID 는 그 화면에 확정 목업이 생기면 보드가 생길 수 있는 위치를 알린다.

프로젝트 `CLAUDE.md`와 `docs/index.md`는 `docs/design-variants/README.md`를 가리키는 포인터만 둔다. 생성 진입점에 계약을 손으로 추가하지 않는다.
