# AGENTS — Common Instructions

작업 규칙 SSOT: [`CLAUDE.md`](CLAUDE.md). 본 파일은 *지침* 일 뿐 규칙을 *재기술하지 않는다*.

## 모든 에이전트(사람 포함) 강제 절차

1. 반드시 **branch → PR → merge** 로 진행한다 (main 직접 commit 금지)
2. **commit 직전**: git pre-commit hook 자동 실행 (main-block). 전체 단위 테스트는 PR CI 가 실행한다. 로컬 테스트 범위는 [`CLAUDE.md` 작업 절차](CLAUDE.md#작업-절차-모든-변경-공통) 2번을 따른다.
3. **PR**: `.github/PULL_REQUEST_TEMPLATE.md` 체크리스트 작성.
4. **검증**: 에이전트가 실행할 수 있는 확인은 사람에게 넘기지 않고 직접 검증한다. 무엇을 사용자에게 남기는지는 [`CLAUDE.md` 작업 절차](CLAUDE.md#작업-절차-모든-변경-공통)를 따른다.

## 금지

- `git commit --no-verify` 등 hook 우회.
- `CLAUDE.md` 외 파일에 작업 규칙 *재기술*. 참조만.

## 환경별 설정

### Claude Code

`.claude/settings.json` 에 PreToolUse hook(`cc-pre-commit.sh`)이 등록되어 브랜치 생성·PR 생성 명령의 이름 형식을 검사한다. main 직접 commit 차단은 아래 git pre-commit hook 이 담당한다.

### 공통 (Claude Code / 외부 에이전트 / 사람)

git pre-commit hook 1회 설치:

```sh
cp scripts/hooks/pre-commit .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
```

이후 모든 `git commit` 이 자동 검사된다.

## 자유서술 방식 패턴 (검증 에이전트)

본 저장소는 [`CLAUDE.md`](CLAUDE.md#dcness-강제-원칙-룰-추가설계-시-가드레일) (자유서술 방식 원칙 — 진행 판정용 결론 줄만 예외) 에 따라 검증 결과를 **자유 prose** 로 emit 한다. 검증 에이전트(impl-validator, architecture-validator, product-acceptance 등) 호출 시:

1. **stdout 으로 prose**: 형식 자유 (markdown / 평문 / 표). harness 가 prose 파일로 저장(`.claude/harness-state/<run_id>/<agent>[-<MODE>].md`).
2. **결론 줄**: 보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
3. **이유 필수**: 결론 근거 = 파일 path + 라인 번호 + 구체적 사실. 추측 금지.
4. **폐기된 컨벤션**:
   - `---MARKER:X---` 마지막 줄 정형 + `MARKER_ALIASES` 폴백 (사다리 자체 폐기)
   - status JSON `@OUTPUT_FILE` / `@OUTPUT_SCHEMA` / `@OUTPUT_RULE` (이전 dcNess 패턴 — JSON 형식도 형식 강제)
   - `preamble.md` 자동 주입 / agent-config 별 layer (자기완결 docs)
   - 모두 사용 금지.

자세한 형식: [`agents/impl-validator.md`](agents/impl-validator.md), [`agents/architecture-validator.md`](agents/architecture-validator.md), [`CLAUDE.md`](CLAUDE.md#dcness-강제-원칙-룰-추가설계-시-가드레일).

orchestrator는 결론 줄의 결정적 판정과 본문 근거를 읽고 다음 호출을 판단한다. [`harness/signal_io.py`](harness/signal_io.py) 는 prose 파일 I/O (`write_prose` / `read_prose`) 만 담당 — `MissingSignal` 은 not_found / empty 단일 normalize.

## 참조

- [`CLAUDE.md`](CLAUDE.md) — 작업 규칙 SSOT
- [`CLAUDE.md`](CLAUDE.md#dcness-강제-원칙-룰-추가설계-시-가드레일) — 자유서술 방식 원칙 현행 SSOT (강제 영역 2 + 안티패턴 4)
- [`PROGRESS.md`](PROGRESS.md) — 현재 상태 / TODO / Blockers
- [`README.md`](README.md) — 프로젝트 개요 + Quick Start
