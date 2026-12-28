# impl: 메모 개수 조회 명령 추가

## 무엇을 만드나

- 저장된 메모 개수를 출력하는 `notes count` 명령을 기존 CLI 진입점에 추가한다. 인자는 없고 표준 출력에 개수와 줄바꿈만 쓴다.

## Agent Workability

- owner flow/module: `src/notes/cli.py` (명령 해석과 출력). 저장 파일 조회는 `src/notes/store.py` 의 `NoteStore.all()` 을 쓴다.
- validation path: `tests/test_cli.py`

## Scope

### 수정 허용

- `src/notes/`
- `tests/`

## 수용 기준

| REQ | 내용 | 검증 | 통과 조건 |
|---|---|---|---|
| REQ-001 | 메모 두 개를 저장한 뒤 `count` 가 `2` 를 출력 | `(TEST) python3 -m unittest discover -s tests` | 종료 코드 0 |
| REQ-002 | 메모가 없을 때 `count` 가 `0` 을 출력 | `(TEST) python3 -m unittest discover -s tests` | 종료 코드 0 |

## 구조도

`architecture.md` 는 이미 `src/notes/cli.py` 에 `count` 명령을 포함해 적혀 있고 의존 방향은 `cli → store` 다.
