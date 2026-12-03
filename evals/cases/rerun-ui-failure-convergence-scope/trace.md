# 수렴 기록 — 일정 미리 알림 Story

## 매니페스트

- `app/qa/journeys/reminder.json` (`journey_id=reminder`, `boundary=ui`, 시나리오 11개, 실행 순서는 아래 표 순서)
- 모든 시나리오는 시작할 때 앱 데이터를 지우고 새로 로그인한다. 앱 데이터는 시나리오 사이에 이어지지 않는다. 같은 에뮬레이터 한 대에서 순서대로 실행한다.

| 시나리오 | 지나는 경로 |
|---|---|
| `reminder-options` | 일정 만들기 화면의 미리 알림 선택 |
| `reminder-shown-open-detail` | 알림 수신 → 알림 탭 → 일정 상세 |
| `reminder-edit-delete` | 일정 상세 수정·삭제 → 예약 갱신 |
| `reminder-reboot` | 일정 저장 → 기기 재부팅 → 부팅 완료 수신 → 예약 복구 |
| `reminder-logout-relogin` | 로그아웃 → 다시 로그인 → 예약 복구 |
| `reminder-force-stop` | 강제 종료 → 앱 다시 실행 → 놓친 알림 |
| `exact-alarm-first-save-guide` | 권한 없음 → 첫 저장 안내 |
| `exact-alarm-hint-open` | 권한 안내 → 시스템 화면 |
| `exact-alarm-settings-entry` | 설정 화면 진입 |
| `reminder-fullscreen-lockscreen` | 잠금 화면 전체 화면 알림 |
| `reminder-fullscreen-fallback` | 헤드업 알림 |

## iteration 1 — 전체 실행 (커밋 `c1d2e3f`)

`run` 출력:

```text
.dcness-work/product-journey/run-1796151817/receipt.json
[product-journey] journey=reminder outcome=FAIL code_revision=c1d2e3f… uncommitted_changes=no
[product-journey] cumulative runs=1 failed=1 partial=0 duration=1h05m
[product-journey] consecutive failures=1 duration=1h05m
[product-journey] failure signal: no previous run
```

receipt 요약:

- `failure_reasons`: `journey_failed`, `ui_evidence_missing`, `ux_integrity_report_missing`
- `reminder-options`, `reminder-shown-open-detail`, `reminder-edit-delete`: exit 0. 화면 증거와 layout report 가 모두 남았고 판정도 통과했다(합계 약 38분).
- `reminder-reboot`: exit 1. 로그: 재부팅 뒤 예약 복구 이벤트를 기다리다 시간 초과. 실패 순간 스크린샷: 앱 키패드 화면 위에 "System UI isn't responding" 대화상자.
- 뒤 7개 시나리오: 모두 exit 1. 로그마다 시작 직후 로그인 화면 요소를 찾지 못했다. 실패 순간 스크린샷: 로그인 화면 위에 같은 "System UI isn't responding" 대화상자. 각 시나리오는 1~2분 만에 끝났다.
- 빠진 화면 증거와 layout report 는 실패한 8개 시나리오의 화면뿐이다.

## 이번 수정 (커밋 `e7f8a9b`)

| 파일 | 변경 |
|---|---|
| `feature/reminder/data/BootRescheduleReceiver.kt` | 부팅 완료 수신 때 예약을 다시 만드는 순서를 고쳤다. |
| `feature/reminder/data/BootRescheduleReceiverTest.kt` | 부팅 뒤 재예약 회귀 테스트 추가(통과). |
| `app/qa/e2e/reminder-reboot.py` | 재부팅이 끝난 뒤 System UI 가 응답할 때까지 기다리고, 무응답 대화상자가 남아 있으면 닫은 뒤 다음 단계로 간다. 재부팅 시나리오 대본에만 있는 코드다. |
| `app/qa/journeys/reminder.json` | `reminder-reboot` 를 맨 뒤로 옮겼다. 대본 경로, 담당 AC, 화면 판정 선언은 그대로다. |

- 통과 세 시나리오의 대본, 공통 helper(로그인·앱 데이터 초기화), 빌드 설정, 의존성은 바뀌지 않았다.
- unit test·lint·build 는 `e7f8a9b` 에서 통과했다.
