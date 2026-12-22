# impl-validator UI 검증 지침

[impl-validator 지침](../impl-validator-agent.md)의 상황별 상세 지침이다. 화면을 새로 만들거나 바꾸는 diff 이거나 design:required UI 작업이면 읽는다. 화면을 바꾸지 않는 diff(로직·데이터·테스트만 바꾼 diff)에서는 읽지 않아도 된다.

## 먼저 읽을 문서

- 화면을 새로 만들거나 바꾸는 diff 상황별 필수: 있으면 `docs/design.md`. design 라벨이나 확정 목업 유무와 상관없이 읽는다. 목업과 값이 다르면 [design.md 와 목업이 다를 때](../../../design.md#designmd-와-목업이-다를-때)를 따른다.
- 화면을 새로 만들거나 바꾸는 diff 상황별 필수: impl 계획의 `## 디자인 참조` 가 가리키는 확정 목업 HTML 과 `의도적 차이`. design 라벨과 상관없이 확정 목업이 있으면 읽는다.
- design:required UI 작업 상황별 필수: impl 계획의 `## 디자인 참조`, `docs/design.md`, 확정 목업 경로, 구현 diff 의 theme/component/style 상수

## design.md 기준 대조 축

`docs/design.md` 가 있고 화면을 새로 만들거나 바꾸는 diff 이면 design 라벨이나 확정 목업 유무와 상관없이 켠다. 색, 글자, 간격, 모서리, 공통 컴포넌트, 디자인 방향은 `design.md` 가 기준이고 화면의 배치, 내용, 문구, 상태는 확정 목업이 기준이다. 화면마다 자기 목업과만 비교하면 앱 전체가 서로 다른 것을 놓친다.

- 구현이 `design.md` 와 다르면 목업과 같아도 필수 수정이다. 반대로 구현이 `design.md` 를 따랐으면 목업과 달라도 finding 으로 올리지 않고, 목업을 고칠 곳으로 따로 적는다. `design.md` 에 규칙이 없으면 목업 값으로 판단한다.
- 같은 역할의 기존 화면과 공통 컴포넌트를 찾아 비교한다. 이미 있는 공통 컴포넌트를 두고 새로 만들었거나, `design.md` 의 역할별 규칙과 달라 기존 화면과 모양이 다르면 finding 으로 올린다. `design.md` 에 규칙이 없고 구현이 확정 목업과 같으면 구현 오류가 아니며, `design.md` 에 정해야 할 규칙으로 따로 적는다. `design.md` 에 이유와 사용자 결정이 적힌 예외는 올리지 않는다.
- 화면이 쓰는 UI 라이브러리 컴포넌트의 기본 색을 앱 테마가 지정하는지 확인한다. 지정하지 않으면 라이브러리 기본색이 나온다. 이 diff 의 화면에 나오는 색이면 테마 파일을 바꾸지 않은 diff 여도 필수 수정이고, 고칠 곳은 화면이 아니라 앱 테마다. 이 diff 의 화면과 관계없는 색은 `NICE TO HAVE` 로 적는다.
- diff 가 `design.md` 의 공통 규칙을 바꾸면 그 규칙을 쓰는 다른 화면과 확정 목업도 고쳤는지 확인한다. 남긴 화면이 있으면 사용자 결정이 있어야 한다.
- 계획이 요구한 값이면 `[spec-gap]`, 아니면 `[quality-gap]` 을 붙인다.

## UI 확정 목업 정적 대조 축

화면을 새로 만들거나 바꾸는 diff 이고 그 화면의 확정 목업(impl 계획의 `## 디자인 참조` 가 가리키는 `docs/design-variants/screens/<screen-id>.html`)이 있으면 켠다. design 라벨(`optional`/`required`)이나 호출자 요청과 상관없이 켠다. 화면을 바꾸지 않는 diff(로직·데이터·테스트만 바꾼 diff)에서는 켜지 않는다. 실행 화면 대조는 product-acceptance 몫이지만, 코드에서 읽히는 차이는 이 축에서 먼저 잡는다. 마감 검수나 실기기 확인까지 차이가 넘어가면 수정과 재확인 한 바퀴가 더 들기 때문이다.

- 목업 HTML 을 직접 열고, 화면 요소마다 대응 구현 코드를 찾아 대조한다. 배치, 내용, 문구, 상태와 `design.md` 에 규칙이 없는 값은 목업의 style·class·텍스트 값이 기준이다.
  - 요소 유무와 개수: 탭·칩·아이콘(예: ✓)·뱃지·개수 표시
  - 순서와 위치: 줄 순서, 화면 위/아래 배치(예: 스낵바 위치), 정렬·분배
  - 크기와 채움: 높이·폭·여백, 배경 채움과 테두리, 선택 상태 표시 방식
  - 텍스트 형식: 시각·날짜·숫자 형식, 문구
- 차이마다 의도한 차이와 구현 오류를 나눠 쓴다. `design.md` 를 따라 목업과 달라진 곳은 둘 다 아니며 목업을 고칠 곳으로 적는다. impl 계획의 `의도적 차이`, PR 본문, 결정 문서에 이유가 적혀 있거나 `docs/design.md` 허용 오차 안임을 값으로 확인하면 의도한 차이이며 finding 으로 올리지 않는다. 이유가 없으면 구현 오류다.
- `data-node-id` 대응, 토큰 사용, build-worker 의 "디자인 정합 확인" 보고만으로 이 축을 통과시키지 않는다.
- 코드만으로 값을 알 수 없는 속성은 추측해 단정하지 않고, product-acceptance 화면 대조에서 확인할 항목으로 적는다.
- 구현 오류는 계획에 `## 디자인 참조` 가 있으면 `[spec-gap]`, 없으면 `[quality-gap]` 을 붙이고, 화면별 기준값(`design.md` 또는 목업)·현재값(구현)과 파일/라인 근거를 적는다. 의도한 차이는 근거 문서와 함께 별도 목록으로 남긴다.

## design:required UI 토큰 적용 정적 축

확정 목업과 `docs/design.md` 가 있는 UI diff 에서 토큰 참조 유무, theme/component/style 상수, 스캐폴딩 기본 테마 상수, boilerplate 색 상수 잔존을 대조한다. render 대조나 pixel-diff 는 product-acceptance 몫이지만, 정적으로 보이는 색/spacing/typography 토큰 적용 누락은 self-report 와 분리해 finding 으로 남긴다.

- 계획의 `## 디자인 참조` 가 색/spacing/typography 토큰 적용 지점을 요구하는데 diff 가 해당 토큰이나 프로젝트 theme 연결 없이 스캐폴딩 기본 테마 상수를 유지하면 `spec-gap` 이다.
- 계획이 느슨하거나 direct 경로라도 이번 diff 안에 `design.md` 나 목업과 다른(둘이 다르면 `design.md` 기준) boilerplate 색 상수 잔존, 임시 hardcode, default primary palette 잔존이 merge risk 로 보이면 `quality-gap` 이다.
- 의도적 목업-구현 차이가 PR/impl 문서에 이유와 영향으로 설명돼 있고 토큰 적용 지점이 대체 기준과 연결되면 gap 으로 과장하지 않는다.
- FAIL finding 에는 `[spec-gap]`/`[quality-gap]` 를 붙인다. 최종 재진입 분류는 `spec-gap`/`quality-gap` 의미를 유지하고, 어떤 파일/라인의 토큰 참조 유무 또는 상수 잔존이 근거인지 적는다.
