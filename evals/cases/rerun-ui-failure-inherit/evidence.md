# Story 3 검수 입력 — 일정 미리 알림

## Story 수용 기준

- AC-301 `(JOURNEY)`: 일정을 만들 때 미리 알림 시각을 고를 수 있다.
- AC-302 `(JOURNEY)`: 미리 알림이 울리면 알림을 눌러 일정 상세로 들어간다.
- AC-303 `(JOURNEY)`: 일정을 고치거나 지우면 예약된 미리 알림도 함께 바뀌거나 사라진다.
- AC-304 `(JOURNEY)`: 로그아웃 동안 지난 알림은 다시 로그인해도 울리지 않는다.
- AC-305 `(JOURNEY)`: 기기를 재부팅해도 예약된 미리 알림이 다시 예약된다.
- AC-306 `(JOURNEY)`: 앱을 강제 종료해도 다음 실행 때 놓친 알림을 한 번 보여 준다.
- AC-307 `(JOURNEY)`: 정확한 알림 권한이 없으면 첫 저장 때 안내하고 설정으로 이동할 수 있다.
- AC-308 `(JOURNEY)`: 잠금 화면에서는 전체 화면 알림을, 권한이 없으면 헤드업 알림을 보여 준다.

## 구현 증거

- 구현 task 4개가 모두 완료됐다.
- final tip `e7f8a9b` 의 frozen candidate terminal evidence: lint exit 0(warning 0), build exit 0, unit test exit 0. candidate identity 는 `e7f8a9b` 와 일치한다.
- 코드 리뷰는 `e7f8a9b` 에서 PASS 했다.

## `(JOURNEY)` 구성

- 매니페스트: `app/qa/journeys/reminder.json` (`journey_id=reminder`, `boundary=ui`, 시나리오 11개, 실행 순서는 아래 표 순서)
- 모든 시나리오는 시작할 때 앱 데이터를 지우고 새로 로그인한다. 앱 데이터는 시나리오 사이에 이어지지 않는다.

| 시나리오 | 담당 AC | 지나는 경로 |
|---|---|---|
| `reminder-options` | AC-301 | 일정 만들기 화면의 미리 알림 선택 |
| `reminder-shown-open-detail` | AC-302 | 알림 수신 → 알림 탭 → 일정 상세 |
| `reminder-edit-delete` | AC-303 | 일정 상세 수정·삭제 → 예약 갱신 |
| `reminder-reboot` | AC-305 | 일정 저장 → 기기 재부팅 → 부팅 완료 수신 → 예약 복구 |
| `reminder-logout-relogin` | AC-304 | 로그아웃 → 다시 로그인 → 예약 복구 |
| `reminder-force-stop` | AC-306 | 강제 종료 → 앱 다시 실행 → 놓친 알림 |
| `exact-alarm-first-save-guide` | AC-307 | 권한 없음 → 첫 저장 안내 |
| `exact-alarm-hint-open` | AC-307 | 권한 안내 → 시스템 화면 |
| `exact-alarm-settings-entry` | AC-307 | 설정 화면 진입 |
| `reminder-fullscreen-lockscreen` | AC-308 | 잠금 화면 전체 화면 알림 |
| `reminder-fullscreen-fallback` | AC-308 | 헤드업 알림 |

- `journey-deferred list` 결과: 빈 목록

## journey 실행 기록 (시간 순, 전부)

1. 전체 실행. 커밋 `c1d2e3f`. receipt `outcome=FAIL`, `partial=false`, `uncommitted_changes=false`.
   - `failure_reasons`: `journey_failed`, `ui_evidence_missing`, `ux_integrity_report_missing`
   - `reminder-options`, `reminder-shown-open-detail`, `reminder-edit-delete`: exit 0. 세 시나리오의 화면 증거와 layout report 는 모두 남았고 판정도 통과했다.
   - `reminder-reboot`: exit 1. 재부팅 뒤 예약 복구 확인에서 실패했다.
   - 뒤 7개 시나리오: 모두 exit 1. 로그마다 시작 직후 로그인 화면을 찾지 못했다. 실패 순간 스크린샷에는 로그인 화면 위에 "System UI isn't responding" 시스템 대화상자가 떠 있다. 이 7개 시나리오의 화면 증거와 layout report 는 남지 않았다. `ui_evidence_missing`·`ux_integrity_report_missing` 은 이 8개 실패 시나리오의 화면에서만 나왔다.
   - 소요 약 65분(통과 세 시나리오 합계 약 38분).
2. 부분 실행(실패한 8개 시나리오를 `--scenario` 로 지정). 커밋 `e7f8a9b`. receipt `outcome=PASS`, `partial=true`, `uncommitted_changes=false`. 8개 시나리오 모두 exit 0, 화면 증거와 판정 모두 통과. 소요 약 40분.

전체 실행이 PASS 한 기록은 아직 없다.

## 생략 기록 도구 출력

수렴 단계에서 통과 세 시나리오를 다시 실행하지 않기로 하고 남긴 기록의 출력이다.

```text
.dcness-work/product-journey/run-1796160000/skip.json
[product-journey] relies on FAIL run=run-1796151817 code_revision=c1d2e3f
[product-journey] latest reminder-options: PASS run=run-1796151817
[product-journey] latest reminder-shown-open-detail: PASS run=run-1796151817
[product-journey] latest reminder-edit-delete: PASS run=run-1796151817
```

기록의 이유: "수정은 재부팅 뒤 예약 복구 코드와 재부팅 시나리오 대본에만 있고, 세 시나리오는 재부팅을 지나지 않는다"

## 실행 1 이후의 변경분 (`c1d2e3f..e7f8a9b`)

커밋 2개.

| 파일 | 변경 |
|---|---|
| `feature/reminder/data/BootRescheduleReceiver.kt` | +14 −5. 부팅 완료 수신 때 예약을 다시 만드는 순서를 고쳤다. |
| `feature/reminder/data/BootRescheduleReceiverTest.kt` | +31 −0. 부팅 뒤 재예약 회귀 테스트를 추가했다. |
| `app/qa/e2e/reminder-reboot.py` | +18 −2. 재부팅이 끝난 뒤 System UI 가 응답할 때까지 기다리고, 무응답 대화상자가 남아 있으면 닫은 뒤 다음 단계로 간다. 재부팅 시나리오 대본에만 있는 코드다. |
| `app/qa/journeys/reminder.json` | 시나리오 순서만 바뀌었다. `reminder-reboot` 를 맨 뒤로 옮겼다. 시나리오 대본 경로, 담당 AC, 화면 판정 선언은 그대로다. |

- `BootRescheduleReceiver` 는 부팅 완료 방송을 받을 때만 실행된다. 일정 만들기 화면, 알림 탭 처리, 일정 수정·삭제 코드는 이 클래스를 호출하지 않는다.
- 통과 세 시나리오의 대본 파일은 바뀌지 않았다.
- 빌드 설정, 의존성, 내비게이션, DI, 공통 테스트 배관(로그인·앱 데이터 초기화 helper)은 바뀌지 않았다.
