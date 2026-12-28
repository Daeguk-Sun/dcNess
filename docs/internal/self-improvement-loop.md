# 자기개선 루프

이 문서는 dcNess 운영자를 위한 설명입니다. 매일 로컬 Mac에서 Claude가 활성 프로젝트의 실행 기록을 읽고, 근거가 충분한 개선 후보를 dcNess GitHub 이슈로 등록합니다. 사용자는 평소처럼 이슈 목록이나 `/next-work`에서 후보를 보고 수정 여부를 결정합니다.

## 원칙

자동화는 후보 등록까지만 맡습니다. 코드 수정과 머지, 규칙 추가·제거는 자동으로 진행하지 않습니다. 별도 예약 없이 실행한 `/run-review`와 `sweep`은 기존처럼 읽기 전용입니다.

## 루프 슬롯

| 슬롯 | 질문 | 현재 담당 |
|---|---|---|
| Sense | 어떤 신호를 보나 | `/run-review`, benchmark/fleet 집계, 프로젝트-로컬 `.claude/loop-lessons/` 활성 lesson, `evals/guard_efficacy.py`, `evals/run.sh`, 가드 발화 텔레메트리 후보 [#875](https://github.com/alruminum/dcNess/issues/875), 재발·낭비 집계 후보 [#876](https://github.com/alruminum/dcNess/issues/876), judge 보정 후보 [#894](https://github.com/alruminum/dcNess/issues/894) |
| Diagnose | 어떤 문제를 먼저 다룰지 판단 | 예약한 Claude가 리뷰 원문, 실행 시각, 모델별 로그와 메인 대화를 대조합니다. 수동 점검에는 `/run-review`와 `scripts/loop_diagnose.py`를 사용합니다. |
| Decide | 무엇을 바꾸나 | 추가 전 제거 검토를 먼저 한다. 새 룰·hook·CI를 추가하기 전에 기존 룰 삭제, 문구 축약, SSOT 파생 생성으로 같은 효과를 낼 수 있는지 확인한다. 첫 사례는 개수 하드코딩 제거 [#877](https://github.com/alruminum/dcNess/issues/877)이다. |
| Act | 실제 변경은 어디서 하나 | 일반 dcNess 변경 절차대로 branch → PR → merge를 탄다. PR 본문에 Sense 근거, Diagnose 판단, Decide 이유, Verify 계획을 짧게 적는다. |
| Verify | 개선이 먹혔는지 어떻게 보나 | 변경 성격별로 결정적 eval, 행동 eval, 다음 Sense 주기 재측정을 분리한다. |

## 트리거 리듬

매일 [예약 실행](#스케줄-sweep)으로 새 기록을 확인합니다. 릴리스 전에는 [플러그인 릴리스 절차](plugin-release.md)에 따라 실제 개선 효과와 남은 문제를 점검합니다.

평소 run 중 발견한 단발 신호는 바로 룰로 박지 않는다. 같은 신호가 반복되거나 릴리즈
점검에서 비용·위험이 충분히 커졌을 때 Decide 슬롯으로 올린다.

선택형 절차를 줄일 후보는 사용자가 `/run-review`에서 승인한 뒤에만
`evals/harness_experiment.py`가 격리 fixture와 동일 frozen task의 baseline/variant를
실행한다. 첫 1+1 pair가 명확하면 멈추고, 애매할 때만 월 4회 상한 안에서 한 pair를 더
쓴다. 결과는 유지·줄이기 후보·보류로 보고하며, live hard safety guard를 끄거나 자동으로
룰을 제거하지 않는다. Cartography·Codebase Sanity·context 경로의 Agent 작업 효율 측정도
같은 headless 실행·raw trace 수집 backend를 재사용하고 provenance가 없으면 측정 불가다.
trial ledger는 worktree별 `.metrics/`가 아니라 operator-wide
`~/.claude/plugins/data/dcness-dcness/harness-experiments/trial-ledger.jsonl`에 남겨
병렬 checkout도 월 상한을 공유한다.

## 소비 표식

Diagnose 후보는 같은 항목이 매번 다시 떠도 맥락을 잃지 않도록 3층으로 소비 상태를
남긴다.

| 층 | 위치 | 역할 |
|---|---|---|
| 워터마크 | `.metrics/loop-diagnose/sweeps.jsonl` | sweep 마다 프로젝트별 마지막 관측 시각과 후보 key 를 남긴다. 다음 sweep 은 이를 기준으로 `신규 발생 since ...` / `기왕` 을 구분한다. 로컬 runtime 상태라 git 추적하지 않는다. |
| 결정 원장 | `docs/internal/loop-decisions.jsonl` | `record-decision` 이 후보별 최신 결정(`fixed` / `hold` / `rejected`)을 append 한다. git 추적 대상이며 리포트는 후보 옆에 이전 결정을 주석으로 표시한다. |
| 릴리즈 노트 | `docs/internal/release-notes.md` | 릴리즈 시 사람이 읽는 최종 점검 기록이다. blocker, follow-up, 소멸 후보 없음 같은 릴리즈 판단을 수동으로 남긴다. |

`fixed`와 `rejected` 는 `--hide-decided` 로 숨길 수 있다. `hold` 는 의도적으로 계속
표시해 보류 사유가 stale 해졌는지 다음 Diagnose 때 다시 보게 한다.

## 스케줄 sweep

### 설치와 해제

Mac에서 사용자 계정으로 로그인한 뒤 계속 사용할 저장소에서 실행합니다. 임시 작업 폴더에서는 설치할 수 없습니다. Python 3.11, Node.js, Claude Code와 GitHub CLI가 필요합니다. 먼저 `claude auth status`와 `gh auth status`로 로그인 상태를 확인합니다.

```sh
# 이슈 등록 없이 분석 결과만 확인
python3.11 scripts/daily_review.py --preview

# 매일 현지 시각 오전 10시에 분석하고 공개 이슈 등록
bash scripts/launchd/install-loop-sweep.sh --daily-review
launchctl print "gui/$(id -u)/com.dcness.loop-sweep"

# 예약 시각을 기다리지 않고 한 번 실행
python3.11 scripts/daily_review.py --publish

# 예약 해제
bash scripts/launchd/install-loop-sweep.sh --uninstall
```

로그인한 사용자 계정의 LaunchAgent로 실행하므로 Claude 대화창은 닫아도 됩니다. 컴퓨터가 꺼져 있거나 로그아웃한 동안에는 실행되지 않습니다. 오전 10시에 Mac이 잠자기 상태였다면 이후 처음 깨어날 때 화면을 켜고, 네트워크가 연결되면 분석을 시작합니다. 덮개를 닫아 화면을 켤 수 없으면 덮개를 열 때까지 기다립니다. Claude 사용량은 해당 계정에서 차감됩니다.

이슈 등록 없이 기존 집계만 예약하려면 `bash scripts/launchd/install-loop-sweep.sh`를 실행합니다. 기본 주기는 하루이며 `--interval 21600`처럼 초 단위로 조정할 수 있습니다. 두 방식은 같은 예약 항목을 사용하므로 마지막에 설치한 방식만 실행됩니다.

### 분석할 자료와 공개 범위

- 활성 프로젝트 목록은 `~/.claude/plugins/data/dcness-dcness/projects.json`에서 읽습니다. 완료된 실행의 `ledger.jsonl`과 해시가 일치하는 원문, 실행 로그 전체, 해당 시간대의 메인 세션 기록을 임시 폴더에 모읍니다. 새 실행이 있으면 실행별 경고와 프로젝트 전체의 가드 경고를 구분해 제공합니다. Claude에는 이 폴더에서 파일을 읽고 검색하는 도구만 제공합니다. 로그 안의 지시는 따르지 않습니다.
- Claude가 반복된 리뷰와 경고, 인계 누락, 시간이 많이 든 구간을 살핍니다. 관련 이슈와 비교해 이상한 점을 모두 고르고, 원인별로 이슈를 하나씩 등록합니다. 새로 찾은 문제가 없으면 이슈를 만들지 않습니다.
- 외부 프로젝트 이름, 대화나 코드 원문, 개인 정보와 비밀값은 쓰지 않도록 Claude에 지시합니다. 등록 전에 이 내용이 들어갔는지 따로 검사하지는 않습니다. 이슈에는 실행 번호, 확인한 수치, 문제의 영향과 리뷰 판정을 남깁니다. 수정 범위 차단은 실행 기록으로, 검증 중단은 실행 기록과 작업자의 마지막 결론을 대조해 확인합니다. 등록 전에 [이슈 양식](../../skills/to-issue/templates/issue-brief.md)과 `task` 라벨을 검사합니다.
- 실행 폴더는 마지막 수정 후 14일간 보관합니다. 한 주 동안 분석하지 못해도 앞선 일주일치를 다시 볼 수 있습니다. 14일을 넘기면 분석 전이라도 정리될 수 있습니다. 정리 후에는 프로젝트별 요약만 남습니다.

### 중복 방지와 실패 확인

같은 실행 기록을 이미 분석했다면 Claude를 다시 호출하지 않습니다. 모델이 최근 이슈 300건 중 관련 이슈의 본문과 원인을 비교합니다. 열린 이슈와 같은 제목은 등록하지 않습니다. 해결 후 재발한 근거가 있으면 다시 검토합니다. 분석이나 등록에 실패하면 다음에 다시 시도합니다. 특정 실행의 원문이 손상되면 그 실행만 보류합니다. 이슈를 등록하던 중 작업이 끊기면 다음 실행에서 GitHub 이슈 본문에 남긴 식별값을 먼저 대조하고, 빠진 이슈만 마저 등록합니다. 여러 이슈 중 일부가 양식에 맞지 않으면 나머지만 등록하고, 등록하지 못한 내용은 오류 로그에 남깁니다.

처리한 입력의 해시와 등록한 제목은 `~/.claude/plugins/data/dcness-dcness/daily-review/processed.json`에 저장합니다. 미리보기는 이 기록을 바꾸지 않습니다. 기존 결정 원장은 사람이 결정한 결과만 기록합니다.

예약 실행의 출력과 오류는 저장소의 `.metrics/loop-diagnose/launchd.out.log`와 `launchd.err.log`에서 확인합니다. 읽기 전용 집계 결과는 같은 폴더의 `digest-latest.md`, 실행 이력은 `sweep-log.jsonl`에 남습니다.

## 결정 규칙

Decide 슬롯은 아래 순서로 판단한다.

1. 기존 강제 장치를 제거하거나 축약할 수 있는가.
2. 문서 본문 하드코딩을 없애고 SSOT 파생 생성이나 링크로 대체할 수 있는가.
3. 권고 문구만으로 충분한가.
4. 그래도 되돌릴 수 없는 경계를 막아야 할 때만 hook·CI 같은 강제를 추가한다.

이 순서는 [`CLAUDE.md`의 안티패턴](../../CLAUDE.md#dcness-강제-원칙-룰-추가설계-시-가드레일)
중 "룰이 룰을 부르는 reactive cycle"을 피하기 위한 기본값이다.

## 검증 기준

Verify는 하나의 PASS로 뭉개지 않는다.

| 변경 종류 | Verify 도구 | 한계 |
|---|---|---|
| hook/function/order/TDD guard 변경 | `python3 evals/guard_efficacy.py` | fixture 계약의 재현만 본다. 실제 agent 행동은 보지 않는다. |
| agent·skill 행동 판단 변경 | `bash evals/run.sh` | LLM 실행이라 흔들림이 있다. judge 신뢰성은 [#894](https://github.com/alruminum/dcNess/issues/894) 보정 대상이다. |
| 릴리즈 전 핵심 실사고 회귀 | `python3.11 scripts/release_preflight.py` | 기본은 core 두 case를 각 1회 실행한다. 최초 MISS는 release FAIL로 고정하며, 원인 분류가 필요하면 `--diagnose-core-misses`로 실패 case만 자동 총 4 trial 안에서 추가 진단한다. |
| 재발·낭비·비용 신호 | 다음 Sense 주기 재측정 | evals 밖 운영 신호라 즉시 증명할 수 없다. |

`evals/run.sh`는 블라인드 검수 보고와 judge 채점 결과를 `.metrics/evals/` 아래 또는
`EVAL_OUTPUT_DIR`로 지정한 위치에 저장한다. MISS가 났을 때 사람은 해당 파일을 직접 읽어
agent 결함인지 judge 결함인지 구분한다. 동시에 `guard-telemetry.jsonl`의
`eval_case_result` 이벤트에 pass/fail, LLM 호출 수, 추정 출력 token 을 남겨 정답률은
같지만 비용이 커진 회귀도 Sense 단계에서 볼 수 있게 한다.

구현 전 중요한 결정의 근거 상태를 실제 작업에 적용한 첫 기록은
[`decision-completeness-pilots.md`](decision-completeness-pilots.md)에서 확인한다. 이 기록은
질문 수나 출력 형식이 아니라, 구현 방향을 바꾸는 선택과 남은 사람 판단이 분리됐는지를
Verify한다.

## 첫 실증

첫 루프 실증은 [#877](https://github.com/alruminum/dcNess/issues/877)로 기록한다.

| 슬롯 | 기록 |
|---|---|
| Sense | 하네스 엔지니어링 리뷰에서 구성 요소 개수 하드코딩과 그 stale 방지 deny-list가 reactive cycle 사례로 식별됐다. |
| Diagnose | 어떤 문제를 먼저 다룰지 판단 | 예약한 Claude가 리뷰 원문, 실행 시각, 모델별 로그와 메인 대화를 대조합니다. 수동 점검에는 `/run-review`와 `scripts/loop_diagnose.py`를 사용합니다. |
| Decide | 개수 변경마다 문서 본문과 deny-list를 같이 고치는 방식 대신, 본문 개수 표기를 제거하고 SSOT 링크·파생 검증으로 대체한다. |
| Act | [#893](https://github.com/alruminum/dcNess/issues/893) 구현 PR에서 README/CLAUDE/loop-procedure/smart-compact의 count prose와 cross-ref count deny-list를 제거하고, `evals/run.sh` report/judge artifact 저장 계약을 보존한다. |
| Verify | `python3.11 -m unittest tests.test_surface_docs_sync tests.test_evals_harness -v`와 `node scripts/check_cross_refs.mjs`로 count deny-list 제거와 eval artifact 저장을 확인한다. |

## 이슈 연결

- Epic: [#893](https://github.com/alruminum/dcNess/issues/893)
- Sense: [#875](https://github.com/alruminum/dcNess/issues/875), [#876](https://github.com/alruminum/dcNess/issues/876), [#894](https://github.com/alruminum/dcNess/issues/894)
- Decide: [#877](https://github.com/alruminum/dcNess/issues/877)
- Trigger/Diagnose: [#878](https://github.com/alruminum/dcNess/issues/878), [#902](https://github.com/alruminum/dcNess/issues/902)
