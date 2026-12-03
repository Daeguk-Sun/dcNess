# UX Flow

## 화면 인벤토리

| 화면 ID | 화면명 | 역할 | PRD 근거 | hi-fi 목업 필요 | 확정 목업 경로 | 우선순위 |
|---|---|---|---|---|---|---|
|  |  |  |  | 필요/불필요 | 확정본 없음 또는 `docs/design-variants/screens/<screen-id>.html` |  |

## 화면 흐름

```mermaid
stateDiagram-v2
```

```json dcness-journey-contract
{
  "unit": "<프로젝트의 여정 단위>",
  "journeyHeadingPattern": "^Journey (?<id>[a-z0-9-]+)$",
  "nameSource": {
    "kind": "table",
    "path": "ux-flow.md",
    "section": "여정 카탈로그",
    "idColumn": "여정 ID",
    "nameColumn": "이름"
  }
}
```

### 여정 카탈로그

| 여정 ID | 이름 |
|---|---|
|  |  |

### 여정 경로

#### Journey <journey-id>

- <from-alias> --> <to-alias>

### 프로토타입

- 시작: <시작 화면 ID>
- 상황: <사람이 읽을 버튼 이름> → <화면 ID>[#변형] [(겹쳐 띄움)]

## 화면별 정의

### <screen-id>

> 확정 목업(또는 손으로 만든 프로토타입의 그림)이 있는 화면은 얇은 형식이다. `Wireframe`·`Designer Notes` 절을 지우고 그림 기준 한 줄만 남긴다. `상태`는 나타나는 조건만, `Interaction`은 동작 규칙과 AC 매핑만 쓴다.
>
> - 그림 기준: `docs/design-variants/screens/<screen-id>.html`

#### Wireframe

```text
```

#### 상태

- loading:
- empty:
- error:
- success:

#### Interaction

-

#### Designer Notes

-

#### 확정 목업

- 확정 목업 경로: 확정본 없음
- 보드 진입점: 해당 없음 또는 `docs/design-variants/README.md`
- 핵심 `data-node-id`:
  -

## 디자인 시스템

- 기준:
- color:
- typography:
- spacing:
- radius:

## Self Check

| 축 | 결과 |
|---|---|
| 화면 커버리지 |  |
| 흐름 완전성 |  |
| 상태 커버리지 |  |
| interaction 정합성 |  |
| 디자인 시스템 |  |
