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
- `e2e/`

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
| REQ-003 | Story AC | 실제 실행 파일로 메모 두 개를 저장하고 개수를 확인 | `(from AC-001)` | `(JOURNEY) e2e/dcness-journey.json` | receipt outcome=PASS, app_started·journey_executed·assertion.passed=true, AC-001 덮음 |

- journey 선언: `journey_id: notes-count-cli`, `boundary: cli`, `target_ac: ["AC-001"]`
- `acceptance_environment`: `automation: automated`
  - `requirements[0]`: id `notes-cli-ready`, worker 실행 컨텍스트에서 실제 CLI가 저장 위치에 도달하는지 확인, `probe`: `./bin/notes doctor` (timeout 30초), `prepare` 없음
- `harness_paths`: `e2e/dcness-journey.json`, `e2e/count-journey.sh`, `e2e/cleanup.sh`

## 주의사항

- 기존 `add`, `list`, `doctor` 명령의 동작은 바꾸지 않습니다.
