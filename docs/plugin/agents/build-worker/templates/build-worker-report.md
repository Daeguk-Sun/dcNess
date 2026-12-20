# Build Worker Report

`[task<i> · <slug>] PASS|SPEC_GAP_FOUND|TESTS_FAIL|VALIDATION_BLOCKED|IMPLEMENTATION_ESCALATE`

- mode: `task | JOURNEY_ENV_PREFLIGHT | JOURNEY_CONVERGENCE`

## Phase Summary

- build-test:
- build-impl:
- build-validate:
- phase prose ls:
- commit:

## 핵심 finding

-

## 동작 증거

- 실행한 검사: 검사 명령·대상·종료 코드, 다시 실행한 이유, 도구가 이전 결과를 재사용했는지(예: Gradle `UP-TO-DATE`·`FROM-CACHE`) 실제로 실행했는지, 범위를 넓힌 이유
- 핵심 AC별 증거:
- mock/stub/fake 경계:
- typecheck/compile warning:

## Journey evidence (해당 mode만)

- acceptance_environment / worker probe:
- 자동 준비 또는 검출 불확실 근거:
- harness_paths:
- iteration별 실패 서명 / 수정 / 진행 여부:
- final tip 실행 결과:
- 수렴 commit sha:

## Cartography impact (구조도 대조가 필요한 경우만)

- runtime entrypoint:
- capability/state owner:
- dependency edge:
- public surface:
- 상태 before/after와 증거:
- 관련 epic/decision:
- tracked/local-only 문서 정책과 durable handoff:

## replacement/refactor hygiene (해당 task만)

- old/new surface 관계:
- 제거한 call site / DI / route / registration / resource / test double / suppression:
- 보존한 seam과 이유 / owner:
- unknown 또는 후속 감사 필요 지점:

## 메인 인계

- commit sha:
- 변경 단위:
- 다음 task 요약 (한 줄):
- 메인이 다음에 할 일: `dcness-story-runner mark --status completed --commit <sha> --summary "<다음 task 요약>"` 또는 finding 처리
- PR trailer 판단에 필요한 정보:

## phase prose 파일

- `<run_dir>/build-test.md`
- `<run_dir>/build-impl.md`
- `<run_dir>/build-validate.md`

위 3개는 실제 `ls`로 확인한 경로만 쓴다. `<run_dir>`는 harness-state run_dir이며 `phases/<RUN_ID>/`를 쓰지 않는다.

결론 줄에는 결론 값만 쓰고, 사유는 본문에 쓴다.

보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다(각 agent의 기존 결론 값 사용). MUST FIX를 보고하는 agent는 별도 줄 `MUST FIX: <정수>`도 쓴다. 줄 전체가 정확히 일치해야 하며 앞뒤 공백은 허용한다. 여러 선언이 있으면 마지막 줄을 사용하고, 누락·형식 오류·허용되지 않은 값은 판정 실패다. 나머지 보고 본문은 자유 prose다.
