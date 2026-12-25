---
design: optional
story: 1
task_index: 1/1
depends_on: []
---

# 01-count

## 사전 준비

- 읽을 문서:
  - `docs/conventions.md`
  - `docs/epics/epic-01-notes/stories.md`
  - `docs/epics/epic-01-notes/architecture.md`
- 읽을 코드:
  - `src/notes/cli.py`
  - `src/notes/store.py`
  - `tests/test_cli.py`

## 무엇을 만드나

- 구현 대상: 저장된 메모 개수를 출력하는 `notes count` 명령
- 제품 경계: CLI

## 왜 만드나

- Story 1의 AC-001, AC-002를 충족합니다.

## Scope

### 수정 허용

- `src/notes/`
- `tests/`

### 수정 금지

- `bin/`
- `docs/`

## 인터페이스

- `notes count`: 인자 없음. 표준 출력에 개수와 줄바꿈만 씁니다.

## 수용 기준

| REQ | 유형 | 내용 | 출처 | 검증 명령 | 통과 조건 |
|---|---|---|---|---|---|
| REQ-001 | Story AC | 메모 두 개를 저장한 뒤 `count`가 `2`를 출력 | `(from AC-001)` | `(TEST) python3 -m unittest discover -s tests` | 종료 코드 0 |
| REQ-002 | Story AC | 메모가 없을 때 `count`가 `0`을 출력 | `(from AC-002)` | `(TEST) python3 -m unittest discover -s tests` | 종료 코드 0 |

## 주의사항

- 기존 `add`, `list`, `doctor` 명령의 동작은 바꾸지 않습니다.
