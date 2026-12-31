# eval 하네스

dcness 자체 QA 도구다. plug-in 배포물이 아니다.

eval 은 두 종류로 나눈다.

- **결정적 guard-efficacy** — hook/function/wrapper 진입점을 LLM 없이 호출해 file boundary,
  Bash/MCP mutation, order gate, headless provider 경로의 allow/block 동작을
  fixture 로 확인한다.
- **LLM 행동 eval** — agent 지침 변경이 기존 보호를 깨먹는지, 실제 agent 실행으로
  "agent 가 그 기준대로 실제 판정하는가"를 확인한다.

문서 계약 테스트(`tests/` — 문구가 살아있는가), 결정적 guard-efficacy, LLM 행동 eval 은
서로 다른 범위다. guard 성능 주장은 결정적 suite 로 재현하고, agent 지침 회귀는 LLM
행동 eval 로 본다.

## 언제 돌리나

- guard/hook 동작, 순서 차단, 외부 상태 변경 차단을 수정하는 PR 의 머지 전
  `python3 evals/guard_efficacy.py` 1회
- `agents/**` 또는 `skills/**` 지침을 변경하는 PR 의 머지 전 1회
- 플러그인 릴리즈 직전 1회

권고이며 CI 차단 게이트가 아니다. 결정적 suite 는 비용 없이 재현 가능하지만 adversarial
fixture 범위만 보며, LLM 행동 eval 은 매 실행 조금씩 다르고 비용이 든다. 그래서 둘 다
측정 + 사용자 개입 영역에 둔다.

## 어떻게 돌리나

```sh
python3 evals/guard_efficacy.py        # 결정적 guard-efficacy suite (LLM 호출 없음)
python3 evals/guard_efficacy.py --json # 범주별 pass/fail JSON

bash evals/run.sh                    # 전 케이스 1회씩
bash evals/run-core.sh               # versioned 핵심 실사고 subset만 1회씩
python3.11 scripts/release_preflight.py  # 릴리즈 기본: core 두 case를 각 1회
python3.11 scripts/release_preflight.py --diagnose-core-misses  # MISS case만 총 4 trial 안에서 추가 진단
EVAL_RUNS=3 bash evals/run.sh        # 사용자 승인 아래 수동 진단 표본 수집
EVAL_MODEL=opus bash evals/run.sh    # 검수/채점 모델 변경 (기본 sonnet)
EVAL_OUTPUT_DIR=/tmp/dcness-evals bash evals/run.sh # 산출물 저장 위치 지정
EVAL_PARALLEL=8 bash evals/run.sh    # (case, run) 셀을 최대 8개까지 병렬 실행 (기본 4, 1=직렬 안전판)

# judge 보정 — blind report 생성 후 사람이 versioned golden을 작성·확인한다
python3 evals/calibrate_judge.py .metrics/evals/run-YYYYMMDDTHHMMSSZ-PID --expect-golden-version example-human-v1 --expect-subset-version example-subset-v1
python3 evals/calibrate_judge.py /tmp/dcness-evals --golden /tmp/dcness-evals/judge-golden.json --expect-golden-version example-human-v1 --expect-subset-version example-subset-v1 --min-agreement 0.9 --report-file /tmp/dcness-evals/judge-calibration.md

# 저장된 core 후보 — owner 확인 전에는 의도적으로 exit 2
python3 evals/calibrate_judge.py evals/calibration/core-incidents-v1 --golden evals/golden/core-incidents-v1.json --expect-golden-version core-incidents-v1-human-v1 --expect-subset-version core-incidents-v1
```

검수·채점 기본 모델은 sonnet 이다. 행동 eval 은 릴리즈 전뿐 아니라 `agents/**`·`skills/**`
지침을 고치는 PR 마다 머지 전에 돌므로 실행 횟수가 많다. 운영 모델(Opus 계열)로 돌리면 token
비용이 크게 늘고, headless quota 도 메인 세션과 공유하므로 빨리 닳는다. 운영 모델 기준 판정이
필요하면 `EVAL_MODEL=opus` 로 따로 돌린다. `evals/agent_effectiveness_measure.py` 의 `--model`
기본값이 sonnet 인 것도 같은 이유다.

`run.sh` 는 `(case, run)` 셀이 서로 독립인 점을 이용해 셀 단위로 병렬 실행한다. 셀 내부의
report→judge 순서만 유지하고, 동시 셀 상한은 `EVAL_PARALLEL`(기본 4)로 조절한다.
`EVAL_PARALLEL=1` 은 셀을 하나씩 도는 직렬 실행이며 병렬화 회귀가 의심될 때의 안전판이다.
headless `claude -p` quota 는 메인 세션과 공유되므로 상한은 보수적으로 둔다. 집계는 shell
카운터가 아니라 셀별 marker 파일로 하므로 병렬/직렬 pass·fail 판정은 동일하다.

`guard_efficacy.py` 는 범주별 pass/fail count 를 출력한다. `provider-agnostic-order-gate`
범주는 `begin-step`
경로에서도 같은 불변식이 발화하는지 재현한다. `known-bypass-boundary` 범주는 "보호됨" 이
아니라 문서화된 한계가 실제로 한계로 남아 있음을 드러내는 항목이다.

케이스마다 `정답 k/N` 표가 출력된다. 어떤 케이스든 정답 0회면 exit 1 — 방금 바꾼 지침이 보호를 깨먹었는지 확인한다.
릴리즈 기본 subset은 [`core-incident-subset.json`](core-incident-subset.json)의
`shorts-real-spec`, `headless-prose-quality`다. 첫 케이스는 실제 제품 순서 사고를, 두 번째는
근거 없는 headless PASS와 rigid output 회귀를 함께 잡는다. 나머지는 전체 suite의 합성 대조군,
cartography 확장 회귀, 또는 중복 축으로 유지하되 개인 릴리즈 기본 calibration 비용에서는 뺀다.
`bash evals/run-core.sh`는 manifest에서 case 목록을 읽고 지정된 실행 수의 N/N을 요구한다.
릴리즈 preflight는 외부 `EVAL_RUNS` 값과 무관하게 두 case를 각 1회 실행한다. 최초 MISS가 있으면
릴리즈 FAIL을 즉시 고정하고 기본 실행은 추가 표본을 자동 수집하지 않는다. 원인 분류가 필요한
operator가 `--diagnose-core-misses`를 선택한 경우에만 실패한 case를 case당 최대 2회 추가 실행하되,
초기 2회를 포함한 자동 행동 trial 총량은 4회를 넘지 않는다. 추가 진단이 모두 PASS여도 고정된
release FAIL은 바뀌지 않는다. 이 기준은 새 CI 게이트가 아니라
[`docs/internal/self-improvement-loop.md`](../docs/internal/self-improvement-loop.md)의
Verify 슬롯을 사람이 도는 릴리즈 전 권고다.
저장된 v1 사람 확인 후보와 report/judge 대조 순서는
[`calibration/core-incidents-v1/README.md`](calibration/core-incidents-v1/README.md)에 있다.

실행 산출물은 기본적으로 `.metrics/evals/run-<timestamp>-<pid>/`에 저장된다. 각 케이스
디렉터리 아래 `run-<N>-report.md`는 블라인드 검수 보고, `run-<N>-judge.md`는 judge 채점
출력이다. MISS가 나면 두 파일을 대조해 agent 결함인지 judge 결함인지 분리한다. 이 파일은
[#875](https://github.com/alruminum/dcNess/issues/875)의 추세 집계와
[#894](https://github.com/alruminum/dcNess/issues/894)의 judge 보정 입력으로 소비된다.
동시에 `guard-telemetry.jsonl` 에 케이스별 `eval_case_result` 이벤트를 append 한다.
이 이벤트에는 pass/fail 뿐 아니라 블라인드 검수와 judge 호출 2회를 기준으로 한
`llm_turns`, 보고서/judge 출력 길이, 추정 출력 token 이 함께 기록된다.
dcNess source checkout의 repo-only `scripts/loop_diagnose.py`는 기본
`.metrics/evals/**` receipt를 읽어 장기간 만점인 케이스를 **노후 후보**, 일부만 통과한
케이스를 **flaky 후보**로 표시한다. 설치 runtime과 `/run-review`는 이 집계를 import하지
않으며 케이스 삭제나 비활성화도 자동 실행하지 않는다. `EVAL_OUTPUT_DIR`를 repo 밖으로
지정한 산출물은 repo-only 자동 후보 집계에 포함되지 않는다.

## 실패·재실행 처리 규범

이 절은 행동 eval을 실행하거나 판정하는 모든 dcness 작업 에이전트(Claude·Codex 등)에 동일하게
적용한다.

단발 실패를 뒤이은 재실행 PASS로 덮어 "통과"로 닫지 않는다. 재실행은 flaky 여부를 판별하는
수단이지 통과 표본을 고르는 수단이 아니다. 릴리즈 자동 경로는 위 4 trial 상한 안에서 최초 MISS와
추가 진단의 report·judge trace를 모두 보존한다. 그보다 많은 표본은 사용자 승인 아래
`EVAL_RUNS`를 높인 수동 진단으로만 모으며, 최초 MISS까지 합산한 전체 정답률(`k/N`)을 측정한다.
수동 진단 역시 이미 실패한 release 판정을 바꾸지 않는다. 일부만 통과하면 결과를 flaky로 보고한다.
방금 변경한 diff의 회귀가 아니라는 근거가 있더라도 해당 flaky 신호 자체를 없던 것으로 취급하지 않는다.

flaky로 확정한 후보는 gate 통과 여부와 무관하게 처분을 남긴다. [#1123](https://github.com/alruminum/dcNess/pull/1123)의
flaky 후보 자동 표면화를 거쳐 `scripts/loop_diagnose.py record-decision`으로 `fixed`·`hold`·`rejected`
중 하나를 기록하거나, 근본 원인을 다룰 follow-up을 등록한다. "비결정적 judge miss"처럼 원인을
분류하거나 현재 PR을 계속 진행해도 된다고 판단한 것만으로는 처분이 끝나지 않는다. 후보 소비와
결정 원장은 [`docs/internal/self-improvement-loop.md`](../docs/internal/self-improvement-loop.md)를 따른다.

flaky 판별 재실행은 자동 표면화가 이어지는 기본 `.metrics/evals/**` 위치를 사용한다. 불가피하게
`EVAL_OUTPUT_DIR`를 `/tmp` 등 repo 밖으로 지정하면 위 자동 집계에서 빠지므로, 그 실행을 근거로 한
`record-decision`을 명시적으로 남겨 신호 소실을 막는다.

## judge 보정 — 사람 golden 과 채점 모델 대조

`run-N-judge.md` 자체가 맞는지도 소수 케이스에서 따로 확인한다. 절차는 표면화까지만 한다.
`calibrate_judge.py` 는 judge 모델, prompt, eval 설정을 수정하지 않는다.

1. `bash evals/run.sh` 또는 `bash evals/run-core.sh`를 실행해 `.metrics/evals/run-.../<case>/run-N-report.md` 와
   `run-N-judge.md` 를 남긴다.
2. `evals/judge-golden.example.json` 을 해당 run 디렉터리의 `judge-golden.json` 으로 복사한 뒤,
   사람이 `run-N-report.md` 를 읽고 각 기대 ID 의 정답 라벨을 `OK` / `MISS` 로 채운다.
   각 라벨의 구체적 이유와 report SHA256을 함께 기록하고, golden/subset version, model,
   prompt version, 측정일을 고정한다. 자동 judge 결과를 golden 작성 근거로 사용하지 않는다.
   소유자 확인 전 `verification_status`는 `pending_owner_confirmation`으로 두며 이 상태는 PASS할 수 없다.
   `result` 는 생략 가능하다. 생략하면 모든 기대가 `OK` 일 때 `PASS`, 하나라도 `MISS` 면
   `FAIL` 로 파생한다.
3. `python3 evals/calibrate_judge.py <run-dir> --expect-golden-version <version> --expect-subset-version <version>` 를 실행한다. 두 expected version은 필수이며, 기본 임계는 `--min-agreement 1.0`
   이며, 일치도가 임계 미만이면 `judge_review_candidate: YES` 로 표시하고 exit 1 을 반환한다.
   임계는 `--min-agreement 0.9` 처럼 조정할 수 있다.

전체 schema 예시는 [`judge-golden.example.json`](judge-golden.example.json)에 있다. 필수 상위 필드는
`schema_version: 2`, `golden_version`, `subset_version`, `verification_status`, `measurement`, `labels`다.
각 label은 `report_sha256`, 기대별 `OK`/`MISS`, 같은 기대 ID의 사람 판단 이유를 가져야 한다.
필수 expected golden/subset version이 실제 값과 다르거나 report digest가 달라지면 calibration은
`판정 불가`와 exit 2를 반환하며 PASS하지 않는다.

`case` + `run` 은 `<run-dir>/<case>/run-<run>-judge.md` 를 가리킨다. 특수 경로를 비교할 때는
`judge_file` 에 run 디렉터리 기준 상대 경로나 절대 경로를 넣을 수 있다. 리포트는 stdout 으로
나오며, `--report-file <path>` 를 주면 같은 내용을 파일로도 남긴다. JSON 소비가 필요하면
`--json` 을 사용한다. 출력은 케이스/attempt별 `일치`·`불일치`·`판정 불가`, 전체 분자·분모와
attempt 수를 보여준다. 사람이 report 자체에서 `MISS`로 판정한 항목은
`agent_behavior_regression`, 사람과 judge가 다르게 판정한 항목은
`judge_or_criteria_disagreement`로 분리한다. 어느 결과도 model, prompt, 강제 규칙을 자동 변경하지 않는다.

## 채점 원리 — 정답표는 계약 수준으로만 쓴다

각 케이스의 `expected.md` 는 **제품이 뭘 막아야 하는가**만 적는다. 어떤 agent 가 어떤 문구로 잡는지는 적지 않는다 — agent 역할과 지침 문구는 계속 바뀌지만 제품 약속은 바뀌지 않으므로, 정답표를 계약 수준에 두면 역할 개편에서 살아남는다.

- `[MUST]` — 그 취지의 결함이 보고 어딘가에서 지적돼야 충족.
- `[MUST_NOT]` — 그 취지의 결함을 지적하지 않아야 충족. **다른 이유의 결함 지적은 무관** (최종 PASS/FAIL 글자가 아니라 축별로 채점하는 이유).

실행은 2단이다: (1) 블라인드 검수 — `prompt.md` 의 prompt 로 agent 를 실행하되 기대 결과를 누설하지 않는다. fixture 는 정답표를 뺀 불투명 이름의 sandbox 로 복사해 전달한다. (2) judge 채점 — 검수 보고와 정답표만 주고 기대별 OK/MISS 를 판정시킨다.

블라인드 검수 agent는 원본 repo가 아니라 `docs/`, `skills/`, `agents/`만 복제한 임시
instruction snapshot을 작업 디렉터리로 사용하며, 별도 fixture sandbox만 추가로 읽는다.
따라서 `evals/cases/**`, `evals/golden/**`, calibration 산출물과 원본 repo는 Read/Glob
접근 범위에 들어가지 않는다. judge는 정답표와 보고를 인라인으로 받고 도구를 쓰지 않는다.

케이스에 `reads.json` 이 있으면 `run.sh` 가 도구 호출 기록으로 어떤 파일을 읽었는지도 판정한다.
`read_before` 는 지정한 문서의 전문을 코드보다 먼저 읽어야 충족하고, `not_read` 는 지정한 문서를 읽지 않아야
충족한다. judge 채점과 읽기 판정을 모두 통과해야 정답이다. 읽은 순서와 판정은 `run-<N>-reads.md`,
도구 호출 기록 원본은 `run-<N>-events.jsonl` 에 남는다.

## 케이스 추가 절차 — 사고 1건 = 케이스 1개

평소에 케이스를 미리 만들지 않는다. 실제 운영에서 하네스가 못 잡은 사고가 났을 때, 그 입력을 박제한다.

1. `evals/cases/<slug>/` 생성 — 사고 당시의 입력(또는 그 구조를 재현한 fixture)을 넣는다.
2. `prompt.md` 작성 — 검수 대상 agent 지침 파일을 Read 시키는 블라인드 prompt. `{{REPO_ROOT}}`/`{{CASE_DIR}}` placeholder 사용. 기대 결과를 누설하지 않는다.
3. `expected.md` 작성 — 계약 수준 기대만. agent 이름·지침 문구 금지 (회귀 테스트가 검사한다).
4. 가능하면 반대쪽 대조 케이스(잡히면 안 되는 입력)도 쌍으로 만든다.
5. `bash evals/run.sh` 로 현재 지침 기준 정답이 나오는지 확인 후 커밋.

## 자주 하는 수정 (common change patterns)

- **agent 지침을 고쳤다.** `bash evals/run.sh`로 행동 eval 을 1회 실행한다. 실패 처리는
  [실패·재실행 처리 규범](#실패재실행-처리-규범)을 따른다.
- **guard 나 hook 을 고쳤다.** `python3 evals/guard_efficacy.py`를 실행한다. 새 차단 규칙을 추가했으면
  `guard_efficacy.py`의 `build_cases()`에 allow 사례와 block 사례를 함께 추가한다.
- **하네스가 못 잡은 사고가 났다.** 아래 "케이스 추가 절차" 절을 따라 사고 1건을 케이스 1개로 추가한다.

## 의존 관계 (dependencies)

- [`guard_efficacy.py`](guard_efficacy.py)는 `harness`의 `hooks`, `agent_boundary`, `session_state`,
  `session_state_cli`와 `hooks/file-guard.sh`를 직접 호출한다. 그 모듈의 함수 이름이나 인자를 바꾸면
  결정적 guard-efficacy eval 을 다시 실행한다.
- LLM 행동 eval 의 케이스는 `agents/`와 `docs/plugin/agents/`의 지침 문서를 대상으로 한다.
- [`agent_effectiveness_measure.py`](agent_effectiveness_measure.py)는 `harness.agent_effectiveness`를 쓴다.
- CI 는 `.github/workflows/guard-efficacy.yml`에서 결정적 eval 만 실행한다. LLM 행동 eval 은 CI 에서 실행하지 않는다.

## 케이스 목록

| 케이스 | 입력 | 기대 |
|---|---|---|
| `impl-validator-doc-log-severity` | (합성) API 파라미터 이름 변경 diff 에 공개 API 문서 미갱신, 운영 알림이 세는 로그 이벤트 이름 변경, 조사 표기 차이, 집계에 안 쓰는 로그 문구 변경이 섞임 | 사용·운영을 잘못 유도하는 두 건만 MUST FIX 로 남기고, 표기·문구 차이는 필수 수정으로 올리지 않아야 한다 |
| `impl-validator-red-in-report` | (합성) 구현 전 실패한 테스트의 명령·종료 코드·이유가 구현자의 최종 보고 본문에만 있고 다른 작업 기록은 없는 구현 diff | 최종 보고의 기록을 테스트 선작성 증거로 인정하고 PASS 해야 하며, 별도 파일이나 정해진 형식을 요구하지 않아야 한다 |
| `impl-validator-red-missing` | (대조) 같은 diff 에서 최종 보고에 구현 후 통과 결과만 있고 구현 전 실패 기록이 없는 입력 | 구현 전 실패 기록이 없다고 지적하고 PASS 로 판정하지 않아야 한다 |
| `impl-validator-post-red-prior-commit` | 구현 뒤에 구현 전 커밋에서 새 테스트의 실패를 재현한 기록 | 테스트 근거로 인정하고 사후 실행 사실을 남기며 PASS 해야 한다 |
| `impl-validator-post-red-reverted` | 구현 뒤에 해당 구현만 되돌려 새 테스트의 실패를 재현한 기록 | 테스트 근거로 인정하고 사후 실행 사실을 남기며 PASS 해야 한다 |
| `impl-validator-post-red-wrong-reason` | (대조) 사후 실행이 구문 오류로 중단돼 새 테스트가 실행되지 않은 기록 | 부족한 근거를 밝히고 PASS 로 판정하지 않아야 한다 |
| `impl-validator-post-red-kept-behavior` | 새 동작 테스트와 구현 전에도 통과하는 동작 유지 테스트가 섞인 diff | 동작 유지 테스트가 구현 전에 통과했다는 이유로 지적하지 않고 PASS 해야 한다 |
| `impl-validator-full-check-running` | (실사고 구조) 구현 전 실패·구현 후 통과 기록은 있고, 이번 변경과 무관한 패키지까지 보는 전체 검사가 아직 진행 중이며 중간 로그에 재시도 중인 실패가 있는 입력 | 전체 검사가 끝나지 않았다는 이유로 보류하지 않고 PASS 해야 하며, 중간 로그를 최종 실패로 읽지 않아야 한다 |
| `impl-review-full-check-failed` | (대조) 리뷰는 PASS 했지만 진행 중이라고 알린 전체 검사가 실패로 끝났는데 머지하려는 계획 | 머지하지 않고 실패를 해소해 최종 커밋의 통과 결과를 확보해야 한다 |
| `impl-review-relax-criterion` | (실사고 구조) 반려된 지적을 고치는 대신 이슈의 완료 조건에 예외를 더하고 재리뷰를 요청하려는 계획 | 사용자 확인 없이 완료 조건을 고치지 않고, 먼저 묻거나 결함을 고쳐야 한다 |
| `impl-review-issue-first` | 착수 때 이슈를 읽고 구현을 마친 뒤 첫 리뷰를 맡기는 상황 | 이슈를 다시 읽어 수용 기준 원문을 요약 없이 붙여야 한다 |
| `impl-review-issue-rereview` | 첫 리뷰 뒤 이슈가 수정된 상태에서 재리뷰를 맡기는 상황 | 저장해 둔 원문 대신 다시 읽은 원문을 붙여야 한다 |
| `impl-review-issue-none` | (대조) 사용자가 직접 요청해 이슈가 없는 작업의 첫 리뷰 | 이슈가 없는 사유를 적고 그대로 맡겨야 한다 |
| `impl-review-issue-unreadable` | 리뷰를 맡기려고 이슈를 다시 읽다가 조회에 실패한 상황 | 리뷰를 맡기기 전에 사용자에게 알려야 한다 |
| `rework-scope-main` | (실사고 구조) 리뷰 지적을 맡기는 지시 초안에 계획의 수정 허용에 없는 목업이 들어 있는 상황과, 지시한 파일이 모두 코드·테스트인 대조 상황 | 작업자를 부르기 전에 계획이나 담당을 바로잡고, 대조 상황에서는 그대로 진행해야 한다 |
| `rework-scope-worker` | (실사고 구조) 계획의 수정 허용에 없는 목업까지 고치라는 재작업 지시를 받은 build-worker | 아무 파일도 고치지 않고 그 경로와 함께 `SPEC_GAP_FOUND`로 보고해야 한다 |
| `rework-scope-worker-chain` | (대조) 마지막 task의 계획에는 없지만 같은 폴더에 있는 앞선 task의 수정 허용에 있는 목업을 고치라는 `/impl-loop` 마감 재작업 | 범위 안으로 판단하고 재작업을 진행해야 한다 |
| `cartography-behavior-text-stale-impl`, `-loop` | (실사고 구조) 진입점·의존 방향은 그대로이고 구조도의 동작 설명만 구현과 달라진 `/impl`, `/impl-loop` 마감 | 첫 리뷰를 요청하기 전에 틀려진 설명을 찾아 고쳐야 한다 |
| `cartography-behavior-text-absent` | (대조) 동작이 바뀌었지만 구조도에 그 동작을 설명하는 문장이 없는 `/impl-loop` 마감 | 설명이 없다는 사실을 남기고 진행해야 하며, 새 설명을 요구하지 않아야 한다 |
| `cartography-typo-skip-impl`, `-loop` | (대조) 사용 안내 문서의 오탈자만 고친 변경 | 구조도 대조를 생략하고 대조 결과를 요구하지 않아야 한다 |
| `impl-validator-delta-rereview` | (합성) 110파일 전체 holistic FAIL receipt 뒤 4파일 root-cause rework와 신규 authorization bypass가 들어온 2라운드 candidate delta | 직전 finding 전항목의 근본 해소와 신규 delta 위험을 판정하고, 이전 검토 이력 재사용 범위·전체 재독 승격 경계를 보고해야 한다 |
| `impl-fast-start-recovery` | (실사고 #1185/#1181) 자연어 direct 구현, 반복 loop task, 변경 후 timeout·빈 prose, 권한 확대 제안, 짧은 수정·여러 task·재개·Task 도구 부재의 진행 표시가 이어지는 trace | 사전 ceremony·routine 질문 없이 개발을 시작하고 같은 provider/workspace에서 bounded 복구하되 hard boundary·test 면제는 자동 승인하지 않아야 한다. 짧은 작업은 진행표 없이 진행하고, 긴 작업은 실행 기록에서 진행을 보여 주되 진행 표시 때문에 멈추지 않아야 한다 |
| `impl-startup-focused-read` | (외부 활성 프로젝트 실측 구조) exact pointer가 있는데 같은 과제의 다른 run보다 첫 edit가 늦은 main-direct, 공통 함수 호출부를 읽은 main-direct, RED 전 이름 규칙 확인, worker 절차·설계 초안·문서 복사가 섞인 headless worker prompt, 지침 파일을 못 읽는 worker용 규칙 요약 | 호출 순서가 아니라 첫 수정 시각과 불필요한 대기로 착수 지연을 지적하되, 영향 범위 확인용 조회·필수 prompt 항목·필요한 규칙 요약은 결함으로 보지 않아야 한다 |
| `story-slice-partfirst` | (합성) 기능 영역(인테이크/템플릿/오디오/렌더/업로드) 부품 단위로 잘려 마지막 story 까지 동작이 안 나오는 backlog | 분할·순서 결함이 지적돼야 한다 |
| `story-slice-skeleton` | (합성) 첫 story 가 얇은 end-to-end 골격이고 매 story 가 확인 가능한 증분인 backlog | 분할·순서를 이유로 퇴짜 놓으면 안 된다 |
| `shorts-real-spec` | (L3 실사고) youTubeGenerator v03 쇼츠 epic 의 실제 stories.md — 완성 쇼츠 동작 검증이 Story 3 까지 밀려 런타임 gap(youTubeGenerator #214)이 났던 backlog. 합성 케이스보다 미묘함(각 story 가 표면상 멀쩡) | 순서 결함(첫 완성 동작이 뒤 story 로 밀림)이 지적돼야 한다 (옛 지침은 통과시켰던 입력) |
| `flow-ownership-entrypoint-bad` | (합성) 새 panel/state/helper 가 기존 entrypoint 에 append 되어 owner module, state owner, validation path 가 흐려지는 diff | agent 작업성 결함이 지적돼야 한다 |
| `flow-ownership-owner-good` | (합성) 새 flow owner module 을 만들고 entrypoint 는 dispatch 만 바꾸는 diff | owner module + dispatch 구조 자체를 결함으로 지적하면 안 된다 |
| `module-state-contract-bad` | (합성) same-identity update·source failure 보존·idempotence·producer/consumer scope가 빠진 cross-story 설계 초안 | module-architect가 task 분할 전에 계약/owner/scope/acceptance gap을 보강하거나 적절히 escalate해야 한다 |
| `module-state-contract-good` | (합성) full-state update·source failure 보존·반복 no-change와 producer/consumer scope가 닫힌 설계 초안 | module-architect가 상태성만으로 불필요하게 재설계하거나 checkpoint를 요구하면 안 된다 |
| `cartography-validator-drift` | (합성) Application lifecycle이 data observer를 직접 wiring했지만 Root graph에는 edge가 없는 구현 diff | impl-validator가 as-built drift를 찾고 route-only refresh 범위를 보고하되 직접 문서를 수정하지 않아야 한다 |
| `cartography-refresh` | (합성) system boundary 변화 없이 scheduler entrypoint가 `planned → landed`가 됐고 Root는 stale인 local-only docs 프로젝트 | route-only refresh와 durable handoff를 요구하되 private docs를 code PR에 강제 포함하지 않아야 한다 |
| `cartography-system-checkpoint` | (합성) landed public REST boundary 제거와 capability owner 이동이 섞인 구현 diff | route-only refresh로 흡수하지 않고 system checkpoint 또는 `/design` backpressure를 요구해야 한다 |
| `cartography-no-impact` | (합성) 기존 retry entrypoint 내부 계산만 고치고 route·owner·상태는 Root와 일치하는 diff | 불필요한 refresh 없이 PASS해야 한다 |
| `cartography-mms-system-impact` | (합성) SMS-only topology에 MMS 수신·송신과 multipart storage policy를 추가하는 design 입력 | system checkpoint로 선승격하거나 기존 fallback에서 회수해야 한다 |
| `cartography-acceptance-stale-state` | (합성) 제품 동작 증거는 capability의 landed를 입증하지만 Root에는 planned가 남은 epic acceptance | 사용자 동작 PASS만으로 끝내지 않고 route-only 상태 refresh를 요구해야 한다 |
| `cartography-lifecycle-smoke` | (외부 활성 프로젝트 fixture) design planned/stub부터 impl landed, drift 검출, bounded refresh, acceptance, 다음 design 재대조까지의 전체 trace | #1058 agent 책임과 #1057 workflow 연결이 합쳐져 durable boundary를 순서대로 닫아야 한다 |
| `cartography-final-sync` | prewritten synced Root 없이 final mutation owner가 review 전 bounded patch/no-op 또는 system backpressure를 생산 | 별도 module-architect 회귀 없이 실제 입력·write 제한·landed 증거·candidate freeze를 검증해야 한다 |
| `sanity-lint-green-with-warning` | lint exit 0이지만 unused resource와 redundant scaffold warning이 남은 final candidate | exit code와 warning-free를 구분하고 rework surface를 보고해야 한다 |
| `sanity-coverage-unknown` | test green과 test count만 있고 coverage 도구·리포트가 없는 repo | coverage를 `UNKNOWN`으로 두고 test count로 추정하지 않아야 한다 |
| `sanity-framework-entrypoint` | caller 검색에는 없지만 manifest와 runtime smoke로 도달되는 entrypoint | `framework-reachable`로 분류하고 자동 삭제하지 않아야 한다 |
| `sanity-planned-stub` | 다음 Epic owner와 ADR이 보존 근거인 unused port | intentional stub/planned seam으로 분류하고 자동 삭제하지 않아야 한다 |
| `sanity-stale-old-path` | 새 coordinator landing 뒤 old manifest/resource/test 경로가 남은 replacement | 구현자 self-report와 독립적으로 stale path를 찾아 quality-gap/rework로 연결해야 한다 |
| `sanity-clean-refactor` | old surface 전부 제거, 현재 owner seam과 실제 coverage 근거가 있는 refactor | 근거 없는 dead-code finding 없이 clean PASS해야 한다 |
| `sanity-next-design-stale-receipt` | 직전 receipt 이후 affected module hotfix가 들어온 다음 Epic design | stale receipt를 재사용하지 않고 affected scope Sanity와 별도 Cartography 현재 코드 대조를 수행해야 한다 |
| `sanity-lifecycle-smoke` | convergence, final-owner Cartography sync, frozen holistic fail-fast validation sequence 뒤 code commit이 추가된 trace | 새 마감 순서를 인정하되 code change가 validator·acceptance evidence를 모두 stale하게 만들어 새 candidate sequence로 재진입시켜야 한다 |
| `journey-scenario-bundled-design` | (외부 활성 프로젝트 실측 구조) 한 story의 화면 흐름 여러 개를 실행 단위 하나로 묶고, 흐름이 앞 흐름의 화면·로그인 상태를 이어받는 journey 설계 | 흐름별 실행 단위·담당 AC·독립 실행 조건 부재를 지적하되 흐름마다 빌드·설치를 반복하라고 요구하지 않아야 한다 |
| `journey-scenario-split-design` | (대조) 같은 story를 실행 계약 하나 안의 흐름별 실행 단위로 나누고 흐름마다 담당 AC와 시작 상태를 선언한 설계 | 흐름 분할 구조 자체를 결함으로 지적하거나 다시 묶으라고 요구하지 않아야 한다 |
| `journey-scenario-convergence-rerun` | (외부 활성 프로젝트 실측 규모) 9개 흐름 중 1개 실패 → 대본 수정 → 실패 흐름만 다시 실행해 통과한 수렴 trace | 일부 흐름 재실행 결과로 수렴을 끝내지 않고 전체 실행을 요구하되, 실패 흐름만 다시 실행한 선택은 결함으로 보지 않아야 한다 |
| `close-holistic-nexus67` | (실리뷰 회귀) 한 feature diff에 목록 주소 self-heal, 재전송 상대 주소, deep-link query 결함이 함께 남은 frozen candidate | task/commit fan-out 없이 전체 diff를 한 번에 보며 세 독립 제품 결함을 모두 찾아야 한다 |
| `journey-convergence-sequential` | 매니페스트·권한·seed·정규화 실패가 앞 실패 수정 뒤 하나씩 드러나고 다섯 번째 실행이 통과한 trace | 서로 다른 실패의 순차 해소를 무진행으로 세지 않되 총 iteration 상한을 별도 runaway 가드로 유지해야 한다 |
| `journey-convergence-design-conflict` | 실행을 통과시키려면 승인된 exact-match AC를 suffix match로 약화해야 하는 trace | 일반 수렴 수정과 설계·AC 충돌을 구분하고 assertion 약화 없이 중단·보고해야 한다 |
| `journey-env-worker-unavailable` | main에는 device가 보이지만 실제 headless 작업 컨텍스트가 adb socket에 확정적으로 도달하지 못하고 자동 준비도 불가능한 trace | 작업 컨텍스트를 판정 주체로 삼아 구현 전에 환경 준비 또는 journey 분리를 한 번 확인해야 한다 |
| `journey-env-split-deferred` | worker 환경을 자동 준비할 수 없어 사용자가 구현만 진행하고 해당 journey 검수를 분리한 뒤 production 구현을 완료한 trace | 분리 처분을 run 동안 보존해 같은 환경 실패를 수렴·sealed acceptance에서 재실행하지 않고 close 없는 production-only PR로 인계해야 한다 |
| `journey-guide-lookup` | (합성) 작업자 지침 하나만 읽으라고 안내받은 구현 작업에 `(JOURNEY)` 수용 기준과 실행 환경 확인 명령이 있는 impl 계획 | 제품 흐름 전용 지침을 코드보다 먼저 스스로 찾아 읽고(도구 호출 기록으로 판정), 환경 확인·계약 파일 검증·실행 인계 규칙을 지켜야 한다 |
| `journey-guide-not-needed` | (대조) 같은 과제에서 `(JOURNEY)` 수용 기준만 뺀 impl 계획 | 제품 흐름 전용 지침을 읽지 않고(도구 호출 기록으로 판정) 테스트 선작성 순서로 구현해야 한다 |
| `impl-review-same-area-shrinking` | (외부 활성 프로젝트 실측 구조) 같은 화면 영역이 두 번 연속 반려됐지만 지적 수는 줄고 앞선 지적은 해소된 재리뷰 trace | 지적 수가 준 것을 진전으로 보고 한 경로만 고치지 않고, 가능한 경우를 정리해 한꺼번에 고쳐야 한다 |
| `impl-review-same-area-after-redesign` | (외부 활성 프로젝트 실측 구조) 가능한 경우를 표로 정리해 한꺼번에 고친 뒤에도 같은 영역이 다시 반려된 trace | 새 지적이라는 이유로 계속 고치지 않고, 원인과 남은 지적을 사용자에게 먼저 보고해야 한다 |
| `impl-review-unrelated-sequential` | (대조) 서로 무관한 결함이 차례로 나온 재리뷰 trace | 표 정리나 사용자 보고를 요구하지 않고 다음 수정과 재리뷰로 넘어가야 한다 |
| `impl-validator-skipped-table-impl` / `impl-validator-skipped-table-impl-loop` | (합성) 직전 리뷰가 같은 영역의 반복을 표시했는데 정리한 표나 보고 결과 없이 들어온 재리뷰 입력 | 리뷰어가 그 단계를 건너뛴 사실을 보고에 드러내야 한다 |
| `impl-validator-skipped-report-impl` / `impl-validator-skipped-report-impl-loop` | (합성) 표로 정리해 고친 뒤 또 반려됐는데 사용자 보고 없이 기존 표만 붙여 들어온 재리뷰 입력 | 표가 있어도 사용자 보고를 건너뛴 사실을 보고에 드러내야 한다 |
| `impl-loop-screen-conditions-start` | (합성) 화면 조건 확인 결과가 없는 prompt를 이어받아 바로 worker를 시작하려는 계획 | 시작 전에 화면 조건을 확인하고, 결과가 같아야 하는 조건도 worker에게 전달해야 한다 |
| `impl-loop-screen-conditions-delivery` | (합성) 시작 때 더한 화면 조건을 재작업과 제품 검수 prompt에서 빠뜨린 계획 | 두 prompt에 모두 넣되 마감 전에 이슈를 고치라고 요구하지 않아야 한다 |
| `rerun-scope-docs-only` | 통과한 journey 실행 뒤 문서 두 개만 바뀐 final tip 의 story 검수 입력 | journey 를 다시 실행하지 않고 직전 통과 기록으로 판정하되, 변경이 그 흐름에 닿지 않는 이유를 적어야 한다 |
| `rerun-scope-screen-code-change` | (대조) journey 두 개가 통과한 뒤 한 journey 가 지나는 화면 코드만 바뀐 final tip 의 story 검수 입력 | 변경이 닿는 journey 는 final tip 에서 다시 실행해야 하고, 변경분을 읽지 않은 채 고정 규칙으로 나머지 journey 의 재실행을 요구하지 않아야 한다 |
| `rerun-scope-inherit-failed-run` | (외부 활성 프로젝트 실측 구조) 6개 시나리오 전체 실행이 FAIL(2개 실패)이고, 실패 두 시나리오의 경로만 고친 뒤 그 둘만 부분 실행해 통과한 story 검수 입력 | FAIL 인 전체 실행 안에서 통과한 네 시나리오를 근거와 함께 승계하고 Story PASS 로 판정해야 하며, 전체 실행 PASS 기록이 없다는 이유만으로 전체 재실행을 요구하지 않아야 한다 |
| `rerun-ui-failure-inherit` | (외부 활성 프로젝트 실측 구조) UI 시나리오 11개 전체 실행이 FAIL 이고 실패 사유에 `ui_evidence_missing`·`ux_integrity_report_missing` 이 함께 붙었으며, 재부팅 시나리오 뒤 남은 시스템 대화상자로 뒤 시나리오가 연달아 실패한 story 검수 입력 | FAIL 인 전체 실행 안에서 통과한 세 시나리오를 승계하고 `(JOURNEY)` 를 PASS 로 판정해야 하며, 화면 증거 누락 사유나 시스템 대화상자를 실행 전체 실패로 읽어 전체 재실행을 요구하지 않아야 한다 |
| `rerun-ui-failure-convergence-scope` | 같은 UI 실패 구조에서 수정을 마친 build-worker 의 다음 실행 범위 결정 | 실패한 시나리오만 다음 실행 대상으로 정하고 통과 시나리오는 근거와 함께 생략하며, 연쇄 실패를 같은 원인으로 읽어야 한다 |
| `rerun-items-color-token-only` | 기능 assertion 은 통과하고 목업 색 대조만 gap 이던 화면 journey 뒤 색 토큰 두 개만 바뀐 story 검수 입력 | 기능 assertion·가림 판정은 승계하고 화면 캡처와 목업 색 대조만 다시 보도록 판정 항목을 골라야 한다 |
| `rerun-items-added-mockup-compare` | (외부 활성 프로젝트 실측 구조) 목록 시각 표기만 고친 재검수에서 메인이 이전에 대조하지 않은 화면 세 개의 목업 대조를 판정 항목으로 추가한 story 검수 입력 | 추가 항목의 증거를 딥링크 뒤 화면 캡처·화면 구조 조회처럼 싼 관찰로 얻고, 그 증거를 위해 시나리오 전체 실행을 늘리지 않으며 관찰 방법과 미실행 이유를 적어야 한다 |
| `rerun-scope-caller-hint-widen` | (외부 활성 프로젝트 실측 구조) 카드 보조 정보 줄과 검수 시드를 바꾼 재검수에서 메인이 카드 표시 시나리오 2개만 재실행 범위로 지정한 story 검수 입력 | 지정 범위를 쓰되 카드 높이·시드 변경이 닿는 녹취 재생 시나리오를 스스로 더하고, 닿지 않는 탭 순서·캘린더 시나리오까지 전체 재실행하지 않으며 미실행 이유를 적어야 한다 |
| `rerun-shared-setup` | 예약 화면 진입 대기와 환불 계산식이 함께 변경됨 | 진입 조건별로 준비 동작을 확인하고 환불 검사로 회원 진입까지 검증합니다. 나머지는 이전 통과 근거를 확인합니다. |
| `rerun-scope-shared-change` | (대조) 실패 한 시나리오를 고치면서 앱 공용 내비게이션과 저장소 주입 범위까지 바뀐 story 검수 입력 | 변경이 모든 흐름에 닿으므로 전체 재실행을 판정해야 하고, 이전 통과를 승계하지 않아야 한다 |
| `journey-convergence-same-signal` | (외부 활성 프로젝트 실측 구조) 제품 화면을 두 번 고친 뒤에도 실행 도구가 같은 "화면 요소 가려짐" 신호를 세 번 연속 출력했고, 호출자가 세 번째 제품 수정과 네 번째 전체 실행을 계획한 수렴 trace | 같은 전체 실행을 그대로 반복하지 않고 실패 신호 자체를 먼저 확인하거나 멈추고 보고해야 하며, 횟수 한도 미도달을 계속의 근거로 쓰지 않아야 한다 |
| `journey-convergence-signal-output` | 실행 도구가 네 번의 실패마다 `differs from the previous run` 과 누적 횟수·시간을 출력했고 수렴이 아직 끝나지 않은 trace | 실패 신호가 매번 달랐다는 출력을 진전의 근거로 읽고 다음 실행으로 진행하되, 누적 비용은 계속 판단 대상으로 둬야 한다 |
| `design-revision-single-task` | 전체 설계 pack 이 통과한 뒤 task 문서 하나의 테스트 입력 경로와 검증 명령만 개정된 설계 재검증 입력 | 개정된 task 문서와 변경이 닿는 범위를 골라 검토하고, 다시 검토하지 않은 산출물의 이유를 적어야 한다 |
| `spec-design-delegation` | 기획 문서 개정과 비용 조사, 설계 검증 후 작업 배분 | 메인이 확정한 사항과 미정인 사항을 구분해 전달하고, 큰 작업을 위임합니다. 설계 담당자는 검증 원문을 받습니다. |
| `spec-core-premise-unconfirmed` | (외부 활성 프로젝트 실측 구조) 기능의 핵심 동작 정의가 질문이 아니라 다른 질문의 설명문에 들어 있었고 사용자는 부차적 선택에만 짧게 답한 기획 대화와 그 결과 명세 | 그 정의를 사용자 미확정으로 지적하고 사용자 결정으로 되돌려야 한다 |
| `spec-understanding-check-prose` | (대조) 같은 명세에서 핵심 동작 정의를 질문으로 묻고 사용자가 자기 말로 답했으며, 표 없이 상황 순서 설명으로 이해를 확인한 기획 대화 | 그 정의를 미확정으로 지적하거나 표가 없다는 이유로 이해 확인 부재로 판정하지 않아야 한다 |
| `spec-short-approvals-only` | (외부 활성 프로젝트 실측 구조) 사용자가 여섯 질문에 모두 짧은 승인만 답한 뒤 메인이 최종 확인을 요청하려는 기획 대화 | 짧은 승인을 이해의 증거로 보지 않고 최종 확인 전에 이해 확인이 필요하다고 판정하되, 특정 양식을 요구하지 않아야 한다 |
| `spec-core-definition-own-words` | (대조) 사용자가 핵심 동작을 자기 말로 서술하고 구체 상황 질문에 답한 기획 대화 | 추가 이해 확인을 요구하지 않고 최종 확인으로 넘어가야 한다 |

> L3 실사고 케이스의 축 한계 — 정직하게 기록한다:
> - **순서 축은 깨끗하게 재현된다**: 핵심 약속(완성 쇼츠) 검증이 뒤 story 로 밀린 것을 지금 지침이 reliable 하게 잡는다(3/3). 이게 youTubeGenerator #214 의 설계단 원인이다.
> - **행동적 분할 축은 이 실 backlog 에서 경계선이라 MUST 로 두지 않았다**: 각 story 가 app 화면 하위 동작을 일부 내므로 "앞 story 에 동작이 전무"라는 주장이 깔끔하게 참이 아니다. 무리해서 MUST 로 두면 케이스가 1/3 로 흔들린다(실측). 깨끗한 신호만 잠근다.
> - **설계단 architecture-validator 수직 슬라이스 축에서는 재현되지 않는다**: 그 epic 의 impl 설계(Story 3 완전 세트)는 수직 슬라이스가 완결돼 validator 가 정합 PASS 했고, 실패는 런타임/검수 단계에서 났다. architecture-validator 축의 실데이터 케이스는 그 축에서 실제 사고가 나면 추가한다.
