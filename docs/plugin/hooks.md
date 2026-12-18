# Hooks SSOT — 3-layer enforcement map

> **Status**: ACTIVE
> **Scope**: `/init-dcness` 로 활성화된 사용자 프로젝트에서 dcNess 가 어떤 시점에 무엇을 막는지 설명한다.
> **Cross-ref**: [`CLAUDE.md`](https://github.com/Daeguk-Sun/dcNess/blob/main/CLAUDE.md#dcness-강제-원칙-룰-추가설계-시-가드레일) (대원칙), [`terms.md`](terms.md) (사용자-facing 용어), [`harness/agent_boundary.py`](../../harness/agent_boundary.py) (권한 매트릭스). 순서 차단 훅 진본 = 본 문서 [catastrophic-gate.sh](#catastrophic-gatesh).

dcNess 의 강제 영역은 두 가지뿐이다.

1. **작업 순서** — agent 시퀀스 + retry 전제
2. **접근 영역** — 파일 경계 + 외부 상태 변경 차단

진행 판정용 결론 줄은 harness가 읽는 약속이며, 그 외 prose 형식, handoff 형식, preamble, marker, status JSON, flag 는 agent 자율이다. 이 문서는 위 두 강제 영역이 실제 실행 환경에서 어느 레이어에 걸려 있는지 보여준다.

## 한눈 요약

| Layer | 실행 주체 | 발화 시점 | 주 역할 | 대표 차단 |
|---|---|---|---|---|
| **1. runtime hooks/helpers** | Claude Code plug-in hook + dcness helper/wrapper | Claude 가 tool 을 쓰기 전/후, helper step 시작, headless worker 종료, sub-agent 종료, 메인 응답 종료 | 작업 순서, 파일 경계, TDD, run state 보존 | 잘못된 agent 순서, out-of-bound file write, test 없는 TS/JS 구현 |
| **2. git hooks** | local git | commit / checkout / push lifecycle | 로컬 git 조작 조기 차단 | 커밋 제목 위반, main 직접 push, 브랜치명 위반 |
| **3. CI/CD workflows** | GitHub Actions | PR / issue / merge event | 로컬 우회와 원격 상태 drift 검증 | PR 제목/body 위반, 문서 경로 위반, Project lifecycle drift |

주의: CI workflow 파일이 설치되어 실행되는 것과 branch protection 또는 ruleset 의 required check 로 merge 를 막는 것은 별개다. 활성 프로젝트에서 hard merge gate 로 쓰려면 해당 repo 의 GitHub 설정에서 required check 로 연결해야 한다.

## Layer 1 — CC hooks

등록 SSOT: [`hooks/hooks.json`](../../hooks/hooks.json). Claude Code 가 plug-in 활성 시 이 파일을 읽어 hook 을 등록한다. 모든 wrapper 는 `CLAUDE_PLUGIN_ROOT` 를 기준으로 plug-in 코드를 찾고, 현재 프로젝트가 dcNess 활성 whitelist 에 없으면 즉시 no-op 한다.

| Hook | Event / matcher | 언제 | 하는 일 | 차단 |
|---|---|---|---|---|
| `session-start.sh` | `SessionStart` | 새 세션, resume, `/clear` 직후 | sid/live state 초기화 + 활성 안내 inject | X |
| `catastrophic-gate.sh` | `PreToolUse / Agent` | sub-agent 호출 직전 | 작업 순서 보호 + 진행 순서 검사 | O |
| `subagent-start-lifecycle.sh` | `SubagentStart` | 실제 sub-agent spawn 직후 | Agent step 시작 + 동적 context 주입 | X |
| `file-guard.sh` | `PreToolUse / Edit|Write|NotebookEdit|Read|Bash|mcp__.*` | file/bash/MCP tool 호출 직전 | agent 별 파일 경계 + 외부 변경 차단 목록 검사 + 메인의 PR 본문·제목 사전 검사 + 로컬 lint-build-test 우회 차단 | O |
| `tdd-guard.sh` | `PreToolUse / Edit|Write|NotebookEdit|Bash` | 파일 수정 직전 | project-local generated TDD hook 우선 실행, 없으면 TS/JS fallback 으로 매칭 test 존재 확인 | O |
| `worktree-files.sh` | `PostToolUse / EnterWorktree` | `EnterWorktree` 성공 직후 | 커밋하지 않은 하네스 파일을 새 worktree 에 main worktree 원본 링크로 연결 | X |
| `post-agent-clear.sh` | `PostToolUse / Agent` | Agent tool 성공 결과 직후 | completed foreground prose + receipt 기록, 비동기 실행은 step 유지 | X |
| `post-agent-failure.sh` | `PostToolUseFailure / Agent` | Agent tool 실패 직후 | step abort + 복구 진단 | X |
| `subagent-stop-clear.sh` | `SubagentStop` | sub-agent 컨텍스트 종료 직후 | 최종 응답으로 receipt 기록(비동기 실행 포함) + active agent clear 보강 | X |
| `stop-end-run.sh` | `Stop` | 메인 응답 종료 시 | end-run 누락 안내 + 마감 검증 순서 진단 | 조건부 재발화 |
| `session-end-close-run.sh` | `SessionEnd` | 세션 종료 시 | 그 세션 메인이 연 run 중 닫을 수 있는 run 종료 | X |

### CC hook 공통 실행 패턴

```bash
set -uo pipefail
export PYTHONPATH="${CLAUDE_PLUGIN_ROOT:-.}:${PYTHONPATH:-}"
python3 -m harness.session_state is-active >/dev/null 2>&1 || exit 0
CC_PID=$PPID
python3 -m harness.hooks <handler> --cc-pid "$CC_PID"
```

PreToolUse 차단 hook 은 정책 위반만 `exit 2` 로 내보낸다. Claude Code 에서 `exit 2` 는 tool 호출을 막고 stderr 를 모델에게 보여준다. import 오류나 hook 자체 오류는 fail-open 쪽으로 처리해 hook 버그가 전체 작업을 과차단하지 않게 한다.

Fail-open 관측성: 미활성 프로젝트 no-op, main Claude turn, active run 밖 Agent 호출처럼 예상된 benign skip 은 조용히 통과한다. 반대로 활성 프로젝트에서 enforcement hook 이 payload 파싱 실패, session id 부재, state read/write 오류, handler 비정상 종료 때문에 검사를 평가하지 못하고 allow 한 경우는 `<project>/.claude/harness-state/fail-open-events.jsonl` 에 structured event 로 남긴다. `dcness-helper status` 의 `hook fail-open 진단` 항목은 최근 24시간 count 와 reason category 를 WARN 으로 보여준다.

Guard hit 관측성: 정책 위반을 실제로 차단한 경우는 `<project>/.claude/harness-state/guard-telemetry.jsonl` 또는 active run의 `guard-telemetry.jsonl`에 최소 `guard_hit` receipt를 append한다. 기록 필드는 guard 이름, category, source, 시각, 필요한 식별자이며 기록 실패는 원래 차단/허용 판정을 바꾸지 않는다. runtime hook은 이 receipt를 집계하거나 효과를 해석하지 않는다.

기존 `dcness-helper guard-telemetry`와 `insight` 명령명은 조용히 사라지지 않고 exit 2와 migration 안내를 반환한다. 전자는 dcNess source checkout의 `scripts/loop_diagnose.py`, 완료 run 복기는 `/run-review`를 사용한다.

Stop hook 은 tool 호출을 막는 hook 이 아니다. 필요할 때 `decision: "block"` JSON 을 stdout 으로 내보내 메인 turn 을 재발화시킨다.

## Safety 범위

dcNess hook 은 보안 sandbox 가 아니다. file boundary 와 외부 상태 변경 denylist 의 목적은 활성화된 개발 프로젝트에서 agent 가 실수로 순서·역할·외부 상태 경계를 넘는 일을 줄이는 것이다. 신뢰하지 않는 코드를 OS 수준으로 격리하거나, shell/runtime 의 모든 우회 형태를 완전 차단하는 보안 장치로 해석하면 안 된다.

구체적으로, `file-guard.sh` 는 payload 에 드러난 `agent_type`, file path, Bash write target, 알려진 `gh`/GitHub MCP mutation 패턴을 검사한다. sub-agent 권한은 각 tool payload의 `agent_type`으로만 귀속하며, 동시 호출에서 서로 덮어쓸 수 있는 공유 `live.active_agent`를 폴백으로 사용하지 않는다. `agent_type`이 없는 payload는 메인 호출로 취급한다. 새 CLI subcommand, shell command substitution, 런타임 안에서 생성되는 두 번째 명령, 권한 있는 외부 프로세스처럼 payload 정적 검사에 드러나지 않는 경로는 차단 대상이 아닐 수 있다. `tdd-guard.sh` 도 test 존재와 생성형 hook 계약을 확인하지만 test 품질이나 실제 green 상태를 보장하지 않는다.

이 한계 때문에 dcNess 는 hook 자체 오류나 판정 불가를 과차단하지 않고 fail-open 으로 기록한다. 활성 프로젝트에서 payload 파싱 실패, session id 부재, state read/write 오류, handler 비정상 종료 때문에 검사를 평가하지 못하고 allow 한 경우는 `<project>/.claude/harness-state/fail-open-events.jsonl` 에 남고, `dcness-helper status` 의 `hook fail-open 진단` 항목이 최근 24시간 count 와 reason category 를 `WARN` 으로 보여준다.

보안 경계가 필요한 작업은 별도 sandbox, 컨테이너, OS 권한 분리, secret 격리 정책으로 다뤄야 한다. dcNess hook 은 그 위에서 개발 workflow 순서와 역할 경계를 보조하는 장치다.

### session-start.sh

**시점**: Claude Code 세션 시작, resume, `/clear` 직후.

**역할**:

- sid 추출, `.by-pid/<cc_pid>` 작성, `live.json` 초기화
- 상태 위생 청소 (세션당 1회, fail-open): 프로세스가 죽은 pid 의 by-pid 파일(pid 재사용 보호 — 살아 있는 메인의 매핑은 run 이 오래 열려 있어도 유지) + 본 세션의 만료 run 슬롯(24h) + 전 세션의 run 디렉토리(prose/ledger, 7d — `/run-review` 원자료라 슬롯보다 길게 보관). TTL 상수 SSOT = `harness/session_state.py`. run 디렉토리를 지우기 직전 그 run 의 요약(진입점, 시작·종료 시각, 단계별 결론, blocked·PR 이벤트)을 `.claude/harness-state/run-summaries.jsonl` 에 남긴다. run 이 끝날 때도 같은 요약을 남기며, 같은 run 은 마지막 기록이 최신이다. 청소 직전 재기록이 지금의 결론 줄 계약으로 단계 결론을 다시 읽지 못하면 같은 run 의 앞선 기록에 남은 결론을 그대로 쓰고, 앞선 기록도 없으면 빈 결론 옆에 판정 불가 사유(`conclusion_error`)를 남긴다. 이 요약 기록은 청소 대상이 아니어서 장기 성과 집계와 지난 작업 조회에 쓰인다. prose 본문·절대경로는 담지 않고, 기록 실패는 run 종료·청소를 막지 않는다
- `hookSpecificOutput.additionalContext` 로 dcNess 활성 사실과 핵심 guard 안내 inject
- 이전 세션이 `/handoff` 로 남긴 `.dcness-work/handoffs/next-session.md` 가 있으면 `.dcness-work/handoffs/archive/<ts>.md` 로 먼저 옮겨(mv) 원자적으로 소비한 뒤 그 내용을 `additionalContext` 최상단에 최우선 주입함(무손실 clear) — 다음다음 세션 stale 재주입 차단. mv(rename)를 read 보다 선행하므로 병렬 peer 세션 중 rename 에 성공한 first-consumer 만 소비(단일 소비자 계약). `.dcness-work/` 는 writable 이라 심어진 심링크(→ 로컬 시크릿)를 따라가 컨텍스트로 유출하지 않도록 정규 파일(심링크 아님)일 때만 소비. 파일 부재 시 기존 동작 그대로
- 메인 Claude 첫 응답 첫 줄에 `[dcness 활성 확인]` 토큰을 요구해 활성 여부를 사용자가 바로 확인 가능하게 함
- `## 머지된 설계의 제품 동작 정정` 블록으로 main 에 머지된 설계의 제품 동작을 사용자가 정정할 때(skill 밖 대화 중 직접 수정 포함) 따를 순서를 안내함. 고치기 전에 그 동작이 적힌 설계 문서(PRD, stories, 화면 흐름, 확정 목업, 결정 문서, 전역·epic architecture, impl 문서)를 모두 찾아 수정 대상 목록을 먼저 보여 주고, 고친 뒤 옛 표현 잔존과 일괄 바꾸기의 다른 의미 오변경을 점검하며, 범위가 크면 `/design <epic-path> --revise` 로 설계 검증을 다시 받는 선택지를 제시함. 머지 뒤 정정에는 설계 검증이 다시 실행되지 않아 영향 문서 누락을 아무도 지적하지 않는 빈틈을 메운다. 재실행은 사용자가 정하며 hook 이 검사하거나 차단하지 않는다
- `## 에이전트가 할 수 있는 검증` 블록으로 `/impl`·`/impl-loop` 를 거치지 않는 일반 세션에도 에이전트가 실행할 수 있는 확인은 직접 검증하고, 선호도·제품 정책·운영 승인·사용자가 맡거나 미룬 검수만 사용자에게 남기도록 안내함. 막혔을 때 보고할 내용과 미실행 검증을 통과로 기록하지 않는다는 기준도 담는다. 상세 기준은 [`issue-lifecycle.md` 에이전트 검증과 사용자 결정 구분](issue-lifecycle.md#에이전트-검증과-사용자-결정-구분)이며 hook 이 검사하거나 차단하지 않는다
- 프로젝트 상태나 다음 작업 질문에는 `docs/index.md` 와 `## 진행 상태 · 다음 작업` 섹션이 실제로 있을 때만 해당 포인터를 안내하고, 파일/섹션이 없으면 `/next-work` issue/label 조회와 `/init-dcness` 보강 경로를 안내함
- linked worktree 에서 시작한 세션이면 커밋하지 않은 하네스 파일을 main worktree 원본 링크로 연결 ([worktree-files.sh](#worktree-filessh)와 같은 동작). main worktree 에서는 아무것도 하지 않음
- 이전 작업 폴더 정리: `pr-finalize.sh --sweep` 으로 머지가 끝나고 미커밋 변경이 없는 linked worktree 를 묻지 않고 정리하고(로컬 브랜치는 남김), 정리 결과와 미커밋 변경으로 보존한 폴더(위치·파일 수, 같은 상태는 한 번만)를 `additionalContext` 로 알린다. 미머지·잠금·최근 활동이 있는 폴더는 그대로 둔다. GitHub 를 조회하지 않고, hook 제한 시간 안에 끝내려고 2초에서 끊는다. 판정 기준 = [`loop-procedure.md` 머지 후 작업 폴더 정리](loop-procedure.md#머지-후-작업-폴더-정리)
- 설치된 plug-in 버전과 `main` 의 최신 버전을 비교(하루 1회 캐시)해 더 높은 버전이 있을 때만 `claude plugin update` 알림을 함께 inject — 외부 활성 프로젝트가 옛 plug-in 버전 운영 룰에 묶이는 drift 회피

**차단**: 없음. 실패해도 세션 시작을 막지 않는다.

### catastrophic-gate.sh

사용자-facing 용어: **순서 차단 훅**. 코드 식별자는 `catastrophic-gate.sh` 다.

**시점**: 메인 Claude 가 `Agent` tool 로 sub-agent 를 호출하기 직전, 그리고 `dcness-helper begin-step` 이 headless/modeful step 시작을 기록하기 직전. Claude Agent provider 는 전자를 타고, Codex/headless provider 는 후자를 탄다.

**역할**: 작업 순서와 호출 적합성만 검사한다. 모든 matching PreToolUse hook은 병렬 평가되므로 이 시점에는 `step_started`/`active_agent`를 확정하지 않고, `tool_use_id` correlation intent만 runtime state에 둔다. sibling hook deny 뒤 실제 spawn이 없으면 ledger lifecycle event도 없다. build-worker 설계 산출물 사전 조건과 impl-validator step 순서를 provider와 무관하게 같은 판정 함수로 검사한다. repo scan이나 generated TDD 설치 health 같은 advisory preflight는 여기서 실행하지 않는다.

PASS prose 판정은 `end-step` 저장 규칙과 같은 파일명을 본다. 즉 `<agent>.md`, 재호출 occurrence 인 `<agent>-1.md`, mode-suffix 인 `<agent>-MODE.md`, mode 재호출인 `<agent>-MODE-1.md` 안의 `PASS` 모두 같은 agent 의 완료 증거로 인정한다.

| Gate | 차단 조건 |
|---|---|
| implementation gate | 설계 산출물 없이 build-worker 가 src 구현으로 진입 — 같은 run 의 module-architect PASS *또는* `begin-run --design-doc` 으로 기록된 설계 문서 실존 *또는* direct 구현 경로 기록, 셋 중 하나로 충족 |
| 진행 순서 검사 | 명시적 modeful/current step과 다른 agent/mode 호출, 이미 완료된 stale step. mode 없는 foreground Claude Agent의 current step 부재는 SubagentStart 자동 시작 대상으로 허용 |

**대상 run**: Claude Agent 경로의 훅(이 훅과 Agent lifecycle 훅)은 메인이 `begin-run` 으로 직접 연 run 의 매핑으로만 대상 run 을 정한다. 매핑이 없으면 run 밖 호출로 통과하고 기록하지 않는다. 같은 세션의 다른 열린 run 을 추측해 고르지 않으므로, implementation chain 이 연 백그라운드 run 의 `current_step` 이 관계없는 작업의 Agent 호출을 막지 않는다. 그 run 의 step 은 메인이 run id 를 붙인 `begin-step` 으로 열며 순서 검사는 거기서 일어난다. 완료 기록은 [`loop-procedure.md`](loop-procedure.md)의 "표준 1 step 시퀀스" 절을 따른다.

**진행 순서 검사 대상**: `entry_point=design|impl|ux`. 정상 `/design` 은 `begin-run design` 로 시작하며 같은 진행 순서 검사를 탄다. module-architect 는 `/design` 기본 선두 진입, greenfield thin bootstrap 이후 진입, opt-in system checkpoint 이후 재진입 모두 별도 validator 게이트 없이 허용한다. checkpoint 필요 여부와 재진입 흐름은 `skills/design/design-routing.md` 의 agent enum(`SYSTEM_CHECKPOINT_REQUIRED`)과 lifecycle identity/mode 검사로만 다룬다.

**implementation gate 의 design_doc 경로**: 설계(impl 문서)가 *별도 run* 에서 작성·머지된 뒤 구현 run 으로 진입하는 흐름(예: `/impl-loop` story/epic runner)에서는 같은 run 안에 module-architect prose 가 없다. 이때 `begin-run impl --design-doc <머지된 설계 문서 경로>` 로 run 에 설계 산출물을 기록하면 implementation gate 가 그 실존을 사전 조건 증거로 인정한다. 경로는 설계 산출물 규약(`docs/epics/**`) 안의 실존 `.md` 만 허용 — 기록 시점에 resolve 절대경로로 fail-fast 검증(traversal / repo 밖 경로 거부)하고, 게이트 시점에 실존을 재확인한다. `--design-doc` 은 `entry_point=impl` run 에서만 수용된다(다른 entry_point 는 begin-run 이 거부) — design / architect-loop run 의 기존 module-architect PASS 강제는 코드 보장으로 유지된다.

**impl mutation-time scope**: `begin-run --design-doc`이 가리키는 impl 문서의 정규화된 `### 수정 허용` 경로는 현재 run에 한해 task-scope capability로 재사용한다. 현재 step이 `build-worker JOURNEY_CONVERGENCE`이면 implementation chain이 그 step에 기록한 story-run state(`begin-step --chain-state`)에서 같은 impl 디렉토리에 있는 chain task 전체의 `### 수정 허용` 합집합을 쓴다. chain task 가 모두 completed(`action=done`) 뒤 mode 없는 build-worker step(holistic `impl-validator` FAIL 수정 rework)도 같은 합집합을 쓴다. state 기록이 없는 step은 범위를 넓히지 않는다. 수렴 호출은 모든 story의 여정 배관을, 마감 rework 는 base..tip 전체를 본 validator finding 을 고치기 때문이다. 매니페스트 `harness_paths`는 이 범위를 넓히지 않는다. 이 경로는 preflight scan이나 `.dcness/boundary.json` 영구 확장이 아니다. INFRA, 코드 agent 전용 deny, 프로젝트 `remove`, repo 밖 경로는 먼저 차단되므로 hard boundary를 열 수 없다. task-scope 밖 변경은 실제 file-op 또는 headless post-run boundary guard에서 차단하고(INFRA·프로젝트 루트 밖이 아닌 추적 안 된 파일은 차단 대신 메인 판단으로 넘김), headless chain은 같은 provider/workspace에서 bounded rework 뒤 guard를 다시 실행한다.

**implementation gate 의 direct 경로 면제 (#714)**: `/impl` direct 경로(설계도 없음)는 module-architect PASS 도 design_doc 도 없으므로, `begin-run impl --lane lite` 로 run 슬롯에 구현 경로를 기록하면 implementation gate 가 그 기록을 build-worker 설계 산출물 사전 조건 면제 신호로 인정한다. **면제 경계** — (1) `--lane` 값은 닫힌 enum(`lite` / `standard`)만 수용(임의 문자열 거부), (2) `--lane lite` 는 `entry_point=impl` run 에서만 수용(다른 entry_point 는 begin-run 이 거부)되어 design / architect-loop 의 module-architect PASS 강제는 영향받지 않음, (3) 면제는 *명시적으로 기록된* `lane=lite` 한정 — 값 미기록(`/impl-loop` story/epic runner / 기본)과 `lane=standard` 는 종전대로 설계 산출물을 요구한다.

**tech-review 관례**: `/design` 진입 후 tech-reviewer 재호출은 관례상 비권장이지만 코드 차단은 아니다. /design 도중 미검증 새 외부 의존이 발견되면 design 의 `NEW_DEP_ESCALATE` 경로로 처리한다.

**차단**: Claude Code PreToolUse 에서는 위반 시 `exit 2` + stderr, helper `begin-step` 에서는 비-0 종료 + stderr. implementation / 진행 순서 게이트 위반은 `[순서 차단 훅: <gate>]`, 진행 순서 검사 위반은 `[진행 순서 검사]` 접두사를 포함한다. 게이트 자체 예외는 fail-open 계측으로 남기고 과차단하지 않는다.
차단이 발생하면 `guard-telemetry.jsonl` 에 `guard=catastrophic-gate` 로 기록된다.

### subagent-start-lifecycle.sh

**시점**: Claude Code가 Agent tool의 sub-agent를 실제 spawn한 직후, sub-agent가 첫 prompt를 처리하기 전.

**역할**:

- PreToolUse correlation intent의 agent type과 최신 미claim `tool_use_id`를 `agent_id`에 bind
- mode 없는 Claude Agent면 실제 spawn 뒤 `step_started`를 1건 기록. `run_in_background` 호출과 Claude Code 가 비동기로 띄운 호출도 같으며, 완료는 [subagent-stop-clear.sh](#subagent-stop-clearsh)가 기록
- modeful Claude Agent면 선행 explicit `begin-step <agent> <mode>`에 identity만 bind하고 시작 receipt를 중복 생성하지 않음
- worktree 절대경로와 build-worker `[PREVIOUS_TASKS]`를 `additionalContext`로 sub-agent의 첫 prompt 처리 전에 직접 전달. worktree 경로는 호출 cwd 기준 사실이므로 메인 매핑이 없는 run 밖 호출에도 전달하며, 이때 run 상태는 기록하지 않음. `[PREVIOUS_TASKS]`는 `/impl-loop` chain이 현재 run의 build-worker step에 기록한 chain state의 요약만 전달하고, 그 기록이 없으면 전달하지 않음
- 같은 `agent_id` 재전달은 멱등 처리

PreToolUse intent가 없거나 current step identity가 다르면 ledger를 추측 보정하지 않고 `lifecycle 복구` 진단만 전달한다.

**차단**: 없음. SubagentStart는 실제 spawn 이후 event라 state/context만 다룬다.

### file-guard.sh

**시점**: `Edit`, `Write`, `NotebookEdit`, `Read`, `Bash`, `mcp__.*` tool 호출 직전.

**역할**: [`harness/agent_boundary.py`](../../harness/agent_boundary.py) 권한 매트릭스를 강제한다.

| Rule | 효과 |
|---|---|
| `DCNESS_INFRA_PATTERNS` | sub-agent 의 `.claude/`, `hooks/`, `harness/*.py`, `docs/plugin/*.md`, `scripts/*.mjs` 등 infra path **쓰기** 차단. 읽기는 막지 않는다 |
| `RUN_DIR_PROSE_ALLOW` | build-worker 가 자기 run dir 의 `build-{test,impl,validate,polish}.md` prose 를 쓰는 좁은 예외 |
| `ALLOW_MATRIX` | agent 별 Write 허용 path 제한 |
| `.dcness/boundary.json` | **프로젝트별 override** — agent 별 `add`(허용 확장) / `remove`(코어 기본 제거)로 코어 `ALLOW_MATRIX` 를 양방향 커스텀 (아래 참조) |
| `READ_DENY_MATRIX` | agent 별 Read 금지 path 제한. Read 를 막는 규칙은 이것 하나다. 모든 agent 에 적용되는 읽기 금지는 없다 |
| 외부 변경 차단 목록 | sub-agent 의 `git push`, Bash `gh pr create/merge/review`, Bash `gh issue create/edit/close/comment`, 상태 변경 `gh api`, GitHub MCP PR/repo 외부 상태 변경 차단 |

메인 Claude turn 은 file boundary 를 통과한다. 메인에는 아래 PR 사전 검사, PR 직접 머지 차단, 로컬 lint-build-test 우회 차단만 적용한다.

**PR 본문·제목 사전 검사 (메인 한정)**: git 에는 PR 생성 직전 hook 이 없다. 그래서 메인 Claude 가 PR 을 만들거나 PR 본문·제목을 바꾸는 명령을 실행하기 직전에 [`harness/pr_precheck.py`](../../harness/pr_precheck.py) 가 본문과 제목을 검사한다. CI workflow 를 설치하지 않았거나 끈 프로젝트에서도 동작한다.

- 대상: Bash `gh pr create`, 본문·제목 인자가 있는 `gh pr edit`, GitHub MCP `create_pull_request` / `update_pull_request`.
- 판정: 본문은 [`scripts/check_pr_body.mjs`](../../scripts/check_pr_body.mjs), 제목은 [`scripts/check_git_naming.mjs`](../../scripts/check_git_naming.mjs) `--title` 을 그대로 실행한다. CI 의 `pr-body-validation.yml` / `git-naming-validation.yml` 과 같은 스크립트이므로 판정이 같다.
- 본문 출처: `--body-file <파일>`, `--body "<글자 그대로>"`, `--body "$(cat <<'EOF' … EOF)"` 를 읽는다.
- 본문을 명령에서 확정할 수 없으면 차단한다: `--fill` 계열, 본문 인자 없음, 쉘 변수·명령 치환, 구분자에 따옴표가 없고 본문에 `$`·백틱·역슬래시가 있는 heredoc(`<<EOF`), `--body-file -`, 같은 명령에서 쓰는 본문 파일, 같은 명령이 `cd` 로 작업 디렉터리를 바꾼 뒤의 상대경로 본문 파일. 검사하지 못한 본문으로 PR 을 만들면 이 검사의 목적이 사라지기 때문이다. 차단 메시지는 `--body-file <파일>` 사용과 허용 트레일러 형식을 안내한다.
- 통과: `--web`, `--help`, 본문·제목 인자가 없는 `gh pr edit`, 쉘 변수로 준 제목.
- `node` 가 없거나 판정 스크립트가 비정상 종료하면 통과시키고 `pr_precheck_node_missing` / `pr_precheck_checker_error` fail-open event 를 남긴다.
- 차단은 `guard=file-guard`, `category=pr_precheck` 로 기록된다.
- 한계: `bash -c "…"`, `eval`, 다른 스크립트 안의 `gh` 호출은 보지 못한다. [`scripts/pr-create.sh`](../../scripts/pr-create.sh) 는 commit·push 전에 같은 판정 스크립트 2개를 직접 실행한다.
- sub-agent 의 PR 생성·수정은 위 외부 변경 차단 목록이 먼저 막는다.

**PR 직접 머지 차단 (메인 한정)**: 메인 Claude 가 Bash `gh pr merge` 를 실행하거나 GitHub MCP `merge_pull_request` 를 호출하면 같은 [`harness/pr_precheck.py`](../../harness/pr_precheck.py) 가 차단하고 [`scripts/pr-finalize.sh`](../../scripts/pr-finalize.sh) 실행 경로를 안내한다. 직접 머지는 머지 뒤 기본 브랜치 동기화와 feature worktree 정리를 하지 않기 때문이다.

- 통과: `pr-finalize.sh` 실행 명령(스크립트 안의 머지는 hook 이 보지 않는다), `gh pr merge --help`, `gh pr merge --disable-auto`.
- 예외: 사용자가 직접 머지를 지시했거나 `pr-finalize.sh` 가 머지를 거부한 경우(base 가 기본 브랜치가 아닌 PR 등) `DCNESS_ALLOW_DIRECT_MERGE=1 gh pr merge ...` 처럼 머지 명령 바로 앞에 붙인다. 같은 줄의 다른 명령 앞에 붙인 값은 인정하지 않는다. MCP 머지 도구에는 예외가 없다.
- `node` 가 없어도 동작한다. 차단은 `guard=file-guard`, `category=pr_precheck` 로 기록된다.
- `.no-dcness-guard` 표시 프로젝트와 dcNess 자체 저장소는 PR 사전 검사와 같이 건너뛴다.

**로컬 lint-build-test 우회 차단 (메인·sub-agent 공통)**: 비공개 저장소에서 `/init-dcness` 가 workflow 대신 `.dcness/lint-build-test.sh` 를 설치하면 git pre-push hook 이 push 직전에 lint·build·test 를 실행한다. git hook 은 건너뛸 수 있으므로 [`harness/local_check_guard.py`](../../harness/local_check_guard.py) 가 Claude 의 우회 명령을 실행 전에 막는다.

- 적용 조건: 현재 작업 디렉터리의 git 저장소 루트에 `.dcness/lint-build-test.sh` 가 있음. 없으면 검사하지 않음
- 차단 대상
  - `git push` 의 `--no-verify` (git 이 받는 약어 `--no-veri` 이상 포함). `git push -n` 은 `--dry-run` 이라 허용
  - `git -c core.hooksPath=…`, `git --config-env=core.hooksPath=…`
  - `git config core.hooksPath …` 설정·해제. `--get`·`--list` 같은 읽기는 허용
  - `.git/hooks/`(linked worktree 는 공통 git 디렉터리의 hooks 포함) 파일에 대한 `Edit`·`Write`·`NotebookEdit`, Bash 쓰기 대상(redirect, `rm`, `mv`, `cp`, `tee`, in-place edit)
- `bash -c "…"` 안의 명령도 검사함
- 차단은 `guard=file-guard`, `category=local_check_bypass` 로 기록됨
- 한계: 사람이 터미널에서 직접 실행하는 명령은 대상이 아님. `eval`, command substitution, `GIT_CONFIG_*` 환경변수로 만든 우회는 보지 못함

**프로젝트 밖 경로**: 프로젝트 루트 밖 쓰기는 차단한다. 임시 폴더(`/tmp`, `/private/tmp`, `/var/folders`, 세션 임시 폴더 포함) 쓰기는 예외로 모든 agent 에 허용한다. 임시 폴더의 메모와 증거 파일은 제품 파일이 아니기 때문이다. 읽기 전용 agent 도 임시 폴더에는 쓸 수 있고, 프로젝트 안 파일에는 쓸 수 없다. 프로젝트 자체가 임시 폴더 안에 있으면 이 예외를 적용하지 않는다. Bash 의 쉘 변수 경로(`"$D/a.md"`)는 같은 명령 안의 단순 대입으로 값을 확정할 수 있을 때만 그 값으로 검사한다. 값을 확정할 수 없으면 위치를 알 수 없으므로 차단한다.

차단이 발생하면 `guard-telemetry.jsonl` 에 `guard=file-guard` 로 기록된다.

#### 프로젝트별 write 경계 override — `.dcness/boundary.json`

코어 `ALLOW_MATRIX` 는 흔한 언어·레이아웃의 합리적 기본값만 잡는다. 프로젝트 사정은 무한하므로(비표준 소스 디렉토리, 또는 코어 기본 제외를 의도적으로 완화하고 싶은 경우), 프로젝트가 **루트의 `.dcness/boundary.json`** 으로 자기 사정을 직접 선언한다. 코어는 건드리지 않고, 예외는 프로젝트가 SSOT 로 가진다.

```json
{
  "build-worker": { "add": ["(^|/)remotion/", "(^|/)custom-e2e/"], "remove": ["^app/"] }
}
```

- **형식**: agent 별 `add` / `remove` 정규식(코어 `ALLOW_MATRIX` 와 동일한 `re.search` 패턴) 배열.
- **`add`**: 코어 `ALLOW_MATRIX` 에 없는 경로를 그 agent 에 허용 (비표준 레이아웃 / 의도적 기본 제외 완화).
- **`remove`**: 코어 기본 허용 경로를 이 프로젝트에서 제거 (ALLOW 보다 우선하는 DENY 오버레이).
- **탐색**: `harness/agent_boundary.py` 가 cwd 에서 **working tree top-level(`git rev-parse --show-toplevel`)까지만** 조상을 거슬러 이 파일을 찾는다. nested·linked worktree 와 하위 디렉토리에서도 worktree 루트 설정이 적용되지만, 그 *위* 상위 워크스페이스·home 디렉토리의 `.dcness/boundary.json` 은 무시된다 (무관한 상위 설정이 경계를 약화하지 못하도록).
- **제안 트리거**: `/init-dcness` 설정/진단 시 `dcness-helper boundary-suggestions` 가 비표준 소스 디렉터리의 `build-worker.add` 후보를 read-only 로 출력한다. 일반 `/impl`·`/impl-loop` 착수 앞에서는 실행하지 않으며, 실제 파일 작성은 사람 승인 뒤 메인이 수행한다.
- **build-worker override**: `/impl-loop` 의 mutation agent 는 build-worker 이므로 `build-worker` 키로 `add`·`remove` 를 선언한다. 다른 agent key는 build-worker에 전파되지 않는다.
- **안전 degrade**: 파일 부재·깨진 JSON·형식 위반·컴파일 불가 정규식은 조용히 무시하고 코어 기본값을 유지한다 (잘못된 설정이 경계를 깨뜨리지 않는다).
- **배포**: 읽는 로직은 plugin 본체(`harness/`)라 plugin 버전업으로 자동 적용 (cp 0). 설정 파일은 프로젝트가 직접 작성한다.

**override 가 뚫지 못하는 가드 (되돌릴 수 없는 경계만)**:

- **INFRA 경로** (`DCNESS_INFRA_PATTERNS` — `hooks/`, `harness/*.py` 등) 는 `add` 로 열 수 없다. INFRA 검사가 ALLOW(코어+add) 검사보다 *먼저* 발화하기 때문.
- **`.dcness/boundary.json` 자신**(과 `.dcness/` 디렉토리 전체) 은 sub-agent write 차단 영역 (자기 경계 셀프 확장/축소 금지). INFRA 로 보호되며 `remove` 로도 풀 수 없고, 디렉토리 타깃 write 우회도 닫힌다.
- **판정/검증 전용 agent**(`impl-validator` / `architecture-validator` / `product-acceptance` — 코어 ALLOW 가 빈 `()`) 는 `add` 로도 write 를 열 수 없다. "검증자는 자기가 검증하는 것을 못 고친다" 는 역할 격리는 catastrophic gate 신뢰의 근간이라 되돌릴 수 없는 경계 — `add` 로 mutation agent 로 승격시킬 수 없다.
- **guard self-disable 마커** (`.no-dcness-guard` = file-guard 임시 우회 / `.claude-plugin/` = `is_infra_project` self-repo 신호) 도 INFRA 로 보호된다. broad `add`(예 `.*`)로도 sub-agent 가 file guard 자체를 끄는 통제 파일을 쓸 수 없다.
- 그 외 기본값은 **강제 가드가 아니라 권고** 다. 프로젝트가 `add` 로 풀 수 있고, 그 경우 self-grading drift(구현자가 자기 코드를 통과시키도록 테스트를 편향) 위험은 프로젝트가 감수한다.

GitHub issue 외부 상태 변경은 경로에 따라 다르게 처리한다 — 같은 "issue 변경"이라도 차단 여부가 갈린다.

| issue 외부 상태 변경 경로 | file-guard 동작 |
|---|---|
| Bash `gh issue create/edit/close/comment/...` | **차단** (Bash 외부 변경 차단 목록 — `harness/agent_boundary.py` 의 `check_bash_mutation`) |
| GitHub MCP issue 도구 (`mcp__github__create_issue`, `update_issue`, `add_issue_comment` 등) | **통과** (의도된 예외 — `check_github_mcp_mutation`). per-agent `tools:` 권한이 이미 gate 하므로 도구 미부여 agent 는 호출 자체 불가. designer 등 issue 도구를 가진 agent 의 설계된 흐름을 막지 않는다. |

PR/repo 외부 상태 변경 (`gh pr ...` / `merge_pull_request` / `push_files` / `create_or_update_file` 등) 은 Bash·MCP 양쪽 다 sub-agent 에서 차단한다.

**차단**: 경계 위반 시 `exit 2` + stderr. `.no-dcness-guard` marker 는 file-guard 만 임시 우회한다.

### tdd-guard.sh

**시점**: `Edit`, `Write`, `NotebookEdit` 로 파일을 수정하기 직전. `Bash` 는 명시적 write target 추출 직후, 각 target 에 같은 검사를 적용한다. Codex/headless 구현 worker 는 Codex 성공 종료 후 `end-step` 저장 전에 변경 파일 목록에 같은 검사를 적용한다.

**우선순위**: 프로젝트에 generated TDD hook 이 있으면 project-local hook 이 TDD 판단을 소유한다. Interactive Claude Code 경로에서 `.claude/settings.json` 이 generated hook 을 등록한 상태라면 중앙 plug-in `tdd-guard.sh` 는 중복 판단을 피하고 즉시 allow 한다. Headless worker 와 synthetic 검사 경로는 `DCNESS_HEADLESS_TDD_CHECK=1` 로 중앙 hook 을 호출해 `.claude/hooks/dcness-tdd-guard.sh` 에 위임한다. generated hook 이 없을 때만 중앙 TS/JS fallback 이 돈다.

**TDD 계약 + self-test**: 계약은 생성물과 독립이다. `scripts/dcness-tdd-hooks self-test` 는 fixture 로 `무-test 구현 파일 → deny`, `매칭 test 있음 → allow`, `test 파일 자체 → allow` 를 재현한다. `/init-dcness` 의 `scripts/dcness-tdd-hooks ensure --targets cc,codex` 는 이 계약 self-test 를 먼저 실행하고, 통과한 후보만 hook 으로 등록한다.

**프로젝트 로컬 계약**: `.dcness/tdd-hooks.json` 이 있으면 helper 는 코어 프리셋보다 이 파일을 우선한다. 모든 계약은 `source_roots`, `impl_exts` 가 필요하고, custom 플랫폼은 `test_candidate_templates` 도 필요하다. `test_file_globs` 는 test 파일 자체를 구현 파일로 오인하지 않게 하는 선택 필드다. template placeholder 는 `{parent}`, `{stem}`, `{base}`, `{ext}`, `{path}`, `{path_no_ext}`, `{filename}` 을 지원한다. 기존 파일이 깨진 JSON 이거나 필수 필드가 없으면 덮어쓰지 않고 등록을 중단한다.

**지원 플랫폼**: helper 는 `python`, `web`, `go`, `android`, `ios` 프리셋으로 기본 project-local config 를 만들 수 있다. 새 플랫폼은 코어 프리셋을 추가하지 않아도 프로젝트 에이전트나 사람이 위 형식의 `.dcness/tdd-hooks.json` 을 승인·커밋하면 같은 self-test/등록 경로를 쓴다. helper 는 파일 구성으로 플랫폼과 소스 경로를 추측하지 않는다. `/init-dcness` 가 사용자에게 확인한 프리셋 이름과 소스 경로를 `ensure --platform <값> --source-roots <경로,경로>` 로 넘기고, 생성된 계약의 `platform`·`source_roots` 가 이후 기준이 된다. `--source-roots` 는 프로젝트 안에 실재하는 디렉터리만 받으며 저장소 전체는 `.` 로 명시한다. 계약과 `--platform` 이 모두 없으면 생성 skip 이며 안전 no-op 이다. 중앙 fallback 은 TS/JS (`*.ts`, `*.tsx`, `*.js`, `*.jsx`)만 검사한다. 그 외 확장자는 generated hook 이 없으면 silent skip 이다.

**기본 테스트 위치**: 프리셋은 구현 파일 `<dir>/<name>.<ext>` 에 대해 아래 위치 중 하나에 테스트 파일이 있으면 통과시킨다. 프로젝트의 테스트 위치가 이와 다르면 `ensure --platform` 대신 `test_candidate_templates` 를 넣은 계약을 직접 작성한다.

| 프리셋 | 인정하는 테스트 위치 |
|---|---|
| `python` | `<dir>/test_<name>.py`, `<dir>/<name>_test.py`, `<dir>/tests/test_<name>.py`, `tests/test_<name>.py`, `tests/<name>_test.py` |
| `web` | `<dir>/<name>.test.<ext>`, `<dir>/<name>.spec.<ext>`, `<dir>/__tests__/<name>.test.<ext>`, `src/__tests__/<name>.test.<ext>` (`<ext>` 는 `ts`·`tsx`·`js`·`jsx`) |
| `go` | `<dir>/<name>_test.go` |
| `android` | 구현 파일 경로의 `main` 디렉터리를 `test` 로 바꾼 위치의 `<name>Test.<ext>` (경로에 `main` 이 없으면 `app/src/test/java/<name>Test.<ext>`), `<dir>/<name>Test.<ext>` |
| `ios` | `Tests/<name>Tests.swift`, `<dir>/<name>Tests.swift` |

**생성/등록 순서**: CC hook 이 먼저다. `.claude/hooks/dcness-tdd-guard.sh` 후보가 self-test 를 통과해야 `.claude/settings.json` PreToolUse(`Edit|Write|NotebookEdit|Bash`) 에 등록된다. Codex hook 은 그 다음 같은 패턴으로 `.codex/hooks/dcness-tdd-guard.sh` 와 `.codex/hooks.json` PreToolUse(`Edit|Write|apply_patch`) 에 등록된다. 기존 `.claude/settings.json` 또는 `.codex/hooks.json` 이 깨진 JSON 이면 등록을 거부하고 파일을 덮어쓰지 않는다. Codex 쪽은 CLI 의 사용자 신뢰 승인(`~/.codex/config.toml` trusted hash 흐름)이 추가로 필요할 수 있으므로, `registered` 는 project-local 파일 등록 상태이지 사용자 trust 승인 완료를 뜻하지 않는다.

**Git 도달성**: 생성 파일(`.dcness/tdd-hooks.json`, `.claude/settings.json`, `.claude/hooks/dcness-tdd-guard.sh`, `.codex/hooks.json`, `.codex/hooks/dcness-tdd-guard.sh`)은 커밋하거나 로컬 전용으로 둔다. 로컬 전용이면 새 linked worktree 가 main worktree 원본 링크로 받는다 ([worktree-files.sh](#worktree-filessh)). 자동 workflow PR 대상은 아니다. `scripts/dcness-tdd-hooks status` 는 생성 파일이 커밋되지 않았으면 `commit-advisory`, linked worktree 에서 생성 파일이 커밋되지도 연결되지도 않았으면 `commit-required` 로 표시한다. `dcness-helper status` 는 `commit-required` 인 경우만 WARN 으로 표시한다.

**공존 규칙**: generated hook 이 interactive CC project hook 으로 등록되어 있으면 중앙 hook 은 중복 실행하지 않는다. Headless/synthetic 경로는 중앙 hook 이 generated hook 에 위임한 뒤 종료한다. 따라서 TS/JS 프로젝트에서도 중앙 fallback 과 project-local hook 이 같은 파일을 이중 deny 하지 않는다. generated hook 이 실패하거나 self-test 를 통과하지 못한 후보는 등록되지 않으며, 미설정·생성 실패 시 no-op 으로 안전 통과한다.

**중앙 fallback 역할**: generated hook 이 없는 프로젝트에서는 TS/JS 구현 파일에 대응하는 test/spec 파일이 *존재하는지* 확인한다. 없으면 구현 파일 작성을 막는다. **test 의 존재만 검사하고, test 를 실행하지는 않는다** — green/red 판정이 아니라 "작성 전 test 가 먼저 있는가" 강제다.

**파일 단위 override marker**: 테스트가 구조적으로 불필요한 파일은 파일 내용 또는 이번 `Write` / `Edit` / `apply_patch` payload 에 `tdd-exempt: <사유>` 를 남기면 해당 파일의 test 부재 차단만 통과한다. 콜론 뒤 사유는 같은 줄에 최소 1단어 이상 있어야 하며, 빈 `tdd-exempt:` 는 통과하지 않는다. 주석 형태를 권장한다. 마커는 코드에 커밋되므로 `rg "tdd-exempt:"` 로 사용 빈도를 확인하고 impl-validator 가 남용 여부를 검토할 수 있다.

**skip 대상**:

- test/spec 파일 자체 — basename 의 `.test.` / `.spec.` 접미 컨벤션 (`foo.test.ts`, `bar.spec.tsx`)
- 표준 test 디렉터리 마디 — `__tests__/`, `__test__/`, `__mocks__/`, `test/`, `tests/`, `spec/`, `specs/`, `e2e/`
- 설정, markdown, yaml, env, css, 타입 선언
- Next.js 특수 파일 (`layout`, `page`, `loading`, `error`, `not-found`, `globals.css`)
- entry-file 예외 — path heuristic (`*/App.{ts,tsx,js,jsx}`, `*/_layout.*`, `*/apps/*/index.*`, `*/src/main.*`) + 내용 시그니처 (`registerRootComponent(`, `AppRegistry.registerComponent(`)
- `templates/`, `docs/design-variants/`
- TS/JS 외 언어

> basename 에 우연히 `test`/`spec` 이 든 **구현 파일** (`contest.ts`, `spectrum.ts`, `latest.ts`) 은 skip 하지 않는다 — TDD 강제 대상이다 (#681). skip 은 `.test.`/`.spec.` 접미와 슬래시로 구분된 표준 test 디렉터리 마디에만 적용된다.

**매칭 위치**: 같은 디렉터리, 같은 디렉터리의 `__tests__`, 부모/조부모 `__tests__`, monorepo `src_root/__tests__`, 프로젝트 root `src/__tests__`.

**Bash write target 정책**: `Bash` payload 는 [`harness.agent_boundary.extract_bash_paths`](../../harness/agent_boundary.py) 가 추출하는 명시적 write target 에 한해 검사한다. 예: redirect(`>`, `>>`), `tee`, in-place edit(`sed/perl/awk -i`), `cp`/`mv`/`rm` target, python heredoc·`-c` 스크립트의 `open(<경로>, 'w'/'a')`·`Path(<경로>).write_text`/`write_bytes` 대상. 경로가 python 변수나 쉘 변수(`T=src/a.ts; sed -i .. "$T"`)이면 같은 명령 안의 대입값으로 푼다. python 변수는 쓰기 호출 지점에 실제로 도달하는 대입 하나로 푼다(같은 블록에서 가장 가까운 앞선 단순 대입, 또는 호출을 감싼 반복문의 변수). 그 사이에 조건문·반복문 안의 재대입이 있으면 실행 지점의 값을 모르므로 미확정으로 남긴다. generator 표현식 `( ... for x in ...)` 본문은 소비 시점에 실행되므로, generator 자신의 반복 변수가 아닌 바깥 이름은 미확정으로 남긴다(생성 시점에 계산되는 첫 반복 대상은 예외). 리터럴 목록을 도는 반복문 변수(`for p in ['src/a.ts', 'src/b.ts']`)는 반복마다 원소 하나씩을 대입해 각각의 대상으로 풀고, 확정된 값끼리의 문자열 결합(`root + 'a.ts'`)과 f-string(`f'{root}/a.ts'`)도 푼다. import 한 다른 라이브러리의 `open`(예: `Image.open(f)`)은 쓰기가 아니므로 대상에서 뺀다. 쉘 변수는 실행이 확정된 단순 대입만 쓰고, 조건부·재대입·인용 보호(`'$T'`)처럼 값을 확정할 수 없으면 `$T` 원형을 남긴다. 임시 디렉터리(`/tmp` 등)에 쓰는 python 과 읽기 전용 `open` 은 대상이 아니다. 대상을 끝내 확정할 수 없는 python 쓰기는 추측하지 않고 `bash_python_target_unresolved` fail-open event 로 기록한다(생성형 project-local TDD hook 과 file-guard 도 같다). 추출된 target 이 TS/JS 구현 파일이면 직접 `Edit`/`Write`/`NotebookEdit` 와 동일한 skip 규칙 및 6-tier matching-test 존재 검사를 탄다. write target 이 없거나 TS/JS 구현 파일이 아니면 silent skip 한다.

**Headless worker 정책**: [`scripts/dcness-codex-worker`](../../scripts/dcness-codex-worker) 와 [`scripts/dcness-claude-worker`](../../scripts/dcness-claude-worker) 의 post-run mutation guard는 file-boundary 검사 후 changed path(`git diff`/staged diff/base..HEAD diff) 중 삭제가 아닌 파일을 synthetic `Edit` payload 로 `tdd-guard.sh` 에 다시 넣는 순서다. Codex sandbox permission 분류와의 순서는 아래 승인 복구 계약을 따른다. 중앙 `tdd-guard.sh` 가 generated hook 을 위임하므로 headless worker 도 non-TS/JS 플랫폼에서 같은 project-local **TDD 계약**을 재사용한다. 단, 이 재사용은 generated hook 파일들이 Git 에 커밋되어 해당 worktree 에 존재할 때만 성립한다. `exit 2` 는 step 성공 종료를 차단하고 위반 파일 목록을 출력한다. guard 자체 오류는 `headless-tdd-guard` fail-open event 로 기록하고 작업을 과차단하지 않는다.

**Codex build-worker Gradle 데몬**: wrapper 는 Codex 실행 환경의 `GRADLE_OPTS` 에 `-Dorg.gradle.daemon=false` 를 덧붙인다(기존 값은 보존). sandbox 안에서 뜬 Gradle 데몬은 sandbox 의 제한된 권한을 유지한 채 worker 종료 뒤에도 남는다. 이후 호스트의 gradle 이 그 데몬에 다시 붙으면 `Operation not permitted` 로 빌드를 시작하지 못한다. 대가로 worker 안의 Gradle 호출마다 JVM 기동 시간이 더해진다. 이 변경 전에 남은 데몬은 호스트에서 `./gradlew --stop` 으로 정리한다.

**Codex build-worker sandbox 승인 복구**: 기본 호출은 sandbox 완화 환경변수 없이 `-s workspace-write`만 전달한다. build-worker가 `VALIDATION_BLOCKED`를 보고하고 명령 실행 증거에 `SocketException: Operation not permitted` 같은 좁은 Codex sandbox signature가 있을 때만 wrapper가 run 디렉터리에 helper-generated `permission_required` receipt를 남긴다. 명령 실행 증거는 raw log(최종 prose 제외)와, raw log 의 `session id` 로 찾은 Codex 세션 rollout(`$CODEX_HOME/sessions`, 기본 `~/.codex/sessions`)의 도구 출력이다. Codex 는 코드 실행 도구로 돌린 명령의 출력을 raw log 에 남기지 않을 수 있어 rollout 도 함께 읽는다. rollout 의 assistant 메시지는 증거로 쓰지 않는다. Gradle cache 쓰기 거부는 Codex 가 별도 문구를 출력하지 않으므로 도구가 남기는 `<path>: Operation not permitted`, `Operation not permitted: '<path>'`, `<path> (Operation not permitted)` 형식으로 인식하고, `.gradle`·`.konan` 루트나 `GRADLE_USER_HOME` 아래 경로만 writable root 로 제안한다. 분류는 post-run file-boundary/TDD guard 종료보다 먼저 실행하므로 guard 실패와 sandbox permission 요구가 겹치면 두 evidence가 함께 남는다. implementation chain은 이 조합을 같은 권한으로 자동 재시도하거나 dirty workspace를 다른 provider에 넘기지 않는다. assertion/compile/test 실패, 일반 `Permission denied`, Codex CLI/auth/timeout 실패는 permission request로 분류하지 않는다.

메인 `/impl-loop`은 receipt의 capability, 제안 writable root 절대경로, 근거를 읽고 다음 사실을 사용자에게 설명한 뒤 승인을 받는다.

- `network_access`는 loopback만 여는 옵션이 아니라 Codex `workspace-write`의 **outbound network** 접근을 허용한다.
- 추가 writable root는 로그에서 확인된 `GRADLE_USER_HOME` 또는 `~/.gradle`처럼 안전하게 좁힌 절대경로만 제안한다. 안전한 root를 추론하지 못하면 root 권한을 제안하지 않는다.
- 승인 여부와 무관하게 sandbox는 `workspace-write`로 유지한다. `danger-full-access`는 자동 폴백이나 사용자 선택지로 제공하지 않는다.
- 선택지는 **이번 실행에만 허용 / 이 프로젝트에 저장 / 거부**다.

`이번 실행에만 허용`은 승인한 env를 Codex build-worker 재시도 프로세스 한 번에만 전달하며 `.claude/settings.local.json`을 생성하거나 수정하지 않는다. `이 프로젝트에 저장`은 기존 JSON의 다른 최상위 키와 기존 `env` 키를 보존하면서 승인한 키만 아래처럼 병합하고, 현재 세션의 제한 재시도에도 같은 값을 명시적으로 전달한다. 저장값은 이미 실행 중인 임의 프로세스에 소급 적용되지 않으며, 이후 **새 세션**에서는 Claude Code가 `.claude/settings.local.json`의 `env`를 로드한 뒤 spawn하는 Codex worker부터 적용된다.

```json
{
  "env": {
    "DCNESS_CODEX_NETWORK_ACCESS": "1",
    "DCNESS_CODEX_WRITABLE_ROOTS": "/Users/name/.gradle:/Users/name/.konan"
  }
}
```

- `DCNESS_CODEX_NETWORK_ACCESS=1|true|on`은 `-c sandbox_workspace_write.network_access=true`만 추가한다. 미설정 또는 `0|false|off`는 옵션을 추가하지 않으며, 그 밖의 값은 오타로 보고 worker 시작을 거부한다.
- `DCNESS_CODEX_WRITABLE_ROOTS`는 플랫폼 path separator(macOS/Linux `:`)로 구분한 절대경로 목록이다. wrapper가 각 원소를 JSON 호환 TOML string array로 encode한 뒤 `-c sandbox_workspace_write.writable_roots=[...]`를 추가하므로 공백·따옴표·backslash가 한 CLI 인자 안에서 보존된다.
- worker는 이 env와 별개로 대상 프로젝트의 git 메타데이터 위치를 git에 직접 물어 writable root에 자동으로 추가한다. linked worktree에서 `.git`은 디렉터리가 아니라 주 저장소를 가리키는 파일이고 실제 메타데이터는 워크스페이스 밖에 있으므로, 이 자동 확인이 없으면 구현·테스트·빌드가 모두 성공한 뒤 로컬 커밋만 실패한다. 공용 메타데이터와 worktree 전용 메타데이터를 함께 열며, 일반 체크아웃은 둘이 같은 경로라 한 번만 추가한다. git 저장소가 아닌 프로젝트에서는 조용히 no-op이고 실행을 막지 않는다. 호출자가 env로 넘긴 root는 이 자동 확인이 대체하지 않고 함께 유지한다.
- 두 opt-in은 서로 독립이며 `workspace-write`를 유지한다. git 메타데이터 자동 확인도 sandbox를 `workspace-write` 위로 올리지 않는다. `danger-full-access` 전환은 제공하지 않는다.
- 승인 후 자동 재시도는 최대 1회다. 같은 sandbox 거부가 반복되면 추가 root/network 확대 없이 중단한다. malformed settings는 덮어쓰지 않으며, 사용자 거부·안전한 root 추론 실패와 함께 `VALIDATION_BLOCKED` 상태를 유지한다. 이 permission 경로에서는 host 직접 검증이나 다른 provider로 우회하지 않는다.
- 이 계약은 Codex 설정 키를 사용하는 `codex-headless` build-worker 전용이다. `claude-headless` worker는 Claude Code의 `--permission-mode acceptEdits` 경로이며 Codex sandbox 설정을 소비하지 않으므로 동일 env를 적용하지 않는다. 다른 provider로의 자동 확장은 범위 밖이다.

**차단**: test 부재 시 `exit 2` + 한국어 안내. Bash write target 차단 메시지는 `TDD GUARD[Bash]` 로 시작해 어떤 target 이 matching-test enforcement 에 실패했는지 함께 표시한다. Headless worker 차단 메시지는 `[dcness-codex-worker] BLOCKED: TDD GUARD ...` 또는 `[dcness-claude-worker] BLOCKED: TDD GUARD ...` 로 시작하고 위반 파일 목록을 포함한다.

### worktree-files.sh

**시점**: `EnterWorktree` tool 성공 직후. `EnterWorktree` 는 git `post-checkout` hook 을 실행하지 않으므로 이 hook 이 대신한다.

**역할**: [`harness/worktree_files.py`](../../harness/worktree_files.py) 가 hook 입력의 `tool_response.worktreePath` 로 새 worktree 를 찾아, 커밋하지 않은 하네스 파일을 main worktree 원본에 심볼릭 링크로 건다. 하네스 파일을 로컬 전용(`.git/info/exclude`)으로 두는 프로젝트에서 worktree 세션의 생성형 TDD hook·경계 계약·프로젝트 지침이 빠지지 않게 하기 위함이다.

- 기본 대상: `CLAUDE.md`, `AGENTS.md`, `.claude/settings.json`, `.claude/hooks/dcness-tdd-guard.sh`, `.codex/hooks.json`, `.codex/hooks/dcness-tdd-guard.sh`, `.dcness/tdd-hooks.json`, `.dcness/boundary.json`, `docs/index.md`
- 프로젝트 추가 대상: main worktree 의 `.dcness/worktree-files.json` — `{"link": ["app/qa/.env"], "copy": ["local.properties"]}`. `copy` 는 worktree 마다 값이 달라질 수 있는 파일용
- 건너뜀: 원본 없음, 원본이 커밋됨(checkout 이 이미 제공), worktree 에 실제 파일이 이미 있음(보존), worktree 에서 git 무시 대상이 아님(링크하면 미추적 파일이 되어 커밋될 수 있음)
- 공유하지 않음: `.dcness-work/` 등 branch 별 실행 상태, `.claude/settings.local.json`(Claude Code 가 worktree 에서도 main checkout 루트의 파일을 읽음)
- 같은 동작의 다른 호출 지점: `git worktree add` 의 [post-checkout](#githookspost-checkout), worktree 에서 시작한 세션의 [session-start.sh](#session-startsh), 수동 `dcness-helper worktree-files sync [--all]`
- 상태 확인: `dcness-helper status` 의 `linked worktree 하네스 파일` 항목
- 한계: 링크된 파일을 worktree 에서 고치면 main worktree 원본이 바뀐다. Codex worker 의 쓰기 허용 경로는 worktree 기준이라 링크된 원본 쓰기는 sandbox 에서 막힐 수 있다

**차단**: 없음. 실패해도 작업을 막지 않는다.

### post-agent-clear.sh

**시점**: `Agent` tool 결과가 돌아온 직후.

**역할**:

- `tool_response.status=completed`인 foreground 최종 응답에서만 비어 있지 않은 prose를 `<run_dir>/<agent>[-<MODE>].md`로 저장
- 동일 `tool_use_id`/`agent_id`로 `step_completed` receipt를 즉시 기록하고 `live.json.active_agent / active_mode` clear
- `status=async_launched`는 결과가 아니라 실행 시작이다. Claude Code 는 `run_in_background` 가 없어도 Agent 를 비동기로 띄울 수 있으므로, 시작된 step 과 spawn identity 를 닫지 않고 남겨 두어 [subagent-stop-clear.sh](#subagent-stop-clearsh)가 종료 시 receipt 를 기록하게 한다
- status 누락/미인식, 빈 prose는 false `step_completed`를 만들지 않음. 이미 시작된 step은 `step_aborted` 진단으로 닫음
- 같은 `tool_use_id` 재전달은 prose occurrence 파일과 ledger receipt를 중복 생성하지 않음
- current step의 agent/mode/tool_use_id/agent_id가 다르면 prose write와 receipt append 전에 거부하고 `hookSpecificOutput.additionalContext`로 복구 진단

**차단**: 없음.

### post-agent-failure.sh

**시점**: `Agent` tool이 오류나 failure result로 끝난 직후.

**역할**: `PostToolUseFailure`의 `tool_use_id`로 pending/current identity를 대조한다. matching foreground step이 실제 시작됐다면 `step_aborted(category=tool_failure)`로 닫고, spawn 전 deny/failure면 ledger step을 만들지 않는다. 어느 경우든 `step_completed` receipt는 만들지 않고 오류와 재시도 지점을 `additionalContext`로 전달한다.

**차단**: 없음.

### subagent-stop-clear.sh

**시점**: sub-agent 컨텍스트 종료 직후.

**역할**:

- payload 의 `agent_id` 로 spawn 때 묶인 pending step 을 찾고, `last_assistant_message` 를 최종 prose 로 삼아 [post-agent-clear.sh](#post-agent-clearsh)와 같은 identity 검사·prose 저장·`step_completed` receipt 기록을 수행한다. 비동기로 실행된 Agent 는 `PostToolUse(completed)` 가 오지 않으므로 이 지점이 유일한 완료 기록이다. foreground Agent 도 여기서 먼저 기록되면 뒤이은 PostToolUse 는 같은 `tool_use_id` receipt 를 보고 중복 기록하지 않는다.
- `last_assistant_message` 가 없으면 receipt 를 추측하지 않고 PostToolUse 에 맡긴다.
- `agent_type` 으로 active agent state 를 정리한다. PostToolUse Agent clear 보다 sub-agent 종료 시점에 더 가깝기 때문에 stale state 를 줄이는 보조 안전망이다.

**차단**: 없음. SubagentStop 은 차단 권한이 있지만 dcNess 는 state clear 만 수행하고 항상 종료를 허용한다.

### stop-end-run.sh

**시점**: 메인 Claude 응답 종료 시.

**역할**:

- 대상 run 은 훅 입력의 세션 id 와 메인이 `begin-run` 으로 직접 연 run 의 매핑으로만 정한다. 둘 중 하나라도 없으면 아무것도 하지 않는다. 열린 run 을 탐색해 고르거나 환경변수가 가리키는 다른 세션 run 을 닫지 않는다
  - implementation chain 이 연 run 은 메인 매핑에 남지 않으므로 아래 안내와 마감 진단 대상이 아니다. run 은 열린 채 남고, 메인이 chain 출력의 run id 로 `end-run` 한다 ([`loop-procedure.md` run id 명시 전달](loop-procedure.md#run-id-명시-전달))
- run 을 닫지 않는다. 마지막 step 이 완료돼 닫을 수 있는 상태이면 run id 와 함께 `end-run` 을 아직 호출하지 않았다는 기록을 디버그 로그(`/tmp/dcness-hook-stderr.log`)에 남긴다. 이 기록은 메인에게 전달되지 않는다. Stop 훅이 메인에게 무언가를 전달하려면 추가 턴을 강제해야 하기 때문이다. 메인은 같은 세션의 다음 `begin-run` 안내로 열린 run 을 보고, 잊은 run 은 세션 종료 때 아래 SessionEnd 훅이 닫는다. 턴 종료는 PR 마감을 뜻하지 않는다. 리뷰 통과 뒤 머지 승인이나 CI 결과를 기다리는 턴에서 run 을 닫으면 이후 재검증과 커밋이 run 기록 밖에 남는다. `end-run` 은 메인이 PR 마감 뒤 호출한다
- `end-run` 으로 이미 닫힌 run 은 판정하지 않는다. 종료 뒤 같은 run 에 쌓인 추가 검증 기록이 이미 끝난 작업의 Stop 을 막지 않는다
- 마지막 `end-step` 이후 새 `begin-step` 이 열린 run 은 동일 agent 재라운드여도 진행 중으로 보고 안내 대상에서 제외
- 마지막 step 이 종료 agent(`impl-validator`)가 아니고 결론이 다음 step 으로 이어지는 enum 이면 run 을 열어 둔다. 메인에 계속 진행을 요구하지 않고 안내도 하지 않는다. 다음 step 이 사용자 확인인 흐름에서 메인이 사용자 답을 기다리며 멈출 수 있기 때문이다. 열린 채 남은 run 은 메인의 `end-run` 호출 또는 24시간 stale 정리로 닫힌다.
- `impl-validator:CODEBASE_SANITY` `PASS`와 `begin-run impl --acceptance-required` run 의 `impl-validator` `PASS`는 종료 결과가 아니다. 위와 같이 run 을 열어 둔다.
- 종료 agent(`impl-validator`)가 `PASS` 가 아닌 결론(`FAIL` 등)을 내면 run 을 열어 둔다. 메인이 같은 run 에서 `--rework` 로 수정을 이어갈 수 있어야 하기 때문이다. block 출력은 하지 않는다.
- **마감 검증 순서 보호**: `--acceptance-required` run 과 candidate 기록이 있는 run 은 `impl-validator` `PASS` 뒤 같은 candidate(HEAD/tree/workspace)에서 `product-acceptance` `PASS` 가 있어야 마감 조건을 충족한다. 순서를 지키지 않은 상태에서 메인이 멈추면 Stop hook 은 `end-run` 안내 대신 진단을 남긴다. 메인이 사용자 결정을 기다리며 멈춘 턴일 수 있으므로 `decision: "block"` 으로 추가 턴을 만들지 않는다. 충족되지 않은 사실(빠진 receipt, PASS 가 아닌 판정이나 결론 없음과 그 prose 위치, candidate 불일치, candidate 확인 불능)과 판정 대상 session id·run id 는 stderr 진단으로만 남긴다. 다음 행동(기다림, 재실행 범위, 수정 주체, run 정리)은 훅이 처방하지 않고 메인이 판정 prose 와 마감 절차 문서를 읽고 정한다. 두 receipt 뒤에 기록된 `pr_merged` 의 merge head 가 candidate HEAD 와 같고 고정한 worktree 가 지워진 run(`pr-finalize.sh` 의 merge 뒤 정리)은 검증한 commit 이 그대로 merge 된 것으로 보고 지워진 worktree 를 다시 확인하지 않고 마감 조건을 충족한 것으로 본다.

**차단**: tool 차단은 아니다. 필요 시 stdout JSON 으로 메인 turn 을 재발화한다.

### session-end-close-run.sh

**시점**: Claude Code 세션 종료 시.

**역할**:

- 훅 입력 세션의 열린 run 을 모두 본다. 같은 세션에서 run 을 여러 개 열면 메인 매핑은 마지막 run 만 가리키므로, 매핑 하나만 보면 앞의 run 이 닫히지 않는다. 각 run 에 Stop 훅과 같은 보류 판정을 적용해 닫을 수 있는 run 만 `end-run` 으로 닫는다.
- 진행 중인 step 이 있거나, 마감 검증 순서를 지키지 않았거나, 이미 닫힌 run 은 건드리지 않는다.
- 세션 종료는 그 세션에서 더 할 작업이 없다는 뜻이라 PR 마감 전에 run 을 닫는 문제가 없다. 메인이 `end-run` 을 잊은 run 도 마감 기록(`run_finished`, `review.md`)을 남겨 `/run-review` 와 측정 집계에서 빠지지 않게 한다.
- 같은 세션을 나중에 이어 열면 닫힌 run 은 다시 열리지 않는다. 이어서 작업하면 메인이 새 run 을 연다.

**차단**: 없다. 실패해도 세션 종료를 막지 않는다.

## Layer 2 — git hooks

설치 경로: 사용자 repo 의 `.git/hooks/`. `/init-dcness` bootstrap 이 plug-in 의 `scripts/hooks/*` thin shim 을 복사한다. 본체 검증 로직은 사용자 repo 에 복사하지 않고 plug-in SSOT 를 직접 호출한다.

| Hook | Source | 언제 | 하는 일 | 차단 |
|---|---|---|---|---|
| `.git/hooks/pre-commit` | `scripts/hooks/pre-commit` | commit 직전 | main 직접 commit 차단 | O |
| `.git/hooks/commit-msg` | `scripts/hooks/commit-msg` | commit message 확정 전 | 커밋 제목 git-spec 검증 | O |
| `.git/hooks/post-checkout` | `scripts/hooks/post-checkout` | branch checkout/switch 직후 | 브랜치명 위반 경고 + rename 안내 + 새 linked worktree 에 로컬 전용 하네스 파일 연결 | X |
| `.git/hooks/pre-push` | `scripts/hooks/pre-push` | push 직전 | main 직접 push 차단 + 브랜치명 검증 + 로컬 lint-build-test 실행 | O |

`pre-commit` 은 외부 활성 프로젝트에도 배포되며 그 역할은 main 직접 commit 차단 전용이다. 단위 테스트는 커밋 전에 실행하지 않는다. TDD 강제는 git hook 이 아니라 Layer 1 의 `tdd-guard.sh` 가 구현 파일 작성 전에 수행한다.
git hook 차단도 같은 receipt 체계를 쓰되, 기록은 `is-active` 또는 dcness self repo 판정 통과 뒤에만 수행한다. 비활성 외부 프로젝트에서 남아 있는 git hook 이 차단하더라도 `guard-telemetry.jsonl` 을 만들지 않는다. dcness self repo 는 plugin hook 전체를 active 로 만들지 않고, self 작업 중 발생한 `pre-commit` / `commit-msg` / `pre-push` 차단 신호만 git hook shim 기록 지점에서 보존한다. `DCNESS_SESSION_ID` / `DCNESS_RUN_ID` 가 있는 headless worker 컨텍스트에서는 active run 로그에 귀속하고, 없으면 프로젝트 로그에 fallback 한다. `commit-msg` 차단은 `guard=git-commit-msg`, `pre-push` 차단은 `guard=git-pre-push`, `pre-commit` 차단은 `guard=git-pre-commit` 으로 기록한다.

### .git/hooks/pre-commit

**Source**: `scripts/hooks/pre-commit`

**시점**: `git commit` 이 커밋을 만들기 직전.

**역할**:

- 현재 브랜치가 `main` 이면 commit 을 차단한다 (branch → PR → merge 절차 강제). 외부 활성 프로젝트에도 동일 적용된다.
- 단위 테스트는 실행하지 않는다.

**차단**: main 브랜치 commit 시 commit 실패.
차단 시 `guard-telemetry.jsonl` 에 `category=main_block` hit 가 남는다.

### .git/hooks/commit-msg

**Source**: `scripts/hooks/commit-msg`

**시점**: `git commit` 이 commit message 를 확정하기 직전.

**역할**: commit title 을 읽고 `check_git_naming.mjs --title` 로 git-spec 제목 규칙을 검증한다. merge commit 제목은 면제한다.

**차단**: 제목 위반 시 commit 실패.
차단 시 `guard-telemetry.jsonl` 에 `category=git_naming` hit 가 남는다.

### .git/hooks/post-checkout

**Source**: `scripts/hooks/post-checkout`

**시점**: branch checkout/switch 직후.

**역할**:

- 현재 브랜치명이 git-spec 을 어기면 경고와 `git branch -m <올바른-브랜치명>` 안내를 출력한다.
- `git worktree add` 로 새 linked worktree 가 생기면(이전 HEAD 인자가 0) 커밋하지 않은 하네스 파일을 main worktree 원본 링크로 연결한다. 규칙은 [worktree-files.sh](#worktree-filessh)와 같다. clone 직후 main worktree 와 `--no-checkout` worktree 에서는 아무것도 하지 않는다.

**차단**: 없음. Git 이 post-checkout exit code 로 checkout 을 취소하지 않기 때문에 경고 전용이다.

### .git/hooks/pre-push

**Source**: `scripts/hooks/pre-push`

**시점**: `git push` 직전.

**역할**:

- `refs/heads/main` 으로 직접 push 하는 경우 차단
- push 대상 브랜치명이 git-spec 을 어기면 차단
- 저장소 루트에 `.dcness/lint-build-test.sh`가 있으면 push 직전에 확인합니다. 마감 때 `harness/local_checks.py finish`로 실행해 통과했고 커밋과 검사 입력이 같으면 그 결과를 한 번 사용합니다. 기록이 없거나 입력이 달라졌으면 다시 실행하며 실패하면 차단합니다. 브랜치 삭제만 하는 push 는 실행하지 않음. 비공개 저장소에서 `/init-dcness` 가 lint-build-test workflow 대신 설치함 ([`init-dcness.md`](init-dcness.md#lint-build-testyml))

마감 담당자가 기본 Android 스크립트의 입력 범위를 확인해 `finish --project-inputs`로 실행한 경우만 성공 기록을 재사용합니다. 저장소 밖의 별도 설정을 읽거나 빌드 출력 경로에 입력이 섞여 있으면 옵션 없이 실행해 push 때 다시 검사합니다. 작업 파일과 환경변수 외에 `GRADLE_USER_HOME` 또는 기본 `~/.gradle`의 사용자 설정과 초기화 스크립트도 비교합니다. Gradle이나 JVM 실행 옵션으로 설정 경로가 달라질 수 있으면 다시 검사합니다. Gradle이 검사 중에 갱신하는 디렉터리도 검사 종료 시점부터 push까지 비교합니다. Git이 추적하지 않는 하네스 실행 기록은 제외합니다. 명령을 직접 편집했거나 입력을 확인할 수 없으면 push 전에 다시 실행합니다.

**차단**: main push, 브랜치명 위반, 로컬 lint-build-test 실패 시 push 실패.
차단 시 `guard-telemetry.jsonl` 에 `category=main_push_block`, `category=branch_naming`, `category=local_lint_build_test` 중 하나의 hit 가 남는다.

## Layer 3 — CI/CD workflows

설치 경로: 사용자 repo 의 `.github/workflows/`. `/init-dcness` 에서 사용자가 Y 를 선택한 경우 workflow 와 그 workflow 가 실행하는 검사 스크립트 사본(`.github/ci-checks/`)을 함께 설치한다. 설치된 workflow 는 외부 저장소 action 을 호출하지 않고 사용자 repo 체크아웃과 GitHub 공식 `actions/*` 만으로 실행된다. 설치 목록·중립 명명 설치·갱신 경로는 [`init-dcness.md#ci-workflow-snippets`](init-dcness.md#ci-workflow-snippets) 가 SSOT 다.

| Workflow | Trigger | 언제 | 하는 일 | 성격 |
|---|---|---|---|---|
| `.github/workflows/git-naming-validation.yml` | `pull_request` opened/synchronize/reopened/edited | PR 생성/수정/동기화 | 브랜치명 + PR 제목 git-spec 검증 | 선택형 CI gate |
| `.github/workflows/pr-body-validation.yml` | `pull_request` opened/synchronize/reopened/edited | PR 생성/수정/동기화 | PR body issue trailer 검증 | 선택형 CI gate |
| `.github/workflows/doc-path-integrity.yml` | `pull_request` opened/synchronize/reopened/edited | PR 생성/수정/동기화 | repo-relative 경로 참조 실존 검증 | 선택형 CI gate |
| `.github/workflows/doc-sync.yml` | `pull_request` opened/synchronize/reopened/edited | PR 생성/수정/동기화 | index epic 표 drift 검증 + `/design` 산출물 구조 감사 | 선택형 CI gate |
| `.github/workflows/lint-build-test.yml` | `pull_request` | PR 생성/동기화 | 프로젝트 플랫폼의 lint → 빌드 → 단위 테스트 | 선택형 CI gate |
| `.github/workflows/github-project-lifecycle.yml` | `issues`, `pull_request closed` | issue 변경 또는 PR merge | issue/label drift 검출, merged PR `in-progress` label cleanup, 선택적 Project 미러 warning | 선택형 CI/CD |

### .github/workflows/git-naming-validation.yml

**설치**: `/init-dcness` 의 선택형 CI workflow 질문에서 사용자가 CI git-naming 강제를 선택하면 생성한다.

**시점**: `main` 대상 PR 이 opened, synchronize, reopened, edited 될 때.

**역할**: 복사된 `.github/ci-checks/scripts/check_git_naming.mjs` 로 `github.head_ref` 와 PR title 을 검증한다.

**차단**: workflow 실패. hard merge gate 여부는 사용자 repo 의 branch protection/ruleset 설정에 달려 있다.

### .github/workflows/pr-body-validation.yml

**설치**: `/init-dcness` 의 선택형 CI workflow 질문에서 사용자가 PR body close-keyword gate 를 선택하면 생성한다.

**시점**: `main` 대상 PR 이 opened, synchronize, reopened, edited 될 때.

**역할**: 복사된 `.github/ci-checks/scripts/check_pr_body.mjs` 로 PR body 에 issue trailer 가 있는지 확인한다.

허용 패턴:

- `Closes #N`, `Fixes #N`, `Resolves #N`
- `Part of #N`
- `Document-Exception-PR-Close: <사유>`

**차단**: workflow 실패. hard merge gate 여부는 사용자 repo 의 branch protection/ruleset 설정에 달려 있다.

### .github/workflows/doc-path-integrity.yml

**설치**: `/init-dcness` 의 선택형 CI workflow 질문에서 사용자가 doc-path 무결성 검증을 선택하면 생성한다.

**시점**: `main` 대상 PR 이 opened, synchronize, reopened, edited 될 때. 문서가 그대로여도 참조 대상 파일이 삭제·이동되면 stale path 가 생길 수 있으므로 path filter 를 두지 않는다.

**역할**: 복사된 `.github/ci-checks/scripts/check_doc_path_integrity.mjs` 로 활성 프로젝트의 context/SSOT 문서(`CLAUDE.md`, `AGENTS.md`, root `architecture.md`, `docs/index.md`, `docs/project-context.md`, `docs/architecture.md`, `docs/conventions.md`, `docs/modules/**`, `docs/decisions/**`) 안 repo-relative path 참조가 실제 파일 또는 디렉토리를 가리키는지 확인한다.

**차단**: workflow 실패. hard merge gate 여부는 사용자 repo 의 branch protection/ruleset 설정에 달려 있다.

### .github/workflows/doc-sync.yml

**설치**: `/init-dcness` 의 선택형 CI workflow 질문에서 사용자가 doc-sync 신선도 검증을 선택하면 생성한다.

**시점**: `main` 대상 PR 이 opened, synchronize, reopened, edited 될 때.

**역할**: 복사된 `.github/ci-checks/` 사본으로 활성 프로젝트의 `docs/index.md` `## 에픽` / `## 모듈` 생성 표가 파생 원본과 일치하는지 확인한다. index 표는 `docs/epics/epic-NN-*` 디렉토리, `stories.md` frontmatter, `docs/modules/<module-id>/` 에서 파생된다. 같은 workflow 안에서 복사된 `check_design_artifact_structure.mjs` 도 실행해 신규 `/design` 산출물의 agent-first 핵심 섹션과 line budget 을 감사하고, `dcness-story-runner plan` 을 재사용해 path 정렬 후 story 비연속 block 또는 알려진 `depends_on` 역순인 pack 을 설계 PR 단계에서 차단한다.

**빈 환경**: `docs/index.md`, `docs/architecture.md`, 또는 유효 epic/module 이 없는 갓 시드된 프로젝트에서는 no-op PASS 한다.

**차단**: workflow 실패. hard merge gate 여부는 사용자 repo 의 branch protection/ruleset 설정에 달려 있다.

### .github/workflows/lint-build-test.yml

**설치**: `/init-dcness` 의 선택형 CI workflow 질문에서 프로젝트 플랫폼(TDD 계약의 `platform` 또는 사용자에게 확인한 값)에 template 이 있으면 추천 ON 으로 생성한다. 현재 template 은 Android 만 있으며, 플랫폼 미지정·template 없음·Android 모듈 구성 불일치면 설치를 건너뛰고 이유를 출력한다.

**시점**: `main` 대상 PR 이 열리거나 동기화될 때.

**역할**: 사용자 repo 의 빌드 도구로 lint → 빌드 → 단위 테스트를 실행한다. Android 기본 명령은 `./gradlew :app:lintDebug`, `:app:assembleDebug`, `:app:testDebugUnitTest` 이며 설치 후 수정할 수 있다. 결정 규칙은 [`init-dcness.md#lint-build-testyml`](init-dcness.md#lint-build-testyml) 가 SSOT 다.

**차단**: 한 단계라도 실패하면 workflow 실패. hard merge gate 여부는 사용자 repo 의 branch protection/ruleset 설정에 달려 있다.

### .github/workflows/github-project-lifecycle.yml

**설치**: `/init-dcness` 의 GitHub Project lifecycle bootstrap 에서 사용자가 lifecycle guard 를 선택하면 생성한다.

**시점**:

- issue opened/edited/labeled/unlabeled
- PR closed, 단 merged PR 만 `in-progress` label cleanup 후보

**역할**:

- issue/label drift 검출. Project 좌표가 있으면 Project field drift 는 warning 으로만 보고
- merged PR body 의 close keyword 대상 issue 에서 `in-progress` label 제거. Project 좌표가 있으면 Project Status `Done` 도 best-effort 미러
- `Part of #N` 만 있는 PR 은 cleanup 후보로 보지 않음

**필수 설정**: label cleanup 에는 workflow `issues: write` 권한이 필요하다. Project v2 미러까지 쓰려면 `secrets.DCNESS_PROJECT_TOKEN`, `vars.DCNESS_PROJECT_NUMBER`, `vars.DCNESS_PROJECT_OWNER` 가 필요하다.

**차단/보정**: issue/label drift 는 workflow 실패로 드러난다. Project field drift 와 미러 실패는 warning 으로만 보고한다. 전달된 token 을 GitHub 이 거부하면(HTTP 401) 검증·보정을 수행할 수 없으므로 건너뛴 대상과 이유를 warning 으로 남기고 성공으로 끝낸다 — 권한 부족(403)이나 잘못된 인자는 종전대로 실패다. merged PR 보정은 `apply: "true"` 로 label 을 수정하고, 좌표가 있으면 선택적 Project 상태를 best-effort 로 미러한다.

## 문서 동기화 게이트

hook 또는 workflow 를 추가/삭제/이름 변경할 때 이 문서가 빠지지 않도록 `tests/test_surface_docs_sync.py` 가 다음을 검사한다.

| Source | 문서에 있어야 하는 것 |
|---|---|
| `hooks/hooks.json` | 모든 CC hook script 의 `### <script>.sh` 상세 섹션 |
| `commands/init-dcness.md` / `docs/plugin/init-dcness.md` 의 `scripts/hooks/*` copy 목록 | 모든 사용자 repo git hook 의 `### .git/hooks/<name>` 상세 섹션 |
| `commands/init-dcness.md` / `docs/plugin/init-dcness.md` 의 선택형 `.github/workflows/*.yml` 목록 | 모든 workflow 의 `### .github/workflows/<name>.yml` 상세 섹션 |

이 테스트는 hook 구현 변경의 의미까지 판정하지 않는다. 하지만 등록 공개 노출 범위가 바뀌었는데 `hooks.md` 요약/상세가 누락되는 회귀는 CI에서 막는다.

## 등록 메커니즘

**CC hooks**: [`hooks/hooks.json`](../../hooks/hooks.json) 이 event, matcher, script command 를 정의한다. Claude Code 가 plug-in 활성 시 표준 경로를 자동 인식한다.

**git hooks**: `/init-dcness` bootstrap 이 사용자 repo 의 `.git/hooks/` 에 thin shim 을 always-overwrite 한다. hook 본체는 self-repo, `CLAUDE_PLUGIN_ROOT`, plug-in cache 중 실행 문맥에 맞는 검증 script 를 resolve 한다.

**CI/CD workflows**: `/init-dcness` 가 사용자 선택에 따라 workflow 를 `.github/workflows/` 에, 검사 스크립트 사본을 `.github/ci-checks/` 에 always-overwrite 한다. 사본은 설치 시점 plugin 버전에 고정되며 `/init-dcness` 재실행으로 갱신한다.

`CLAUDE_PLUGIN_ROOT` 는 plug-in hook 실행 시 Claude Code 가 자동 설정하는 env 다. 이 값은 모든 활성 프로젝트 hook 에서 존재하므로 infra mode 신호로 쓰면 안 된다.

## 우회 / opt-out

| Mechanism | Scope | Effect |
|---|---|---|
| 미활성 프로젝트 | 전체 CC hook | `is-active` 게이트에서 즉시 no-op |
| `.no-dcness-guard` cwd marker | file-guard | file boundary / 외부 변경 차단 목록 / PR 본문·제목 사전 검사 / 로컬 lint-build-test 우회 차단 임시 우회 |
| `tdd-exempt: <사유>` 파일 marker | tdd-guard | 해당 파일의 test 부재 차단만 사유와 함께 override |
| `DCNESS_INFRA=1`, `~/.claude/.dcness-infra`, dcNess self repo marker | file-guard | dcNess 자체 작업에서 infra path 보호와 PR 본문·제목 사전 검사 해제 |

catastrophic-gate 에는 marker override 가 없다. `tdd-exempt: <사유>` 는 tdd-guard 의 test 부재 차단에만 적용되며, file-guard / catastrophic-gate / git hook 을 우회하지 않는다. git hook 의 `--no-verify` 우회는 가능하지만 dcNess 절차상 금지다. 로컬 lint-build-test 를 설치한 프로젝트에서는 file-guard 가 Claude 의 `git push --no-verify` 를 막는다. CI/CD workflow 는 GitHub 에 올라온 PR/issue 이벤트에서 다시 검증한다.

## 참조

자연어 SSOT:

- [`CLAUDE.md`](https://github.com/Daeguk-Sun/dcNess/blob/main/CLAUDE.md#dcness-강제-원칙-룰-추가설계-시-가드레일) — 강제 영역 2가지
- 본 문서 [catastrophic-gate.sh](#catastrophic-gatesh) — 순서 차단 훅 진본
- [`git-spec.md`](git-spec.md) — branch / commit / PR naming + PR trailer
- [`issue-lifecycle.md`](issue-lifecycle.md) — Project lifecycle workflow 의미
- [`loop-procedure.md`](loop-procedure.md) — begin-run / begin-step / end-step / end-run mechanics

코드 SSOT:

- [`harness/hooks.py`](../../harness/hooks.py) — CC hook handler dispatch
- [`harness/session_state.py`](../../harness/session_state.py) — 활성 프로젝트 판정 + run state machine
- [`harness/agent_boundary.py`](../../harness/agent_boundary.py) — file boundary + 외부 변경 차단 목록
- [`scripts/check_git_naming.mjs`](../../scripts/check_git_naming.mjs) — git naming validator
- [`scripts/check_pr_body.mjs`](../../scripts/check_pr_body.mjs) — PR body validator
- [`scripts/github_project_lifecycle.mjs`](../../scripts/github_project_lifecycle.mjs) — Project lifecycle validator/applicator

등록 manifest:

- [`hooks/hooks.json`](../../hooks/hooks.json) — CC hook 등록
- [`.claude-plugin/plugin.json`](../../.claude-plugin/plugin.json) — plug-in metadata

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
