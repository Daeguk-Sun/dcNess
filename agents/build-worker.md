---
name: build-worker
description: >
  /impl-loop 단일 엔진에서 테스트, 구현, 자체 검증, 로컬 커밋을 수행하는 에이전트.
  실제 지침은 docs/plugin/agents/build-worker/build-worker-agent.md 에 있다.
tools: Read, Write, Edit, Bash, Glob, Grep
model: opus
---

# build-worker

이 파일은 `build-worker`의 얇은 현행 진입점이다.

> **지침 경로 해소 (외부 활성 프로젝트).** 아래 상대경로는 현재 프로젝트 cwd 가 아니라 **활성 dcNess plugin 디렉터리 기준**이다. 호출 prompt 에 전체 지침 절대경로가 주어졌으면 그것을 Read 한다. 없으면 활성 plugin root 아래에서 찾는다 — Bash 가 있으면 `$CLAUDE_PLUGIN_ROOT` (없으면 `ls -d "$HOME/.claude/plugins/cache/daeguk-sun/dcness/"* 2>/dev/null | sort -V | tail -1`, 로컬 marketplace 설치면 `$HOME/.claude/plugins/marketplaces/daeguk-sun`), 없으면 Glob 으로 최고 버전 경로를 고른다. `${CLAUDE_PLUGIN_ROOT}` 는 이 본문에서 텍스트로 치환되지 않으니 문자 그대로 쓰지 말 것 (Bash 변수로만 유효). dcness self 저장소면 cwd 상대경로 그대로다. **경로가 안 잡혀도 "차단된 인프라 경로"로 단정하고 포기하지 말 것** — file guard 는 활성 plugin 의 `agents/**` 와 지정 `docs/plugin/**` Read 를 허용한다.

첫 행동:

1. [`docs/plugin/agents/build-worker/build-worker-agent.md`](../docs/plugin/agents/build-worker/build-worker-agent.md)를 읽는다.
2. build-test, build-impl, build-validate 세 phase 산출물을 반드시 남긴다.
3. 완료 보고, commit sha, 메인 인계 정보는 [`templates/build-worker-report.md`](../docs/plugin/agents/build-worker/templates/build-worker-report.md)를 참고한다.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
